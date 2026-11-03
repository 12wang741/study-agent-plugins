"""证据分级与引用核查（纯程序规则，不经模型）。"""

from __future__ import annotations

import pytest

from conftest import ABSTRACT, BAD_REPORT, GOOD_REPORT, QUOTE, record
from study_agent_plugins.deep_research import grading, identifiers, verify

LEDGER = {"S1": record("11111111"), "S2": record("33333333", abstract="Other text about kidneys.")}


@pytest.mark.parametrize("types, level", [
    (["Meta-Analysis", "Journal Article"], "A"),
    (["Practice Guideline"], "A"),
    (["Randomized Controlled Trial"], "B"),
    (["Observational Study", "Review"], "C"),
    (["Case Reports"], "D"),
    (["Journal Article"], "U"),
    ([], "U"),
])
def test_grade(types, level):
    assert grading.grade(types) == level


def test_grade_web_and_best_level():
    assert grading.grade(["Meta-Analysis"], kind="web") == "W"
    assert grading.best_level(["C", "A", "U"]) == "A"


def test_good_report_passes():
    assert verify.verify_report(GOOD_REPORT, LEDGER) == []


def test_unknown_source_flagged_and_marked():
    issues = verify.verify_report(BAD_REPORT, LEDGER)
    assert len(issues) == 1 and "来源不在台账：S9" in issues[0].reasons[0]
    marked = verify.mark_unverified(BAD_REPORT, issues)
    assert "[S9]〔未核实〕。" in marked
    assert verify.verify_report(marked, LEDGER) == []


def test_quote_must_be_verbatim_from_cited_source():
    wrong_source = f'## 各子问题证据\n\n文献称 "{QUOTE}" [S2]。\n'
    reasons = verify.verify_report(wrong_source, LEDGER)[0].reasons
    assert any("不是所引来源的原文" in r for r in reasons)
    uncited = f'## 背景\n\n有人说 "{QUOTE}"。\n'
    assert any("没有标注来源" in r for r in verify.verify_report(uncited, LEDGER)[0].reasons)
    spaced = f'## 背景\n\n文献称 "{QUOTE.upper().replace(" ", "  ")}" [S1]。\n'
    assert verify.verify_report(spaced, LEDGER) == []


def test_fact_section_needs_citation_but_background_does_not():
    assert verify.verify_report("## 结论摘要\n\n这是一句没有来源的结论。\n", LEDGER)[0].reasons == ["事实句缺少 [S#] 来源"]
    assert verify.verify_report("## 背景\n\n这是一句背景说明。\n", LEDGER) == []
    # ### 子标题仍属于 ## 各子问题证据
    assert verify.verify_report("## 各子问题证据\n\n### q1\n\n这一句缺少来源。\n", LEDGER)


def test_identifiers_must_come_from_ledger():
    text = "## 背景\n\n见 PMID: 99999999 和 https://evil.example/x 以及 10.9999/fake.1。\n"
    reasons = verify.verify_report(text, LEDGER)[0].reasons
    assert any("PMID 99999999" in r for r in reasons)
    assert any("evil.example" in r for r in reasons)
    assert any("10.9999/fake.1" in r for r in reasons)
    ok = "## 背景\n\n见 PMID: 11111111 和 https://pubmed.ncbi.nlm.nih.gov/11111111/ 。\n"
    assert verify.verify_report(ok, LEDGER) == []
    assert identifiers.unsupported_identifiers("```\nhttps://x.example\n```", set()) == []


def test_tables_and_fences_skipped():
    text = "## 结论摘要\n\n| 结论 | 来源 |\n|---|---|\n| 无来源 | - |\n\n```\n无来源的代码\n```\n"
    assert verify.verify_report(text, LEDGER) == []


def test_check_finding():
    assert verify.check_finding({"sids": ["S1"], "quote": QUOTE}, LEDGER) == []
    assert verify.check_finding({"sids": ["S1"], "quote": ABSTRACT[:20] + " invented"}, LEDGER)
    assert "S7" in verify.check_finding({"sids": ["S7"], "quote": ""}, LEDGER)[0]
