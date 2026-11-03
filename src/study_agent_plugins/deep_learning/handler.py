"""「深度学习」流程处理器（与宿主无关）。

阶段：scope 定范围 → diagnose 摸底 → guide 引导讲解 ⇄ remediate 补讲 → check 小测 ⇄ remediate
→ consolidate 巩固 → done。

- 模型只能用 advance（``to`` + ``state_patch``）改状态；每个阶段的补丁由 ``PATCH_MODELS`` 校验，
  ``guard`` 决定能不能换阶段（返回中文原因，阶段不变）。
- 小测的单选 / 判断题由程序在 ``before_turn`` 里按用户原话判分，模型只看到判分结果。
- 补讲：同一个点最多换 2 个角度，仍没讲通就记为薄弱。
- 进入 done 时按顺序通过 :class:`~study_agent_plugins.ports.Sink` 写入：学习卡片 → 错题本 → 掌握度 → 记忆 → 今日笔记。
  每一步做完记在 ``data["writes"]`` 里，重试不会重复写。
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ANGLES = ("类比", "临床病例", "机制图", "对比表", "反例", "口诀")
MAX_ANGLES = 2
MAX_GUIDE_MISSES = 2
LETTERS = "ABCDEF"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ScopePatch(_Strict):
    topic: str = Field(min_length=1, max_length=60)
    sources: list[str] = Field(default_factory=list, max_length=5)


class DiagnosePatch(_Strict):
    level: Literal["零基础", "有基础", "复习"]
    misconceptions: list[str] = Field(default_factory=list, max_length=5)

    @model_validator(mode="after")
    def _short(self) -> "DiagnosePatch":
        if any(not item.strip() or len(item) > 80 for item in self.misconceptions):
            raise ValueError("每条误解需要是 1–80 字")
        return self


class ObjectiveResult(_Strict):
    objective_id: str = Field(min_length=1, max_length=10)
    outcome: Literal["correct", "partial", "wrong"]


class GuidePatch(_Strict):
    objectives: list[str] | None = Field(default=None, min_length=3, max_length=6)
    result: ObjectiveResult | None = None

    @model_validator(mode="after")
    def _check(self) -> "GuidePatch":
        if self.objectives is not None and any(not item.strip() or len(item) > 80 for item in self.objectives):
            raise ValueError("每条学习目标需要是 1–80 字")
        return self


class RemediatePatch(_Strict):
    angle: Literal["类比", "临床病例", "机制图", "对比表", "反例", "口诀"]
    outcome: Literal["correct", "partial", "wrong"]


class CheckItemIn(_Strict):
    kind: Literal["single", "tf", "short"]
    stem: str = Field(min_length=4, max_length=400)
    options: list[str] = Field(default_factory=list, max_length=6)
    answer: str = Field(min_length=1, max_length=300)
    explanation: str = Field(default="", max_length=400)

    @model_validator(mode="after")
    def _shape(self) -> "CheckItemIn":
        if self.kind == "single":
            if not 3 <= len(self.options) <= 6 or any(not item.strip() or len(item) > 200 for item in self.options):
                raise ValueError("单选题需要 3–6 个非空选项（每个 ≤200 字）")
            if self.answer not in LETTERS[: len(self.options)]:
                raise ValueError("单选题的 answer 写正确选项的字母")
        elif self.kind == "tf":
            if self.options or self.answer not in {"对", "错"}:
                raise ValueError("判断题不写 options，answer 写「对」或「错」")
        elif self.options:
            raise ValueError("简答题不写 options")
        return self


class ShortResult(_Strict):
    qid: str = Field(min_length=1, max_length=10)
    outcome: Literal["correct", "wrong"]
    feedback: str = Field(default="", max_length=200)


class CheckPatch(_Strict):
    items: list[CheckItemIn] | None = Field(default=None, min_length=3, max_length=5)
    short_result: ShortResult | None = None


class CardIn(_Strict):
    kind: Literal["basic", "cloze"]
    front: str = Field(min_length=1, max_length=300)
    back: str = Field(min_length=1, max_length=600)


class ConsolidatePatch(_Strict):
    cards: list[CardIn] = Field(min_length=1, max_length=8)
    weak_points: list[str] = Field(default_factory=list, max_length=3)
    summary: str = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def _weak(self) -> "ConsolidatePatch":
        if any(not item.strip() or len(item) > 80 for item in self.weak_points):
            raise ValueError("每条薄弱点需要是 1–80 字")
        return self


PATCH_MODELS: dict[str, type[BaseModel]] = {
    "scope": ScopePatch,
    "diagnose": DiagnosePatch,
    "guide": GuidePatch,
    "remediate": RemediatePatch,
    "check": CheckPatch,
    "consolidate": ConsolidatePatch,
}


# ---- state ---------------------------------------------------------------------------------


def initial_data(request: str) -> dict[str, Any]:
    return {
        "request": request[:200],
        "topic": "",
        "sources": [],
        "level": None,
        "misconceptions": [],
        "objectives": [],
        "remediation": None,
        "last_return": None,
        "check_items": [],
        "weak": [],
        "consolidation": None,
        "graded_now": [],
        "writes": {},
    }


def _objective(data: dict[str, Any], objective_id: str) -> dict[str, Any] | None:
    return next((item for item in data["objectives"] if item["id"] == objective_id), None)


def _item(data: dict[str, Any], qid: str) -> dict[str, Any] | None:
    return next((item for item in data["check_items"] if item["qid"] == qid), None)


def _open_item(data: dict[str, Any]) -> dict[str, Any] | None:
    return next((item for item in data["check_items"] if item["status"] == "open"), None)


def _start_remediation(data: dict[str, Any], target: str, ref: str, label: str) -> None:
    data["remediation"] = {"target": target, "ref": ref, "label": label, "angles": []}


def _mark_weak(data: dict[str, Any], label: str) -> None:
    if label not in data["weak"]:
        data["weak"].append(label)


def apply_patch(data: dict[str, Any], phase: str, patch: BaseModel) -> str | None:
    """Apply one validated patch to a copy of ``data``. Returns a reason when it does not fit."""
    if isinstance(patch, ScopePatch):
        data["topic"] = patch.topic.strip()
        data["sources"] = [item.strip()[:80] for item in patch.sources if item.strip()]
    elif isinstance(patch, DiagnosePatch):
        data["level"] = patch.level
        data["misconceptions"] = [item.strip() for item in patch.misconceptions]
    elif isinstance(patch, GuidePatch):
        if patch.objectives is not None:
            if data["objectives"]:
                return "学习目标已经定好了，不能重写；请用 result 记录每条目标的结果。"
            data["objectives"] = [
                {"id": f"o{index}", "text": text.strip(), "status": "pending", "misses": 0}
                for index, text in enumerate(patch.objectives, start=1)
            ]
        if patch.result is not None:
            target = _objective(data, patch.result.objective_id)
            if target is None:
                return f"没有学习目标 {patch.result.objective_id}。"
            if target["status"] != "pending":
                return f"目标 {target['id']} 已经结束（{target['status']}）。"
            if data["remediation"] is not None:
                return "还有待补讲的点，先转到 remediate。"
            if patch.result.outcome == "correct":
                target["status"] = "done"
            else:
                target["misses"] += 1
                if target["misses"] >= MAX_GUIDE_MISSES:
                    _start_remediation(data, "objective", target["id"], target["text"])
    elif isinstance(patch, RemediatePatch):
        pending = data["remediation"]
        if pending is None:
            return "现在没有需要补讲的点。"
        if patch.angle in pending["angles"]:
            return f"「{patch.angle}」这个角度已经用过，换一个。"
        if len(pending["angles"]) >= MAX_ANGLES:
            return "这个点已经换过两个角度。"
        pending["angles"].append(patch.angle)
        resolved = patch.outcome == "correct"
        if resolved or len(pending["angles"]) >= MAX_ANGLES:
            _finish_remediation(data, pending, resolved)
    elif isinstance(patch, CheckPatch):
        if patch.items is not None:
            if data["check_items"]:
                return "小测题已经出好了，不能重写。"
            data["check_items"] = [
                {
                    "qid": f"q{index}",
                    "kind": item.kind,
                    "stem": item.stem.strip(),
                    "options": [option.strip() for option in item.options],
                    "answer": item.answer.strip(),
                    "explanation": item.explanation.strip(),
                    "status": "open",
                    "shown": False,
                    "chosen": "",
                    "first_correct": None,
                    "feedback": "",
                }
                for index, item in enumerate(patch.items, start=1)
            ]
        if patch.short_result is not None:
            item = _item(data, patch.short_result.qid)
            if item is None or item["kind"] != "short":
                return f"{patch.short_result.qid} 不是简答题。单选和判断由程序判分。"
            if item["status"] != "open" or not item["chosen"]:
                return f"{item['qid']} 还没有收到回答或已经判过。"
            _grade(data, item, patch.short_result.outcome == "correct", patch.short_result.feedback)
    elif isinstance(patch, ConsolidatePatch):
        data["consolidation"] = patch.model_dump()
    else:
        return f"这个阶段（{phase}）不接受这种补丁。"
    return None


def _finish_remediation(data: dict[str, Any], pending: dict[str, Any], resolved: bool) -> None:
    if pending["target"] == "objective":
        target = _objective(data, pending["ref"])
        assert target is not None
        target["status"] = "done" if resolved else "weak"
        data["last_return"] = "guide"
    else:
        data["last_return"] = "check"
    if not resolved:
        _mark_weak(data, pending["label"])
    data["remediation"] = None


def _grade(data: dict[str, Any], item: dict[str, Any], correct: bool, feedback: str) -> None:
    item["status"] = "graded"
    item["first_correct"] = correct
    item["feedback"] = feedback
    data["graded_now"].append(item["qid"])
    if not correct:
        _start_remediation(data, "check", item["qid"], item["stem"][:80])


def guard(data: dict[str, Any], phase: str, to: str) -> str | None:
    pending = data["remediation"]
    if pending is not None and phase != "remediate" and to != "remediate":
        return (
            f"「{pending['label']}」还没讲通，需要先补讲：请用同样的 state_patch，把 to 改成 \"remediate\"。"
        )
    if to == phase:
        return None
    if to == "diagnose" and not data["topic"]:
        return "还没定下知识点，state_patch 里写 topic。"
    if to == "guide" and phase == "diagnose" and data["level"] is None:
        return "还没判断水平，state_patch 里写 level。"
    if to == "remediate" and pending is None:
        return "现在没有需要补讲的点。"
    if phase == "remediate" and pending is not None:
        return f"「{pending['label']}」还在补讲，先用 flow_advance（to=\"remediate\"）记录这次的角度和结果。"
    if to == "guide" and phase == "remediate" and not any(item["status"] == "pending" for item in data["objectives"]):
        return "学习目标都已结束，回到 check。"
    if to == "check":
        if not data["objectives"]:
            return "还没定学习目标。"
        left = [item["id"] for item in data["objectives"] if item["status"] == "pending"]
        if left:
            return f"还有学习目标没完成：{'、'.join(left)}。"
    if to == "consolidate":
        if not data["check_items"]:
            return "还没做小测，先进入 check 出题。"
        if any(item["status"] == "open" for item in data["check_items"]):
            return "小测还有题没判完。"
    if to == "done" and data["consolidation"] is None:
        return "进入完成前，state_patch 里需要写 cards、weak_points 和 summary。"
    return None


# ---- per-turn hooks ------------------------------------------------------------------------

_SINGLE = re.compile(r"^\s*(?:我?选(?:项|择)?|答案(?:是|选)?|应该是|是)?\s*[:：]?\s*([A-Fa-f])\s*(?:项|选项)?\s*[。.！!]?\s*$")
_TF = {
    "对": "对", "正确": "对", "√": "对", "是": "对", "t": "对", "true": "对",
    "错": "错", "错误": "错", "×": "错", "否": "错", "不对": "错", "f": "错", "false": "错",
}


def parse_choice(kind: str, text: str, options: list[str]) -> str | None:
    """Read a single-choice letter or a 对/错 from the learner's reply. ``None`` when unclear."""
    cleaned = text.strip()
    if kind == "single":
        match = _SINGLE.match(cleaned)
        if match:
            letter = match.group(1).upper()
            return letter if letter in LETTERS[: len(options)] else None
        for index, option in enumerate(options):
            if cleaned == option:
                return LETTERS[index]
        return None
    key = re.sub(r"^(?:我?选|答案是?)\s*", "", cleaned).strip(" 。.！!").lower()
    return _TF.get(key)


