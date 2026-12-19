"""知行工作台分发格式。构建只读取随 Python 包发布的教学素材，不读取用户目录。"""

from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile
from dataclasses import dataclass
from functools import lru_cache
from importlib.resources import files
from pathlib import Path
from typing import Any

# The Python distribution and individual installed packages update independently.
DEFAULT_BUNDLE_VERSION = "0.2.0"

ID = re.compile("[a-z][a-z0-9-]{0,47}")
ROOT = files(__package__)
LIBRARY = ROOT.joinpath("library")
PAGES = ROOT.joinpath("pages")
FLOW_TOOLS = {
    "deep-learning": ("deep_learning", ()),
    "case-sim": ("case_sim", ("case_sim_reveal", "case_sim_cases")),
    "mechanism-chain": ("mechanism_chain", ("mechanism_render",)),
    "deep-research": (
        "deep_research",
        (
            "deep_research_report",
            "pubmed_search",
            "mesh_lookup",
            "deep_research_submit_findings",
            "deep_research_write",
        ),
    ),
}
REVIEW = {
    "srs_due": "读取工作台今天的首张到期卡片与建议间隔",
    "srs_review": "经本人确认，提交当前卡片的四级自评",
    "srs_stats": "读取工作台复习数量与未来七天到期分布",
}
METHODS = {
    "quiz": "辨析练习",
    "sequence": "机制推演",
    "station": "病例推理",
    "ecg": "读图测量",
    "gas": "检验判读",
    "kinetics": "交互实验",
    "bayes": "交互实验",
    "risk": "交互实验",
    "recall": "主动回忆",
    "pico": "循证检索",
    "review": "间隔复习",
    "cloze": "笔记制卡",
    "plan": "学习计划",
    "atlas": "图谱定位",
    "mask": "读图遮挡",
    "terms": "双向词卡",
    "compare": "对照回忆",
    "interval": "交互实验",
}


def _read(resource) -> str:
    return resource.read_text(encoding="utf-8").replace("\r\n", "\n")


def _validate_content(item: dict) -> None:
    key = item["id"]
    data = item["data"]
    engine = item["engine"]
    if not all(
        isinstance(item[k], str) and item[k].strip()
        for k in ("name", "description", "group", "icon", "front", "back", "guide")
    ):
        raise ValueError(f"{key} 缺少课程信息")
    for field in ("subjects", "keywords"):
        if (
            not isinstance(item[field], list)
            or not item[field]
            or not all(isinstance(s, str) and s for s in item[field])
        ):
            raise ValueError(f"{key} 的 {field} 无效")
    if not isinstance(data, dict):
        raise TypeError(f"{key} 课程数据应为对象")
    if engine == "quiz":
        if len(data["items"]) < 3:
            raise ValueError(f"{key} 题量不足")
        for question, answer, b, c, why in data["items"]:
            if not question or len({answer, b, c}) != 3 or not why:
                raise ValueError(f"{key} 选项重复或解析缺失")
    elif engine == "station":
        for name, intro, stages, summary in data["cases"]:
            if not name or not intro or not summary or len(stages) < 2:
                raise ValueError(f"{key} 情境不完整")
            for _, question, answer, b, c, why in stages:
                if not question or not why or len({answer, b, c}) != 3:
                    raise ValueError(f"{key} 情境选项或解析有误")
    elif engine == "sequence":
        for name, seed, steps in data["chains"]:
            targets = {step[0] for step in steps}
            if not name or not seed or len(targets) != len(steps) or len(steps) < 2:
                raise ValueError(f"{key} 因果链无效")
            for target, why, distractor in steps:
                if distractor in targets or not why or not target:
                    raise ValueError(f"{key} 因果链选项有误")
    elif engine == "terms":
        sets = data["sets"]
        pairs = [pair for _, deck in sets for pair in deck]
        if (
            not sets
            or any(len(deck) < 4 for _, deck in sets)
            or any(len({entry[col] for entry in pairs}) != len(pairs) for col in (0, 1))
        ):
            raise ValueError(f"{key} 双向词卡数量不足或含重复词义")
    elif engine == "compare":
        rows = data["rows"]
        if len(rows) < 3 or any(
            len(row) != len(rows[0]) or not all(row) for row in rows
        ):
            raise ValueError(f"{key} 对照表缺少条目或列数不同")
    elif engine == "interval":
        if not data["levels"] or data["sd"] <= 0:
            raise ValueError(f"{key} 置信区间练习的数据无效")
    elif engine == "atlas":
        for x, y, name, clue, fact in data["points"]:
            if not (0 < x < 100 and 0 < y < 100 and name and clue and fact):
                raise ValueError(f"{key} 定位点无效")


@lru_cache(maxsize=1)
def courses() -> dict[str, dict]:
    rows = {}
    for source in sorted(LIBRARY.iterdir(), key=lambda x: x.name):
        if source.name.endswith(".json"):
            for item in json.loads(_read(source)):
                key = item["id"]
                if (
                    not ID.fullmatch(key)
                    or key in rows
                    or item["engine"] not in METHODS
                ):
                    raise ValueError(f"课程标识、页面类型有误或重复：{key}")
                _validate_content(item)
                rows[key] = item
    if not set(FLOW_TOOLS).union({"spaced-review"}) <= rows.keys():
        raise ValueError("缺少学习流程插件")
    return rows


