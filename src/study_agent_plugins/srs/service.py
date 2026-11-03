"""间隔复习（FSRS，py-fsrs 6.3.2）。

- 卡片内容只在卡片目录（``Sink.load_cards``）里；这里只保存复习状态：``StateStore`` 里键为 ``srs-deck`` 的一个
  JSON（默认 ``<数据目录>/srs/srs-deck.json``）：每张卡的 FSRS 状态、复习记录、可选的优化参数。
- 每次操作前先 :meth:`SrsService.sync`：目录里新出现的卡片（深度学习、病例模拟、机制链、导入）自动纳入排期，
  首次到期时间取卡片的 ``next_review_at``（当地时间零点）。
- 时钟和时区可注入，测试用固定时钟；``fuzz=False`` 关闭 FSRS 的间隔随机扰动。
"""

from __future__ import annotations

import threading
from collections import Counter
from datetime import date, datetime, time, timedelta, timezone, tzinfo
from pathlib import Path
from typing import Any, Callable

from fsrs import Card, Rating, ReviewLog, Scheduler, State

from study_agent_plugins.cards import CardIn, parse_csv, parse_markdown, read_apkg
from study_agent_plugins.errors import PluginError
from study_agent_plugins.ports import Sink, StateStore

DECK_KEY = "srs-deck"
RATINGS = {1: "重来", 2: "困难", 3: "良好", 4: "简单"}
STATE_NAMES = {State.Learning: "学习中", State.Review: "复习", State.Relearning: "重新学习"}
MIN_LOGS_FOR_OPTIMIZER = 50
MAX_DUE = 100


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class SrsService:
    def __init__(self, store: StateStore, sink: Sink, *, now: Callable[[], datetime] = _utc_now,
                 tz: tzinfo | None = None, fuzz: bool = True) -> None:
        self.store = store
        self.sink = sink
        self.now = now
        self.tz = tz or datetime.now().astimezone().tzinfo
        self.fuzz = fuzz
        self._lock = threading.Lock()

    # ---- state ----------------------------------------------------------------------------

    def _load(self) -> dict[str, Any]:
        return self.store.load(DECK_KEY) or {"version": 1, "parameters": None, "desired_retention": 0.9,
                                              "next_fsrs_id": 1, "cards": {}, "logs": []}

    def _scheduler(self, deck: dict[str, Any]) -> Scheduler:
        if deck["parameters"] is None:
            return Scheduler(desired_retention=deck["desired_retention"], enable_fuzzing=self.fuzz)
        return Scheduler(parameters=deck["parameters"], desired_retention=deck["desired_retention"],
                         enable_fuzzing=self.fuzz)

    def _utc(self) -> datetime:
        return self.now().astimezone(timezone.utc)

    def _local_day(self, moment: datetime) -> date:
        return moment.astimezone(self.tz).date()

    def _sync(self, deck: dict[str, Any]) -> tuple[dict[str, dict[str, Any]], int]:
        catalog = {row["id"]: row for row in self.sink.load_cards()}
        added = 0
        for card_id, row in catalog.items():
            if card_id in deck["cards"]:
                continue
            first = datetime.combine(date.fromisoformat(row["next_review_at"]), time(0), self.tz).astimezone(timezone.utc)
            card = Card(card_id=deck["next_fsrs_id"], due=first)
            deck["next_fsrs_id"] += 1
            deck["cards"][card_id] = {"fsrs": card.to_dict(), "reviews": 0, "lapses": 0}
            added += 1
        return catalog, added

    def sync(self) -> int:
        """把目录里的新卡纳入排期，返回新纳入的张数。"""
        with self._lock:
            deck = self._load()
            _catalog, added = self._sync(deck)
            self.store.save(DECK_KEY, deck)
        return added

    # ---- operations -----------------------------------------------------------------------

    def due(self, limit: int = 20, topic: str | None = None) -> dict[str, Any]:
        if type(limit) is not int or not 1 <= limit <= MAX_DUE:
            raise PluginError(f"limit 需要是 1–{MAX_DUE} 的整数。")
        with self._lock:
            deck = self._load()
            catalog, added = self._sync(deck)
            self.store.save(DECK_KEY, deck)
        now = self._utc()
        rows = []
        for card_id, entry in deck["cards"].items():
            card = Card.from_dict(entry["fsrs"])
            row = catalog.get(card_id)
            if row is None or card.due > now or (topic and row["topic"] != topic):
                continue
            rows.append((card.due, card_id, row, card))
        rows.sort(key=lambda item: (item[0], item[1]))
        cards = [{"card_id": card_id, "topic": row["topic"], "kind": row["kind"], "front": row["front"], "back": row["back"],
                  "origin": row["origin"], "state": STATE_NAMES[card.state],
                  "due": card.due.astimezone(self.tz).isoformat(timespec="minutes")}
                 for _due, card_id, row, card in rows[:limit]]
        return {"ok": True, "now": now.astimezone(self.tz).isoformat(timespec="minutes"), "total_due": len(rows),
                "newly_enrolled": added, "cards": cards}

    def review(self, card_id: str, rating: int, duration_ms: int | None = None) -> dict[str, Any]:
        if type(rating) is not int or rating not in RATINGS:
            raise PluginError("rating 需要是 1（重来）/ 2（困难）/ 3（良好）/ 4（简单）。")
        if duration_ms is not None and (type(duration_ms) is not int or duration_ms < 0):
            raise PluginError("duration_ms 需要是非负整数。")
        with self._lock:
            deck = self._load()
            catalog, _added = self._sync(deck)
            entry = deck["cards"].get(card_id)
            if entry is None or card_id not in catalog:
                raise PluginError(f"没有卡片 {card_id}。")
            scheduler = self._scheduler(deck)
            now = self._utc()
            card = Card.from_dict(entry["fsrs"])
            before = card.state
            retrievability = scheduler.get_card_retrievability(card, now) if card.last_review is not None else None
            card, log = scheduler.review_card(card, Rating(rating), review_datetime=now, review_duration=duration_ms)
            entry["fsrs"] = card.to_dict()
            entry["reviews"] += 1
            if rating == 1 and before == State.Review:
                entry["lapses"] += 1
            deck["logs"].append({**log.to_dict(), "card": card_id, "state_before": int(before)})
            self.store.save(DECK_KEY, deck)
        interval = card.due - now
        return {"ok": True, "card_id": card_id, "rating": RATINGS[rating], "state": STATE_NAMES[card.state],
                "next_due": card.due.astimezone(self.tz).isoformat(timespec="minutes"),
                "interval_days": round(interval.total_seconds() / 86400, 2),
                "retrievability_before": None if retrievability is None else round(retrievability, 3),
                "display": f"「{catalog[card_id]['front'][:30]}」评为{RATINGS[rating]}，下次复习："
                           f"{card.due.astimezone(self.tz).strftime('%Y-%m-%d %H:%M')}"}

    def stats(self, days: int = 14) -> dict[str, Any]:
        if type(days) is not int or not 1 <= days <= 90:
            raise PluginError("days 需要是 1–90 的整数。")
        with self._lock:
            deck = self._load()
            _catalog, _added = self._sync(deck)
            self.store.save(DECK_KEY, deck)
        scheduler = self._scheduler(deck)
        now = self._utc()
        today = self._local_day(now)
        cards = [Card.from_dict(entry["fsrs"]) for entry in deck["cards"].values()]
        states = Counter(STATE_NAMES[card.state] for card in cards)
        never = sum(1 for card in cards if card.last_review is None)
        due_days = Counter(max(self._local_day(card.due), today) for card in cards)
        forecast = [{"date": (today + timedelta(days=offset)).isoformat(), "due": due_days.get(today + timedelta(days=offset), 0)}
                    for offset in range(days)]
        since = now - timedelta(days=30)
        recent = [log for log in deck["logs"] if log["state_before"] == int(State.Review)
                  and datetime.fromisoformat(log["review_datetime"]) >= since]
        retention = None if not recent else round(sum(1 for log in recent if log["rating"] > 1) / len(recent), 3)
        reviewed = [card for card in cards if card.state == State.Review]
        recall = None if not reviewed else round(
            sum(scheduler.get_card_retrievability(card, now) for card in reviewed) / len(reviewed), 3)
        lines = [f"共 {len(cards)} 张卡片（未复习过 {never} 张）；今天到期 {forecast[0]['due']} 张。",
                 f"近 30 天复习期卡片的真实记忆保持率：{'—' if retention is None else f'{retention:.0%}'}"
                 f"（{len(recent)} 次）；目标 {deck['desired_retention']:.0%}。",
                 "未来到期：" + "，".join(f"{row['date'][5:]} {row['due']}" for row in forecast[:7])]
        return {"ok": True, "total": len(cards), "never_reviewed": never, "by_state": dict(states),
                "reviews": len(deck["logs"]), "true_retention_30d": retention, "reviews_30d": len(recent),
                "average_retrievability": recall, "desired_retention": deck["desired_retention"],
                "optimized": deck["parameters"] is not None, "forecast": forecast, "display": "\n".join(lines)}

    def import_cards(self, rows: list[tuple[str, CardIn]], origin: str) -> dict[str, Any]:
        if not rows:
            raise PluginError("没有读到卡片。Markdown 用「## 主题 / **正面**：… / **背面**：…」或「- 正面 → 背面」，CSV 用「正面,背面[,标签]」。")
        by_topic: dict[str, list[dict[str, str]]] = {}
        for topic, card in rows:
            by_topic.setdefault(topic[:60] or "导入", []).append(card.model_dump())
        created = skipped = 0
        for topic, cards in by_topic.items():
            result = self.sink.add_cards(topic, cards, origin)
            created += result["created"]
            skipped += result["skipped"]
        enrolled = self.sync()
        return {"ok": True, "created": created, "skipped": skipped, "enrolled": enrolled, "topics": list(by_topic),
                "display": f"导入 {created} 张卡片（跳过重复 {skipped} 张），已纳入间隔复习。"}

    def optimize(self) -> dict[str, Any]:
        """用复习记录优化 FSRS 参数（需要 ``pip install 'study-agent-plugins[optimizer]'``，会装 torch）。"""
        with self._lock:
            deck = self._load()
            logs = deck["logs"]
            if len(logs) < MIN_LOGS_FOR_OPTIMIZER:
                raise PluginError(f"复习记录只有 {len(logs)} 条，至少 {MIN_LOGS_FOR_OPTIMIZER} 条再优化参数。")
            try:
                from fsrs.optimizer import Optimizer
                optimizer = Optimizer([ReviewLog.from_dict({key: log[key] for key in
                                                            ("card_id", "rating", "review_datetime", "review_duration")})
                                       for log in logs])
            except ImportError as exc:
                raise PluginError("参数优化需要可选依赖：pip install 'study-agent-plugins[optimizer]'（含 torch）。") from exc
            parameters = optimizer.compute_optimal_parameters()
            deck["parameters"] = list(parameters)
            self.store.save(DECK_KEY, deck)
        return {"ok": True, "parameters": deck["parameters"], "reviews_used": len(logs),
                "display": f"已用 {len(logs)} 条复习记录优化 FSRS 参数，之后的排期按新参数计算。"}

    def export_ics(self, out: Path, days: int = 30) -> int:
        """把未来 ``days`` 天每天的到期张数写成全天日历事件（.ics），返回事件数。"""
        forecast = self.stats(days)["forecast"]
        stamp = self._utc().strftime("%Y%m%dT%H%M%SZ")
        lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//study-agent-plugins//srs//ZH", "CALSCALE:GREGORIAN"]
        events = 0
        for row in forecast:
            if not row["due"]:
                continue
            day = date.fromisoformat(row["date"])
            lines += ["BEGIN:VEVENT", f"UID:srs-{day.isoformat()}@study-agent-plugins", f"DTSTAMP:{stamp}",
                      f"DTSTART;VALUE=DATE:{day.strftime('%Y%m%d')}",
                      f"DTEND;VALUE=DATE:{(day + timedelta(days=1)).strftime('%Y%m%d')}",
                      f"SUMMARY:间隔复习：{row['due']} 张卡片", "END:VEVENT"]
            events += 1
        lines.append("END:VCALENDAR")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text("\r\n".join(lines) + "\r\n", encoding="utf-8")
        return events


def read_import(kind: str, *, text: str | None, path: Path | None, default_topic: str) -> list[tuple[str, CardIn]]:
    if kind == "apkg":
        if path is None:
            raise PluginError(".apkg 需要文件（filename）。")
        return read_apkg(path, default_topic)
    if text is None:
        assert path is not None
        text = path.read_text(encoding="utf-8-sig")
    if kind == "md":
        return parse_markdown(text, default_topic)
    if kind == "csv":
        return parse_csv(text, default_topic)
    raise PluginError("导入格式只能是 md / csv / apkg。")
