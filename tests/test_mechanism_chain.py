"""机制链：图校验、Mermaid 渲染、「为什么」展开、程序出题与判分、巩固写入。"""

from __future__ import annotations

import json

import pytest

from study_agent_plugins.errors import PluginError
from study_agent_plugins.mechanism_chain.graph import causal_paths, make_quiz, parse_graph, problems, to_mermaid
from study_agent_plugins.mechanism_chain.handler import parse_order


def graph():
    return {"topic": "1 型糖尿病酮症酸中毒", "nodes": [
        {"id": "cause", "label": "胰岛素绝对缺乏", "type": "病因"},
        {"id": "lipo", "label": "脂肪分解增加", "type": "机制"},
        {"id": "ketone", "label": "酮体生成增多", "type": "机制"},
        {"id": "acid", "label": "代谢性酸中毒", "type": "机制"},
        {"id": "kuss", "label": "Kussmaul 呼吸", "type": "临床表现"},
        {"id": "glu", "label": "高血糖渗透性利尿", "type": "机制"},
        {"id": "dehyd", "label": "脱水", "type": "临床表现"},
        {"id": "bg", "label": "血气分析", "type": "检查"},
        {"id": "ins", "label": "小剂量胰岛素静滴", "type": "治疗"},
    ], "edges": [
        {"from": "cause", "to": "lipo", "type": "导致"},
        {"from": "lipo", "to": "ketone", "type": "导致"},
        {"from": "ketone", "to": "acid", "type": "导致"},
        {"from": "acid", "to": "kuss", "type": "表现为"},
        {"from": "cause", "to": "glu", "type": "导致"},
        {"from": "glu", "to": "dehyd", "type": "表现为"},
        {"from": "bg", "to": "acid", "type": "检出"},
        {"from": "ins", "to": "cause", "type": "治疗"},
    ]}


def ok(out):
    assert out["ok"], out.get("detail")
    return out


def test_validation_rules():
    assert problems(parse_graph(graph())) == []
    bad = graph()
    bad["edges"] += [{"from": "kuss", "to": "cause", "type": "导致"},      # 临床表现不能「导致」
                     {"from": "lipo", "to": "ghost", "type": "导致"},      # 不存在的节点
                     {"from": "bg", "to": "ins", "type": "检出"}]          # 检查不能指向治疗
    bad["nodes"].append({"id": "lone", "label": "孤立", "type": "机制"})
    found = problems(bad)
    assert any("kuss(临床表现) -导致→ cause" in item for item in found)
    assert any("ghost" in item for item in found)
    assert any("bg(检查) -检出→ ins(治疗)" in item for item in found)
    assert any("lone" in item for item in found)

    cyclic = graph()
    cyclic["nodes"].append({"id": "loop", "label": "反馈", "type": "机制"})
    cyclic["edges"] += [{"from": "acid", "to": "loop", "type": "加重"}, {"from": "loop", "to": "lipo", "type": "加重"}]
    assert problems(cyclic) == ["图里有环：机制链必须是有向无环图"]

    no_cause = graph()
    no_cause["nodes"][0]["type"] = "机制"
    assert "至少需要一个「病因」节点" in problems(no_cause)
    with pytest.raises(PluginError, match="格式不合法"):
        parse_graph({"topic": "x", "nodes": [{"id": "1bad", "label": "a", "type": "病因"}], "edges": []})


def test_mermaid_and_paths():
    text = to_mermaid(graph())
    assert text.startswith("flowchart LR") and 'cause["病因：胰岛素绝对缺乏"]:::cause' in text
    assert "ins -.->|治疗| cause" in text and "lipo -->|导致| ketone" in text
    assert causal_paths(graph())[0] == ["cause", "lipo", "ketone", "acid", "kuss"]


def test_quiz_is_deterministic_and_correct():
    quiz = make_quiz(graph(), "seed-1")
    assert quiz == make_quiz(graph(), "seed-1")
    kinds = [item["kind"] for item in quiz]
    assert kinds.count("order") == 1 and 1 <= kinds.count("single") <= 3
    labels = {node["id"]: node["label"] for node in graph()["nodes"]}
    for item in quiz:
        if item["kind"] == "single":
            assert item["options"]["ABCD".index(item["answer"])] == labels[item["path"][1]]
            assert len(set(item["options"])) == len(item["options"])
        else:
            ordered = [item["options"]["ABCD".index(letter)] for letter in item["answer"]]
            assert ordered == [labels[node] for node in item["path"]]


