"""机制链图：格式校验、渲染（Mermaid / JSON）、出题。

图是有向无环图（DAG）。节点类型：病因 / 机制 / 临床表现 / 检查 / 治疗；边类型和端点约束：

=========  ======================  ==========================
边类型      起点                     终点
=========  ======================  ==========================
导致 / 加重  病因、机制               机制、临床表现
表现为      病因、机制               临床表现
检出        检查                     病因、机制、临床表现
治疗 / 抑制  治疗                     病因、机制、临床表现
=========  ======================  ==========================
"""

from __future__ import annotations

import json
import random
from collections import defaultdict, deque
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from study_agent_plugins.errors import PluginError

NodeType = Literal["病因", "机制", "临床表现", "检查", "治疗"]
EdgeType = Literal["导致", "加重", "表现为", "检出", "治疗", "抑制"]
MAX_NODES = 40
MAX_EDGES = 80
CAUSAL = {"导致", "加重", "表现为"}
_DISEASE = {"病因", "机制", "临床表现"}
EDGE_RULES: dict[str, tuple[set[str], set[str]]] = {
    "导致": ({"病因", "机制"}, {"机制", "临床表现"}),
    "加重": ({"病因", "机制"}, {"机制", "临床表现"}),
    "表现为": ({"病因", "机制"}, {"临床表现"}),
    "检出": ({"检查"}, _DISEASE),
    "治疗": ({"治疗"}, _DISEASE),
    "抑制": ({"治疗"}, _DISEASE),
}
_CLASSES = {"病因": "cause", "机制": "mech", "临床表现": "sign", "检查": "test", "治疗": "treat"}
MAX_PATHS = 500


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class Node(_Strict):
    id: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,19}$")
    label: str = Field(min_length=1, max_length=40)
    type: NodeType
    note: str = Field(default="", max_length=200)


class Edge(_Strict):
    source: str = Field(alias="from", min_length=1, max_length=20)
    target: str = Field(alias="to", min_length=1, max_length=20)
    type: EdgeType


class Graph(_Strict):
    topic: str = Field(min_length=1, max_length=60)
    nodes: list[Node] = Field(min_length=3, max_length=MAX_NODES)
    edges: list[Edge] = Field(min_length=2, max_length=MAX_EDGES)


def problems(graph: dict[str, Any]) -> list[str]:
    """语义校验（pydantic 已保证字段格式）。返回中文问题列表，空表示合格。"""
    found: list[str] = []
    types = {}
    for node in graph["nodes"]:
        if node["id"] in types:
            found.append(f"节点 id 重复：{node['id']}")
        types[node["id"]] = node["type"]
    if len(graph["nodes"]) > MAX_NODES:
        found.append(f"节点超过 {MAX_NODES} 个")
    seen, touched = set(), set()
    for edge in graph["edges"]:
        src, dst, kind = edge["from"], edge["to"], edge["type"]
        missing = [item for item in (src, dst) if item not in types]
        if missing:
            found.append(f"边 {src}→{dst} 引用了不存在的节点：{'、'.join(missing)}")
            continue
        if src == dst:
            found.append(f"节点 {src} 指向自己")
            continue
        if (src, dst) in seen:
            found.append(f"边 {src}→{dst} 重复")
        seen.add((src, dst))
        touched.update((src, dst))
        sources, targets = EDGE_RULES[kind]
        if types[src] not in sources or types[dst] not in targets:
            found.append(f"边 {src}({types[src]}) -{kind}→ {dst}({types[dst]}) 不合规：「{kind}」只能从"
                         f"{'/'.join(sorted(sources))}指向{'/'.join(sorted(targets))}")
    isolated = [node_id for node_id in types if node_id not in touched]
    if isolated:
        found.append(f"这些节点没有连任何边：{'、'.join(isolated)}")
    if "病因" not in types.values():
        found.append("至少需要一个「病因」节点")
    if "临床表现" not in types.values():
        found.append("至少需要一个「临床表现」节点")
    if not found and _has_cycle(graph):
        found.append("图里有环：机制链必须是有向无环图")
    return found


def _has_cycle(graph: dict[str, Any]) -> bool:
    indegree = {node["id"]: 0 for node in graph["nodes"]}
    children = defaultdict(list)
    for edge in graph["edges"]:
        children[edge["from"]].append(edge["to"])
        indegree[edge["to"]] += 1
    queue = deque(node_id for node_id, degree in indegree.items() if degree == 0)
    visited = 0
    while queue:
        node_id = queue.popleft()
        visited += 1
        for child in children[node_id]:
            indegree[child] -= 1
            if indegree[child] == 0:
                queue.append(child)
    return visited != len(indegree)


def parse_graph(raw: Any) -> dict[str, Any]:
    """校验并返回规范化的图（边用 ``from`` / ``to``）。不合格抛 PluginError，列出全部问题。"""
    try:
        graph = Graph.model_validate(raw).model_dump(by_alias=True)
    except ValidationError as exc:
        raise PluginError("机制链格式不合法：" + "；".join(
            f"{'.'.join(str(part) for part in err['loc'])}: {err['msg']}" for err in exc.errors()[:8])) from exc
    found = problems(graph)
    if found:
        raise PluginError("机制链不合格：" + "；".join(found[:10]))
    return graph


