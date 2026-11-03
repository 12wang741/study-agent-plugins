"""「机制链」流程处理器：构建病理生理因果图 → 追问「为什么」展开 → 程序出题判分 → 巩固。

阶段：build 构建 → drill 追问为什么 ⇄ quiz 小测 → consolidate 巩固 → done。

- 图由模型写（state_patch.graph），程序校验（DAG、节点类型、边类型端点、引用存在），不合格整张退回。
- 「为什么」：state_patch.expand 给某个节点补一段子链（新节点 + 新边，至少一条边连到该节点），合并后整图重新校验；最多 3 次。
- 小测完全由程序按图出题（补全缺失环节单选、四环节排序）并按学生原话判分，模型不出题也不判分。
- 进入 done 时写入：机制图报告（Mermaid + JSON）→ 学习卡片（答错的环节自动成卡 + 模型补充）→ 掌握度 → 记忆 → 今日笔记。
"""

from __future__ import annotations

import copy
import hashlib
import re
from datetime import date
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from study_agent_plugins.cards import CardIn
from study_agent_plugins.deep_learning.handler import parse_choice
from study_agent_plugins.mechanism_chain.graph import (
    Edge, Graph, Node, causal_paths, chain_text, make_quiz, parse_graph, problems, to_json, to_markdown, to_mermaid,
)

MAX_DRILLS = 3
LETTERS = "ABCD"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BuildPatch(_Strict):
    graph: Graph


class Expansion(_Strict):
    node: str = Field(min_length=1, max_length=20)
    why: str = Field(min_length=1, max_length=300)
    nodes: list[Node] = Field(default_factory=list, max_length=8)
    edges: list[Edge] = Field(min_length=1, max_length=12)


class DrillPatch(_Strict):
    expand: Expansion


class ConsolidatePatch(_Strict):
    cards: list[CardIn] = Field(default_factory=list, max_length=6)
    weak_points: list[str] = Field(default_factory=list, max_length=3)
    summary: str = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def _weak(self) -> "ConsolidatePatch":
        if any(not item.strip() or len(item) > 80 for item in self.weak_points):
            raise ValueError("每条薄弱点需要是 1–80 字")
        return self


PATCH_MODELS: dict[str, type[BaseModel]] = {"build": BuildPatch, "drill": DrillPatch, "consolidate": ConsolidatePatch}


def initial_data(request: str) -> dict[str, Any]:
    return {"request": request[:200], "graph": None, "drills": [], "quiz": [], "graded_now": [],
            "pending_blocks": [], "consolidation": None, "writes": {}}


def _graph_block(graph: dict[str, Any], title: str) -> dict[str, Any]:
    return {"type": "mechanism_graph", "title": title, "topic": graph["topic"], "mermaid": to_mermaid(graph),
            "nodes": len(graph["nodes"]), "edges": len(graph["edges"])}


def apply_patch(data: dict[str, Any], phase: str, patch: BaseModel) -> str | None:
    if isinstance(patch, BuildPatch):
        graph = patch.graph.model_dump(by_alias=True)
        found = problems(graph)
        if found:
            return "机制链不合格：" + "；".join(found[:10])
        data["graph"] = graph
        data["pending_blocks"].append(_graph_block(graph, "机制链"))
    elif isinstance(patch, DrillPatch):
        expand = patch.expand
        graph = data["graph"]
        if graph is None:
            return "还没有机制链。"
        if len(data["drills"]) >= MAX_DRILLS:
            return f"已经追问过 {MAX_DRILLS} 次，进入 quiz。"
        ids = {node["id"] for node in graph["nodes"]}
        if expand.node not in ids:
            return f"没有节点 {expand.node}。"
        new_nodes = [node.model_dump() for node in expand.nodes]
        clash = [node["id"] for node in new_nodes if node["id"] in ids]
        if clash:
            return f"新节点 id 和已有节点重复：{'、'.join(clash)}"
        new_edges = [edge.model_dump(by_alias=True) for edge in expand.edges]
        if not any(expand.node in (edge["from"], edge["to"]) for edge in new_edges):
            return f"展开的子链至少要有一条边连到节点 {expand.node}。"
        merged = copy.deepcopy(graph)
        merged["nodes"] += new_nodes
        merged["edges"] += new_edges
        found = problems(merged)
        if found:
            return "展开后机制链不合格：" + "；".join(found[:10])
        data["graph"] = merged
        label = next(node["label"] for node in graph["nodes"] if node["id"] == expand.node)
        data["drills"].append({"node": expand.node, "label": label, "why": expand.why.strip(),
                               "added": [node["id"] for node in new_nodes]})
        data["pending_blocks"].append(_graph_block(merged, f"为什么「{label}」：展开后的机制链"))
    elif isinstance(patch, ConsolidatePatch):
        data["consolidation"] = patch.model_dump()
    else:
        return f"这个阶段（{phase}）不接受这种补丁。"
    return None


