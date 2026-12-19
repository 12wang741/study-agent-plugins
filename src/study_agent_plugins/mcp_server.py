"""MCP stdio 服务（JSON-RPC 2.0，每行一条消息）。

这是唯一的错误边界：工具里抛出的 :class:`PluginError`（参数不合法、找不到会话、PubMed 出错……）变成
``isError`` 结果，原因是中文；其他异常同样以 ``isError`` 返回（带异常类型），并把 traceback 打到 stderr。

工具（名字符合 ``^[a-zA-Z0-9_-]{1,64}$``，DSH 里显示为 ``mcp__study_agent__<工具名>``）：

- 深度学习：deep_learning_start / reply / advance / status / exit
- 深度研究：deep_research_start / reply / advance / status / report / exit
- 病例模拟：case_sim_start / reply / advance / status / exit，case_sim_reveal（披露台账），case_sim_cases
- 机制链：mechanism_chain_start / reply / advance / status / exit，mechanism_render
- 间隔复习（FSRS）：srs_due / srs_review / srs_stats / srs_import / srs_optimize，cards_export（md / csv / apkg / ics）；
  cards_due 是 srs_due 的已弃用别名（参数和返回完全相同），留给按旧名配置的宿主
- host 模式额外提供：pubmed_search，mesh_lookup，deep_research_submit_findings，deep_research_write
"""

from __future__ import annotations

import json
import re
import sys
import traceback
from typing import Any, Callable, TextIO

from study_agent_plugins import __version__
from study_agent_plugins.deep_research.engine import MAX_RESULTS, HostRunner
from study_agent_plugins.errors import PluginError
from study_agent_plugins.mechanism_chain.handler import render_tool
from study_agent_plugins.registry import App
from study_agent_plugins.srs.service import MAX_DUE, read_import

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


def _filename(args: dict[str, Any], default: str) -> str:
    name = _str(args, "filename", optional=True) or default
    if not EXPORT_NAME.fullmatch(name) or name.startswith("."):
        raise PluginError("filename 只能包含字母、数字、点、下划线和连字符。")
    return name


def _cards_export(app: App, args: dict[str, Any]) -> Any:
    fmt = _str(args, "format") or ""
    out = app.settings.data_dir / "exports" / _filename(args, f"cards.{fmt}")
    if fmt == "ics":
        events = app.srs.export_ics(out, args.get("days", 30))
        return {"ok": True, "events": events, "path": str(out),
                "display": f"已导出未来的复习日程（{events} 天有到期卡片）：{out}"}
    count = app.sink.export_cards(fmt, out)
    return {"ok": True, "count": count, "path": str(out), "display": f"已导出 {count} 张卡片：{out}"}


def _case_reveal(app: App, args: dict[str, Any]) -> Any:
    session = _str(args, "session_id") or ""
    return app.engine.act(session, "case_sim", "reveal", {key: value for key, value in args.items() if key != "session_id"})


def _case_list(app: App, args: dict[str, Any]) -> Any:
    cases = app.cases.list()
    return {"ok": True, "cases": cases, "display": "\n".join(
        f"- {row['id']}：{row['title']}（{row['setting']}，主诉：{row['chief_complaint']}）" for row in cases) or "病例库为空。"}


def _mechanism_render(app: App, args: dict[str, Any]) -> Any:
    return render_tool(args.get("graph"))


def _srs_due(app: App, args: dict[str, Any]) -> Any:
    return app.srs.due(args.get("limit", 20), _str(args, "topic", optional=True))


def _srs_review(app: App, args: dict[str, Any]) -> Any:
    return app.srs.review(_str(args, "card_id") or "", args.get("rating"), args.get("duration_ms"))


def _srs_stats(app: App, args: dict[str, Any]) -> Any:
    return app.srs.stats(args.get("days", 14))


def _srs_import(app: App, args: dict[str, Any]) -> Any:
    fmt = _str(args, "format") or ""
    content = _str(args, "content", optional=True)
    name = args.get("filename")
    if (content is None) == (name is None):
        raise PluginError("content 和 filename 二选一：content 直接给文本，filename 是数据目录 imports/ 下的文件名。")
    path = None
    if name is not None:
        path = app.settings.data_dir / "imports" / _filename(args, "")
        if not path.is_file():
            raise PluginError(f"没有文件 {path}。把要导入的文件放到 {path.parent}/ 下再试。")
    topic = (_str(args, "topic", optional=True) or "导入").strip()[:60] or "导入"
    rows = read_import(fmt, text=content, path=path, default_topic=topic)
    return app.srs.import_cards(rows, f"import:{fmt}")


def _srs_optimize(app: App, args: dict[str, Any]) -> Any:
    return app.srs.optimize()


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
_DUE_SCHEMA = _schema({"limit": {"type": "integer", "minimum": 1, "maximum": MAX_DUE}, "topic": {"type": "string"}}, [])
_FINDING = _schema({
    "claim": {"type": "string", "maxLength": 300}, "sids": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 5},
    "quote": {"type": "string", "maxLength": 600, "description": "摘要里逐字复制的英文原句"},
    "population": {"type": "string"}, "effect": {"type": "string"}, "notes": {"type": "string"}}, ["claim", "sids"])


