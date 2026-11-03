"""「深度研究」流程处理器（与宿主无关）。

阶段：clarify 澄清问题 → plan 研究计划 → run 检索与撰写 → done。

- clarify：模型最多问一轮澄清问题（≤3 个），用户回答后必须转到 plan。
- plan：模型用 ``PlanPatch`` 提交完整计划，程序编号子问题并显示计划卡片。
  模型不能自己转到 run（``guard`` 拒绝）；用户回复「开始」时由 ``before_turn`` 通过
  :class:`~study_agent_plugins.ports.ResearchRunner` 提交研究。
- run：
  - server 模式（插件服务里有大模型）：程序直接回复进度；「停止」取消；``poll`` 完成后交付结果。
  - host 模式（宿主 agent 自己检索和撰写）：notes 里给出 run_id 和步骤，宿主调用 pubmed_search /
    submit_findings / write；``poll`` 在报告发布后交付结果。
  失败或取消就回到 plan，保留计划。
"""

from __future__ import annotations

from importlib import resources
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from study_agent_plugins.errors import PluginError

START_COMMANDS = ("开始", "开始研究")
STOP_COMMANDS = ("停止", "停止研究", "取消研究")
STAGE_LABELS = {"retrieve": "检索 PubMed", "write": "撰写报告", "verify": "核验引用", "publish": "保存报告",
                "done": "完成"}
STATUS_LABELS = {"queued": "排队中", "running": "执行中", "awaiting_host": "等待宿主检索与撰写",
                 "succeeded": "已完成", "failed": "失败", "cancelled": "已取消"}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ClarifyPatch(_Strict):
    question: str = Field(min_length=4, max_length=200)
    scope: list[str] = Field(default_factory=list, max_length=5)


class SubquestionIn(_Strict):
    text: str = Field(min_length=4, max_length=120)
    query: str = Field(min_length=3, max_length=300)
    mesh: list[str] = Field(default_factory=list, max_length=5)


class PlanPatch(_Strict):
    title: str = Field(min_length=2, max_length=40)
    brief: str = Field(min_length=20, max_length=600)
    subquestions: list[SubquestionIn] = Field(min_length=3, max_length=6)


PATCH_MODELS: dict[str, type[BaseModel]] = {"clarify": ClarifyPatch, "plan": PlanPatch}


def initial_data(request: str) -> dict[str, Any]:
    return {
        "request": request[:300],
        "question": "",
        "scope": [],
        "clarify_turns": 0,
        "plan": None,
        "plan_version": 0,
        "shown_version": 0,
        "run_id": None,
        "mode": None,
        "attempts": 0,
        "result": None,
        "last_error": "",
    }


def apply_patch(data: dict[str, Any], phase: str, patch: BaseModel) -> str | None:
    if isinstance(patch, ClarifyPatch):
        data["question"] = patch.question.strip()
        data["scope"] = [item.strip()[:80] for item in patch.scope if item.strip()]
        return None
    assert isinstance(patch, PlanPatch)
    data["plan"] = {
        "title": patch.title.strip(),
        "brief": patch.brief.strip(),
        "subquestions": [
            {"id": f"q{index}", "text": item.text.strip(), "query": item.query.strip(),
             "mesh": [term.strip()[:80] for term in item.mesh if term.strip()]}
            for index, item in enumerate(patch.subquestions, 1)
        ],
    }
    data["plan_version"] += 1
    return None


def guard(data: dict[str, Any], phase: str, to: str) -> str | None:
    if phase == "clarify" and to == "plan" and not data["question"]:
        return "转到研究计划前，先在 state_patch 里写 question（一句话重述研究问题）。"
    if phase == "plan" and to == "run":
        return "研究只有在用户回复「开始」后才由程序提交，你不能自己转到「检索与撰写」。请提示用户确认计划。"
    if phase == "run":
        return "「检索与撰写」阶段由程序推进：完成后调用 deep_research_status 交付结果，用户说「停止」会回到计划。"
    return None


def plan_block(plan: dict[str, Any], mode: str) -> dict[str, Any]:
    count = len(plan["subquestions"])
    how = "插件服务并行执行（最多 3 个子问题同时进行）" if mode == "server" else "由当前 agent 按子问题检索"
    return {
        "type": "research_plan",
        "title": plan["title"],
        "brief": plan["brief"],
        "subquestions": plan["subquestions"],
        "estimate": f"{count} 个子问题，{how}；只检索 PubMed。",
    }


