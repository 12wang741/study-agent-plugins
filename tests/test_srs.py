"""间隔复习（FSRS）：固定时钟的排期往返、统计、导入（md / csv / apkg）、.ics、优化器依赖、卡片互通。"""

from __future__ import annotations

import json
import sqlite3
import zipfile
from datetime import date, datetime, time, timedelta, timezone

import pytest

from study_agent_plugins.cards import parse_csv, parse_markdown, read_apkg
from study_agent_plugins.errors import PluginError
from study_agent_plugins.flow.sinks import FileSink
from study_agent_plugins.flow.stores import JsonFileStore
from study_agent_plugins.mcp_server import Server
from study_agent_plugins.srs.service import SrsService

TZ = timezone(timedelta(hours=8))


class Clock:
    def __init__(self, start: datetime) -> None:
        self.at = start

    def __call__(self) -> datetime:
        return self.at


@pytest.fixture
def clock():
    # 卡片目录用真实日期（明天起到期），所以固定时钟放在「明天上午 9 点」（东八区）。
    return Clock(datetime.combine(date.today() + timedelta(days=1), time(9), TZ))


@pytest.fixture
def srs(tmp_path, clock):
    sink = FileSink(tmp_path)
    return SrsService(JsonFileStore(tmp_path / "srs"), sink, now=clock, tz=TZ, fuzz=False)


def add(srs, n=2, topic="酸碱平衡"):
    return srs.sink.add_cards(topic, [{"kind": "basic", "front": f"问题{i}", "back": f"答案{i}"} for i in range(n)], "test")


def test_schedule_roundtrip_with_fixed_clock(srs, clock, tmp_path):
    add(srs)
    clock.at -= timedelta(days=1)
    assert srs.due()["total_due"] == 0  # 今天还没到期（目录里写的是明天）
    clock.at += timedelta(days=1)
    due = srs.due()
    assert due["total_due"] == 2 and due["newly_enrolled"] == 0 and due["cards"][0]["state"] == "学习中"

    first = srs.review("c1", 3)
    assert first["state"] == "学习中" and first["retrievability_before"] is None
    clock.at += timedelta(minutes=10)
    second = srs.review("c1", 3)
    assert second["state"] == "复习" and second["interval_days"] >= 1
    # 同样的输入、同样的时钟：结果完全一样（fuzz 关闭）
    replay = SrsService(JsonFileStore(tmp_path / "srs2"), srs.sink, now=Clock(clock.at - timedelta(minutes=10)),
                        tz=TZ, fuzz=False)
    replay.review("c1", 3)
    replay.now = Clock(clock.at)
    assert replay.review("c1", 3)["next_due"] == second["next_due"]

    # 状态持久化：换一个实例读回来
    again = SrsService(JsonFileStore(tmp_path / "srs"), srs.sink, now=clock, tz=TZ, fuzz=False)
    assert {row["card_id"] for row in again.due()["cards"]} == {"c2"}
    clock.at = datetime.fromisoformat(second["next_due"]) + timedelta(minutes=1)
    later = again.review("c1", 1)
    assert later["state"] == "重新学习" and 0 < later["retrievability_before"] <= 1
    deck = json.loads((tmp_path / "srs" / "srs-deck.json").read_text(encoding="utf-8"))
    assert deck["cards"]["c1"]["reviews"] == 3 and deck["cards"]["c1"]["lapses"] == 1
    assert [log["state_before"] for log in deck["logs"]] == [1, 1, 2]

    with pytest.raises(PluginError, match="rating"):
        srs.review("c1", 5)
    with pytest.raises(PluginError, match="没有卡片"):
        srs.review("c99", 3)


def test_stats_and_ics(srs, clock, tmp_path):
    add(srs, 3)
    srs.review("c1", 4)
    stats = srs.stats(7)
    assert stats["total"] == 3 and stats["never_reviewed"] == 2 and stats["by_state"] == {"学习中": 2, "复习": 1}
    assert stats["forecast"][0]["due"] == 2 and sum(row["due"] for row in stats["forecast"]) == 2  # 「简单」首评 > 7 天
    assert stats["true_retention_30d"] is None and "共 3 张卡片" in stats["display"]

    out = tmp_path / "plan.ics"
    events = srs.export_ics(out, 7)
    text = out.read_bytes().decode("utf-8")
    assert events == 1 and text.startswith("BEGIN:VCALENDAR\r\n") and text.endswith("END:VCALENDAR\r\n")
    today = clock.at.date().strftime("%Y%m%d")
    assert f"DTSTART;VALUE=DATE:{today}" in text and "SUMMARY:间隔复习：2 张卡片" in text


