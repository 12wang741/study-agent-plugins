"""深度学习：完整流程、程序判分（单选 / 判断 / 简答）、补讲、巩固写入。"""

from __future__ import annotations

import csv
import json

import pytest

from study_agent_plugins.deep_learning.handler import parse_choice
from study_agent_plugins.errors import PluginError

ITEMS = [
    {"kind": "single", "stem": "GFR 的主要决定因素是？", "options": ["滤过膜面积", "肾小管重吸收", "集合管"], "answer": "A",
     "explanation": "滤过面积和通透性决定 Kf。"},
    {"kind": "tf", "stem": "入球小动脉收缩使 GFR 下降。", "answer": "对"},
    {"kind": "short", "stem": "简述肾小球有效滤过压的组成。", "answer": "毛细血管血压 − 血浆胶体渗透压 − 囊内压"},
]


def ok(out):
    assert out["ok"], out.get("detail")
    return out


def to_check(engine, sid="s1"):
    engine.start("deep_learning", "肾小球滤过", sid)
    ok(engine.advance(sid, {"to": "diagnose", "state_patch": {"topic": "肾小球滤过"}, "phase_summary": "范围"}))
    ok(engine.advance(sid, {"to": "guide", "state_patch": {"level": "有基础"}, "phase_summary": "摸底"}))
    ok(engine.advance(sid, {"to": "guide", "state_patch": {"objectives": ["有效滤过压", "Kf", "自身调节"]}}))
    for oid in ("o1", "o2", "o3"):
        ok(engine.advance(sid, {"to": "guide", "state_patch": {"result": {"objective_id": oid, "outcome": "correct"}}}))
    ok(engine.advance(sid, {"to": "check", "phase_summary": "讲完"}))
    return ok(engine.advance(sid, {"to": "check", "state_patch": {"items": ITEMS}}))


def test_full_flow_grades_and_consolidates(host_app, data_dir):
    engine = host_app.engine
    out = to_check(engine)
    assert "第 1/3 题" in out["display"]
    wrong = engine.reply("s1", "选B")
    assert any("程序判为错误（正确答案 A）" in note for note in wrong["notes"])
    assert "✗" in wrong["display"]
    # 答错后必须先补讲
    blocked = engine.advance("s1", {"to": "consolidate", "phase_summary": "x"})
    assert not blocked["ok"] and "补讲" in blocked["detail"]
    ok(engine.advance("s1", {"to": "remediate", "phase_summary": "去补讲"}))
    ok(engine.advance("s1", {"to": "remediate", "state_patch": {"angle": "类比", "outcome": "correct"}}))
    shown = ok(engine.advance("s1", {"to": "check", "phase_summary": "讲通了"}))
    assert "第 2/3 题" in shown["display"]
    right = engine.reply("s1", "对")
    assert any("程序判为正确" in note for note in right["notes"]) and "第 3/3 题" in right["display"]
    short = engine.reply("s1", "血压减胶体渗透压减囊内压")
    assert any("short_result" in note for note in short["notes"])
    ok(engine.advance("s1", {"to": "check", "state_patch": {"short_result": {"qid": "q3", "outcome": "correct"}}}))
    ok(engine.advance("s1", {"to": "consolidate", "phase_summary": "小测完"}))
    no_plan = engine.advance("s1", {"to": "done", "phase_summary": "完"})
    assert not no_plan["ok"] and "cards" in no_plan["detail"]
    done = ok(engine.advance("s1", {"to": "done", "phase_summary": "完", "state_patch": {
        "cards": [{"kind": "basic", "front": "有效滤过压=?", "back": "Pgc − πgc − Pbs"}],
        "weak_points": ["Kf 的影响因素"], "summary": "学会了有效滤过压"}}))
    assert done["flow"]["status"] == "done"
    assert "学习卡片：新增 1 张" in done["display"] and "错题本" in done["display"]
    cards = json.loads((data_dir / "cards.json").read_text(encoding="utf-8"))
    assert cards[0]["front"] == "有效滤过压=?"
    wrong_rows = [json.loads(line) for line in (data_dir / "wrong_book.jsonl").read_text(encoding="utf-8").splitlines()]
    assert wrong_rows[0]["user_wrong_answer"] == "B" and wrong_rows[0]["correct_answer"] == "A"
    assert "Kf 的影响因素" in (data_dir / "memory.md").read_text(encoding="utf-8")
    assert json.loads((data_dir / "mastery.json").read_text(encoding="utf-8"))["肾小球滤过"]["level"] == "了解"


def test_unclear_answer_is_not_guessed(host_app):
    engine = host_app.engine
    to_check(engine)
    out = engine.reply("s1", "我觉得可能是第一个吧")
    assert any("没能从学生的回复里认出" in note for note in out["notes"])
    assert engine.status("s1")["flow"]["counters"][1]["value"].startswith("0/0")


def test_rewrite_objectives_rejected(host_app):
    engine = host_app.engine
    to_check(engine, "s2")
    out = engine.advance("s2", {"to": "check", "state_patch": {"items": ITEMS}})
    assert not out["ok"] and "不能重写" in out["detail"]


@pytest.mark.parametrize("kind, text, options, expected", [
    ("single", "B", ["a", "b", "c"], "B"),
    ("single", "我选c。", ["a", "b", "c"], "C"),
    ("single", "答案是 A", ["a", "b", "c"], "A"),
    ("single", "D", ["a", "b", "c"], None),
    ("single", "b", ["a", "b", "c"], "B"),
    ("single", "c", ["x", "c", "y"], "C"),
    ("tf", "正确", [], "对"),
    ("tf", "×", [], "错"),
    ("tf", "不知道", [], None),
])
def test_parse_choice(kind, text, options, expected):
    assert parse_choice(kind, text, options) == expected


def test_card_export_formats(host_app, data_dir, tmp_path):
    sink = host_app.sink
    first = sink.add_cards("肾", [{"kind": "basic", "front": "F1", "back": "B1"}], "t")
    again = sink.add_cards("肾", [{"kind": "basic", "front": "F1", "back": "B1"}, {"kind": "basic", "front": "F2", "back": "B2"}], "t")
    assert (first["created"], again["created"], again["skipped"]) == (1, 1, 1)
    assert sink.export_cards("csv", tmp_path / "c.csv") == 2
    rows = list(csv.reader((tmp_path / "c.csv").open(encoding="utf-8")))
    assert rows[0] == ["F1", "B1", "肾"]
    sink.export_cards("md", tmp_path / "c.md")
    assert "**正面**：F2" in (tmp_path / "c.md").read_text(encoding="utf-8")
    with pytest.raises(PluginError):
        sink.export_cards("pdf", tmp_path / "c.pdf")
