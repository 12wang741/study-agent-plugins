"""病例格式（pydantic 校验）与病例库。

病例 JSON 里分「公开」和「隐藏」两部分：公开的只有标题、场景、病人基本信息、主诉和开场白；病史、查体、检查结果、
诊断、处理要点都是隐藏的，只能通过 ``case_sim_reveal`` 按学生的提问逐条揭示（见 handler）。

病例来源：包内 ``cases/*.json``（教学示例）+ ``<数据目录>/cases/*.json``（用户自己的病例，同 id 覆盖内置）。
只接受人写的病例文件，不接受模型现场生成的病例（见 handler 模块说明）。

``reviewed``：病例是否经过临床教师审核。内置的 3 个示例是 ``false``——它们是依据常见教材内容编写的虚构病例，
没有逐条出处，也没有经过临床审核；正式使用请换成有出处、经过审核的病例（``reviewed: true``，``source`` 写出处）。
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from study_agent_plugins.errors import PluginError

_ID = r"^[A-Za-z0-9_.-]{1,40}$"
MAX_LIBRARY = 50
_NORMALIZE = re.compile(r"[\s，,。．.;；:：、/／（）()\[\]【】\-—_·'\"“”‘’!！?？]+")


def normalize(text: str) -> str:
    return _NORMALIZE.sub("", text).lower()


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Patient(_Strict):
    age: int = Field(ge=0, le=120)
    sex: Literal["男", "女"]
    persona: str = Field(min_length=1, max_length=300)


class HistoryItem(_Strict):
    id: str = Field(pattern=_ID)
    category: Literal["现病史", "既往史", "个人史", "婚育史", "家族史", "用药与过敏", "系统回顾"]
    label: str = Field(min_length=1, max_length=40)
    fact: str = Field(min_length=1, max_length=300)
    key: bool = False


class ExamItem(_Strict):
    id: str = Field(pattern=_ID)
    label: str = Field(min_length=1, max_length=40)
    aliases: list[str] = Field(default_factory=list, max_length=10)
    fact: str = Field(min_length=1, max_length=300)
    key: bool = False


class TestItem(_Strict):
    id: str = Field(pattern=_ID)
    name: str = Field(min_length=1, max_length=40)
    aliases: list[str] = Field(default_factory=list, max_length=10)
    result: str = Field(min_length=1, max_length=400)
    category: Literal["必要", "合理", "不必要", "有害"]
    reason: str = Field(default="", max_length=200)


class Named(_Strict):
    name: str = Field(min_length=1, max_length=40)
    synonyms: list[str] = Field(default_factory=list, max_length=10)


class ManagementItem(_Strict):
    id: str = Field(pattern=_ID)
    point: str = Field(min_length=1, max_length=120)
    keywords: list[str] = Field(min_length=1, max_length=10)
    key: bool = False


class Weights(_Strict):
    history: int = Field(default=25, ge=0)
    exam: int = Field(default=15, ge=0)
    tests: int = Field(default=20, ge=0)
    diagnosis: int = Field(default=20, ge=0)
    differentials: int = Field(default=10, ge=0)
    management: int = Field(default=10, ge=0)

    @model_validator(mode="after")
    def _total(self) -> "Weights":
        if sum(self.model_dump().values()) != 100:
            raise ValueError("评分权重加起来需要是 100")
        return self


class Case(_Strict):
    id: str = Field(pattern=_ID)
    title: str = Field(min_length=1, max_length=60)
    teaching_example: Literal[True]
    source: str = Field(min_length=1, max_length=200)
    reviewed: bool
    setting: str = Field(min_length=1, max_length=60)
    tags: list[str] = Field(default_factory=list, max_length=10)
    patient: Patient
    chief_complaint: str = Field(min_length=1, max_length=100)
    opening: str = Field(min_length=1, max_length=200)
    history: list[HistoryItem] = Field(min_length=3, max_length=40)
    exam: list[ExamItem] = Field(min_length=1, max_length=30)
    exam_default: str = Field(min_length=1, max_length=200)
    tests: list[TestItem] = Field(min_length=1, max_length=30)
    diagnosis: Named
    differentials: list[Named] = Field(default_factory=list, max_length=6)
    management: list[ManagementItem] = Field(min_length=1, max_length=15)
    weights: Weights = Field(default_factory=Weights)

    @model_validator(mode="after")
    def _check(self) -> "Case":
        for name, items in (("history", self.history), ("exam", self.exam), ("tests", self.tests),
                            ("management", self.management)):
            ids = [item.id for item in items]
            if len(set(ids)) != len(ids):
                raise ValueError(f"{name} 里的 id 重复")
        if not any(item.key for item in self.history):
            raise ValueError("history 至少要有一条 key=true 的关键病史")
        if not any(item.key for item in self.exam):
            raise ValueError("exam 至少要有一项 key=true 的关键查体")
        if not any(item.category == "必要" for item in self.tests):
            raise ValueError("tests 至少要有一项「必要」检查")
        if not any(item.key for item in self.management):
            raise ValueError("management 至少要有一条 key=true 的处理要点")
        return self


def summary(case: dict[str, Any]) -> dict[str, Any]:
    """病例的公开部分（可以给学生看）。"""
    return {key: case[key] for key in ("id", "title", "setting", "chief_complaint", "tags", "teaching_example", "reviewed")}


class CaseLibrary:
    def __init__(self, folders: list[Path]) -> None:
        self.folders = folders

    def _load(self) -> dict[str, dict[str, Any]]:
        cases: dict[str, dict[str, Any]] = {}
        for folder in self.folders:
            if not folder.is_dir():
                continue
            for path in sorted(folder.glob("*.json"))[:MAX_LIBRARY]:
                try:
                    case = Case.model_validate(json.loads(path.read_text(encoding="utf-8")))
                except (ValidationError, json.JSONDecodeError) as exc:
                    raise PluginError(f"病例文件 {path.name} 不合法：{str(exc)[:300]}") from exc
                cases[case.id] = case.model_dump()
        return cases

    def list(self) -> list[dict[str, Any]]:
        return [summary(case) for case in self._load().values()]

    def get(self, case_id: str) -> dict[str, Any] | None:
        return self._load().get(case_id)

    def match(self, text: str) -> dict[str, Any] | None:
        query = normalize(text)
        if not query:
            return None
        for case in self._load().values():
            names = [case["id"], case["title"], *case["tags"]]
            if any(normalize(name) and (normalize(name) in query or query == normalize(name)) for name in names):
                return case
        return None
