"""共享流程运行时（与宿主无关）。

宿主（MCP 客户端、DSH、Claude Code、Codex……）里的模型扮演导师 / 研究助理；本运行时持有状态机：

- :meth:`FlowEngine.start`   用户说「深度学习 …」「深度研究 …」时开始；
- :meth:`FlowEngine.reply`   把用户这一轮的原话交给流程（客观题在这里由程序判分；「开始」「停止」「退出」也在这里处理）；
- :meth:`FlowEngine.advance` 模型唯一能改状态的方式：``to`` + ``state_patch`` + ``phase_summary``。
  补丁先用 pydantic（``extra=forbid``）校验，再由插件的 ``guard`` 判断转移是否合法；不合法返回中文原因，阶段不变；
- :meth:`FlowEngine.poll`    读后台任务（深度研究），完成后交付结果；
- :meth:`FlowEngine.act`     插件自定义动作（``handler.ACTIONS``），例如病例模拟的「揭示病例事实」。动作可以读写状态，
  返回值并入结果；不合法时抛 :class:`PluginError`。

每次调用结束都会调用插件的 ``after_turn`` 并保存状态。返回值里 ``display`` 是要原样展示给用户的 Markdown。
"""

from __future__ import annotations

import copy
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ValidationError

from study_agent_plugins.errors import PluginError
from study_agent_plugins.flow.render import render_blocks
from study_agent_plugins.flow.spec import FLOW_DONE, Phase, Plugin
from study_agent_plugins.ports import CaseLibrary, ResearchRunner, Sink, StateStore

EXIT_COMMANDS = ("退出", "结束学习", "停止流程")
ACTIVE = "active"
INTERRUPTED = "interrupted"
DONE = "done"
EXITED = "exited"
RENDER_LIMIT = 2000
SUMMARY_LIMIT = 400


@dataclass
class Services:
    sink: Sink
    research: ResearchRunner | None = None
    cases: CaseLibrary | None = None


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _fail(detail: str) -> dict[str, Any]:
    return {"ok": False, "detail": detail}


def _errors(exc: ValidationError) -> str:
    parts = []
    for error in exc.errors()[:4]:
        where = ".".join(str(item) for item in error.get("loc") or ())
        parts.append(f"{where or '整体'}：{error.get('msg')}")
    return "；".join(parts)


def inline_schema(model: type[BaseModel]) -> dict[str, Any]:
    """pydantic JSON Schema，``$ref`` 展开（有的模型服务商不接受 ``$defs``）。"""
    schema = model.model_json_schema()
    defs = schema.pop("$defs", {})

    def resolve(node: Any) -> Any:
        if isinstance(node, dict):
            if "$ref" in node:
                return resolve(defs[node["$ref"].rsplit("/", 1)[-1]])
            return {key: resolve(value) for key, value in node.items() if key != "title"}
        if isinstance(node, list):
            return [resolve(item) for item in node]
        return node

    return resolve(schema)


@dataclass
class Turn:
    """一次调用里的流程上下文。插件钩子通过它读写 ``state['data']``。"""

    plugin: Plugin
    state: dict[str, Any]
    services: Services
    notes: list[str] = field(default_factory=list)
    blocks: list[dict[str, Any]] = field(default_factory=list)
    report: list[str] = field(default_factory=list)
    phase_changes: list[tuple[str, str, str]] = field(default_factory=list)
    direct_reply: str | None = None

    @property
    def data(self) -> dict[str, Any]:
        return self.state["data"]

    @property
    def phase(self) -> Phase | None:
        return self.plugin.flow.phase(self.state["phase"])

    def title_of(self, phase_id: str) -> str:
        phase = self.plugin.flow.phase(phase_id)
        return phase.title if phase is not None else "完成"

    def enter(self, to: str, summary: str) -> dict[str, Any]:
        """换阶段（程序自己的转移也用它；是否合法由调用方先检查）。"""
        phase = self.phase
        if phase is None:
            raise PluginError("流程已经完成，不能再换阶段。")
        self.plugin.handler.on_enter(self, to)
        self.data.setdefault("phase_summaries", []).append(
            {"phase": phase.id, "title": phase.title, "summary": summary.strip()}
        )
        self.phase_changes.append((phase.id, to, summary.strip()))
        self.state["phase"] = to
        self.state["phase_turns"] = 0
        self.state["updated_at"] = _now()
        if to == FLOW_DONE:
            self.state["status"] = DONE
        return {"ok": True, "detail": f"已从「{phase.title}」进入「{self.title_of(to)}」。"}