def test_parse_order():
    assert parse_order("B→A→D→C") == "BADC" and parse_order("badc") == "BADC" and parse_order("B A D C") == "BADC"
    assert parse_order("BADD") is None and parse_order("BADCE") is None and parse_order("不知道") is None


def test_full_flow(host_app, data_dir):
    engine = host_app.engine
    engine.start("mechanism_chain", "机制链 DKA", "m1")
    bad = graph()
    bad["edges"].append({"from": "dehyd", "to": "cause", "type": "导致"})
    out = engine.advance("m1", {"to": "build", "state_patch": {"graph": bad}})
    assert not out["ok"] and "不合规" in out["detail"]
    out = ok(engine.advance("m1", {"to": "build", "state_patch": {"graph": graph()}}))
    assert "```mermaid" in out["display"]

    ok(engine.advance("m1", {"to": "drill", "phase_summary": "主干"}))
    detached = engine.advance("m1", {"to": "drill", "state_patch": {"expand": {
        "node": "ketone", "why": "x", "nodes": [{"id": "cpt", "label": "CPT-1 活性增高", "type": "机制"}],
        "edges": [{"from": "cause", "to": "cpt", "type": "导致"}]}}})
    assert not detached["ok"] and "连到节点 ketone" in detached["detail"]
    out = ok(engine.advance("m1", {"to": "drill", "state_patch": {"expand": {
        "node": "ketone", "why": "胰高糖素/胰岛素比值升高，肝脏 CPT-1 去抑制，脂肪酸进入线粒体 β 氧化",
        "nodes": [{"id": "cpt", "label": "肝 CPT-1 去抑制", "type": "机制"}],
        "edges": [{"from": "lipo", "to": "cpt", "type": "导致"}, {"from": "cpt", "to": "ketone", "type": "导致"}]}}}))
    assert "为什么「酮体生成增多」" in out["display"]

    blocked = engine.advance("m1", {"to": "consolidate", "phase_summary": "x"})
    assert not blocked["ok"]  # drill 只能去 quiz
    out = ok(engine.advance("m1", {"to": "quiz", "phase_summary": "追问了酮体"}))
    quiz = engine.load("m1")["data"]["quiz"]
    assert "第 1/" in out["display"]
    early = engine.advance("m1", {"to": "consolidate", "phase_summary": "x"})
    assert not early["ok"] and "没答完" in early["detail"]

    unclear = engine.reply("m1", "嗯……")
    assert any("没能从学生的回复里认出" in note for note in unclear["notes"])
    for index, item in enumerate(quiz):
        if index == 0:
            wrong = next(letter for letter in "ABCD" if letter != item["answer"][0])
            answer = wrong if item["kind"] == "single" else item["answer"][::-1]
        else:
            answer = item["answer"]
        out = engine.reply("m1", f"选{answer}" if item["kind"] == "single" else answer)
    graded = engine.load("m1")["data"]["quiz"]
    assert [item["correct"] for item in graded] == [False, *[True] * (len(graded) - 1)]

    ok(engine.advance("m1", {"to": "consolidate", "phase_summary": "小测完"}))
    done = ok(engine.advance("m1", {"to": "done", "phase_summary": "完", "state_patch": {
        "summary": "理清了 DKA 酮症的来龙去脉", "cards": [{"kind": "cloze", "front": "DKA 呼吸类型：{{c1::Kussmaul}}", "back": "深大呼吸"}]}}))
    assert "机制图：已保存" in done["display"] and done["flow"]["status"] == "done"
    reports = list((data_dir / "reports").glob("*.md"))
    assert len(reports) == 1 and "```mermaid" in reports[0].read_text(encoding="utf-8")
    cards = json.loads((data_dir / "cards.json").read_text(encoding="utf-8"))
    assert len(cards) == 3 and cards[0]["topic"] == "机制：1 型糖尿病酮症酸中毒"
    assert cards[0]["back"].startswith("胰岛素绝对缺乏 → 脂肪分解增加 → 肝 CPT-1 去抑制")


def test_render_tool_via_mcp(host_app):
    from study_agent_plugins.mcp_server import Server

    server = Server(host_app)
    reply = server.call("mechanism_render", {"graph": graph()})
    assert not reply["isError"] and "flowchart LR" in json.loads(reply["content"][0]["text"])["mermaid"]
    broken = graph()
    broken["edges"][0]["to"] = "nowhere"
    reply = server.call("mechanism_render", {"graph": broken})
    assert reply["isError"] and "nowhere" in reply["content"][0]["text"]
