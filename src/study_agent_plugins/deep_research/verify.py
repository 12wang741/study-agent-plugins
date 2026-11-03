"""Deterministic citation checks for a deep-research report.

Rules (all program-side, no model):
1. every ``[S#]`` must be a source in the ledger;
2. every quoted English passage (“…” or "…", 8+ chars with Latin letters) must
   appear verbatim in one of the sources cited by the same sentence; the
   comparison normalises whitespace and case only;
3. a quote must be cited (a sentence with a quote and no ``[S#]`` fails);
4. factual sections (结论摘要 / 各子问题证据 / 争议与不一致) need ``[S#]`` on every sentence;
5. PMID / DOI / URL in prose must come from the ledger (``identifiers.unsupported_identifiers``).

Failing sentences are given back to the writer once; whatever still fails is
kept and marked 〔未核实〕 by :func:`mark_unverified`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from study_agent_plugins.deep_research import identifiers

UNVERIFIED = "〔未核实〕"
FACT_SECTIONS = ("结论摘要", "各子问题证据", "争议与不一致")
_CITE = re.compile(r"\[(S\d{1,3}(?:\s*[,，]\s*S\d{1,3})*)\]")
_QUOTE = re.compile(r"[“\"]([^”\"\n]{8,500})[”\"]")
_SPACE = re.compile(r"\s+")
_SENTENCE = re.compile(r"[^。！？!?\n]+(?:[。！？!?]+(?:\s*\[S\d{1,3}(?:\s*[,，]\s*S\d{1,3})*\])*)?")
_HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*$")


def normalize(text: str) -> str:
    return _SPACE.sub(" ", text or "").strip().lower()


def cited_sids(text: str) -> list[str]:
    found: list[str] = []
    for group in _CITE.findall(text or ""):
        for sid in re.split(r"\s*[,，]\s*", group):
            if sid not in found:
                found.append(sid)
    return found


def quotes_in(text: str) -> list[str]:
    return [quote.strip() for quote in _QUOTE.findall(text or "") if re.search(r"[A-Za-z]", quote)]


def source_text(record: dict[str, Any]) -> str:
    return normalize(f"{record.get('title', '')} {record.get('abstract', '')}")


def quote_supported(quote: str, records: list[dict[str, Any]]) -> bool:
    needle = normalize(quote).strip(" .,;:")
    return bool(needle) and any(needle in source_text(record) for record in records)


def allowed_identifiers(ledger: dict[str, dict[str, Any]]) -> set[str]:
    evidence = "\n".join(
        f"PMID: {record.get('pmid', '')} {record.get('url', '')} {record.get('doi', '')}" for record in ledger.values()
    )
    return identifiers.tokens(evidence)


@dataclass
class Sentence:
    line: int
    start: int
    end: int
    text: str
    section: str


@dataclass
class Issue:
    sentence: Sentence
    reasons: list[str] = field(default_factory=list)


def sentences(markdown: str) -> list[Sentence]:
    """Prose sentences with their section. Headings, tables and fences are skipped."""
    found: list[Sentence] = []
    section = ""
    fenced = False
    for index, line in enumerate(markdown.split("\n")):
        stripped = line.strip()
        if stripped.startswith("```"):
            fenced = not fenced
            continue
        heading = _HEADING.match(line)
        if heading:
            # Sub-headings (###) stay inside their ## section, so 各子问题证据 keeps its rules.
            if len(heading.group(1)) <= 2:
                section = heading.group(2).strip()
            continue
        if fenced or not stripped or stripped.startswith("|"):
            continue
        for match in _SENTENCE.finditer(line):
            text = match.group(0).strip()
            core = re.sub(r"^[-*+>\d.\s]+", "", text)
            if len(core) < 6 or core.endswith(("：", ":")):
                continue
            found.append(Sentence(index, match.start(), match.end(), text, section))
    return found


def check_sentence(item: Sentence, ledger: dict[str, dict[str, Any]], allowed: set[str]) -> list[str]:
    reasons: list[str] = []
    sids = cited_sids(item.text)
    missing = [sid for sid in sids if sid not in ledger]
    if missing:
        reasons.append("来源不在台账：" + "、".join(missing))
    records = [ledger[sid] for sid in sids if sid in ledger]
    for quote in quotes_in(item.text):
        if not sids:
            reasons.append(f"引语没有标注来源：“{quote[:60]}”")
        elif not quote_supported(quote, records):
            reasons.append(f"引语不是所引来源的原文：“{quote[:60]}”")
    if not sids and any(item.section.startswith(name) for name in FACT_SECTIONS):
        reasons.append("事实句缺少 [S#] 来源")
    reasons.extend(identifiers.unsupported_identifiers(item.text, allowed))
    return reasons


def verify_report(markdown: str, ledger: dict[str, dict[str, Any]]) -> list[Issue]:
    allowed = allowed_identifiers(ledger)
    issues = []
    for item in sentences(markdown):
        if UNVERIFIED in item.text:
            continue
        reasons = check_sentence(item, ledger, allowed)
        if reasons:
            issues.append(Issue(item, reasons))
    return issues


def mark_unverified(markdown: str, issues: list[Issue]) -> str:
    """Append 〔未核实〕 to each failing sentence, before its final punctuation."""
    lines = markdown.split("\n")
    for issue in sorted(issues, key=lambda row: (row.sentence.line, -row.sentence.start)):
        item = issue.sentence
        line = lines[item.line]
        segment = line[item.start:item.end]
        body = segment.rstrip()
        tail = segment[len(body):]
        match = re.search(r"[。！？!?]+$", body)
        if match:
            body = body[: match.start()] + UNVERIFIED + body[match.start():]
        else:
            body = body + UNVERIFIED
        lines[item.line] = line[: item.start] + body + tail + line[item.end:]
    return "\n".join(lines)


def check_finding(finding: dict[str, Any], ledger: dict[str, dict[str, Any]]) -> list[str]:
    """A sub-researcher finding: known sids, and the quote is verbatim from one of them."""
    reasons = []
    missing = [sid for sid in finding["sids"] if sid not in ledger]
    if missing:
        reasons.append("来源不在台账：" + "、".join(missing))
    records = [ledger[sid] for sid in finding["sids"] if sid in ledger]
    if finding.get("quote") and not quote_supported(finding["quote"], records):
        reasons.append(f"quote 不是所引来源摘要的原文：“{finding['quote'][:60]}”")
    return reasons
