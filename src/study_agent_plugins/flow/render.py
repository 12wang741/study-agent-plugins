"""把结构化卡片（quiz_item、card_deck、research_plan、evidence_table、citation_list）渲染成 Markdown。

有界面的宿主可以直接用 ``blocks``；纯文本宿主（CLI agent）把 ``display`` 原样展示给用户。
"""

from __future__ import annotations

from typing import Any

LETTERS = "ABCDEF"
_KIND = {"single": "单选", "tf": "判断", "short": "简答"}


def _quiz(block: dict[str, Any]) -> str:
    head = f"**第 {block['index']}/{block['total']} 题**（{_KIND[block['kind']]}）{block['stem']}"
    if block["state"] == "open":
        lines = [head, *[f"{LETTERS[i]}. {text}" for i, text in enumerate(block["options"])]]
        if block["kind"] == "single":
            lines.append(f"（回复「选 A–{LETTERS[len(block['options']) - 1]}」）")
        elif block["kind"] == "tf":
            lines.append("（回复「对」或「错」）")
        else:
            lines.append("（直接写出你的回答）")
        return "\n".join(lines)
    mark = "✓ 正确" if block["correct"] else "✗ 错误"
    return f"第 {block['index']} 题：你的回答「{block['chosen']}」— {mark}。{block.get('feedback', '')}".strip()


def _deck(block: dict[str, Any]) -> str:
    lines = [f"**{block['title']}**"]
    for card in block["cards"]:
        lines.append(f"- {card['front']} → {card['back']}")
    if block.get("next_review_at"):
        lines.append(f"（{block['next_review_at']} 起到期复习）")
    return "\n".join(lines)


def _plan(block: dict[str, Any]) -> str:
    lines = [f"**研究计划：{block['title']}**", block["brief"], ""]
    for item in block["subquestions"]:
        mesh = f"；MeSH：{', '.join(item['mesh'])}" if item["mesh"] else ""
        lines.append(f"- {item['id']} {item['text']}\n  检索式：`{item['query']}`{mesh}")
    lines += ["", block["estimate"], "回复「开始」执行研究；也可以直接说要怎么改。"]
    return "\n".join(lines)


def _cell(text: Any) -> str:
    return " ".join(str(text).split()).replace("|", "／")


def _evidence(block: dict[str, Any]) -> str:
    lines = [f"**证据表：{block['title']}**", "", "| # | 主要结论 | 等级 | 来源 |", "|---|---|---|---|"]
    for index, row in enumerate(block["evidence_rows"], 1):
        lines.append(f"| {index} | {_cell(row['claim'])} | {row['level']} | {' '.join(row['sids']) or '—'} |")
    return "\n".join(lines)


def _citations(block: dict[str, Any]) -> str:
    return "\n".join(["**参考文献**", *[f"- {item['title']} {item['snippet']} {item['url']}" for item in block["citations"]]])


def _progress(block: dict[str, Any]) -> str:
    lines = [f"研究进度：{block.get('detail') or block.get('title', '')}"]
    lines += [f"- {row['id']} {row['status']}：{row['detail']}" for row in block.get("subquestions", [])]
    return "\n".join(lines)


def _report(block: dict[str, Any]) -> str:
    return f"完整报告已保存：{block['path']}"


_RENDERERS = {
    "quiz_item": _quiz,
    "card_deck": _deck,
    "research_plan": _plan,
    "evidence_table": _evidence,
    "citation_list": _citations,
    "research_progress": _progress,
    "report_file": _report,
    "research_tasks": lambda block: block["text"],
}


def render_blocks(blocks: list[dict[str, Any]]) -> str:
    return "\n\n".join(_RENDERERS[block["type"]](block) for block in blocks)