def test_optimizer_needs_logs_and_extra(srs, monkeypatch):
    with pytest.raises(PluginError, match="至少 50 条"):
        srs.optimize()
    add(srs, 1)
    deck = srs._load()
    srs._sync(deck)
    deck["logs"] = [{"card_id": 1, "rating": 3, "review_datetime": "2026-01-01T00:00:00+00:00",
                     "review_duration": None, "card": "c1", "state_before": 1}] * 50
    srs.store.save("srs-deck", deck)
    import builtins

    real_import = builtins.__import__

    def no_torch(name, *args, **kwargs):
        if name.startswith("fsrs.optimizer"):
            raise ImportError("torch")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_torch)
    with pytest.raises(PluginError, match="optimizer"):
        srs.optimize()


def test_parsers():
    md = "## 心衰\n\n**正面**：NYHA 分级几级？\n\n**背面**：四级\n\n- BNP 升高见于 → 心衰\n- {{c1::呋塞米}} 是袢利尿剂 :: 呋塞米\n"
    rows = parse_markdown(md, "默认")
    assert [(topic, card.front, card.kind) for topic, card in rows] == [
        ("心衰", "NYHA 分级几级？", "basic"), ("心衰", "BNP 升高见于", "basic"), ("心衰", "{{c1::呋塞米}} 是袢利尿剂", "cloze")]
    csv_text = "#separator:tab\n#html:true\n正面<br>第二行\t<b>背面</b>\t心衰 tag2\n只有一列\n"
    rows = parse_csv(csv_text, "默认")
    assert len(rows) == 1 and rows[0][0] == "心衰" and rows[0][1].front == "正面\n第二行" and rows[0][1].back == "背面"
    assert parse_csv("a,b\n", "默认")[0][0] == "默认"


def make_apkg(path, member="collection.anki2"):
    db = path.parent / "c.sqlite"
    connection = sqlite3.connect(db)
    connection.execute("CREATE TABLE notes (id INTEGER PRIMARY KEY, flds TEXT, tags TEXT)")
    connection.executemany("INSERT INTO notes VALUES (?, ?, ?)", [
        (1, "肾小球滤过率\x1f约 125 mL/min", " 生理 "), (2, "<div>Kf</div>\x1f滤过系数", ""), (3, "\x1f空正面", "")])
    connection.commit()
    connection.close()
    with zipfile.ZipFile(path, "w") as archive:
        archive.write(db, member)
        archive.writestr("media", "{}")


def test_read_apkg(tmp_path):
    make_apkg(tmp_path / "deck.apkg")
    rows = read_apkg(tmp_path / "deck.apkg", "导入")
    assert [(topic, card.front, card.back) for topic, card in rows] == [("生理", "肾小球滤过率", "约 125 mL/min"),
                                                                       ("导入", "Kf", "滤过系数")]
    with zipfile.ZipFile(tmp_path / "new.apkg", "w") as archive:
        archive.writestr("collection.anki21b", b"zstd")
    with pytest.raises(PluginError, match="兼容旧版"):
        read_apkg(tmp_path / "new.apkg", "导入")


def test_mcp_srs_tools_and_card_interop(host_app, data_dir):
    """其他插件写进卡片目录的卡片自动进入 FSRS；导入、复习、导出都走 MCP 工具。"""
    server = Server(host_app)

    def call(name, args):
        reply = server.call(name, args)
        text = reply["content"][0]["text"]
        return reply["isError"], (text if reply["isError"] else json.loads(text))

    host_app.sink.add_cards("病例：社区获得性肺炎", [{"kind": "basic", "front": "CURB-65 包括？", "back": "意识、尿素、呼吸、血压、年龄"}],
                            "case_sim:flow-1")
    host_app.sink.add_cards("机制：DKA", [{"kind": "basic", "front": "DKA 主干机制链？", "back": "胰岛素缺乏 → 酮体"}],
                            "mechanism_chain:flow-2")
    err, out = call("srs_import", {"format": "md", "content": "- 正常血钾范围 → 3.5–5.5 mmol/L", "topic": "电解质"})
    assert not err and out["created"] == 1 and out["enrolled"] == 3
    (data_dir / "imports").mkdir()
    make_apkg(data_dir / "imports" / "deck.apkg")
    err, out = call("srs_import", {"format": "apkg", "filename": "deck.apkg"})
    assert not err and out["created"] == 2
    err, text = call("srs_import", {"format": "apkg", "filename": "../secret.apkg"})
    assert err and "filename" in text
    err, text = call("srs_import", {"format": "md"})
    assert err and "二选一" in text

    err, stats = call("srs_stats", {})
    assert not err and stats["total"] == 5 and stats["never_reviewed"] == 5
    origins = {row["origin"].split(":")[0] for row in host_app.sink.load_cards()}
    assert origins == {"case_sim", "mechanism_chain", "import"}
    err, out = call("srs_due", {"limit": 5})
    assert not err and out["total_due"] == 0  # 新卡明天才到期
    err, out = call("srs_review", {"card_id": "c1", "rating": 3})
    assert not err and "CURB-65" in out["display"]
    err, out = call("cards_export", {"format": "ics", "days": 3})
    assert not err and out["events"] >= 1 and out["path"].endswith("cards.ics")
    err, text = call("srs_optimize", {})
    assert err and "至少 50 条" in text