def before_turn(run: Any, message: str) -> None:
    data = run.data
    data["graded_now"] = []
    if run.state["phase"] != "check":
        _remediation_note(run)
        return
    item = _open_item(data)
    if item is None or not item["shown"]:
        return
    if item["kind"] == "short":
        item["chosen"] = message.strip()[:300]
        run.notes.append(
            f"第 {item['qid'][1:]} 题是简答题，学生回答：「{item['chosen']}」。参考要点：{item['answer']}。"
            "请用 short_result 判对错并给 ≤200 字反馈。"
        )
        return
    choice = parse_choice(item["kind"], message, item["options"])
    if choice is None:
        hint = "选 A–" + LETTERS[len(item["options"]) - 1] if item["kind"] == "single" else "对 / 错"
        run.notes.append(f"没能从学生的回复里认出第 {item['qid'][1:]} 题的答案。请让他回复「{hint}」，不要猜，也不要公布答案。")
        return
    item["chosen"] = choice
    correct = choice == item["answer"]
    _grade(data, item, correct, item["explanation"])
    if correct:
        run.notes.append(f"第 {item['qid'][1:]} 题学生答 {choice}，程序判为正确。简短肯定并点出关键。")
    else:
        run.notes.append(
            f"第 {item['qid'][1:]} 题学生答 {choice}，程序判为错误（正确答案 {item['answer']}）。"
            "先别直接讲答案：调用 flow_advance（to=\"remediate\"），换一个角度补讲。"
        )


