"""宿主需要提供（或使用默认实现）的接口。核心库只依赖这些 Protocol。"""

from __future__ import annotations

from typing import Any, Protocol


class StateStore(Protocol):
    """保存流程状态（JSON 可序列化的 dict）。默认实现：:class:`stores.JsonFileStore`。"""

    def load(self, session_id: str) -> dict[str, Any] | None: ...

    def save(self, session_id: str, state: dict[str, Any]) -> None: ...


class Sink(Protocol):
    """「深度学习」巩固阶段和「深度研究」报告的写入目标。默认实现：:class:`sinks.FileSink`。

    每个方法返回一句给用户看的中文结果。
    """

    def add_cards(self, topic: str, cards: list[dict[str, str]], origin: str) -> dict[str, Any]:
        """``cards`` 的元素符合 :class:`~study_agent_plugins.cards.CardIn`。按（主题, 正面）去重。

        返回 ``{"created": int, "skipped": int, "next_review_at": "YYYY-MM-DD" | ""}``（首次复习日）。
        """
        ...

    def load_cards(self) -> list[dict[str, Any]]:
        """卡片目录，元素符合 :class:`~study_agent_plugins.cards.CatalogCard`（间隔复习从这里取卡片）。"""
        ...

    def record_wrong(self, topic: str, items: list[dict[str, Any]], origin: str) -> str: ...

    def set_mastery(self, topic: str, level: str) -> str: ...

    def remember(self, lines: list[str]) -> str: ...

    def append_daily(self, text: str) -> str: ...

    def save_report(self, title: str, markdown: str, origin: str) -> dict[str, str]:
        """返回 ``{"id": ..., "path": ...}``。"""
        ...


class LLMClient(Protocol):
    """一次对话补全。``tool_calls`` 的元素是 ``{"id", "name", "arguments": dict}``。"""

    def complete(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        max_tokens: int,
    ) -> dict[str, Any]:
        """返回 ``{"text": str, "tool_calls": list, "usage": {"total_tokens": int}}``。"""
        ...


class ResearchRunner(Protocol):
    """执行已确认的研究计划。``status`` 返回 ``{"status": queued|running|succeeded|failed|cancelled, ...}``。"""

    mode: str

    def submit(self, flow_id: str, plan: dict[str, Any]) -> dict[str, Any]: ...

    def status(self, run_id: str) -> dict[str, Any]: ...

    def cancel(self, run_id: str) -> None: ...

    def result(self, run_id: str) -> dict[str, Any] | None: ...


class CaseLibrary(Protocol):
    """病例模拟的病例来源。默认实现：:class:`case_sim.cases.CaseLibrary`（内置教学示例 + ``<数据目录>/cases/*.json``）。"""

    def list(self) -> list[dict[str, Any]]:
        """只含 ``id``、``title``、``setting``、``chief_complaint``、``tags``、``teaching_example``，不含隐藏信息。"""
        ...

    def get(self, case_id: str) -> dict[str, Any] | None: ...

    def match(self, text: str) -> dict[str, Any] | None:
        """按 id、标题或标签匹配一个病例；匹配不到返回 None。"""
        ...