def _runner(run: Any) -> Any:
    runner = run.services.research
    if runner is None:
        raise PluginError("宿主没有提供研究执行器（ResearchRunner），无法执行深度研究。")
    return runner


def _progress_block(run: Any) -> dict[str, Any]:
    data = run.data
    status = _runner(run).status(data["run_id"])
    done = sum(1 for row in status["subquestions"] if row["status"] in {"done", "budget", "failed", "cancelled"})
    detail = (f"{STATUS_LABELS.get(status['status'], status['status'])} · {STAGE_LABELS.get(status['stage'], status['stage'])}"
              f" · 子问题 {done}/{len(status['subquestions'])} · 收录来源 {status['sources_total']} 篇")
    return {"type": "research_progress", "run_id": data["run_id"], "title": data["plan"]["title"], "detail": detail,
            "subquestions": [{"id": row["id"], "status": row["status"], "detail": row["detail"]}
                             for row in status["subquestions"]]}


def _prompt(name: str) -> str:
    return resources.files("study_agent_plugins.deep_research").joinpath(f"prompts/{name}.md").read_text(
        encoding="utf-8").strip()


def host_notes(data: dict[str, Any]) -> str:
    lines = [f"【宿主执行】run_id = {data['run_id']}。按「检索与撰写」阶段的步骤完成以下子问题："]
    lines += [f"- {sq['id']}：{sq['text']} ｜ 建议检索式：{sq['query']} ｜ MeSH：{', '.join(sq['mesh']) or '（无）'}"
              for sq in data["plan"]["subquestions"]]
    lines += ["", "【子研究员规则】", _prompt("researcher"), "", "【撰写规则】（提交给 deep_research_write，"
              "直接用参数 report / evidence，不需要输出 JSON 文本）", _prompt("writer")]
    return "\n".join(lines)


def _submit(run: Any) -> None:
    data = run.data
    plan = data["plan"]
    runner = _runner(run)
    submitted = runner.submit(run.state["flow_id"], plan)
    data["run_id"] = submitted["run_id"]
    data["mode"] = submitted["mode"]
    data["attempts"] += 1
    data["result"] = None
    data["last_error"] = ""
    run.enter("run", f"确认研究计划《{plan['title']}》，{len(plan['subquestions'])} 个子问题，已提交（{data['mode']}）。")
    run.blocks.append(_progress_block(run))
    if data["mode"] == "server":
        run.notes.append("【服务端执行】研究在插件服务里进行。隔一段时间调用 deep_research_status 查进度。")
        run.direct_reply = (f"已提交研究《{plan['title']}》。子研究员会并行检索 PubMed，完成后报告会出现在这里。"
                            "回复「停止」可取消。")
    else:
        run.notes.append(host_notes(data))


def before_turn(run: Any, message: str) -> None:
    data = run.data
    phase = run.state["phase"]
    text = (message or "").strip()
    if phase == "clarify" and run.state["turns"] > 1:
        data["clarify_turns"] += 1
        run.notes.append("用户已经回答过澄清问题（或不想再回答）。本轮必须调用 advance 工具（deep_research_advance）转到 plan，"
                         "然后在 plan 阶段提交完整计划；不要再提问。")
    elif phase == "plan" and text in START_COMMANDS:
        if data["plan"] is None:
            run.notes.append("用户想开始，但还没有研究计划。先提交完整计划，再请用户回复「开始」。")
            return
        _submit(run)
    elif phase == "run":
        _run_reply(run, text)


def _run_reply(run: Any, text: str) -> None:
    data = run.data
    runner = _runner(run)
    if text in STOP_COMMANDS:
        status = runner.status(data["run_id"])
        if status["status"] not in {"succeeded", "failed", "cancelled"}:
            runner.cancel(data["run_id"])
        _back_to_plan(run, "研究已按要求停止。")
        return
    run.blocks.append(_progress_block(run))
    if data["mode"] == "server":
        run.direct_reply = "研究还在进行，完成后报告会出现在这里；这一阶段不回答其他问题。回复「停止」可取消。"
    else:
        run.notes.append(host_notes(data))
        run.notes.append("研究还没有发布。继续完成尚未提交的子问题和报告，完成后调用 deep_research_status。")