def _remediation_note(run: Any) -> None:
    pending = run.data["remediation"]
    if pending is None:
        return
    left = [angle for angle in ANGLES if angle not in pending["angles"]]
    run.notes.append(
        f"补讲对象：「{pending['label']}」；已用角度：{'、'.join(pending['angles']) or '无'}；"
        f"还能用：{'、'.join(left)}（最多 {MAX_ANGLES} 个）。"
    )


def after_turn(run: Any) -> None:
    data = run.data
    total = len(data["check_items"])
    for qid in data["graded_now"]:
        item = _item(data, qid)
        assert item is not None
        run.blocks.append(_quiz_block(item, total, answered=True))
    data["graded_now"] = []
    if run.state["phase"] == "check" and data["remediation"] is None:
        item = _open_item(data)
        if item is not None:
            item["shown"] = True
            run.blocks.append(_quiz_block(item, total, answered=False))


def _quiz_block(item: dict[str, Any], total: int, *, answered: bool) -> dict[str, Any]:
    block: dict[str, Any] = {
        "type": "quiz_item",
        "qid": item["qid"],
        "kind": item["kind"],
        "stem": item["stem"],
        "options": item["options"],
        "index": int(item["qid"][1:]),
        "total": total,
        "state": "answered" if answered else "open",
    }
    if answered:
        block["chosen"] = item["chosen"]
        block["correct"] = bool(item["first_correct"])
        right = item["answer"] if item["kind"] != "short" else ""
        feedback = item["feedback"] or item["explanation"]
        block["feedback"] = (f"正确答案：{right}。" if right and not item["first_correct"] else "") + feedback
    return block