# ---- rendering -----------------------------------------------------------------------------


def _text(label: str) -> str:
    return label.replace('"', "'").replace("\n", " ")


def to_mermaid(graph: dict[str, Any]) -> str:
    lines = ["flowchart LR",
             "  classDef cause fill:#fde2e2,stroke:#c0392b,color:#000",
             "  classDef mech fill:#fff3cd,stroke:#b8860b,color:#000",
             "  classDef sign fill:#d6eaf8,stroke:#2471a3,color:#000",
             "  classDef test fill:#e8daef,stroke:#7d3c98,color:#000",
             "  classDef treat fill:#d5f5e3,stroke:#1e8449,color:#000"]
    for node in graph["nodes"]:
        lines.append(f'  {node["id"]}["{_text(node["type"])}：{_text(node["label"])}"]:::{_CLASSES[node["type"]]}')
    for edge in graph["edges"]:
        arrow = "-.->" if edge["type"] in {"治疗", "抑制"} else "==>" if edge["type"] == "加重" else "-->"
        lines.append(f'  {edge["from"]} {arrow}|{edge["type"]}| {edge["to"]}')
    return "\n".join(lines)


def to_json(graph: dict[str, Any]) -> str:
    return json.dumps(graph, ensure_ascii=False, indent=1)


def to_markdown(graph: dict[str, Any]) -> str:
    return "\n".join([f"# 机制链：{graph['topic']}", "", "```mermaid", to_mermaid(graph), "```", "",
                      "## JSON", "", "```json", to_json(graph), "```", ""])


# ---- paths & quiz --------------------------------------------------------------------------


def causal_paths(graph: dict[str, Any]) -> list[list[str]]:
    """病因 / 机制 / 临床表现之间沿「导致 / 加重 / 表现为」的极大路径（最长的在前）。"""
    children = defaultdict(list)
    has_parent = set()
    for edge in graph["edges"]:
        if edge["type"] in CAUSAL:
            children[edge["from"]].append(edge["to"])
            has_parent.add(edge["to"])
    roots = [node["id"] for node in graph["nodes"] if node["id"] in children and node["id"] not in has_parent]
    paths: list[list[str]] = []

    def walk(path: list[str]) -> None:
        if len(paths) >= MAX_PATHS:
            return
        nexts = children.get(path[-1], [])
        if not nexts:
            paths.append(path)
            return
        for child in nexts:
            walk([*path, child])

    for root in roots:
        walk([root])
    return sorted(paths, key=lambda path: (-len(path), path))


def chain_text(graph: dict[str, Any], path: list[str]) -> str:
    labels = {node["id"]: node["label"] for node in graph["nodes"]}
    return " → ".join(labels[item] for item in path)


def make_quiz(graph: dict[str, Any], seed: str, *, fill: int = 3) -> list[dict[str, Any]]:
    """程序出题（同一个 seed 结果相同）：最多 ``fill`` 道「补全缺失环节」单选 + 1 道「排序」。"""
    rng = random.Random(seed)
    labels = {node["id"]: node["label"] for node in graph["nodes"]}
    types = {node["id"]: node["type"] for node in graph["nodes"]}
    paths = causal_paths(graph)
    items: list[dict[str, Any]] = []
    triples = list(dict.fromkeys(tuple(path[index:index + 3]) for path in paths for index in range(len(path) - 2)))
    rng.shuffle(triples)
    used: set[str] = set()
    for before, middle, after in triples:
        if len(items) >= fill or middle in used:
            continue
        pool = [node_id for node_id in labels if node_id not in {before, middle, after} and types[node_id] in _DISEASE]
        pool.sort(key=lambda node_id: (types[node_id] != types[middle], node_id))
        distractors = pool[:6]
        rng.shuffle(distractors)
        distractors = distractors[:3]
        if len(distractors) < 2:
            continue
        options = [middle, *distractors]
        rng.shuffle(options)
        used.add(middle)
        items.append({"kind": "single", "stem": f"补全机制链：「{labels[before]}」→ ？ →「{labels[after]}」",
                      "options": [labels[item] for item in options], "answer": "ABCD"[options.index(middle)],
                      "path": [before, middle, after],
                      "explanation": f"{labels[before]} → {labels[middle]} → {labels[after]}"})
    long = next((path for path in paths if len(path) >= 4), None)
    if long is not None:
        start = rng.randrange(len(long) - 3)
        segment = long[start:start + 4]
        shuffled = segment[:]
        while shuffled == segment:
            rng.shuffle(shuffled)
        answer = "".join("ABCD"[shuffled.index(item)] for item in segment)
        items.append({"kind": "order", "stem": "把下面四个环节按因果顺序排列",
                      "options": [labels[item] for item in shuffled], "answer": answer, "path": segment,
                      "explanation": chain_text(graph, segment)})
    return [{"qid": f"q{index}", **item} for index, item in enumerate(items, start=1)]
