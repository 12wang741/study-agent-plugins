"""默认写入目标：数据目录下的纯文件，便于任何宿主或人直接查看。

布局（``<root>`` 默认 ``~/.study-agent-plugins``）::

    cards.json            学习卡片（按正面去重），可导出 Markdown / Anki CSV / .apkg
    wrong_book.jsonl      错题本
    mastery.json          知识点掌握度
    memory.md             薄弱点记忆
    daily/YYYY-MM-DD.md   今日笔记
    reports/*.md          深度研究报告
"""

from __future__ import annotations

import csv
import io
import json
import re
import threading
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from study_agent_plugins.errors import PluginError
from study_agent_plugins.flow.stores import write_json_atomic

_SLUG = re.compile(r"[^\w\u4e00-\u9fff-]+")


def _slug(text: str) -> str:
    return _SLUG.sub("-", text).strip("-")[:60] or "report"


class FileSink:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self._lock = threading.Lock()

    # ---- cards ----------------------------------------------------------------------------

    def _cards_path(self) -> Path:
        return self.root / "cards.json"

    def load_cards(self) -> list[dict[str, Any]]:
        path = self._cards_path()
        if not path.is_file():
            return []
        return json.loads(path.read_text(encoding="utf-8"))

    def add_cards(self, topic: str, cards: list[dict[str, str]], origin: str) -> dict[str, Any]:
        with self._lock:
            existing = self.load_cards()
            seen = {(row["topic"], row["front"].strip()) for row in existing}
            next_day = (date.today() + timedelta(days=1)).isoformat()
            created, skipped = [], 0
            for card in cards:
                key = (topic, card["front"].strip())
                if key in seen:
                    skipped += 1
                    continue
                seen.add(key)
                row = {"id": f"c{len(existing) + len(created) + 1}", "topic": topic, "kind": card["kind"],
                       "front": card["front"], "back": card["back"], "origin": origin,
                       "created_at": date.today().isoformat(), "next_review_at": next_day}
                created.append(row)
            write_json_atomic(self._cards_path(), [*existing, *created])
        return {"created": len(created), "skipped": skipped, "next_review_at": next_day if created else ""}

    def due_cards(self, today: date | None = None) -> list[dict[str, Any]]:
        day = (today or date.today()).isoformat()
        return [row for row in self.load_cards() if row["next_review_at"] <= day]

    def export_cards(self, fmt: str, out: Path) -> int:
        """导出全部卡片。``fmt``：``md`` / ``csv``（Anki 可导入：正面,背面,标签）/ ``apkg``（需要 genanki）。"""
        cards = self.load_cards()
        out = Path(out)
        out.parent.mkdir(parents=True, exist_ok=True)
        if fmt == "md":
            lines = ["# 学习卡片", ""]
            for row in cards:
                lines += [f"## {row['topic']}", "", f"**正面**：{row['front']}", "", f"**背面**：{row['back']}", ""]
            out.write_text("\n".join(lines), encoding="utf-8")
        elif fmt == "csv":
            buffer = io.StringIO()
            writer = csv.writer(buffer)
            for row in cards:
                writer.writerow([row["front"], row["back"], _slug(row["topic"])])
            out.write_text(buffer.getvalue(), encoding="utf-8")
        elif fmt == "apkg":
            _export_apkg(cards, out)
        else:
            raise PluginError("导出格式只能是 md / csv / apkg。")
        return len(cards)

    # ---- other writes ---------------------------------------------------------------------

    def record_wrong(self, topic: str, items: list[dict[str, Any]], origin: str) -> str:
        path = self.root / "wrong_book.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock, path.open("a", encoding="utf-8") as handle:
            for item in items:
                handle.write(json.dumps({**item, "topic": topic, "origin": origin,
                                         "recorded_at": date.today().isoformat()}, ensure_ascii=False) + "\n")
        return f"错题本：记录 {len(items)} 道错题"

    def set_mastery(self, topic: str, level: str) -> str:
        path = self.root / "mastery.json"
        with self._lock:
            rows = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
            before = rows.get(topic, {}).get("level")
            rows[topic] = {"level": level, "updated_at": date.today().isoformat()}
            write_json_atomic(path, rows)
        return f"「{topic}」{before + ' → ' if before and before != level else ''}{level}"

    def remember(self, lines: list[str]) -> str:
        path = self.root / "memory.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock, path.open("a", encoding="utf-8") as handle:
            handle.writelines(f"- {line}\n" for line in lines)
        return f"记下 {len(lines)} 条薄弱点"

    def append_daily(self, text: str) -> str:
        path = self.root / "daily" / f"{date.today().isoformat()}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock, path.open("a", encoding="utf-8") as handle:
            handle.write(f"- {text}\n")
        return "已追加一句小结"

    def save_report(self, title: str, markdown: str, origin: str) -> dict[str, str]:
        folder = self.root / "reports"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{date.today().isoformat()}-{_slug(title)}-{_slug(origin)[-10:]}.md"
        path.write_text(markdown, encoding="utf-8")
        return {"id": path.stem, "path": str(path)}


def _export_apkg(cards: list[dict[str, Any]], out: Path) -> None:
    try:
        import genanki
    except ModuleNotFoundError as exc:
        raise PluginError("导出 .apkg 需要安装可选依赖：pip install 'study-agent-plugins[anki]'") from exc
    model = genanki.Model(
        1607392319, "study-agent-plugins basic",
        fields=[{"name": "Front"}, {"name": "Back"}],
        templates=[{"name": "Card 1", "qfmt": "{{Front}}", "afmt": "{{FrontSide}}<hr id=answer>{{Back}}"}],
    )
    deck = genanki.Deck(2059400110, "study-agent-plugins")
    for row in cards:
        deck.add_note(genanki.Note(model=model, fields=[row["front"], row["back"]], tags=[_slug(row["topic"])]))
    genanki.Package(deck).write_to_file(str(out))