def on_enter(run: Any, to: str) -> None:
    if to == "done":
        consolidate(run)


def render_state(run: Any) -> str:
    data = run.data
    lines = [f"知识点：{data['topic'] or '（未定）'}；学生原话：{data['request'] or '（无）'}"]
    if data["level"]:
        lines.append(f"水平：{data['level']}；误解：{'；'.join(data['misconceptions']) or '无'}")
    if data["objectives"]:
        marks = {"pending": "待完成", "done": "已掌握", "weak": "薄弱"}
        lines.append("学习目标：" + "；".join(
            f"{item['id']} {item['text']}（{marks[item['status']]}，未答对 {item['misses']} 次）" for item in data["objectives"]
        ))
    if data["remediation"] is not None:
        pending = data["remediation"]
        lines.append(f"待补讲：「{pending['label']}」，已用角度：{'、'.join(pending['angles']) or '无'}")
    elif data["last_return"]:
        lines.append(f"上次补讲结束后应回到：{data['last_return']}")
    if data["check_items"]:
        rows = []
        for item in data["check_items"]:
            state = "未答" if item["status"] == "open" else ("对" if item["first_correct"] else "错")
            rows.append(f"{item['qid']}（{item['kind']}，{state}，答案 {item['answer'][:60]}）")
        lines.append("小测：" + "；".join(rows))
    if data["weak"]:
        lines.append("薄弱：" + "；".join(data["weak"]))
    return "\n".join(lines)


