"""MCP stdio 服务（JSON-RPC 2.0，每行一条消息）。

这是唯一的错误边界：工具里抛出的 :class:`PluginError`（参数不合法、找不到会话、PubMed 出错……）变成
``isError`` 结果，原因是中文；其他异常同样以 ``isError`` 返回（带异常类型），并把 traceback 打到 stderr。

工具（名字符合 ``^[a-zA-Z0-9_-]{1,64}$``，DSH 里显示为 ``mcp__study_agent__<工具名>``）：

- 深度学习：deep_learning_start / reply / advance / status / exit，cards_due，cards_export
- 深度研究：deep_research_start / reply / advance / status / report / exit
- host 模式额外提供：pubmed_search，mesh_lookup，deep_research_submit_findings，deep_research_write
"""

from __future__ import annotations

import json
import re
import sys
import traceback
from datetime import date
from typing import Any, Callable, TextIO

from study_agent_plugins import __version__
from study_agent_plugins.deep_research.engine import MAX_RESULTS, HostRunner
from study_agent_plugins.errors import PluginError
from study_agent_plugins.registry import App

PROTOCOL_VERSIONS = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
DEFAULT_PROTOCOL = "2025-06-18"
TOOL_NAME = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
EXPORT_NAME = re.compile(r"^[A-Za-z0-9_.-]{1,80}$")

Handler = Callable[[App, dict[str, Any]], Any]

_SESSION = {"type": "string", "description": "start 返回的 session_id"}


