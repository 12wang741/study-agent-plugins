"""病例模拟：披露台账（没问到的事实拿不到）、评分表、拒绝模型写的病例、未审核标注、巩固写入、病例库。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from study_agent_plugins.case_sim.cases import Case, CaseLibrary
from study_agent_plugins.case_sim.handler import score_case
from study_agent_plugins.errors import PluginError
from study_agent_plugins.flow.render import render_blocks
from study_agent_plugins.registry import case_library


def ok(out):
    assert out["ok"], out.get("detail")
    return out


def reveal(engine, sid, **args):
    return engine.act(sid, "case_sim", "reveal", args)


def start_stemi(engine, sid="c1"):
    out = engine.start("case_sim", "", sid)
    assert "病例库" in out["state"] and "stemi-chest-pain" in out["state"]
    # 病例列表不泄露诊断
    assert "心肌梗死" not in out["state"] and "STEMI" not in out["state"]
    out = ok(engine.advance(sid, {"to": "intake", "state_patch": {"case_id": "stemi-chest-pain"}}))
    assert "**病例：急性胸痛（中年男性）**" in out["display"] and "教学示例" in out["display"]
    ok(engine.advance(sid, {"to": "history", "phase_summary": "选定胸痛病例"}))
    return sid


def test_start_by_complaint_picks_case(host_app):
    out = host_app.engine.start("case_sim", "胸痛", "c0")
    assert "病例：急性胸痛" in out["state"] and "**病例：急性胸痛（中年男性）**" in out["display"]


def test_ledger_blocks_unrevealed_facts(host_app):
    engine = host_app.engine
    sid = start_stemi(engine)
    state = engine.status(sid)["state"]
    stemi = case_library(host_app.settings.data_dir).get("stemi-chest-pain")
    hidden = [item["fact"] for item in stemi["history"]] + [item["fact"] for item in stemi["exam"]] + \
             [item["result"] for item in stemi["tests"]] + [stemi["diagnosis"]["name"]]
    assert not any(fact in state for fact in hidden)  # 模型只看到条目标题

    engine.reply(sid, "胸口疼多久了？怎么开始的？")
    # quote 不在学生原话里：拒绝
    with pytest.raises(PluginError, match="原文"):
        reveal(engine, sid, kind="history", quote="有没有高血压", ids=["h8"])
    # 不存在的 id：拒绝
    with pytest.raises(PluginError, match="没有这些病史条目"):
        reveal(engine, sid, kind="history", quote="胸口疼多久了", ids=["h99"])
    # 阶段不对：拒绝
    with pytest.raises(PluginError, match="只能揭示病史"):
        reveal(engine, sid, kind="test", quote="胸口疼多久了", names=["心电图"])
    out = reveal(engine, sid, kind="history", quote="胸口疼多久了", ids=["h1"])
    assert out["revealed"][0]["fact"] == stemi["history"][0]["fact"]
    state = engine.status(sid)["state"]
    assert stemi["history"][0]["fact"] in state and stemi["history"][7]["fact"] not in state

    engine.reply(sid, "你平时会做瑜伽吗")
    out = reveal(engine, sid, kind="history", quote="做瑜伽", ids=[])
    assert out["revealed"] == [] and "不清楚" in out["instruction"]

    # 查体：笼统说法要求具体化；病例没写的部位给默认值
    ok(engine.advance(sid, {"to": "exam", "phase_summary": "问了起病"}))
    engine.reply(sid, "我给你做个全身查体，再看看甲状腺")
    with pytest.raises(PluginError, match="太笼统"):
        reveal(engine, sid, kind="exam", quote="全身查体", names=["全身查体"])
    out = reveal(engine, sid, kind="exam", quote="看看甲状腺", names=["甲状腺"])
    assert out["revealed"][0]["fact"] == stemi["exam_default"] and "查体结果" in out["display"]

    # 检查：按别名匹配；病例没写的检查如实说「未提供」
    ok(engine.advance(sid, {"to": "tests", "phase_summary": "查体"}))
    engine.reply(sid, "做个 ECG，再查个甲功")
    out = reveal(engine, sid, kind="test", quote="做个 ECG", names=["ECG", "甲功"])
    assert out["revealed"][0]["label"] == "心电图"
    assert out["revealed"][1]["fact"] == "本教学病例未提供该项检查的结果。"
    # 退出阶段后不能再揭示
    ok(engine.advance(sid, {"to": "diagnosis", "phase_summary": "开了检查"}))
    with pytest.raises(PluginError, match="不能再揭示"):
        reveal(engine, sid, kind="test", quote="做个", names=["肌钙蛋白"])


def play_full(engine, sid, *, good: bool):
    start_stemi(engine, sid)
    engine.reply(sid, "什么时候开始疼的，疼在哪里，往哪里放射，有没有出汗，以前有没有高血压")
    ids = ["h1", "h2", "h3", "h4", "h7", "h8", "h10", "h11", "h12", "h14", "h15"] if good else ["h1", "h2"]
    for chunk in (ids[:5], ids[5:10], ids[10:]):
        if chunk:
            reveal(engine, sid, kind="history", quote="什么时候开始疼的", ids=chunk)
    ok(engine.advance(sid, {"to": "exam", "phase_summary": "病史"}))
    engine.reply(sid, "测血压心率，心脏听诊、肺部听诊")
    reveal(engine, sid, kind="exam", quote="测血压心率", names=["血压", "心脏听诊", "肺部听诊"] if good else ["血压"])
    ok(engine.advance(sid, {"to": "tests", "phase_summary": "查体"}))
    engine.reply(sid, "查心电图、肌钙蛋白、平板运动试验")
    reveal(engine, sid, kind="test", quote="查心电图", names=["心电图", "肌钙蛋白"] if good else ["心电图", "平板运动试验", "腹部CT"])
    ok(engine.advance(sid, {"to": "diagnosis", "phase_summary": "检查"}))
    blocked = engine.advance(sid, {"to": "management", "phase_summary": "x"})
    assert not blocked["ok"] and "诊断" in blocked["detail"]
    engine.reply(sid, "诊断急性前壁 STEMI，需要和主动脉夹层、肺栓塞鉴别" if good else "我觉得是胃食管反流")
    ok(engine.advance(sid, {"to": "management", "phase_summary": "诊断"}))
    engine.reply(sid, "嚼服阿司匹林 300mg、替格瑞洛，心电监护，联系导管室急诊 PCI，肝素抗凝" if good else "先吃点奥美拉唑观察")
    return ok(engine.advance(sid, {"to": "debrief", "phase_summary": "处理"}))


def test_rubric_scoring_full_marks_and_penalties(host_app, data_dir):
    engine = host_app.engine
    out = play_full(engine, "good", good=True)
    assert "**评分：" in out["display"]
    score = engine.load("good")["data"]["score"]
    parts = {part["id"]: part["score"] for part in score["parts"]}
    assert parts == {"history": 25, "exam": 15, "tests": 20, "diagnosis": 20, "differentials": 5, "management": 10}
    assert score["total"] == 95 and score["missed"]["differentials"] == ["急性心包炎", "气胸"]
    # 评分后才公布标准答案
    assert "标准答案：诊断 急性前壁ST段抬高型心肌梗死" in out["state"]

    bad = play_full(engine, "bad", good=False)
    score = engine.load("bad")["data"]["score"]
    parts = {part["id"]: part for part in score["parts"]}
    assert parts["history"]["score"] == round(25 * 2 / 11)
    assert parts["tests"]["score"] == round(20 * 1 / 2) - 5 - 2  # 漏肌钙蛋白，平板试验有害 −5，腹部 CT 不必要 −2
    assert parts["diagnosis"]["score"] == 0 and parts["management"]["score"] == 0
    assert {item["name"] for item in score["inappropriate_tests"]} == {"运动负荷试验", "腹部CT"}
    assert "心肌肌钙蛋白" in score["missed"]["tests"]
    assert "有害检查：运动负荷试验" in bad["display"]

    # 复盘 → 写入
    blocked = engine.advance("good", {"to": "done", "phase_summary": "完"})
    assert not blocked["ok"] and "feedback" in blocked["detail"]
    done = ok(engine.advance("good", {"to": "done", "phase_summary": "完", "state_patch": {
        "feedback": "病史采集全面，鉴别诊断还可以补充心包炎和气胸。", "weak_points": ["胸痛鉴别不全"],
        "cards": [{"kind": "basic", "front": "STEMI 首次医疗接触到 PCI 的目标时间？", "back": "≤90 分钟"}]}}))
    assert "本次写入" in done["display"] and done["flow"]["status"] == "done"
    cards = json.loads((data_dir / "cards.json").read_text(encoding="utf-8"))
    assert {row["topic"] for row in cards} == {"病例：急性前壁ST段抬高型心肌梗死"} and len(cards) == 2
    assert all(row["origin"].startswith("case_sim:") for row in cards)
    mastery = json.loads((data_dir / "mastery.json").read_text(encoding="utf-8"))
    assert mastery["病例：急性前壁ST段抬高型心肌梗死"]["level"] == "熟悉"


def test_budget_fallback_still_scores(host_app):
    engine = host_app.engine
    sid = start_stemi(engine, "fb")
    engine.reply(sid, "哪里疼")
    reveal(engine, sid, kind="history", quote="哪里疼", ids=["h2"])
    state = engine.load(sid)  # 预算用完：直接跳到复盘

    state["turns"] = 999
    engine.store.save(sid, state)
    out = engine.reply(sid, "我说完了")
    assert out["phase"] == "debrief" and "**评分：" in out["display"]


def test_model_written_case_is_rejected(host_app):
    """扮演病人的模型不能自己写病例（它会知道答案）：intake 只接受病例库里的 case_id。"""
    engine = host_app.engine
    out = engine.start("case_sim", "给我出个新病例", "g1")
    assert "properties" in out["state_patch_schema"] and set(out["state_patch_schema"]["properties"]) == {"case_id"}
    stemi = case_library(host_app.settings.data_dir).get("stemi-chest-pain")
    out = engine.advance("g1", {"to": "intake", "state_patch": {"case": {**stemi, "id": "gen1"}}})
    assert not out["ok"] and engine.load("g1")["data"]["case"] is None
    out = engine.advance("g1", {"to": "intake", "state_patch": {"case_id": "gen1"}})
    assert not out["ok"] and "没有病例 gen1" in out["detail"]
    with pytest.raises(Exception):
        Case.model_validate({**stemi, "teaching_example": False})


def test_builtin_cases_marked_unreviewed(host_app):
    library = case_library(Path("/nonexistent"))
    assert len(library.list()) == 3 and all(row["reviewed"] is False for row in library.list())
    for row in library.list():
        assert "未经审核" in library.get(row["id"])["source"]
    stemi = library.get("stemi-chest-pain")
    with pytest.raises(ValidationError, match="reviewed"):  # reviewed 必填
        Case.model_validate({key: value for key, value in stemi.items() if key != "reviewed"})
    out = host_app.engine.start("case_sim", "胸痛", "u1")
    assert "未经临床审核" in out["display"] and "未经审核" in out["state"]
    reviewed = render_blocks([{"type": "case_card", "title": "t", "setting": "s", "patient": "p", "chief_complaint": "c",
                               "opening": "o", "source": "某教材第 3 章", "reviewed": True}])
    assert "未经临床审核" not in reviewed


def test_negation_is_a_known_limitation():
    """关键词匹配不理解否定：「不考虑主动脉夹层」也算提到（README「限制」里写明）。"""
    stemi = case_library(Path("/nonexistent")).get("stemi-chest-pain")
    data = {"ledger": [], "said": {"diagnosis": ["不考虑主动脉夹层"], "management": [], "debrief": []}, "unlisted_tests": []}
    score = score_case(stemi, data)
    assert "主动脉夹层" not in score["missed"]["differentials"]


def test_case_library_override_and_invalid(tmp_path):
    builtin = case_library(tmp_path).list()
    assert len(builtin) == 3
    stemi = case_library(tmp_path).get("stemi-chest-pain")
    (tmp_path / "cases").mkdir()
    (tmp_path / "cases" / "mine.json").write_text(json.dumps({**stemi, "title": "我的胸痛病例"}, ensure_ascii=False),
                                                   encoding="utf-8")
    assert case_library(tmp_path).get("stemi-chest-pain")["title"] == "我的胸痛病例"
    (tmp_path / "cases" / "bad.json").write_text("{}", encoding="utf-8")
    with pytest.raises(PluginError, match="bad.json"):
        case_library(tmp_path).list()
    assert CaseLibrary([tmp_path / "nope"]).list() == []


def test_score_case_pure():
    stemi = case_library(Path("/nonexistent")).get("stemi-chest-pain")
    data = {"ledger": [], "said": {"diagnosis": [], "management": [], "debrief": []}, "unlisted_tests": []}
    score = score_case(stemi, data)
    assert score["total"] == 0 and len(score["missed"]["history"]) == 11


def test_renderers_for_case_blocks():
    text = render_blocks([{"type": "case_findings", "kind": "检查", "rows": [{"label": "心电图", "fact": "窦律"}]}])
    assert text == "**检查结果**\n- 心电图：窦律"
