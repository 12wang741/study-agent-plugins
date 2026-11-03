"""MCP 服务：进程内 JSON-RPC、工具表、错误边界；再用官方 mcp SDK 客户端跑一次真实 stdio 子进程。"""

from __future__ import annotations

import asyncio
import io
import json
import os
import sys

import pytest

from study_agent_plugins.mcp_server import TOOL_NAME, Server, serve

HOST_ONLY = {"pubmed_search", "mesh_lookup", "deep_research_submit_findings", "deep_research_write"}


def names(app) -> set[str]:
    reply = Server(app).handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    return {tool["name"] for tool in reply["result"]["tools"]}


def call(server: Server, name: str, args: dict) -> tuple[bool, object]:
    reply = server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": name, "arguments": args}})
    result = reply["result"]
    text = result["content"][0]["text"]
    return result["isError"], (text if result["isError"] else json.loads(text))


def test_tool_list_by_mode(host_app, server_app):
    host, server = names(host_app), names(server_app)
    assert HOST_ONLY <= host and not (HOST_ONLY & server)
    assert {"deep_learning_start", "deep_learning_reply", "deep_learning_advance", "deep_learning_status",
            "deep_learning_exit", "cards_export", "deep_research_start", "deep_research_status",
            "deep_research_report", "case_sim_start", "case_sim_reveal", "case_sim_cases", "mechanism_chain_start",
            "mechanism_render", "srs_due", "srs_review", "srs_stats", "srs_import", "srs_optimize"} <= server
    assert "cards_due" in server  # srs_due 的已弃用别名
    assert len(server) == 31 and len(host) == 35
    assert all(TOOL_NAME.fullmatch(name) and len(name) <= 64 for name in host)


def test_initialize_and_protocol(host_app):
    server = Server(host_app)
    reply = server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}})
    assert reply["result"]["protocolVersion"] == "2025-03-26"
    reply = server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "1999-01-01"}})
    assert reply["result"]["protocolVersion"] == "2025-06-18"
    assert server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    assert server.handle({"jsonrpc": "2.0", "id": 3, "method": "nope"})["error"]["code"] == -32601


def test_call_flow_and_errors(host_app):
    server = Server(host_app)
    err, out = call(server, "deep_learning_start", {"request": "肾小球滤过"})
    assert not err and out["phase"] == "scope"
    sid = out["session_id"]
    err, out = call(server, "deep_learning_advance", {"session_id": sid, "to": "check", "phase_summary": "x"})
    assert not err and out["ok"] is False  # 非法转移是正常结果，不是工具错误
    err, text = call(server, "deep_learning_reply", {"session_id": "missing", "message": "hi"})
    assert err and "找不到会话" in text
    err, text = call(server, "no_such_tool", {})
    assert err and "没有工具" in text
    err, text = call(server, "cards_export", {"format": "csv", "filename": "../../evil.csv"})
    assert err


def test_unexpected_exception_is_reported_not_raised(host_app, capsys):
    server = Server(host_app)

    def boom(app, args):
        raise RuntimeError("kaput")

    description, schema, _ = server.tools["srs_due"]
    server.tools["srs_due"] = (description, schema, boom)
    err, text = call(server, "srs_due", {})
    assert err and "RuntimeError" in text and "kaput" in capsys.readouterr().err


def test_serve_line_protocol(host_app):
    stdin = io.StringIO("not json\n[1]\n\n" + json.dumps({"jsonrpc": "2.0", "id": 9, "method": "ping"}) + "\n")
    stdout = io.StringIO()
    serve(host_app, stdin, stdout)
    replies = [json.loads(line) for line in stdout.getvalue().splitlines()]
    assert [r.get("error", {}).get("code") for r in replies[:2]] == [-32700, -32600]
    assert replies[2] == {"jsonrpc": "2.0", "id": 9, "result": {}}


def test_real_stdio_with_mcp_sdk(tmp_path):
    mcp = pytest.importorskip("mcp")
    from mcp.client.session import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    env = {"PATH": os.environ.get("PATH", ""), "SAP_DATA_DIR": str(tmp_path), "SAP_RESEARCH_MODE": "host"}
    params = StdioServerParameters(command=sys.executable, args=["-m", "study_agent_plugins", "mcp"], env=env)

    async def run():
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                listed = await session.list_tools()
                started = await session.call_tool("deep_learning_start", {"request": "酸碱平衡"})
                due = await session.call_tool("srs_due", {})
                return listed, started, due

    listed, started, due = asyncio.run(run())
    assert len(listed.tools) == 35 and mcp is not None
    def is_error(result) -> bool:  # SDK 1.x 用 isError，新版用 is_error
        return bool(getattr(result, "is_error", None) or getattr(result, "isError", None))

    assert not is_error(started) and json.loads(started.content[0].text)["phase"] == "scope"
    assert not is_error(due)


def test_cards_due_is_deprecated_alias_of_srs_due(host_app):
    server = Server(host_app)
    alias, current = server.tools["cards_due"], server.tools["srs_due"]
    assert alias[1] == current[1] and alias[2] is current[2]  # 同一个 schema、同一个处理函数
    assert "已弃用" in alias[0] and "srs_due" in alias[0]
    host_app.sink.add_cards("别名测试", [{"kind": "basic", "front": "Q1", "back": "A1"},
                                     {"kind": "basic", "front": "Q2", "back": "A2"}], "test:alias")
    err, first = call(server, "srs_due", {})
    assert not err and first["newly_enrolled"] == 2  # 先纳入排期，后面两边看到的状态相同
    for args in ({}, {"limit": 1}, {"topic": "别名测试"}):
        assert call(server, "cards_due", args) == call(server, "srs_due", args)