def progress(data: dict[str, Any]) -> dict[str, Any]:
    counters = []
    if data["objectives"]:
        done = sum(1 for item in data["objectives"] if item["status"] != "pending")
        counters.append({"label": "目标", "value": f"{done}/{len(data['objectives'])}"})
    if data["check_items"]:
        right = sum(1 for item in data["check_items"] if item["first_correct"])
        graded = sum(1 for item in data["check_items"] if item["status"] == "graded")
        counters.append({"label": "小测", "value": f"{right}/{graded} 对，共 {len(data['check_items'])} 题"})
    if data["weak"]:
        counters.append({"label": "薄弱", "value": str(len(data["weak"]))})
    return {"topic": data["topic"], "counters": counters}




# ---- consolidation writes ----------------------------------------------------------------


def _wrong_items(data: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for item in data["check_items"]:
        if item["first_correct"] is not False:
            continue
        options = [f"{LETTERS[index]}. {text}" for index, text in enumerate(item["options"])]
        rows.append({
            "question": item["stem"],
            "options": options,
            "correct_answer": item["answer"],
            "user_wrong_answer": item["chosen"],
            "explanation": item["explanation"] or item["feedback"],
            "question_type": item["kind"],
        })
    return rows


def consolidate(run: Any) -> None:
    """写入本次学习的结果。每一步做完就记下，重试不会重复写。"""
    data = run.data
    plan = data["consolidation"]
    assert plan is not None
    sink = run.services.sink
    writes: dict[str, str] = data["writes"]
    origin = f"deep_learning:{run.state['flow_id']}"
    topic = data["topic"] or data["request"][:60] or "未命名知识点"
    weak = list(dict.fromkeys([*data["weak"], *plan["weak_points"]]))

    if "cards" not in writes:
        result = sink.add_cards(topic, [dict(item) for item in plan["cards"]], origin)
        next_day = result["next_review_at"]
        writes["cards"] = f"学习卡片：新增 {result['created']} 张" + (
            f"，跳过重复 {result['skipped']} 张" if result["skipped"] else "") + (
            f"，{next_day} 起到期复习" if next_day else "")
        data["deck"] = {
            "type": "card_deck",
            "title": f"「{topic}」学习卡片",
            "cards": [{"kind": item["kind"], "front": item["front"], "back": item["back"]} for item in plan["cards"]],
            "next_review_at": next_day,
        }

    if "errors" not in writes:
        wrong = _wrong_items(data)
        writes["errors"] = sink.record_wrong(topic, wrong, origin) if wrong else "错题本：小测没有答错的题，未写入"

    if "mastery" not in writes:
        missed = any(item["first_correct"] is False for item in data["check_items"])
        level = "了解" if weak or missed else "熟悉"
        writes["mastery"] = "掌握度：" + sink.set_mastery(topic, level)

    if "memory" not in writes:
        if not weak:
            writes["memory"] = "记忆：没有新的薄弱点，未写入"
        else:
            today = date.today().isoformat()
            writes["memory"] = "记忆：" + sink.remember(
                [f"薄弱：{item}（{today} 深度学习「{topic}」）" for item in weak[:3]])

    if "daily" not in writes:
        writes["daily"] = "今日笔记：" + sink.append_daily(f"深度学习「{topic}」：{plan['summary']}"[:400])

    run.report.append("本次写入：")
    run.report.extend(f"- {writes[key]}" for key in ("cards", "errors", "mastery", "memory", "daily"))
    if "deck" in data:
        run.blocks.append(data["deck"])
