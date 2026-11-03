"""插件清单（``flow.json``）与阶段规格。提示词是同目录 ``prompts/`` 下的纯文本文件。"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

FLOW_DONE = "done"
_EFFORTS = {"low", "medium", "high"}


@dataclass(frozen=True)
class Phase:
    id: str
    title: str
    prompt: str
    next: tuple[str, ...]
    effort: str | None


@dataclass(frozen=True)
class FlowSpec:
    system_prompt: str
    start_phase: str
    max_output_tokens: int
    max_turns: int
    max_tokens: int
    fallback_phase: str
    phases: tuple[Phase, ...]

    def phase(self, phase_id: str) -> Phase | None:
        return next((item for item in self.phases if item.id == phase_id), None)


@dataclass(frozen=True)
class Plugin:
    name: str
    title: str
    version: str
    description: str
    commands: tuple[str, ...]
    resume_command: str | None
    flow: FlowSpec
    handler: ModuleType


def _require(raw: dict[str, Any], key: str, kind: type, where: str) -> Any:
    value = raw.get(key)
    if not isinstance(value, kind):
        raise ValueError(f"{where}：{key} 需要是 {kind.__name__}")
    return value


def load_plugin(folder: Path, handler: ModuleType) -> Plugin:
    """读取 ``folder/flow.json`` 和提示词文件，校验阶段图。清单写错直接抛 ValueError。"""
    raw = json.loads((folder / "flow.json").read_text(encoding="utf-8"))
    where = str(folder / "flow.json")
    flow_raw = _require(raw, "flow", dict, where)
    budget = _require(flow_raw, "budget", dict, where)
    phases = []
    for item in _require(flow_raw, "phases", list, where):
        effort = item.get("effort")
        if effort is not None and effort not in _EFFORTS:
            raise ValueError(f"{where}：阶段 {item.get('id')} 的 effort 不合法")
        phases.append(Phase(
            id=_require(item, "id", str, where),
            title=_require(item, "title", str, where),
            prompt=(folder / _require(item, "prompt", str, where)).read_text(encoding="utf-8").strip(),
            next=tuple(_require(item, "next", list, where)),
            effort=effort,
        ))
    ids = {phase.id for phase in phases}
    if len(ids) != len(phases) or FLOW_DONE in ids:
        raise ValueError(f"{where}：阶段 id 重复或使用了保留的 {FLOW_DONE!r}")
    for phase in phases:
        unknown = [target for target in phase.next if target not in ids and target != FLOW_DONE]
        if unknown:
            raise ValueError(f"{where}：阶段 {phase.id} 的 next 指向不存在的阶段 {unknown}")
    start = _require(flow_raw, "start_phase", str, where)
    fallback = _require(budget, "fallback_phase", str, where)
    if start not in ids or fallback not in ids:
        raise ValueError(f"{where}：start_phase / fallback_phase 必须是已声明的阶段")
    entry = _require(raw, "entry", dict, where)
    patch_models = getattr(handler, "PATCH_MODELS")
    unknown_models = sorted(set(patch_models) - ids)
    if unknown_models:
        raise ValueError(f"{where}：PATCH_MODELS 里有不存在的阶段 {unknown_models}")
    return Plugin(
        name=_require(raw, "name", str, where),
        title=_require(raw, "title", str, where),
        version=_require(raw, "version", str, where),
        description=_require(raw, "description", str, where),
        commands=tuple(_require(entry, "commands", list, where)),
        resume_command=entry.get("resume_command"),
        flow=FlowSpec(
            system_prompt=(folder / _require(flow_raw, "system_prompt", str, where)).read_text(encoding="utf-8").strip(),
            start_phase=start,
            max_output_tokens=int(_require(flow_raw, "max_output_tokens", int, where)),
            max_turns=int(_require(budget, "max_turns", int, where)),
            max_tokens=int(_require(budget, "max_tokens", int, where)),
            fallback_phase=fallback,
            phases=tuple(phases),
        ),
        handler=handler,
    )