def flow_targets(key: str) -> tuple[str, ...]:
    if key not in FLOW_TOOLS:
        return ()
    stem, extra = FLOW_TOOLS[key]
    return (
        tuple(stem + "_" + op for op in ("start", "reply", "advance", "status", "exit"))
        + extra
    )


@lru_cache(maxsize=1)
def _descriptions() -> dict[str, str]:
    # Read only the tool descriptions; never start an engine or a background job.
    from study_agent_plugins.mcp_server import tool_table

    return {
        name: description for name, description, *_ in tool_table(host_research=True)
    }


def _tools(key: str, portable: bool) -> list[dict]:
    tools = []
    if key == "deep-research":
        tools.append(
            {
                "name": "search_papers",
                "target": "search_papers",
                "source": "host",
                "description": "经内置文献插件联网检索学术论文",
            }
        )
    if portable:
        return tools
    local = {"save_card": "在页面确认后，将选中的一张问答卡加入工作台复习"}
    if key == "spaced-review":
        local.update(REVIEW)
    elif key in FLOW_TOOLS:
        local.update({name: _descriptions()[name] for name in flow_targets(key)})
    else:
        local["lesson"] = "在对话中读取本插件的教学要点和练习素材"
    for name, description in local.items():
        tools.append(
            {
                "name": name,
                "target": "study." + name,
                "source": "host",
                "description": description,
            }
        )
    return tools


@dataclass(frozen=True)
class Release:
    info: dict[str, Any]
    package: bytes


def _zip(parts: dict[str, str]) -> bytes:
    # Fixed timestamps and stored entries give the same SHA-256 across OS and zlib versions.
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for path, text in parts.items():
            entry = zipfile.ZipInfo(path, date_time=(2026, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, text.encode("utf-8"))
    return out.getvalue()


def _page_package(
    manifest: dict, course: dict, *, portable: bool, literal_text: bool = False
) -> bytes:
    key, engine = course["id"], course["engine"]
    payload = {**course, "portable": portable}
    serialized = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    if literal_text:
        # Keep arbitrary table text inside JSON strings in the inline script.
        serialized = (
            serialized.replace("<", "\\u003c")
            .replace("\u2028", "\\u2028")
            .replace("\u2029", "\\u2029")
        )
    script = "\n".join(
        [
            "(() => {",
            '"use strict";',
            "const course = " + serialized + ";",
            _read(PAGES.joinpath("common.js")),
            _read(PAGES.joinpath("sheet.js"))
            if (engine == "compare" and not course["data"].get("fixed"))
            or course["data"].get("editable")
            else "",
            _read(PAGES.joinpath(engine + ".js")),
            "})();",
        ]
    )
    html = '<main id="app"></main><footer id="foot"></footer>'
    css = _read(PAGES.joinpath("style.css"))
    if len(html + css + script) > 100000 or re.search(
        r"</(?:script|style)", script + css, re.IGNORECASE
    ):
        raise ValueError(f"{key} 页面不符合工作台规范")
    raw = _zip(
        {
            "manifest.json": json.dumps(manifest, ensure_ascii=False, indent=2),
            "page.html": html,
            "page.css": css,
            "page.js": script,
        }
    )
    if len(raw) > 512 * 1024:
        raise ValueError(f"{key} 超过工作台包体上限")
    return raw


@lru_cache(maxsize=256)
def release(key: str, portable: bool = False) -> Release:
    course = courses()[key]
    engine = course["engine"]
    base = {k: course[k] for k in ("id", "name", "description")}
    base["version"] = course.get("version", DEFAULT_BUNDLE_VERSION)
    if portable:
        base["id"] = key + "-lite"
        base["name"] += " · 兼容版"
        if not ID.fullmatch(base["id"]) or base["id"] in courses():
            raise ValueError(f"兼容版编号无效或重复：{key}")
    # A learner can keep the standalone and host-connected editions side by side.
    manifest = {
        "format": 1,
        **base,
        "page": {"html": "page.html", "css": "page.css", "javascript": "page.js"},
        "tools": _tools(key, portable),
    }
    if len(manifest["tools"]) > 16:
        raise ValueError(f"{key} 工具数超过清单上限")
    raw = _page_package(manifest, course, portable=portable)
    info = {
        **base,
        **{
            k: course[k]
            for k in ("group", "subjects", "keywords", "front", "back", "guide")
        },
        "method": METHODS[engine],
        "icon": course["icon"],
        "size": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
    }
    return Release(info, raw)


def catalog(portable: bool = False) -> list[dict]:
    return [release(k, portable).info for k in courses()]


def export(destination: Path, *, portable: bool = False) -> int:
    rows = catalog(portable)
    destination.mkdir(parents=True, exist_ok=True)
    for key in courses():
        item = release(key, portable)
        (destination / (item.info["id"] + ".zip")).write_bytes(item.package)
    (destination / "catalog.json").write_text(
        json.dumps(
            {"format": 1, "portable": portable, "plugins": rows},
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    return len(rows)
