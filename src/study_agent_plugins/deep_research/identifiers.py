"""正文里的 PMID / DOI / 链接必须来自来源台账。"""

from __future__ import annotations

import re

_PMID = re.compile(r"\bPMID\s*[:：]?\s*(\d{4,9})\b", re.IGNORECASE)
_PMID_URL = re.compile(r"pubmed\.ncbi\.nlm\.nih\.gov/(\d{4,9})\b", re.IGNORECASE)
_DOI = re.compile(r"\b(10\.\d{4,9}/[A-Za-z0-9._;()/:+\-]+)")
_URL = re.compile(r"https?://[^\s<>\"')\]]+", re.IGNORECASE)
_IMG = re.compile(r"!\[[^\]]*\]\(([^)\s]+)\)")
_FENCE = re.compile(r"```[\s\S]*?```")


def _norm_url(value: str) -> str:
    return value.strip().rstrip(".,;:，。；、)>]）\"'")


def _norm_doi(value: str) -> str:
    return value.strip().rstrip(".,;:，。；)）]").lower()


def tokens(text: str) -> set[str]:
    found: set[str] = set()
    for pmid in _PMID.findall(text):
        found.add(f"pmid:{pmid}")
    for pmid in _PMID_URL.findall(text):
        found.add(f"pmid:{pmid}")
    for doi in _DOI.findall(text):
        found.add(f"doi:{_norm_doi(doi)}")
    for url in _URL.findall(text):
        found.add(f"url:{_norm_url(url)}")
    return found


def unsupported_identifiers(text: str, allowed: set[str]) -> list[str]:
    """正文里不在 ``allowed`` 中的 PMID、DOI 和链接（每个一条中文原因，最多 8 条）。"""
    issues: list[str] = []
    prose = _IMG.sub(" ", _FENCE.sub(" ", text or ""))
    seen: set[str] = set()
    for pmid in list(_PMID.findall(text or "")) + list(_PMID_URL.findall(text or "")):
        key = f"pmid:{pmid}"
        if key in seen or key in allowed:
            seen.add(key)
            continue
        seen.add(key)
        issues.append(f"PMID {pmid} 不在来源台账中")
    for doi in _DOI.findall(prose):
        key = f"doi:{_norm_doi(doi)}"
        if key in seen or key in allowed:
            seen.add(key)
            continue
        seen.add(key)
        issues.append(f"DOI {doi} 不在来源台账中")
    for url in _URL.findall(prose):
        key = f"url:{_norm_url(url)}"
        if key in seen or key in allowed:
            seen.add(key)
            continue
        seen.add(key)
        issues.append(f"链接 {_norm_url(url)[:180]} 不在来源台账中")
    return issues[:8]