def on_exit(run: Any) -> str:
    data = run.data
    if run.state["phase"] == "run" and data["run_id"]:
        runner = _runner(run)
        if runner.status(data["run_id"])["status"] not in {"succeeded", "failed", "cancelled"}:
            runner.cancel(data["run_id"])
            return "已取消进行中的研究。"
    return ""


def poll(run: Any) -> None:
    """宿主查进度（deep_research_status）时调用。"""
    data = run.data
    if run.state["phase"] != "run":
        return
    runner = _runner(run)
    status = runner.status(data["run_id"])
    state = status["status"]
    if state == "succeeded":
        _deliver(run, runner.result(data["run_id"]))
    elif state == "failed":
        _back_to_plan(run, f"研究失败：{status['error'] or '未知错误'}。")
    elif state == "cancelled":
        _back_to_plan(run, "研究已取消。")
    else:
        run.blocks.append(_progress_block(run))
        if data["mode"] == "host":
            run.notes.append(host_notes(data))


def _back_to_plan(run: Any, reason: str) -> None:
    data = run.data
    data["last_error"] = reason
    run.enter("plan", reason)
    run.blocks.append(plan_block(data["plan"], _runner(run).mode))
    data["shown_version"] = data["plan_version"]
    run.direct_reply = f"{reason}计划已保留，可以修改后回复「开始」重新执行。"


def _deliver(run: Any, result: dict[str, Any] | None) -> None:
    data = run.data
    if result is None:
        _back_to_plan(run, "研究已结束，但没有找到结果文件。")
        return
    data["result"] = {"report": result["report"], "rows": len(result["rows"]), "sources": len(result["sources"]),
                      "unverified": result["unverified"]}
    run.blocks.append({
        "type": "evidence_table",
        "title": result["title"],
        "evidence_rows": result["rows"],
    })
    run.blocks.append({
        "type": "citation_list",
        "citations": [
            {"title": f"[{row['sid']}] {row['title']}", "url": row["url"],
             "snippet": f"〔{row['level']}·{row['pub_types'][0] if row['pub_types'] else '未标注类型'}〕"
                        f"{row['journal']} {row['year']}"}
            for row in result["sources"]
        ],
    })
    run.blocks.append({"type": "report_file", "path": result["report"]["path"]})
    run.enter("done", f"研究完成：引用 {len(result['sources'])} 篇，{result['unverified']} 句未核实。")
    run.direct_reply = result["summary"]


def on_enter(run: Any, to: str) -> None:
    return None


def after_turn(run: Any) -> None:
    data = run.data
    if run.state["phase"] == "plan" and data["plan"] is not None and data["plan_version"] != data["shown_version"]:
        mode = run.services.research.mode if run.services.research is not None else "host"
        run.blocks.append(plan_block(data["plan"], mode))
        data["shown_version"] = data["plan_version"]


def render_state(run: Any) -> str:
    data = run.data
    lines = [f"用户原始请求：{data['request'] or '（空）'}"]
    if data["question"]:
        lines.append(f"研究问题：{data['question']}")
    if data["scope"]:
        lines.append("限定：" + "；".join(data["scope"]))
    plan = data["plan"]
    if plan is not None:
        lines.append(f"当前计划（第 {data['plan_version']} 版）《{plan['title']}》：{plan['brief']}")
        lines += [f"- {item['id']} {item['text']} ｜ {item['query']}" for item in plan["subquestions"]]
    if data["run_id"]:
        lines.append(f"研究 run_id：{data['run_id']}（{data['mode']}）")
    if data["last_error"]:
        lines.append(f"上次执行：{data['last_error']}")
    return "\n".join(lines)


def progress(data: dict[str, Any]) -> dict[str, Any]:
    counters = []
    plan = data["plan"]
    if plan is not None:
        counters.append({"label": "子问题", "value": str(len(plan["subquestions"]))})
    if data["result"] is not None:
        counters.append({"label": "引用", "value": f"{data['result']['sources']} 篇"})
        if data["result"]["unverified"]:
            counters.append({"label": "未核实", "value": f"{data['result']['unverified']} 句"})
    topic = plan["title"] if plan is not None else data["question"] or data["request"][:40]
    return {"topic": topic, "counters": counters}
