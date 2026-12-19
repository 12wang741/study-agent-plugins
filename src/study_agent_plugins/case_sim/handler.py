"""「病例模拟」流程处理器（OSCE / 标准化病人）。

阶段：intake 接诊 → history 问病史 ⇄ exam 体格检查 ⇄ tests 开检查 → diagnosis 诊断与鉴别 → management 处理
→ debrief 评分复盘 → done。

披露台账（核心约束）：
- 模型扮演病人，但看不到病例的隐藏内容。病史只给模型条目 id 和标题；查体、检查连清单都不给。
- 学生问到什么，模型调用 ``case_sim_reveal``（本模块的 ``reveal`` 动作）：``quote`` 必须是学生最近一句话里的原文，
  病史按 id 揭示，查体 / 检查按学生说的项目名由程序匹配。程序把病例原文返回并记进台账（``data["ledger"]``）。
  模型只能复述台账里的事实；台账外的内容一律「不清楚 / 本病例未提供」。
- 评分全部由程序按台账和学生原话计算（:func:`score_case`），模型只写定性反馈。

病例只能来自病例库（内置示例 + 数据目录 ``cases/`` 下人写的病例文件），不接受模型现场生成的病例：扮演病人的模型
如果自己写了病例，就知道全部隐藏内容和标准答案，披露台账和程序评分都失去意义。
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from study_agent_plugins.case_sim.cases import normalize, summary
from study_agent_plugins.cards import CardIn
from study_agent_plugins.errors import PluginError

REVEAL_PHASES = {"history": "history", "exam": "exam", "tests": "test"}
KIND_TITLES = {"history": "病史", "exam": "查体", "test": "检查"}
SAID_PHASES = ("diagnosis", "management", "debrief")
MAX_SAID = 20
MAX_CATALOG = 30
GENERIC_EXAMS = {"全身查体", "体格检查", "查体", "全面查体", "全身检查", "全部", "所有", "全套"}
PENALTY = {"不必要": 2, "有害": 5}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class IntakePatch(_Strict):
    case_id: str = Field(pattern=r"^[A-Za-z0-9_.-]{1,40}$")


class DebriefPatch(_Strict):
    feedback: str = Field(min_length=1, max_length=600)
    weak_points: list[str] = Field(default_factory=list, max_length=3)
    cards: list[CardIn] = Field(min_length=1, max_length=8)

    @model_validator(mode="after")
    def _weak(self) -> "DebriefPatch":
        if any(not item.strip() or len(item) > 80 for item in self.weak_points):
            raise ValueError("每条薄弱点需要是 1–80 字")
        return self


PATCH_MODELS: dict[str, type[BaseModel]] = {"intake": IntakePatch, "debrief": DebriefPatch}


class RevealArgs(_Strict):
    kind: Literal["history", "exam", "test"]
    quote: str = Field(min_length=2, max_length=200)
    ids: list[str] = Field(default_factory=list, max_length=5)
    names: list[str] = Field(default_factory=list, max_length=5)

    @model_validator(mode="after")
    def _shape(self) -> "RevealArgs":
        if self.kind == "history" and self.names:
            raise ValueError("病史用 ids（病史条目 id），不写 names")
        if self.kind != "history" and (self.ids or not self.names):
            raise ValueError("查体 / 检查用 names（学生说的项目名，1–5 个），不写 ids")
        if any(not name.strip() or len(name) > 40 for name in self.names):
            raise ValueError("每个项目名需要是 1–40 字")
        return self


# ---- state ---------------------------------------------------------------------------------


def initial_data(request: str) -> dict[str, Any]:
    return {
        "request": request[:200],
        "case": None,
        "catalog": {},
        "last_message": "",
        "said": {phase: [] for phase in SAID_PHASES},
        "ledger": [],
        "unknown_questions": [],
        "unlisted_tests": [],
        "pending_blocks": [],
        "score": None,
        "debrief": None,
        "writes": {},
    }


def _set_case(data: dict[str, Any], case: dict[str, Any]) -> None:
    data["case"] = case
    data["catalog"] = {}
    patient = case["patient"]
    data["pending_blocks"].append({
        "type": "case_card", "title": case["title"], "setting": case["setting"],
        "patient": f"{patient['age']} 岁{patient['sex']}性", "chief_complaint": case["chief_complaint"],
        "opening": case["opening"], "teaching_example": case["teaching_example"], "source": case["source"],
        "reviewed": case["reviewed"],
    })


def apply_patch(data: dict[str, Any], phase: str, patch: BaseModel) -> str | None:
    if isinstance(patch, IntakePatch):
        if data["case"] is not None:
            return "病例已经选定，不能更换；想换病例请退出后重新开始。"
        case = data["catalog"].get(patch.case_id)
        if case is None:
            return f"没有病例 {patch.case_id}。可选：{'、'.join(data['catalog']) or '（病例库为空）'}"
        _set_case(data, case)
    elif isinstance(patch, DebriefPatch):
        if data["score"] is None:
            return "还没有评分结果。"
        data["debrief"] = patch.model_dump()
    else:
        return f"这个阶段（{phase}）不接受这种补丁。"
    return None


def guard(data: dict[str, Any], phase: str, to: str) -> str | None:
    if to == phase:
        return None
    if data["case"] is None:
        return "还没选定病例：state_patch 里写 case_id（病例库里的 id）。"
    if to == "diagnosis" and not any(entry["kind"] == "history" for entry in data["ledger"]):
        return "学生还没有问过任何病史，先问病史。"
    if to == "management" and not data["said"]["diagnosis"]:
        return "学生还没说出诊断和鉴别诊断，请先让他说。"
    if to == "debrief" and not data["said"]["management"]:
        return "学生还没说处理方案，请先让他说。"
    if to == "done" and data["debrief"] is None:
        return "进入完成前，state_patch 里需要写 feedback、weak_points 和 cards。"
    return None


# ---- disclosure ----------------------------------------------------------------------------


def _match_item(name: str, items: list[dict[str, Any]], label_key: str) -> dict[str, Any] | None:
    """按项目名匹配查体 / 检查条目：完全相同 > 条目名包含在学生说法里（取最长）> 学生说法包含在条目名里。"""
    wanted = normalize(name)
    best: tuple[int, int, dict[str, Any]] | None = None
    for item in items:
        for label in (item[label_key], *item["aliases"]):
            norm = normalize(label)
            if not norm:
                continue
            if norm == wanted:
                rank = (3, len(norm))
            elif norm in wanted:
                rank = (2, len(norm))
            elif wanted in norm:
                rank = (1, -len(norm))
            else:
                continue
            if best is None or rank > best[:2]:
                best = (*rank, item)
    return best[2] if best else None


def _record(data: dict[str, Any], kind: str, ref: str | None, label: str, fact: str, quote: str, turn: int) -> None:
    if any(entry["kind"] == kind and entry["ref"] == ref and entry["label"] == label for entry in data["ledger"]):
        return
    data["ledger"].append({"kind": kind, "ref": ref, "label": label, "fact": fact, "quote": quote, "turn": turn})


def reveal(run: Any, args: dict[str, Any]) -> dict[str, Any]:
    """``case_sim_reveal``：按学生的提问揭示病例事实。不合法直接抛 PluginError（模型看到原因后改正）。"""
    try:
        request = RevealArgs.model_validate(args)
    except ValidationError as exc:
        raise PluginError("case_sim_reveal 参数不合法：" + "；".join(err["msg"] for err in exc.errors())) from exc
    data = run.data
    case = data["case"]
    phase = run.state["phase"]
    if case is None:
        raise PluginError("还没选定病例。")
    expected = REVEAL_PHASES.get(phase)
    if expected != request.kind:
        allowed = f"只能揭示{KIND_TITLES[expected]}" if expected else "不能再揭示病例事实"
        raise PluginError(f"现在是「{run.title_of(phase)}」阶段，{allowed}。需要的话先用 advance 换阶段。")
    quote = request.quote.strip()
    if len(normalize(quote)) < 2 or normalize(quote) not in normalize(data["last_message"]):
        raise PluginError("quote 需要是学生最近一句话里的原文片段（≥2 字）。学生没问到的内容不能揭示。")
    turn = int(run.state["turns"])
    revealed: list[dict[str, str]] = []
    if request.kind == "history":
        by_id = {item["id"]: item for item in case["history"]}
        unknown = [item for item in request.ids if item not in by_id]
        if unknown:
            raise PluginError(f"没有这些病史条目：{'、'.join(unknown)}。只能用 state 里列出的 id。")
        for item_id in request.ids:
            item = by_id[item_id]
            _record(data, "history", item_id, item["label"], item["fact"], quote, turn)
            revealed.append({"label": item["label"], "fact": item["fact"]})
        if not request.ids:
            data["unknown_questions"].append(quote)
            return {"revealed": [], "instruction": "病例里没有这项信息。以病人口吻回答「不清楚 / 没注意过」，不要编造任何新症状或病史。"}
        return {"revealed": revealed,
                "instruction": "以病人口吻、用口语只说出这些事实（可以换说法，不能增减内容）；不要主动透露其他信息。"}
    rows = []
    for name in request.names:
        if normalize(name) in {normalize(item) for item in GENERIC_EXAMS} or len(normalize(name)) < 2:
            raise PluginError(f"「{name}」太笼统。请学生说明具体项目（例如某个部位的视触叩听、某项化验）。")
        if request.kind == "exam":
            item = _match_item(name, case["exam"], "label")
            label, fact = (item["label"], item["fact"]) if item else (name.strip(), case["exam_default"])
            _record(data, "exam", item["id"] if item else None, label, fact, quote, turn)
        else:
            item = _match_item(name, case["tests"], "name")
            if item is None:
                label, fact = name.strip(), "本教学病例未提供该项检查的结果。"
                if label not in data["unlisted_tests"]:
                    data["unlisted_tests"].append(label)
            else:
                label, fact = item["name"], item["result"]
            _record(data, "test", item["id"] if item else None, label, fact, quote, turn)
        rows.append({"label": label, "fact": fact})
        revealed.append({"label": label, "fact": fact})
    data["pending_blocks"].append({"type": "case_findings", "kind": KIND_TITLES[request.kind], "rows": rows})
    return {"revealed": revealed,
            "instruction": "结果卡片已在 display 里，原样展示给学生；不要解读结果，也不要提示下一步该做什么。"}


ACTIONS = {"reveal": reveal}


# ---- scoring -------------------------------------------------------------------------------


def _mentions(text: str, names: list[str]) -> bool:
    """保留按提及计分的口径，否定语境单列待核对项。"""
    return any(normalize(name) and normalize(name) in text for name in names)


def _negation_review(case: dict[str, Any], said: dict[str, list[str]]) -> list[str]:
    """Flag adjacent negations for discussion without changing the existing scoring rubric."""
    flags = []
    cues = ("不考虑", "不支持", "不像", "不是", "排除掉", "不予", "不用", "不做",
            "不建议使用", "无需", "暂缓", "禁用", "避免使用")
    for phase, items in (
        ("diagnosis", [case["diagnosis"], *case["differentials"]]),
        ("management", case["management"]),
    ):
        clauses = [normalize(fragment) for line in said[phase]
                   for fragment in re.split(r"[，。；、,;！？!?\n]", line)]
        for item in items:
            terms = item["keywords"] if phase == "management" else [item["name"], *item["synonyms"]]
            if any(cue + word in fragment for term in terms if (word := normalize(term))
                   for cue in cues for fragment in clauses):
                flags.append(item["point"] if phase == "management" else item["name"])
    return flags


def score_case(case: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    """按台账和学生原话打分（满分 100，权重见病例的 ``weights``）。"""
    weights = case["weights"]
    ledger = data["ledger"]
    asked = {entry["ref"] for entry in ledger if entry["kind"] == "history"}
    examined = {entry["ref"] for entry in ledger if entry["kind"] == "exam"}
    ordered = {entry["ref"] for entry in ledger if entry["kind"] == "test" and entry["ref"]}
    parts = []
    missed: dict[str, list[str]] = {}

    def ratio_part(part_id: str, title: str, keys: list[dict[str, Any]], done: set[str], label_key: str) -> None:
        hit = [item for item in keys if item["id"] in done]
        missed[part_id] = [item[label_key] for item in keys if item["id"] not in done]
        parts.append({"id": part_id, "title": title, "max": weights[part_id],
                      "score": round(weights[part_id] * len(hit) / len(keys)), "detail": f"关键项 {len(hit)}/{len(keys)}"})

    ratio_part("history", "病史采集", [item for item in case["history"] if item["key"]], asked, "label")
    ratio_part("exam", "体格检查", [item for item in case["exam"] if item["key"]], examined, "label")

    needed = [item for item in case["tests"] if item["category"] == "必要"]
    bad = [item for item in case["tests"] if item["id"] in ordered and item["category"] in PENALTY]
    hit = [item for item in needed if item["id"] in ordered]
    penalty = sum(PENALTY[item["category"]] for item in bad)
    missed["tests"] = [item["name"] for item in needed if item["id"] not in ordered]
    parts.append({"id": "tests", "title": "辅助检查", "max": weights["tests"],
                  "score": max(0, round(weights["tests"] * len(hit) / len(needed)) - penalty),
                  "detail": f"必要检查 {len(hit)}/{len(needed)}" + (f"，扣 {penalty} 分" if penalty else "")})

    diagnosis_text = normalize(" ".join(data["said"]["diagnosis"]))
    main = case["diagnosis"]
    got_main = _mentions(diagnosis_text, [main["name"], *main["synonyms"]])
    missed["diagnosis"] = [] if got_main else [main["name"]]
    parts.append({"id": "diagnosis", "title": "主要诊断", "max": weights["diagnosis"],
                  "score": weights["diagnosis"] if got_main else 0, "detail": "命中" if got_main else "未命中"})

    differentials = case["differentials"]
    got = [item for item in differentials if _mentions(diagnosis_text, [item["name"], *item["synonyms"]])]
    missed["differentials"] = [item["name"] for item in differentials if item not in got]
    parts.append({"id": "differentials", "title": "鉴别诊断", "max": weights["differentials"],
                  "score": round(weights["differentials"] * len(got) / len(differentials)) if differentials
                  else weights["differentials"], "detail": f"{len(got)}/{len(differentials)}"})

    plan_text = normalize(" ".join(data["said"]["management"]))
    keys = [item for item in case["management"] if item["key"]]
    covered = [item for item in case["management"] if _mentions(plan_text, item["keywords"])]
    key_hit = [item for item in keys if item in covered]
    missed["management"] = [item["point"] for item in keys if item not in covered]
    parts.append({"id": "management", "title": "处理", "max": weights["management"],
                  "score": round(weights["management"] * len(key_hit) / len(keys)),
                  "detail": f"关键要点 {len(key_hit)}/{len(keys)}，共提到 {len(covered)} 条"})

    return {
        "total": sum(part["score"] for part in parts),
        "parts": parts,
        "missed": missed,
        "inappropriate_tests": [{"name": item["name"], "category": item["category"], "reason": item["reason"]}
                                for item in bad],
        "unlisted_tests": list(data["unlisted_tests"]),
        "reviewed_case": case["reviewed"],
        "negation_review": _negation_review(case, data["said"]),
    }


# ---- per-turn hooks ------------------------------------------------------------------------


def before_turn(run: Any, message: str) -> None:
    data = run.data
    data["last_message"] = message.strip()[:500]
    phase = run.state["phase"]
    if phase == "debrief" and data["case"] is not None and data["score"] is None:
        _score(data)  # 预算用完直接跳到复盘时不经过 on_enter
    if data["case"] is None:
        library = run.services.cases
        case = library.match(message) if library is not None and message.strip() else None
        if case is not None:
            _set_case(data, case)
            run.notes.append(f"已按学生的话选定病例「{case['title']}」。病例卡片在 display 里；接着以病人身份说开场白。")
            return
        if library is not None and not data["catalog"]:
            data["catalog"] = {row["id"]: library.get(row["id"]) for row in library.list()[:MAX_CATALOG]}
        if data["catalog"]:
            run.notes.append("还没选定病例。把病例库列表给学生选（只列标题、场景和主诉），选定后用 state_patch 写 case_id。")
        return
    if phase in SAID_PHASES and message.strip():
        data["said"][phase] = [*data["said"][phase], message.strip()[:500]][-MAX_SAID:]


def after_turn(run: Any) -> None:
    data = run.data
    run.blocks.extend(data["pending_blocks"])
    data["pending_blocks"] = []


def _score(data: dict[str, Any]) -> None:
    data["score"] = score_case(data["case"], data)
    data["pending_blocks"].append({"type": "case_score", "title": data["case"]["title"], **data["score"]})


def on_enter(run: Any, to: str) -> None:
    data = run.data
    if to == "debrief":
        _score(data)
    elif to == "done":
        consolidate(run)


def render_state(run: Any) -> str:
    data = run.data
    case = data["case"]
    if case is None:
        choices = "；".join(f"{row['id']}：{row['title']}（{row['setting']}，主诉：{row['chief_complaint']}）"
                           for row in (summary(item) for item in data["catalog"].values())) or "（病例库为空：请学生把病例 JSON 放到数据目录 cases/ 下，不要自己编病例）"
        return f"还没选定病例。学生原话：{data['request'] or '（无）'}\n病例库：{choices}"
    patient = case["patient"]
    phase = run.state["phase"]
    lines = [
        f"病例：{case['title']}（{case['setting']}；教学示例{'' if case['reviewed'] else '，未经审核'}）",
        f"病人：{patient['age']} 岁{patient['sex']}性；人设：{patient['persona']}",
        f"主诉：{case['chief_complaint']}；开场白：{case['opening']}",
    ]
    if phase == "history":
        lines.append("病史条目（内容要用 case_sim_reveal 取）：" + "；".join(
            f"{item['id']}[{item['category']}]{item['label']}" for item in case["history"]))
    elif phase in {"exam", "tests"}:
        lines.append(f"{'查体' if phase == 'exam' else '检查'}：按学生说的项目名调用 case_sim_reveal（kind="
                     f"{REVEAL_PHASES[phase]}），由程序匹配；你看不到清单，也不要猜结果。")
    if data["ledger"]:
        lines.append("已揭示（只能复述这些）：" + "；".join(
            f"[{KIND_TITLES[entry['kind']]}]{entry['label']}：{entry['fact']}" for entry in data["ledger"][-20:]))
    for said_phase in ("diagnosis", "management"):
        if data["said"][said_phase]:
            lines.append(f"学生在「{run.title_of(said_phase)}」说过 {len(data['said'][said_phase])} 段话。")
    score = data["score"]
    if score is not None:
        lines.append(f"程序评分：{score['total']}/100；" + "；".join(
            f"{part['title']} {part['score']}/{part['max']}（{part['detail']}）" for part in score["parts"]))
        if score.get("negation_review"):
            lines.append("可能在否定语境中提及，需核对原话：" + "、".join(score["negation_review"]))
        lines.append("漏项：" + "；".join(f"{key}：{'、'.join(items)}" for key, items in score["missed"].items() if items))
        lines.append(f"标准答案：诊断 {case['diagnosis']['name']}；鉴别 "
                     f"{'、'.join(item['name'] for item in case['differentials']) or '无'}；处理要点 "
                     f"{'；'.join(item['point'] for item in case['management'])}")
    return "\n".join(lines)


def progress(data: dict[str, Any]) -> dict[str, Any]:
    case = data["case"]
    if case is None:
        return {"topic": "", "counters": []}
    count = {kind: sum(1 for entry in data["ledger"] if entry["kind"] == kind) for kind in KIND_TITLES}
    counters = [{"label": "病史", "value": f"{count['history']}/{len(case['history'])}"},
                {"label": "查体", "value": str(count["exam"])}, {"label": "检查", "value": str(count["test"])}]
    if data["score"] is not None:
        counters.append({"label": "得分", "value": f"{data['score']['total']}/100"})
    return {"topic": case["title"], "counters": counters}


# ---- consolidation writes ----------------------------------------------------------------


def _auto_card(case: dict[str, Any]) -> dict[str, str]:
    patient = case["patient"]
    evidence = "；".join(f"{item['name']}：{item['result']}" for item in case["tests"] if item["category"] == "必要")
    return {"kind": "basic",
            "front": f"{patient['age']} 岁{patient['sex']}性，{case['chief_complaint']}。最可能的诊断和关键依据？"[:300],
            "back": f"{case['diagnosis']['name']}。{evidence}"[:600]}


def consolidate(run: Any) -> None:
    data = run.data
    case, score, plan = data["case"], data["score"], data["debrief"]
    assert case is not None and score is not None and plan is not None
    sink = run.services.sink
    writes: dict[str, str] = data["writes"]
    origin = f"case_sim:{run.state['flow_id']}"
    topic = f"病例：{case['diagnosis']['name']}"
    weak = list(dict.fromkeys([*plan["weak_points"], *(
        f"{case['title']} 漏掉：{item}" for key in ("history", "tests", "management") for item in score["missed"][key][:1])]))[:3]
    cards = [_auto_card(case), *[dict(item) for item in plan["cards"]]]

    if "cards" not in writes:
        result = sink.add_cards(topic, cards, origin)
        writes["cards"] = f"学习卡片：新增 {result['created']} 张" + (
            f"，跳过重复 {result['skipped']} 张" if result["skipped"] else "") + "，已可在间隔复习里排期"
        data["deck"] = {"type": "card_deck", "title": f"「{case['title']}」复盘卡片", "cards": cards,
                        "next_review_at": result["next_review_at"]}
    if "mastery" not in writes:
        level = "熟悉" if score["total"] >= 85 else "了解" if score["total"] >= 60 else "生疏"
        writes["mastery"] = "掌握度：" + sink.set_mastery(topic, level)
    if "memory" not in writes:
        today = date.today().isoformat()
        writes["memory"] = "记忆：" + sink.remember([f"薄弱：{item}（{today} 病例模拟）" for item in weak]) if weak \
            else "记忆：没有新的薄弱点，未写入"
    if "daily" not in writes:
        writes["daily"] = "今日笔记：" + sink.append_daily(
            f"病例模拟「{case['title']}」：{score['total']}/100 分。{plan['feedback']}"[:400])

    run.report.append("本次写入：")
    run.report.extend(f"- {writes[key]}" for key in ("cards", "mastery", "memory", "daily"))
    run.blocks.append(data["deck"])
