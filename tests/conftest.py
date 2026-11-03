"""测试公共件：不联网。PubMed 和大模型都用假实现。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from study_agent_plugins.config import load_settings
from study_agent_plugins.registry import build_app

FIXTURES = Path(__file__).parent / "fixtures"

ABSTRACT = "SGLT2 inhibitors reduced the risk of hospitalisation for heart failure by 30% compared with placebo."
QUOTE = "reduced the risk of hospitalisation for heart failure by 30%"


def record(pmid: str = "11111111", *, retracted: bool = False, pub_types: list[str] | None = None,
           abstract: str = ABSTRACT) -> dict[str, Any]:
    return {"pmid": pmid, "doi": f"10.1000/{pmid}", "url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
            "title": f"Trial {pmid}", "authors": "Zhang W", "year": "2021", "journal": "The Lancet",
            "pub_types": pub_types or ["Meta-Analysis"], "mesh": ["Heart Failure"], "abstract": abstract,
            "retracted": retracted}


class FakePubMed:
    """PubMedClient 的替身：按调用顺序返回记录。"""

    def __init__(self, results: list[list[dict[str, Any]]] | None = None) -> None:
        self.results = results if results is not None else [[record(), record("22222222", retracted=True)]]
        self.queries: list[str] = []

    def search(self, query: str, retmax: int = 5) -> list[dict[str, Any]]:
        self.queries.append(query)
        return self.results[min(len(self.queries) - 1, len(self.results) - 1)]

    def mesh_lookup(self, term: str, match: str = "contains") -> list[dict[str, str]]:
        return [{"id": "D006333", "label": "Heart Failure"}]


class FakeLLM:
    """按 system 提示词区分角色的脚本化模型。"""

    def __init__(self, *, writer_report: str | None = None, fixer_report: str | None = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self.writer_report = writer_report or GOOD_REPORT
        self.fixer_report = fixer_report or GOOD_REPORT

    def complete(self, *, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]],
                 max_tokens: int) -> dict[str, Any]:
        self.calls.append({"system": system[:20], "messages": messages, "tools": [t["function"]["name"] for t in tools]})
        usage = {"total_tokens": 100}
        if system.startswith("你是医学文献子研究员"):
            if not any(m["role"] == "tool" for m in messages):
                return {"text": "", "usage": usage, "tool_calls": [
                    {"id": "c1", "name": "pubmed_search", "arguments": {"query": "SGLT2 heart failure", "max_results": 3}}]}
            return {"text": json.dumps({"findings": [{"claim": "SGLT2 抑制剂降低心衰住院风险", "sids": ["S1"], "quote": QUOTE}],
                                        "gaps": []}), "tool_calls": [], "usage": usage}
        if system.startswith("你是医学研究报告撰写者"):
            return {"text": json.dumps({"report": self.writer_report,
                                        "evidence": [{"claim": "SGLT2 抑制剂降低心衰住院", "sids": ["S1"], "note": ""}]},
                                       ensure_ascii=False), "tool_calls": [], "usage": usage}
        if system.startswith("你是报告修订者"):
            return {"text": json.dumps({"report": self.fixer_report}, ensure_ascii=False), "tool_calls": [], "usage": usage}
        raise AssertionError(f"unexpected system prompt: {system[:30]}")


GOOD_REPORT = (
    "## 结论摘要\n\nSGLT2 抑制剂可降低心衰住院风险 [S1]。\n\n## 背景\n\n心衰是常见病。\n\n"
    f"## 各子问题证据\n\n### q1\n\n一项 Meta 分析指出 \"{QUOTE}\" [S1]。\n\n## 争议与不一致\n\n未检索到相互矛盾的文献 [S1]。\n\n"
    "## 要点\n\n- 关注适应证。\n"
)
BAD_REPORT = GOOD_REPORT.replace("[S1]。\n\n## 背景", "[S9]。\n\n## 背景")

PLAN = {
    "title": "SGLT2 抑制剂与心衰",
    "brief": "评估 SGLT2 抑制剂对射血分数降低心衰患者住院和死亡的影响，优先系统评价和 RCT。",
    "subquestions": [
        {"text": "SGLT2 抑制剂是否降低心衰住院", "query": "SGLT2 inhibitors heart failure hospitalization", "mesh": ["Heart Failure"]},
        {"text": "SGLT2 抑制剂是否降低全因死亡", "query": "SGLT2 inhibitors mortality heart failure", "mesh": []},
        {"text": "主要不良反应有哪些", "query": "SGLT2 inhibitors adverse events", "mesh": []},
    ],
}


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    return tmp_path / "data"


@pytest.fixture
def host_app(data_dir: Path):
    settings = load_settings({"SAP_DATA_DIR": str(data_dir), "SAP_RESEARCH_MODE": "host"})
    return build_app(settings, pubmed=FakePubMed())  # type: ignore[arg-type]


@pytest.fixture
def server_app(data_dir: Path):
    settings = load_settings({"SAP_DATA_DIR": str(data_dir), "SAP_LLM_BASE_URL": "http://llm.invalid/v1",
                              "SAP_LLM_MODEL": "fake"})
    return build_app(settings, pubmed=FakePubMed(), llm=FakeLLM())  # type: ignore[arg-type]
