"""Evidence level from PubMed publication types. Program-assigned; the model cannot change it.

This is a coarse study-design ladder, not GRADE:

A  Practice Guideline / Guideline / Meta-Analysis / Systematic Review
B  Randomized Controlled Trial (incl. pragmatic / equivalence trials)
C  Observational: cohort, case-control, observational, comparative, multicenter, clinical trial (non-randomised)
D  Case reports, narrative reviews, editorials, comments, letters
W  Web page / not peer reviewed (not used while sources are PubMed only)
U  Cannot be determined from the publication types
"""

from __future__ import annotations

LEVELS = ("A", "B", "C", "D", "W", "U")
LEVEL_LABELS = {
    "A": "指南/系统评价/Meta 分析",
    "B": "随机对照试验",
    "C": "观察性研究",
    "D": "病例报告/叙述性综述/评论",
    "W": "网页/非同行评审",
    "U": "无法判定",
}

_TYPE_LEVEL = {
    "Practice Guideline": "A",
    "Guideline": "A",
    "Consensus Development Conference": "A",
    "Meta-Analysis": "A",
    "Systematic Review": "A",
    "Network Meta-Analysis": "A",
    "Randomized Controlled Trial": "B",
    "Pragmatic Clinical Trial": "B",
    "Equivalence Trial": "B",
    "Clinical Trial, Phase III": "B",
    "Clinical Trial, Phase IV": "B",
    "Observational Study": "C",
    "Comparative Study": "C",
    "Multicenter Study": "C",
    "Clinical Trial": "C",
    "Controlled Clinical Trial": "C",
    "Clinical Trial, Phase I": "C",
    "Clinical Trial, Phase II": "C",
    "Validation Study": "C",
    "Evaluation Study": "C",
    "Case Reports": "D",
    "Review": "D",
    "Editorial": "D",
    "Comment": "D",
    "Letter": "D",
    "News": "D",
}


def grade(pub_types: list[str], kind: str = "pubmed") -> str:
    """Best (lowest letter) level among the record's publication types."""
    if kind == "web":
        return "W"
    levels = [_TYPE_LEVEL[item] for item in pub_types if item in _TYPE_LEVEL]
    return min(levels) if levels else "U"


def best_level(levels: list[str]) -> str:
    """Strongest level among several sources; U when there are none."""
    ranked = [level for level in levels if level in LEVELS]
    return min(ranked, key=LEVELS.index) if ranked else "U"