def tool_table(app: App | None = None, *, host_research: bool = False) -> list[tuple[str, str, dict[str, Any], Handler]]:
    tools = [
        *_flow_tools("deep_learning", "深度学习", poll=False),
        *_flow_tools("deep_research", "深度研究", poll=True),
        ("deep_research_report", "读取已发布的研究报告全文（Markdown）。", _schema({"run_id": _RUN}, ["run_id"]), _report),
        *_flow_tools("case_sim", "病例模拟", poll=False),
        ("case_sim_reveal", "（病例模拟）学生问到一项病史 / 查体 / 检查时先调用它，程序从病例里取出事实并记入披露台账；"
         "没取到的事实不许说。quote 是学生最新一句话里的原文片段。",
         _schema({"session_id": _SESSION, "kind": {"type": "string", "enum": ["history", "exam", "test"]},
                  "quote": {"type": "string", "minLength": 2, "maxLength": 200},
                  "ids": {"type": "array", "items": {"type": "string"}, "maxItems": 5, "description": "history：state 里列出的病史条目 id；对不上传空数组"},
                  "names": {"type": "array", "items": {"type": "string", "maxLength": 40}, "minItems": 1, "maxItems": 5,
                            "description": "exam / test：学生说的查体项目或检查名称"}},
                 ["session_id", "kind", "quote"]), _case_reveal),
        ("case_sim_cases", "列出病例库（内置教学病例 + 数据目录 cases/ 下的病例），只含标题、场景和主诉，不含答案。",
         _schema({}, []), _case_list),
        *_flow_tools("mechanism_chain", "机制链", poll=False),
        ("mechanism_render", "不开流程，直接校验并渲染一张机制链图（Mermaid + JSON）。图不合格时返回全部问题。",
         _schema({"graph": {"type": "object", "description": "{topic, nodes:[{id,label,type,note}], edges:[{from,to,type}]}"}},
                 ["graph"]), _mechanism_render),
        ("srs_due", "（间隔复习）列出现在到期的卡片（FSRS 排期，最早到期在前）。所有插件写入的卡片会自动纳入。",
         _DUE_SCHEMA, _srs_due),
        ("cards_due", "（已弃用，请改用 srs_due）srs_due 的别名，参数和返回完全相同。", _DUE_SCHEMA, _srs_due),
        ("srs_review", "（间隔复习）记录一张卡片的复习结果：rating 1 重来 / 2 困难 / 3 良好 / 4 简单，返回下次复习时间。",
         _schema({"card_id": {"type": "string"}, "rating": {"type": "integer", "enum": [1, 2, 3, 4]},
                  "duration_ms": {"type": "integer", "minimum": 0}}, ["card_id", "rating"]), _srs_review),
        ("srs_stats", "（间隔复习）统计：各状态张数、近 30 天真实记忆保持率、平均可提取率、未来每天到期张数。",
         _schema({"days": {"type": "integer", "minimum": 1, "maximum": 90}}, []), _srs_stats),
        ("srs_import", "（间隔复习）导入卡片：format md / csv / apkg；content 直接给文本（md、csv），或 filename 指定数据目录 imports/ 下的文件。",
         _schema({"format": {"type": "string", "enum": ["md", "csv", "apkg"]}, "content": {"type": "string", "maxLength": 500000},
                  "filename": {"type": "string"}, "topic": {"type": "string", "maxLength": 60}}, ["format"]), _srs_import),
        ("srs_optimize", "（间隔复习）用已有复习记录优化 FSRS 参数（至少 50 条；需要可选依赖 optimizer，会装 torch）。",
         _schema({}, []), _srs_optimize),
        ("cards_export", "把学习卡片导出到数据目录 exports/ 下：md（Markdown）、csv（Anki 可导入）、apkg（需要安装 genanki）、"
         "ics（未来每天到期张数的日历事件）。",
         _schema({"format": {"type": "string", "enum": ["md", "csv", "apkg", "ics"]}, "filename": {"type": "string"},
                  "days": {"type": "integer", "minimum": 1, "maximum": 90, "description": "ics 覆盖的天数"}}, ["format"]),
         _cards_export),
    ]
    if host_research or (app is not None and isinstance(app.research, HostRunner)):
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
                "instructions": "医学学习流程插件：深度学习、深度研究、病例模拟、机制链，以及 FSRS 间隔复习。"
                                "用户说「深度学习 <主题>」「深度研究 <问题>」「病例模拟」「机制链 <疾病>」时调用对应 *_start 工具，"
                                "之后按返回的 instructions 进行，用户每句话交给 *_reply，display 原样展示；复习卡片用 srs_due / srs_review。",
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
