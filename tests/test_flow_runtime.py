"""流程运行时：合法 / 非法转移、补丁校验、预算回退、暂停与恢复、退出。"""

from __future__ import annotations

import pytest

from study_agent_plugins.errors import PluginError
from study_agent_plugins.flow.stores import JsonFileStore, check_session_id


def test_start_returns_instructions_and_schema(host_app):
    out = host_app.engine.start("deep_learning", "肾小球滤过", "s1")
    assert out["ok"] and out["phase"] == "scope"
    assert "学习导师" in out["instructions"] and "定范围" in out["instructions"]
    assert out["state_patch_schema"]["properties"]["topic"]["maxLength"] == 60
    assert out["flow"]["phases"][0]["state"] == "active"


def test_legal_transition_and_compaction(host_app):
    engine = host_app.engine
    engine.start("deep_learning", "肾小球滤过", "s1")
    out = engine.advance("s1", {"to": "diagnose", "state_patch": {"topic": "肾小球滤过"}, "phase_summary": "定好范围"})
    assert out["ok"] and out["phase"] == "diagnose"
    assert "【上一阶段「定范围」小结】定好范围" in out["compaction"]
    assert "摸底" in out["instructions"]


@pytest.mark.parametrize("args, reason", [
    ({"to": "check", "phase_summary": "x"}, "不能从「定范围」转到「check」"),
    ({"to": "diagnose", "phase_summary": "x"}, "还没定下知识点"),
    ({"to": "diagnose", "state_patch": {"topic": "x"}}, "必须写 phase_summary"),
    ({"to": "scope", "state_patch": {"topic": "x", "bogus": 1}}, "state_patch 不合法"),
    ({"to": "scope", "extra": 1}, "不认识这些参数"),
])
def test_illegal_transitions_keep_phase(host_app, args, reason):
    engine = host_app.engine
    engine.start("deep_learning", "肾小球滤过", "s1")
    out = engine.advance("s1", args)
    assert out["ok"] is False and reason in out["detail"]
    assert engine.status("s1")["phase"] == "scope"


def test_plugin_mismatch_and_unknown_session(host_app):
    engine = host_app.engine
    engine.start("deep_learning", "x", "s1")
    with pytest.raises(PluginError, match="不是 deep_research"):
        engine.reply("s1", "hi", plugin_name="deep_research")
    with pytest.raises(PluginError, match="找不到会话"):
        engine.status("nope")


def test_budget_fallback_runs_before_turn(host_app):
    engine = host_app.engine
    engine.start("deep_learning", "x", "s1")
    out = engine.reply("s1", "嗯", tokens_used=500_000)
    assert out["phase"] == "consolidate"
    assert any("预算上限" in note for note in out["notes"])
    assert "instructions" in out


def test_interrupt_resume_and_exit(host_app):
    engine = host_app.engine
    engine.start("deep_learning", "x", "s1")
    engine.interrupt("s1")
    with pytest.raises(PluginError, match="继续深度学习"):
        engine.reply("s1", "随便")
    assert engine.reply("s1", "继续深度学习")["flow"]["status"] == "active"
    out = engine.reply("s1", "退出")
    assert "已结束「深度学习」" in out["reply"] and out["flow"]["status"] == "exited"
    with pytest.raises(PluginError, match="已经结束"):
        engine.reply("s1", "hi")


def test_match_command(host_app):
    plugin, rest = host_app.engine.match_command("深度研究：SGLT2 与心衰")
    assert plugin.name == "deep_research" and rest == "SGLT2 与心衰"
    assert host_app.engine.match_command("你好") is None


def test_session_ids_and_store(tmp_path):
    with pytest.raises(PluginError):
        check_session_id("../etc/passwd")
    store = JsonFileStore(tmp_path)
    store.save("a.b-1", {"x": 1})
    assert store.load("a.b-1") == {"x": 1} and store.load("missing") is None