def guard(data: dict[str, Any], phase: str, to: str) -> str | None:
    if to == phase:
        return None
    if data["graph"] is None:
        return "还没有机制链：state_patch 里写 graph（格式见 state_patch_schema）。"
    if to == "quiz" and max(map(len, causal_paths(data["graph"])), default=0) < 3:
        return "机制链太短，至少要有一条 3 个环节以上的「导致 / 加重 / 表现为」因果路径才能出题。"
    if to == "consolidate" and any(item["status"] == "open" for item in data["quiz"]):
        return "小测还有题没答完。"
    if to == "done" and data["consolidation"] is None:
        return "进入完成前，state_patch 里需要写 summary（cards、weak_points 可选）。"
    return None


# ---- quiz ----------------------------------------------------------------------------------

_ORDER = re.compile(r"[A-Da-d]")


def parse_order(text: str) -> str | None:
    """「B A D C」「B→A→D→C」「badc」都认；必须是 A–D 各一次。"""
    letters = "".join(_ORDER.findall(re.sub(r"[^A-Za-z]", " ", text).upper()))
    if re.search(r"[E-Ze-z]", re.sub(r"[^A-Za-z]", "", text)):
        return None
    return letters if sorted(letters) == list(LETTERS) else None


def _open_item(data: dict[str, Any]) -> dict[str, Any] | None:
    return next((item for item in data["quiz"] if item["status"] == "open"), None)


def before_turn(run: Any, message: str) -> None:
    data = run.data
    data["graded_now"] = []
    if run.state["phase"] != "quiz":
        return
    item = _open_item(data)
    if item is None or not item["shown"]:
        return
    choice = parse_order(message) if item["kind"] == "order" else parse_choice("single", message, item["options"])
    if choice is None:
        hint = "按顺序写四个字母，例如「BADC」" if item["kind"] == "order" else f"选 A–{LETTERS[len(item['options']) - 1]}"
        run.notes.append(f"没能从学生的回复里认出第 {item['qid'][1:]} 题的答案。请让他{hint}，不要公布答案。")
        return
    item["chosen"] = choice
    item["correct"] = choice == item["answer"]
    item["status"] = "graded"
    data["graded_now"].append(item["qid"])
    verdict = "正确" if item["correct"] else f"错误（正确答案 {item['answer']}：{item['explanation']}）"
    run.notes.append(f"第 {item['qid'][1:]} 题学生答 {choice}，程序判为{verdict}。用一两句话解释这一环的机制，"
                     "然后等程序出下一题。")


def _quiz_block(item: dict[str, Any], total: int, *, answered: bool) -> dict[str, Any]:
    block = {"type": "quiz_item", "qid": item["qid"], "kind": item["kind"], "stem": item["stem"],
             "options": item["options"], "index": int(item["qid"][1:]), "total": total,
             "state": "answered" if answered else "open"}
    if answered:
        block.update(chosen=item["chosen"], correct=item["correct"],
                     feedback=("" if item["correct"] else f"正确答案：{item['answer']}。") + item["explanation"])
    return block


def after_turn(run: Any) -> None:
    data = run.data
    run.blocks.extend(data["pending_blocks"])
    data["pending_blocks"] = []
    total = len(data["quiz"])
    for qid in data["graded_now"]:
        item = next(row for row in data["quiz"] if row["qid"] == qid)
        run.blocks.append(_quiz_block(item, total, answered=True))
    data["graded_now"] = []
    if run.state["phase"] == "quiz":
        item = _open_item(data)
        if item is not None:
            item["shown"] = True
            run.blocks.append(_quiz_block(item, total, answered=False))


def on_enter(run: Any, to: str) -> None:
    data = run.data
    if to == "quiz" and not data["quiz"]:
        digest = hashlib.sha256((run.state["flow_id"] + str(data["graph"])).encode()).hexdigest()
        data["quiz"] = [{**item, "status": "open", "shown": False, "chosen": "", "correct": None}
                        for item in make_quiz(data["graph"], digest)]
    elif to == "done":
        consolidate(run)


