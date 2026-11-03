"""各插件共用的学习卡片模型，以及从 Markdown / CSV / .apkg 导入。

卡片目录（默认 ``<数据目录>/cards.json``，由 :class:`~study_agent_plugins.ports.Sink` 维护）是唯一的卡片来源：
深度学习、病例模拟、机制链在巩固阶段用 ``Sink.add_cards`` 写入；间隔复习（FSRS）从目录里取卡片排期，
只另存复习状态。``origin`` 约定为 ``<插件名>:<flow_id>`` 或 ``import:<文件名>``。
"""

from __future__ import annotations

import csv
import html
import io
import re
import sqlite3
import tempfile
import zipfile
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from study_agent_plugins.errors import PluginError

MAX_IMPORT = 5000
MAX_APKG_MEMBER = 200 * 1024 * 1024


class CardIn(BaseModel):
    """插件写卡片时用的输入模型（state_patch 里的 cards 也用它）。"""

    model_config = ConfigDict(extra="forbid")
    kind: Literal["basic", "cloze"] = "basic"
    front: str = Field(min_length=1, max_length=300)
    back: str = Field(min_length=1, max_length=600)


class CatalogCard(BaseModel):
    """卡片目录里的一行。"""

    model_config = ConfigDict(extra="forbid")
    id: str
    topic: str
    kind: Literal["basic", "cloze"]
    front: str
    back: str
    origin: str
    created_at: str
    next_review_at: str


def origin_plugin(origin: str) -> str:
    return origin.split(":", 1)[0]


# ---- import --------------------------------------------------------------------------------

_MD_TOPIC = re.compile(r"^##\s+(.+?)\s*$")
_MD_FRONT = re.compile(r"^\*\*正面\*\*[：:]\s*(.*)$")
_MD_BACK = re.compile(r"^\*\*背面\*\*[：:]\s*(.*)$")
_MD_ARROW = re.compile(r"^[-*]\s+(.+?)\s+(?:→|->|::)\s+(.+)$")
_CLOZE = re.compile(r"\{\{c\d+::")


def _card(front: str, back: str) -> CardIn:
    front, back = front.strip(), back.strip()
    return CardIn(kind="cloze" if _CLOZE.search(front) else "basic", front=front[:300], back=(back or front)[:600])


def parse_markdown(text: str, default_topic: str) -> list[tuple[str, CardIn]]:
    """两种写法：本项目导出的 ``## 主题 / **正面**：… / **背面**：…``，或列表行 ``- 正面 → 背面``（也认 ``->``、``::``）。"""
    topic = default_topic
    front: str | None = None
    rows: list[tuple[str, CardIn]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if match := _MD_TOPIC.match(line):
            topic, front = match.group(1), None
        elif match := _MD_FRONT.match(line):
            front = match.group(1)
        elif (match := _MD_BACK.match(line)) and front is not None:
            rows.append((topic, _card(front, match.group(1))))
            front = None
        elif match := _MD_ARROW.match(line):
            rows.append((topic, _card(match.group(1), match.group(2))))
    return rows[:MAX_IMPORT]


def parse_csv(text: str, default_topic: str) -> list[tuple[str, CardIn]]:
    """``正面,背面[,标签]``（本项目的 Anki CSV）；Anki「纯文本笔记」导出的 ``#`` 头行会跳过，制表符分隔也认。"""
    lines = [line for line in text.splitlines() if line.strip() and not line.startswith("#")]
    if not lines:
        return []
    delimiter = "\t" if "\t" in lines[0] else ","
    rows: list[tuple[str, CardIn]] = []
    for fields in csv.reader(io.StringIO("\n".join(lines)), delimiter=delimiter):
        if len(fields) < 2 or not fields[0].strip():
            continue
        topic = fields[2].strip().split()[0] if len(fields) > 2 and fields[2].strip() else default_topic
        rows.append((topic, _card(_strip_html(fields[0]), _strip_html(fields[1]))))
    return rows[:MAX_IMPORT]


def _strip_html(text: str) -> str:
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    return html.unescape(re.sub(r"<[^>]+>", "", text)).strip()


def read_apkg(path: Path, default_topic: str) -> list[tuple[str, CardIn]]:
    """读取 .apkg（旧版集合 ``collection.anki2`` / ``collection.anki21``）。第一个字段作正面，第二个作背面。"""
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        member = next((name for name in ("collection.anki21", "collection.anki2") if name in names), None)
        if member is None:
            raise PluginError("这个 .apkg 只有新版集合格式（anki21b）。请在 Anki 导出时勾选「兼容旧版 Anki」后再导入。")
        if archive.getinfo(member).file_size > MAX_APKG_MEMBER:
            raise PluginError(".apkg 里的集合文件太大。")
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "collection.sqlite"
            target.write_bytes(archive.read(member))
            connection = sqlite3.connect(target)
            try:
                notes = connection.execute("SELECT flds, tags FROM notes ORDER BY id LIMIT ?", (MAX_IMPORT,)).fetchall()
            finally:
                connection.close()
    rows: list[tuple[str, CardIn]] = []
    for fields_raw, tags in notes:
        fields = str(fields_raw).split("\x1f")
        front = _strip_html(fields[0])
        if not front:
            continue
        topic = str(tags).split()[0] if str(tags).strip() else default_topic
        rows.append((topic, _card(front, _strip_html(fields[1]) if len(fields) > 1 else "")))
    return rows