def _schema(properties: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {"type": "object", "properties": properties, "required": required, "additionalProperties": False}


def _str(args: dict[str, Any], key: str, *, optional: bool = False) -> str | None:
    value = args.get(key)
    if value is None and optional:
        return None
    if not isinstance(value, str):
        raise PluginError(f"参数 {key} 需要是字符串。")
    return value


def _flow_tools(plugin: str, label: str, poll: bool) -> list[tuple[str, str, dict[str, Any], Handler]]:
    def start(app: App, args: dict[str, Any]) -> Any:
        return app.engine.start(plugin, _str(args, "request") or "", _str(args, "session_id", optional=True))

    def reply(app: App, args: dict[str, Any]) -> Any:
        tokens = args.get("tokens_used", 0)
        return app.engine.reply(_str(args, "session_id") or "", _str(args, "message") or "", tokens, plugin)

    def advance(app: App, args: dict[str, Any]) -> Any:
        session = _str(args, "session_id") or ""
        return app.engine.advance(session, {key: value for key, value in args.items() if key != "session_id"}, plugin)

    def status(app: App, args: dict[str, Any]) -> Any:
        session = _str(args, "session_id") or ""
        return app.engine.poll(session, plugin) if poll else app.engine.status(session, plugin)

    def exit_(app: App, args: dict[str, Any]) -> Any:
        return app.engine.exit(_str(args, "session_id") or "", plugin)

    return [
        (f"{plugin}_start", f"开始「{label}」流程。用户说「{label} <主题>」时调用，request 是主题原话。返回 instructions（按它扮演角色）、display（原样展示）。",
         _schema({"request": {"type": "string", "maxLength": 300}, "session_id": {"type": "string", "pattern": "^[A-Za-z0-9_.-]{1,80}$"}}, ["request"]), start),
        (f"{plugin}_reply", f"把用户在「{label}」流程里说的话原样交给程序（判分、开始 / 停止 / 退出由程序处理）。有 reply 时直接用它回复。",
         _schema({"session_id": _SESSION, "message": {"type": "string"},
                  "tokens_used": {"type": "integer", "minimum": 0, "description": "宿主本轮消耗的 token（可选，用于预算）"}},
                 ["session_id", "message"]), reply),
        (f"{plugin}_advance", f"「{label}」流程里唯一能改状态的方式（文中称 flow_advance）：to 目标阶段（同阶段只更新状态），state_patch 按 state_patch_schema，换阶段必须写 phase_summary。",
         _schema({"session_id": _SESSION, "to": {"type": "string"}, "state_patch": {"type": "object"},
                  "phase_summary": {"type": "string", "maxLength": 400}}, ["session_id", "to"]), advance),
        (f"{plugin}_status", f"读取「{label}」流程的当前阶段、状态和完整 instructions。" + ("研究进行中时也用它查进度，完成后它交付报告。" if poll else ""),
         _schema({"session_id": _SESSION}, ["session_id"]), status),
        (f"{plugin}_exit", f"结束「{label}」流程。", _schema({"session_id": _SESSION}, ["session_id"]), exit_),
    ]


def _cards_due(app: App, args: dict[str, Any]) -> Any:
    day = _str(args, "date", optional=True)
    try:
        today = date.fromisoformat(day) if day else date.today()
    except ValueError as exc:
        raise PluginError("date 需要是 YYYY-MM-DD。") from exc
    cards = app.sink.due_cards(today)
    return {"ok": True, "count": len(cards), "cards": cards}


def _cards_export(app: App, args: dict[str, Any]) -> Any:
    fmt = _str(args, "format") or ""
    name = _str(args, "filename", optional=True) or f"cards.{fmt}"
    if not EXPORT_NAME.fullmatch(name):
        raise PluginError("filename 只能包含字母、数字、点、下划线和连字符。")
    out = app.settings.data_dir / "exports" / name
    count = app.sink.export_cards(fmt, out)
    return {"ok": True, "count": count, "path": str(out), "display": f"已导出 {count} 张卡片：{out}"}


def _report(app: App, args: dict[str, Any]) -> Any:
    markdown = app.research.report_markdown(_str(args, "run_id") or "")
    return {"ok": True, "markdown": markdown}


def _host(app: App) -> HostRunner:
    if not isinstance(app.research, HostRunner):
        raise PluginError("当前是 server 模式，检索由插件服务完成，宿主不需要调用这个工具。")
    return app.research


def _pubmed_search(app: App, args: dict[str, Any]) -> Any:
    limit = args.get("max_results", 5)
    return _host(app).search(_str(args, "run_id") or "", _str(args, "qid") or "", _str(args, "query") or "", limit)


def _mesh_lookup(app: App, args: dict[str, Any]) -> Any:
    term = (_str(args, "term") or "").strip()
    if not term:
        raise PluginError("term 不能为空。")
    rows = app.pubmed.mesh_lookup(term)
    return {"ok": True, "descriptors": rows}


def _submit_findings(app: App, args: dict[str, Any]) -> Any:
    payload = {"findings": args.get("findings", []), "gaps": args.get("gaps", [])}
    return _host(app).submit_findings(_str(args, "run_id") or "", _str(args, "qid") or "", payload)


def _write(app: App, args: dict[str, Any]) -> Any:
    payload = {"report": args.get("report"), "evidence": args.get("evidence", [])}
    return _host(app).write(_str(args, "run_id") or "", payload)


_RUN = {"type": "string", "pattern": "^run-[0-9a-f]{16}$"}
_FINDING = _schema({
    "claim": {"type": "string", "maxLength": 300}, "sids": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 5},
    "quote": {"type": "string", "maxLength": 600, "description": "摘要里逐字复制的英文原句"},
    "population": {"type": "string"}, "effect": {"type": "string"}, "notes": {"type": "string"}}, ["claim", "sids"])