def render_state(run: Any) -> str:
    data = run.data
    graph = data["graph"]
    if graph is None:
        return f"还没有机制链。学生原话：{data['request'] or '（无）'}"
    lines = [f"主题：{graph['topic']}；{len(graph['nodes'])} 个节点、{len(graph['edges'])} 条边",
             "节点：" + "；".join(f"{node['id']}[{node['type']}]{node['label']}" for node in graph["nodes"]),
             "边：" + "；".join(f"{edge['from']}-{edge['type']}→{edge['to']}" for edge in graph["edges"])]
    if data["drills"]:
        lines.append(f"已追问 {len(data['drills'])}/{MAX_DRILLS} 次：" + "；".join(
            f"「{row['label']}」{row['why'][:60]}" for row in data["drills"]))
    if data["quiz"]:
        lines.append("小测：" + "；".join(
            f"{item['qid']}（{'未答' if item['status'] == 'open' else '对' if item['correct'] else '错'}）"
            for item in data["quiz"]))
    return "\n".join(lines)


def progress(data: dict[str, Any]) -> dict[str, Any]:
    graph = data["graph"]
    counters = []
    if graph is not None:
        counters.append({"label": "节点", "value": str(len(graph["nodes"]))})
    if data["drills"]:
        counters.append({"label": "追问", "value": f"{len(data['drills'])}/{MAX_DRILLS}"})
    if data["quiz"]:
        right = sum(1 for item in data["quiz"] if item["correct"])
        graded = sum(1 for item in data["quiz"] if item["status"] == "graded")
        counters.append({"label": "小测", "value": f"{right}/{graded} 对，共 {len(data['quiz'])} 题"})
    return {"topic": graph["topic"] if graph else "", "counters": counters}


# ---- consolidation writes ----------------------------------------------------------------


def _auto_cards(data: dict[str, Any]) -> list[dict[str, str]]:
    graph = data["graph"]
    paths = causal_paths(graph)
    cards = [{"kind": "basic", "front": f"{graph['topic']}：主要的病理生理机制链？"[:300],
              "back": chain_text(graph, paths[0])[:600]}] if paths else []
    for item in data["quiz"]:
        if item["correct"] is False:
            front = item["stem"] if item["kind"] == "single" else f"{graph['topic']}：按因果顺序排列 " + "、".join(item["options"])
            cards.append({"kind": "basic", "front": front[:300], "back": item["explanation"][:600]})
    return cards


def consolidate(run: Any) -> None:
    data = run.data
    plan, graph = data["consolidation"], data["graph"]
    assert plan is not None and graph is not None
    sink = run.services.sink
    writes: dict[str, str] = data["writes"]
    origin = f"mechanism_chain:{run.state['flow_id']}"
    topic = f"机制：{graph['topic']}"
    quiz = data["quiz"]
    wrong = [item for item in quiz if item["correct"] is False]
    weak = list(dict.fromkeys([*plan["weak_points"], *(f"{graph['topic']}：{item['explanation'][:60]}" for item in wrong)]))[:3]
    cards = [*_auto_cards(data), *[dict(item) for item in plan["cards"]]]

    if "report" not in writes:
        saved = sink.save_report(f"机制链-{graph['topic']}", to_markdown(graph), origin)
        writes["report"] = f"机制图：已保存 {saved['path']}"
    if "cards" not in writes:
        result = sink.add_cards(topic, cards, origin)
        writes["cards"] = f"学习卡片：新增 {result['created']} 张" + (
            f"，跳过重复 {result['skipped']} 张" if result["skipped"] else "") + "，已可在间隔复习里排期"
    if "mastery" not in writes:
        if quiz:
            level = "熟悉" if not wrong else "了解"
            writes["mastery"] = "掌握度：" + sink.set_mastery(topic, level)
        else:
            writes["mastery"] = "掌握度：没有做小测，未更新"
    if "memory" not in writes:
        today = date.today().isoformat()
        writes["memory"] = ("记忆：" + sink.remember([f"薄弱：{item}（{today} 机制链）" for item in weak])) if weak \
            else "记忆：没有新的薄弱点，未写入"
    if "daily" not in writes:
        score = f"小测 {len(quiz) - len(wrong)}/{len(quiz)}；" if quiz else ""
        writes["daily"] = "今日笔记：" + sink.append_daily(f"机制链「{graph['topic']}」：{score}{plan['summary']}"[:400])

    run.report.append("本次写入：")
    run.report.extend(f"- {writes[key]}" for key in ("report", "cards", "mastery", "memory", "daily"))
    run.blocks.append({"type": "card_deck", "title": f"「{graph['topic']}」机制卡片", "cards": cards, "next_review_at": ""})


def render_tool(raw: Any) -> dict[str, Any]:
    """``mechanism_render``：不开流程，只校验并渲染一张机制图。"""
    graph = parse_graph(raw)
    mermaid = to_mermaid(graph)
    paths = causal_paths(graph)
    return {"ok": True, "mermaid": mermaid, "json": to_json(graph),
            "longest_chain": chain_text(graph, paths[0]) if paths else "",
            "display": f"**机制链：{graph['topic']}**\n\n```mermaid\n{mermaid}\n```"}
