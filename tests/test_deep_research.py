"""深度研究：宿主执行（host）与服务端执行（server）两条路径，以及停止 / 退出。"""

from __future__ import annotations

import json

import pytest

from conftest import BAD_REPORT, GOOD_REPORT, PLAN, QUOTE, FakeLLM, FakePubMed
from study_agent_plugins.config import load_settings
from study_agent_plugins.errors import PluginError
from study_agent_plugins.registry import build_app


def ok(out):
    assert out["ok"], out.get("detail")
    return out


def to_plan(engine, sid="r1"):
    out = engine.start("deep_research", "SGLT2 抑制剂对心衰有没有用", sid)
    assert out["phase"] == "clarify" and "PubMed" in out["instructions"]
    ok(engine.advance(sid, {"to": "plan", "phase_summary": "问题已明确",
                            "state_patch": {"question": "SGLT2 抑制剂对 HFrEF 的疗效", "scope": ["成人"]}}))
    shown = ok(engine.advance(sid, {"to": "plan", "state_patch": PLAN}))
    assert any(block["type"] == "research_plan" for block in shown["blocks"])
    return shown


def test_guard_and_patch_rules(host_app):
    engine = host_app.engine
    engine.start("deep_research", "x", "g1")
    out = engine.advance("g1", {"to": "plan", "phase_summary": "x"})
    assert not out["ok"] and "研究问题" in out["detail"]
    ok(engine.advance("g1", {"to": "plan", "phase_summary": "x", "state_patch": {"question": "SGLT2 疗效"}}))
    bad = dict(PLAN, subquestions=PLAN["subquestions"][:2])
    assert not engine.advance("g1", {"to": "plan", "state_patch": bad})["ok"]
    out = engine.advance("g1", {"to": "run", "phase_summary": "x"})
    assert not out["ok"] and "开始" in out["detail"]
    early = engine.reply("g1", "开始")
    assert any("还没有研究计划" in note for note in early["notes"]) or early["phase"] == "plan"


def test_host_mode_end_to_end(host_app, data_dir):
    engine, runner = host_app.engine, host_app.research
    to_plan(engine)
    started = engine.reply("r1", "开始")
    assert started["phase"] == "run"
    notes = "\n".join(started["notes"])
    assert "【宿主执行】" in notes and "你是医学文献子研究员" in notes
    run_id = engine.store.load("r1")["data"]["run_id"]
    assert run_id in notes

    found = runner.search(run_id, "q1", "SGLT2 heart failure", 5)
    assert [row["sid"] for row in found["results"]] == ["S1"]
    assert found["results"][0]["level"] == "A" and found["excluded"][0]["reason"] == "撤稿，已排除"
    with pytest.raises(PluginError):
        runner.write(run_id, {"report": GOOD_REPORT, "evidence": []})  # 子问题未提交

    sub = runner.submit_findings(run_id, "q1", {"findings": [
        {"claim": "降低心衰住院", "sids": ["S1"], "quote": QUOTE},
        {"claim": "编造", "sids": ["S1"], "quote": "this sentence is not in the abstract at all"}], "gaps": []})
    assert sub["accepted"] == 1 and len(sub["rejected"]) == 1 and sub["resubmissions_left"] == 2
    assert sub["pending_subquestions"] == ["q2", "q3"]
    for qid in ("q2", "q3"):
        runner.submit_findings(run_id, qid, {"findings": [], "gaps": ["未检索"]})

    first = runner.write(run_id, {"report": BAD_REPORT, "evidence": [{"claim": "降低住院", "sids": ["S1"]}]})
    assert first["needs_fix"] and "S9" in json.dumps(first["issues"], ensure_ascii=False)
    published = ok(runner.write(run_id, {"report": BAD_REPORT, "evidence": [{"claim": "降低住院", "sids": ["S1"]}]}))
    assert published["result"]["unverified"] == 1

    delivered = engine.poll("r1")
    assert delivered["flow"]["status"] == "done"
    types = [block["type"] for block in delivered["blocks"]]
    assert {"evidence_table", "citation_list", "report_file"} <= set(types)
    report = runner.report_markdown(run_id)
    assert "〔未核实〕" in report and "PMID" in report
    saved = list((data_dir / "reports").glob("*.md"))
    assert saved, "报告应写入 Sink"


def test_host_good_report_publishes_first_try(host_app):
    engine, runner = host_app.engine, host_app.research
    to_plan(engine)
    engine.reply("r1", "开始")
    run_id = engine.store.load("r1")["data"]["run_id"]
    runner.search(run_id, "q1", "SGLT2", 3)
    for qid in ("q1", "q2", "q3"):
        runner.submit_findings(run_id, qid, {"findings": [{"claim": "降低住院", "sids": ["S1"], "quote": QUOTE}]
                                             if qid == "q1" else [], "gaps": []})
    out = ok(runner.write(run_id, {"report": GOOD_REPORT, "evidence": [{"claim": "降低住院", "sids": ["S1"]}]}))
    assert out["result"]["unverified"] == 0


def test_stop_returns_to_plan_and_exit_cancels(host_app):
    engine, runner = host_app.engine, host_app.research
    to_plan(engine)
    engine.reply("r1", "开始")
    run_id = engine.store.load("r1")["data"]["run_id"]
    stopped = engine.reply("r1", "停止")
    assert stopped["phase"] == "plan" and "重新执行" in stopped["reply"]
    assert runner.status(run_id)["status"] == "cancelled"
    again = engine.reply("r1", "开始")
    new_id = engine.store.load("r1")["data"]["run_id"]
    assert again["phase"] == "run" and new_id != run_id
    out = engine.exit("r1")
    assert "已取消进行中的研究" in out["reply"] and runner.status(new_id)["status"] == "cancelled"


def test_server_mode_with_fake_llm(server_app):
    engine, runner = server_app.engine, server_app.research
    assert runner.mode == "server"
    to_plan(engine)
    started = engine.reply("r1", "开始")
    assert started["reply"].startswith("已提交研究")
    run_id = engine.store.load("r1")["data"]["run_id"]
    runner.join(run_id, timeout=20)
    status = runner.status(run_id)
    assert status["status"] == "succeeded", status
    delivered = engine.poll("r1")
    assert delivered["flow"]["status"] == "done"
    assert "SGLT2" in delivered["reply"]


def test_server_mode_failure_goes_back_to_plan(data_dir):
    class Broken(FakeLLM):
        def complete(self, **kwargs):
            raise RuntimeError("boom")

    settings = load_settings({"SAP_DATA_DIR": str(data_dir), "SAP_LLM_BASE_URL": "http://llm.invalid/v1", "SAP_LLM_MODEL": "m"})
    app = build_app(settings, pubmed=FakePubMed(), llm=Broken())  # type: ignore[arg-type]
    to_plan(app.engine)
    app.engine.reply("r1", "开始")
    run_id = app.engine.store.load("r1")["data"]["run_id"]
    app.research.join(run_id, timeout=20)
    assert app.research.status(run_id)["status"] == "failed"
    out = app.engine.poll("r1")
    assert out["phase"] == "plan" and "研究失败" in out["reply"]


def test_run_id_validation(host_app):
    with pytest.raises(PluginError):
        host_app.research.status("../../etc")