def tool_table(app: App) -> list[tuple[str, str, dict[str, Any], Handler]]:
    tools = [
        *_flow_tools("deep_learning", "深度学习", poll=False),
        ("cards_due", "列出到期需要复习的学习卡片（默认今天）。",
         _schema({"date": {"type": "string", "description": "YYYY-MM-DD"}}, []), _cards_due),
        ("cards_export", "把全部学习卡片导出到数据目录 exports/ 下：md（Markdown）、csv（Anki 可导入）、apkg（需要安装 genanki）。",
         _schema({"format": {"type": "string", "enum": ["md", "csv", "apkg"]}, "filename": {"type": "string"}}, ["format"]),
         _cards_export),
        *_flow_tools("deep_research", "深度研究", poll=True),
        ("deep_research_report", "读取已发布的研究报告全文（Markdown）。", _schema({"run_id": _RUN}, ["run_id"]), _report),
    ]
    if isinstance(app.research, HostRunner):
        tools += [
            ("pubmed_search", "（深度研究·宿主执行）为某个子问题检索 PubMed，结果收进来源台账（S# 编号、程序判定证据等级、摘要原文；撤稿排除）。",
             _schema({"run_id": _RUN, "qid": {"type": "string"}, "query": {"type": "string", "maxLength": 300},
                      "max_results": {"type": "integer", "minimum": 1, "maximum": MAX_RESULTS}}, ["run_id", "qid", "query"]),
             _pubmed_search),
            ("mesh_lookup", "查 MeSH 主题词的规范英文写法（NLM）。", _schema({"term": {"type": "string", "maxLength": 120}}, ["term"]),
             _mesh_lookup),
            ("deep_research_submit_findings", "（深度研究·宿主执行）提交一个子问题的发现。程序核验来源编号和逐字引语，未通过的条目会被舍弃并说明原因；可整体重提。",
             _schema({"run_id": _RUN, "qid": {"type": "string"}, "findings": {"type": "array", "items": _FINDING, "maxItems": 8},
                      "gaps": {"type": "array", "items": {"type": "string"}, "maxItems": 6}}, ["run_id", "qid", "findings"]),
             _submit_findings),
            ("deep_research_write", "（深度研究·宿主执行）提交报告正文和证据表。程序核验每个事实句的引用；第一次不通过返回问题清单，可修订一次；然后发布。",
             _schema({"run_id": _RUN, "report": {"type": "string", "maxLength": 30000},
                      "evidence": {"type": "array", "maxItems": 20, "items": _schema({
                          "claim": {"type": "string", "maxLength": 300},
                          "sids": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 6},
                          "note": {"type": "string", "maxLength": 300}}, ["claim", "sids"])}},
                     ["run_id", "report"]), _write),
        ]
    for name, *_rest in tools:
        assert TOOL_NAME.fullmatch(name), name
    return tools


class Server:
    def __init__(self, app: App) -> None:
        self.app = app
        self.tools = {name: (description, schema, handler) for name, description, schema, handler in tool_table(app)}

    def handle(self, message: dict[str, Any]) -> dict[str, Any] | None:
        method = message.get("method")
        msg_id = message.get("id")
        if msg_id is None:  # 通知（notifications/initialized 等）不回复
            return None
        params = message.get("params") or {}
        if method == "initialize":
            asked = params.get("protocolVersion")
            result: Any = {
                "protocolVersion": asked if asked in PROTOCOL_VERSIONS else DEFAULT_PROTOCOL,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "study-agent-plugins", "version": __version__},
                "instructions": "「深度学习」「深度研究」流程插件。用户说「深度学习 <主题>」或「深度研究 <问题>」时调用对应 *_start 工具，"
                                "之后按返回的 instructions 进行，用户每句话交给 *_reply，display 原样展示。",
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": [{"name": name, "description": description, "inputSchema": schema}
                                for name, (description, schema, _handler) in self.tools.items()]}
        elif method == "tools/call":
            result = self.call(params.get("name"), params.get("arguments") or {})
        else:
            return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32601, "message": f"Method not found: {method}"}}
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    def call(self, name: Any, args: Any) -> dict[str, Any]:
        entry = self.tools.get(name) if isinstance(name, str) else None
        if entry is None:
            return _error_result(f"没有工具 {name}。")
        if not isinstance(args, dict):
            return _error_result("arguments 需要是对象。")
        # 唯一的错误边界。
        try:
            payload = entry[2](self.app, args)
        except PluginError as exc:
            return _error_result(str(exc))
        except Exception as exc:  # noqa: BLE001 - 适配器边界：报告给宿主，不让服务进程退出
            traceback.print_exc(file=sys.stderr)
            return _error_result(f"内部错误（{type(exc).__name__}）：{str(exc)[:300]}")
        return {"content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=1)}],
                "isError": False}


def _error_result(text: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}], "isError": True}


def serve(app: App, stdin: TextIO = sys.stdin, stdout: TextIO = sys.stdout) -> None:
    server = Server(app)
    for line in stdin:
        if not line.strip():
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            reply: dict[str, Any] | None = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        else:
            if not isinstance(message, dict):
                reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}}
            else:
                reply = server.handle(message)
        if reply is not None:
            stdout.write(json.dumps(reply, ensure_ascii=False) + "\n")
            stdout.flush()