class FlowEngine:
    def __init__(self, plugins: list[Plugin], store: StateStore, services: Services) -> None:
        self.plugins = {plugin.name: plugin for plugin in plugins}
        self.store = store
        self.services = services

    # ---- lookup ---------------------------------------------------------------------------

    def plugin(self, name: str) -> Plugin:
        plugin = self.plugins.get(name)
        if plugin is None:
            raise PluginError(f"没有插件 {name}。可用：{'、'.join(self.plugins)}")
        return plugin

    def match_command(self, text: str) -> tuple[Plugin, str] | None:
        """「深度学习 肾小球滤过」→ (深度学习插件, "肾小球滤过")。"""
        cleaned = (text or "").replace("\ufeff", "").strip()
        best: tuple[Plugin, str, int] | None = None
        for plugin in self.plugins.values():
            for command in plugin.commands:
                if cleaned == command or cleaned.startswith(command + " ") or cleaned.startswith(command + "：") \
                        or cleaned.startswith(command + ":"):
                    if best is None or len(command) > best[2]:
                        best = (plugin, cleaned[len(command):].lstrip(" ：:").strip(), len(command))
        return None if best is None else (best[0], best[1])

    def load(self, session_id: str, plugin_name: str | None = None) -> dict[str, Any]:
        state = self.store.load(session_id)
        if state is None:
            raise PluginError(f"找不到会话 {session_id}，请先开始一个流程。")
        if plugin_name is not None and state["plugin"] != plugin_name:
            raise PluginError(f"会话 {session_id} 属于「{state['title']}」，不是 {plugin_name}。")
        return state

    # ---- entry points ---------------------------------------------------------------------

    def start(self, plugin_name: str, request: str, session_id: str | None = None) -> dict[str, Any]:
        plugin = self.plugin(plugin_name)
        sid = session_id or f"sess-{uuid.uuid4().hex[:12]}"
        state = {
            "plugin": plugin.name,
            "title": plugin.title,
            "flow_id": f"flow-{uuid.uuid4().hex[:10]}",
            "status": ACTIVE,
            "phase": plugin.flow.start_phase,
            "phases": [{"id": phase.id, "title": phase.title} for phase in plugin.flow.phases],
            "turns": 1,
            "phase_turns": 1,
            "tokens_used": 0,
            "started_at": _now(),
            "updated_at": _now(),
            "data": plugin.handler.initial_data(request),
            "progress": {},
        }
        turn = Turn(plugin=plugin, state=state, services=self.services)
        plugin.handler.before_turn(turn, request)
        return self._finish(sid, turn, include_prompts=True, extra={"ok": True, "detail": f"已开始「{plugin.title}」。"})

    def reply(self, session_id: str, message: str, tokens_used: int = 0, plugin_name: str | None = None) -> dict[str, Any]:
        """用户这一轮说的话（原样）。"""
        state = self.load(session_id, plugin_name)
        plugin = self.plugin(state["plugin"])
        text = (message or "").replace("\ufeff", "").strip()
        if state["status"] not in {ACTIVE, INTERRUPTED}:
            raise PluginError(f"「{plugin.title}」已经结束（{state['status']}），请重新开始。")
        if text in EXIT_COMMANDS:
            return self.exit(session_id)
        resumed = False
        if state["status"] == INTERRUPTED:
            if not plugin.resume_command or text != plugin.resume_command:
                raise PluginError(f"「{plugin.title}」已暂停，回复「{plugin.resume_command or '（不支持恢复）'}」继续。")
            state["status"] = ACTIVE
            resumed = True
        if type(tokens_used) is not int or tokens_used < 0:
            raise PluginError("tokens_used 需要是非负整数。")
        state["turns"] += 1
        state["phase_turns"] += 1
        state["tokens_used"] += tokens_used
        turn = Turn(plugin=plugin, state=state, services=self.services)
        spec = plugin.flow
        over = state["turns"] > spec.max_turns or state["tokens_used"] > spec.max_tokens
        if over and state["phase"] not in {spec.fallback_phase, FLOW_DONE}:
            state["phase"] = spec.fallback_phase
            state["phase_turns"] = 1
            turn.notes.append(
                f"本次流程已用到预算上限（{spec.max_turns} 轮 / {spec.max_tokens} token），"
                f"直接进入「{turn.title_of(spec.fallback_phase)}」收尾。"
            )
        if not resumed:
            plugin.handler.before_turn(turn, text)
        return self._finish(session_id, turn, include_prompts=resumed or over or bool(turn.phase_changes))

    def advance(self, session_id: str, args: dict[str, Any], plugin_name: str | None = None) -> dict[str, Any]:
        state = self.load(session_id, plugin_name)
        plugin = self.plugin(state["plugin"])
        turn = Turn(plugin=plugin, state=state, services=self.services)
        result = self._advance(turn, args)
        if not result["ok"]:
            return {**result, "session_id": session_id, "phase": state["phase"]}
        return self._finish(session_id, turn, include_prompts=bool(turn.phase_changes), extra=result)

    def poll(self, session_id: str, plugin_name: str | None = None) -> dict[str, Any]:
        state = self.load(session_id, plugin_name)
        plugin = self.plugin(state["plugin"])
        turn = Turn(plugin=plugin, state=state, services=self.services)
        hook = getattr(plugin.handler, "poll", None)
        if state["status"] == ACTIVE and hook is not None:
            hook(turn)
        return self._finish(session_id, turn, include_prompts=bool(turn.phase_changes), extra={"ok": True})

    def act(self, session_id: str, plugin_name: str, action: str, args: dict[str, Any]) -> dict[str, Any]:
        state = self.load(session_id, plugin_name)
        plugin = self.plugin(state["plugin"])
        handler_fn = getattr(plugin.handler, "ACTIONS", {}).get(action)
        if handler_fn is None:
            raise PluginError(f"「{plugin.title}」没有动作 {action}。")
        if state["status"] != ACTIVE:
            raise PluginError(f"「{plugin.title}」不在进行中（{state['status']}）。")
        turn = Turn(plugin=plugin, state=state, services=self.services)
        result = handler_fn(turn, args)
        state["updated_at"] = _now()
        return self._finish(session_id, turn, include_prompts=bool(turn.phase_changes), extra={"ok": True, **result})

    def status(self, session_id: str, plugin_name: str | None = None) -> dict[str, Any]:
        state = self.load(session_id, plugin_name)
        plugin = self.plugin(state["plugin"])
        turn = Turn(plugin=plugin, state=state, services=self.services)
        return self._payload(session_id, turn, include_prompts=True)

    def interrupt(self, session_id: str) -> dict[str, Any]:
        """宿主要临时处理别的事（例如用户点名了另一个技能）时暂停；回复恢复命令后继续。"""
        state = self.load(session_id)
        if state["status"] != ACTIVE:
            raise PluginError("只有进行中的流程可以暂停。")
        state["status"] = INTERRUPTED
        state["updated_at"] = _now()
        self.store.save(session_id, state)
        return {"ok": True, "session_id": session_id, "flow": public_view(state, self.plugins)}

    def exit(self, session_id: str, plugin_name: str | None = None) -> dict[str, Any]:
        state = self.load(session_id, plugin_name)
        plugin = self.plugin(state["plugin"])
        phase = plugin.flow.phase(state["phase"])
        topic = state["progress"].get("topic", "")
        where = phase.title if phase is not None else "完成"
        reply = f"已结束「{plugin.title}」{('（' + topic + '）') if topic else ''}，停在「{where}」阶段。"
        if state["status"] in {ACTIVE, INTERRUPTED}:
            on_exit = getattr(plugin.handler, "on_exit", None)
            turn = Turn(plugin=plugin, state=state, services=self.services)
            reply += on_exit(turn) if on_exit is not None else "本次没有执行巩固写入。"
            state["status"] = EXITED
            state["updated_at"] = _now()
        self.store.save(session_id, state)
        return {"ok": True, "session_id": session_id, "reply": reply, "display": reply,
                "flow": public_view(state, self.plugins)}

    # ---- internals ------------------------------------------------------------------------

    def _advance(self, turn: Turn, args: dict[str, Any]) -> dict[str, Any]:
        state = turn.state
        if state["status"] != ACTIVE:
            return _fail("流程不在进行中，不需要再调用 flow_advance。")
        phase = turn.phase
        if phase is None:
            return _fail("流程已经完成。")
        if not isinstance(args, dict):
            return _fail("参数需要是对象。")
        extra = sorted(set(args) - {"to", "state_patch", "phase_summary"})
        if extra:
            return _fail(f"flow_advance 不认识这些参数：{extra}")
        to = args.get("to")
        if not isinstance(to, str) or (to != phase.id and to not in phase.next):
            options = "、".join([phase.id, *phase.next])
            return _fail(f"不能从「{phase.title}」转到「{to}」。可选：{options}。")
        summary = args.get("phase_summary", "")
        if not isinstance(summary, str) or len(summary) > SUMMARY_LIMIT:
            return _fail(f"phase_summary 需要是不超过 {SUMMARY_LIMIT} 字的字符串。")
        if to != phase.id and not summary.strip():
            return _fail("换阶段时必须写 phase_summary，概括这一阶段的结果。")
        raw_patch = args.get("state_patch", {})
        if not isinstance(raw_patch, dict):
            return _fail("state_patch 需要是对象。")
        handler = turn.plugin.handler
        model: type[BaseModel] | None = handler.PATCH_MODELS.get(phase.id)
        patch: BaseModel | None = None
        if raw_patch:
            if model is None:
                return _fail(f"「{phase.title}」阶段不接受 state_patch。")
            try:
                patch = model.model_validate(raw_patch)
            except ValidationError as exc:
                return _fail("state_patch 不合法：" + _errors(exc))
        data = copy.deepcopy(turn.data)
        if patch is not None:
            problem = handler.apply_patch(data, phase.id, patch)
            if problem:
                return _fail(str(problem))
        problem = handler.guard(data, phase.id, to)
        if problem:
            return _fail(str(problem))
        state["data"] = data
        state["updated_at"] = _now()
        if to == phase.id:
            return {"ok": True, "detail": f"已更新状态，仍在「{phase.title}」。"}
        return turn.enter(to, summary)

    def _finish(self, session_id: str, turn: Turn, *, include_prompts: bool,
                extra: dict[str, Any] | None = None) -> dict[str, Any]:
        handler = turn.plugin.handler
        if turn.direct_reply is None:
            handler.after_turn(turn)
        turn.state["progress"] = handler.progress(turn.data)
        self.store.save(session_id, turn.state)
        payload = self._payload(session_id, turn, include_prompts=include_prompts)
        return {**(extra or {}), **payload}

    def _payload(self, session_id: str, turn: Turn, *, include_prompts: bool) -> dict[str, Any]:
        spec = turn.plugin.flow
        phase = turn.phase
        handler = turn.plugin.handler
        out: dict[str, Any] = {
            "session_id": session_id,
            "flow": public_view(turn.state, self.plugins),
            "phase": turn.state["phase"],
            "phase_title": turn.title_of(turn.state["phase"]),
            "state": str(handler.render_state(turn))[:RENDER_LIMIT],
        }
        if phase is not None:
            out["next"] = [{"id": item, "title": turn.title_of(item)} for item in phase.next]
        if include_prompts:
            out["instructions"] = self._instructions(turn)
            if phase is not None and turn.state["status"] == ACTIVE:
                model = handler.PATCH_MODELS.get(phase.id)
                out["state_patch_schema"] = inline_schema(model) if model is not None else None
        if turn.notes:
            out["notes"] = list(turn.notes)
        if turn.phase_changes:
            out["compaction"] = "\n".join(
                f"【上一阶段「{turn.title_of(src)}」小结】{summary}" for src, _dst, summary in turn.phase_changes
            ) + f"\n（现在进入「{turn.title_of(turn.state['phase'])}」阶段。宿主可以用这段小结替换上一阶段的对话。）"
        if turn.direct_reply is not None:
            out["reply"] = turn.direct_reply
        display = [turn.direct_reply] if turn.direct_reply else []
        if turn.blocks:
            out["blocks"] = list(turn.blocks)
            display.append(render_blocks(turn.blocks))
        if turn.report:
            out["report"] = list(turn.report)
            display.append("\n".join(turn.report))
        if display:
            out["display"] = "\n\n".join(part for part in display if part)
        return out

    def _instructions(self, turn: Turn) -> str:
        phase = turn.phase
        parts = [turn.plugin.flow.system_prompt]
        if phase is None:
            parts.append("【当前阶段：已完成】流程已经结束，写入结果在 display 里。用两三句话收尾，不要再调用 advance。")
        else:
            options = "、".join(f"{item}（{turn.title_of(item)}）" for item in phase.next)
            parts.append(
                f"【当前阶段：{phase.title}（{phase.id}）】\n{phase.prompt}\n\n"
                f"可转到：{options}。换阶段必须调用 advance 工具（文中称 flow_advance），并写 phase_summary"
                f"（≤{SUMMARY_LIMIT} 字）。需要用户回答时，先输出问题再结束本轮，不要替用户作答；"
                "用户的下一句话要原样交给 reply 工具。"
            )
        return "\n\n".join(parts)


def public_view(flow: dict[str, Any], plugins: dict[str, Plugin]) -> dict[str, Any]:
    """给界面看的进度：阶段和计数。不含题目答案和评分要点。"""
    phase_ids = [item["id"] for item in flow["phases"]]
    current = flow["phase"]
    position = phase_ids.index(current) if current in phase_ids else len(phase_ids)
    rows = []
    for index, item in enumerate(flow["phases"]):
        if flow["status"] == DONE or index < position:
            state = "done"
        elif index == position:
            state = "active"
        else:
            state = "pending"
        rows.append({"id": item["id"], "title": item["title"], "state": state})
    plugin = plugins.get(flow["plugin"])
    progress = flow["progress"]
    return {
        "plugin": flow["plugin"],
        "title": flow["title"],
        "flow_id": flow["flow_id"],
        "status": flow["status"],
        "phase": current,
        "phase_title": next((item["title"] for item in flow["phases"] if item["id"] == current), "完成"),
        "topic": progress.get("topic", ""),
        "resume_command": (plugin.resume_command or "") if plugin is not None else "",
        "phases": rows,
        "counters": progress.get("counters", []),
        "turns": int(flow["turns"]),
    }
