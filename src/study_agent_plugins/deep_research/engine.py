"""深度研究执行引擎：检索 → 撰写 → 核验 → 发布。

每次研究一个运行目录 ``<data_dir>/research_runs/<run_id>/``：

- ``plan.json``      已确认的简报和子问题；
- ``progress.json``  进度（``status`` / ``stage`` / 各子问题）；
- ``sources.json``   来源台账——引用的唯一来源；
- ``extracts.json``  各子问题通过核验的发现；
- ``draft.json``     核验后的正文和证据表；
- ``report.md`` / ``result.json``  最终报告与交付给对话的摘要。

两种执行方式，共用同一套台账、核验和报告拼装：

- **server**（:class:`ThreadRunner`）：配置了 OpenAI 兼容的大模型时，本服务在后台线程里并行跑子研究员
  （最多 3 个，每个只有 PubMed 检索和 MeSH 查询两个工具），再调用撰写和修订模型。
- **host**（:class:`HostRunner`）：没有配置大模型时，由宿主 agent（或它的子 agent）按子问题调用
  ``pubmed_search`` / ``mesh_lookup``，用 ``submit_findings`` 提交发现（程序逐条核验引语和来源），
  最后用 ``write`` 提交报告（程序核验，允许一次修订，仍不通过的句子标注「未核实」）。

来源只有 PubMed；检索出错会记录在报告「局限与未核实」里，不会换用其它搜索引擎。
"""

from __future__ import annotations

import json
import re
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from importlib import resources
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from study_agent_plugins.deep_research import grading, verify
from study_agent_plugins.deep_research.pubmed import MAX_RESULTS, PubMedClient, PubMedError
from study_agent_plugins.errors import PluginError
from study_agent_plugins.flow.stores import write_json_atomic
from study_agent_plugins.ports import LLMClient, Sink

MAX_PARALLEL = 3
MAX_TOOL_ROUNDS = 4
MAX_FIX_ATTEMPTS = 2
MAX_SOURCES = 40
MAX_TOKENS_TOTAL = 300_000
WRITER_MAX_TOKENS = 8000
RUN_ID = re.compile(r"^run-[0-9a-f]{16}$")
NO_WEB_NOTE = ("来源范围：只检索了 PubMed（读取题录与摘要，未读全文）。没有做网页检索，"
               "也不会换用其他搜索引擎顶替。")
TERMINAL = {"succeeded", "failed", "cancelled"}


def _prompt(name: str) -> str:
    return resources.files("study_agent_plugins.deep_research").joinpath(f"prompts/{name}.md").read_text(
        encoding="utf-8").strip()


def researcher_prompt() -> str:
    return _prompt("researcher").replace("{rounds}", str(MAX_TOOL_ROUNDS))


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


# ---- run folder -------------------------------------------------------------------------------


class RunFolder:
    def __init__(self, root: Path, run_id: str) -> None:
        if not isinstance(run_id, str) or not RUN_ID.fullmatch(run_id):
            raise PluginError("run_id 不合法。")
        self.run_id = run_id
        self.path = Path(root) / "research_runs" / run_id

    def exists(self) -> bool:
        return (self.path / "plan.json").is_file()

    def read(self, name: str) -> Any:
        path = self.path / name
        if not path.is_file():
            raise PluginError(f"研究 {self.run_id} 缺少 {name}。")
        return json.loads(path.read_text(encoding="utf-8"))

    def read_optional(self, name: str) -> Any:
        path = self.path / name
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None

    def write(self, name: str, data: Any) -> None:
        write_json_atomic(self.path / name, data)


def new_run(root: Path, flow_id: str, plan: dict[str, Any], mode: str) -> RunFolder:
    folder = RunFolder(root, f"run-{uuid.uuid4().hex[:16]}")
    folder.write("plan.json", {**plan, "flow_id": flow_id, "mode": mode, "created_at": _now()})
    folder.write("sources.json", {"sources": [], "excluded": [], "full": False})
    folder.write("progress.json", {
        "run_id": folder.run_id, "mode": mode, "status": "queued" if mode == "server" else "awaiting_host",
        "stage": "retrieve", "error": "", "tokens": 0, "budget_stopped": False, "sources_total": 0, "excluded": 0,
        "write_attempts": 0,
        "subquestions": [{"id": sq["id"], "text": sq["text"], "status": "pending", "searches": 0, "sources": 0,
                          "findings": 0, "submissions": 0, "detail": "等待开始"} for sq in plan["subquestions"]],
        "updated_at": _now(),
    })
    return folder


# ---- shared state -----------------------------------------------------------------------------


class Ledger:
    """来源台账：按 PMID 去重，排除撤稿，最多 MAX_SOURCES 篇。"""

    def __init__(self, dump: dict[str, Any] | None = None) -> None:
        self._lock = threading.Lock()
        dump = dump or {"sources": [], "excluded": [], "full": False}
        self.records: dict[str, dict[str, Any]] = {row["sid"]: row for row in dump["sources"]}
        self._by_pmid = {row["pmid"]: row["sid"] for row in dump["sources"]}
        self.excluded: list[dict[str, str]] = list(dump["excluded"])
        self.full = bool(dump["full"])

    def add(self, record: dict[str, Any]) -> tuple[str | None, str]:
        with self._lock:
            pmid = record["pmid"]
            if pmid in self._by_pmid:
                return self._by_pmid[pmid], "dup"
            if record["retracted"]:
                if all(item["pmid"] != pmid for item in self.excluded):
                    self.excluded.append({"pmid": pmid, "title": record["title"], "reason": "撤稿"})
                return None, "retracted"
            if len(self.records) >= MAX_SOURCES:
                self.full = True
                return None, "full"
            sid = f"S{len(self.records) + 1}"
            self.records[sid] = {"sid": sid, "kind": "pubmed",
                                 **{key: value for key, value in record.items() if key != "retracted"},
                                 "level": grading.grade(record["pub_types"]), "fetched_at": _now()}
            self._by_pmid[pmid] = sid
            return sid, "new"

    def by_sid(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            return dict(self.records)

    def dump(self) -> dict[str, Any]:
        with self._lock:
            return {"sources": list(self.records.values()), "excluded": list(self.excluded), "full": self.full}


class Budget:
    def __init__(self, limit: int) -> None:
        self._lock = threading.Lock()
        self.limit = limit
        self.used = 0
        self.stopped = False

    def add(self, usage: dict[str, Any] | None) -> None:
        with self._lock:
            self.used += int((usage or {}).get("total_tokens") or 0)

    def exhausted(self) -> bool:
        with self._lock:
            if self.used >= self.limit:
                self.stopped = True
            return self.stopped


class Progress:
    """``progress.json`` 读写（线程安全）。"""

    def __init__(self, folder: RunFolder) -> None:
        self._lock = threading.Lock()
        self.folder = folder
        self.data = folder.read("progress.json")

    def _save(self) -> None:
        self.data["updated_at"] = _now()
        self.folder.write("progress.json", self.data)

    def sub(self, sq_id: str, **fields: Any) -> None:
        with self._lock:
            for row in self.data["subquestions"]:
                if row["id"] == sq_id:
                    for key, value in fields.items():
                        row[key] = row[key] + value if key in {"searches", "sources", "submissions"} else value
            self._save()

    def set(self, **fields: Any) -> None:
        with self._lock:
            self.data.update(fields)
            self._save()


# ---- PubMed tool (shared by server sub-researchers and host mode) -------------------------------


def run_search(pubmed: PubMedClient, ledger: Ledger, progress: Progress, sq_id: str, query: str,
               limit: int, seen: list[str], searches: list[dict[str, Any]]) -> dict[str, Any]:
    """检索一次并把结果收进台账。PubMed 出错时记录到 ``searches`` 后抛出。"""
    progress.sub(sq_id, searches=1, detail=f"PubMed 检索：{query[:60]}")
    try:
        records = pubmed.search(query, limit)
    except PubMedError as exc:
        searches.append({"query": query[:300], "count": 0, "error": str(exc)})
        raise
    results, excluded, new = [], [], 0
    for record in records:
        sid, state = ledger.add(record)
        if state == "retracted":
            excluded.append({"pmid": record["pmid"], "title": record["title"], "reason": "撤稿，已排除"})
            continue
        if sid is None:
            continue
        if sid not in seen:
            seen.append(sid)
            new += 1
        source = ledger.records[sid]
        results.append({key: source[key] for key in ("sid", "title", "year", "journal", "pub_types", "level", "abstract")})
    searches.append({"query": query[:300], "count": len(records), "error": None})
    dumped = ledger.dump()
    progress.sub(sq_id, sources=new)
    progress.set(sources_total=len(dumped["sources"]), excluded=len(dumped["excluded"]))
    out: dict[str, Any] = {"ok": True, "results": results, "excluded": excluded}
    if not records:
        out["detail"] = "没有检索到文献，可放宽检索式"
    if dumped["full"]:
        out["detail"] = f"来源已达 {MAX_SOURCES} 篇上限，新文献不再收录"
    return out


# ---- findings -------------------------------------------------------------------------------


class Finding(BaseModel):
    claim: str = Field(min_length=2, max_length=300)
    sids: list[str] = Field(min_length=1, max_length=5)
    quote: str = Field(default="", max_length=600)
    population: str = Field(default="", max_length=200)
    effect: str = Field(default="", max_length=300)
    notes: str = Field(default="", max_length=300)


class Findings(BaseModel):
    findings: list[Finding] = Field(default_factory=list, max_length=8)
    gaps: list[str] = Field(default_factory=list, max_length=6)


def check_findings(parsed: Findings, ledger: dict[str, dict[str, Any]]) -> tuple[list[dict], list[dict], list[str]]:
    accepted, rejected, problems = [], [], []
    for item in parsed.findings:
        finding = item.model_dump()
        reasons = verify.check_finding(finding, ledger)
        if reasons:
            rejected.append({**finding, "reasons": reasons})
            problems.extend(f"「{item.claim[:40]}」{reason}" for reason in reasons)
        else:
            accepted.append(finding)
    return accepted, rejected, problems


def json_object(text: str) -> Any:
    """模型回复里的 JSON 对象（允许 ```json 围栏）。"""
    body = (text or "").strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", body, re.DOTALL)
    if fence:
        body = fence.group(1).strip()
    start, end = body.find("{"), body.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("没有找到 JSON 对象")
    return json.loads(body[start:end + 1])


def _validation_text(exc: ValidationError | ValueError) -> str:
    return str(exc)[:300]


# ---- server mode: sub-researcher -------------------------------------------------------------


def _tool(name: str, description: str, properties: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": properties, "required": required,
                       "additionalProperties": False}}}


SUB_TOOLS = [
    _tool("pubmed_search",
          "检索 PubMed。返回来源编号 S#、题录、文献类型、程序判定的证据等级和摘要原文。撤稿文献会被排除并列出。",
          {"query": {"type": "string", "maxLength": 300, "description": "英文检索式，可用布尔式和 MeSH 字段"},
           "max_results": {"type": "integer", "minimum": 1, "maximum": MAX_RESULTS}},
          ["query"]),
    _tool("mesh_lookup", "查 MeSH 主题词（NLM id.nlm.nih.gov），返回规范英文主题词。",
          {"term": {"type": "string", "maxLength": 120}}, ["term"]),
]


def _assistant(text: str, calls: list[dict[str, Any]]) -> dict[str, Any]:
    return {"role": "assistant", "content": text or "", "tool_calls": [
        {"id": str(call["id"]), "type": "function",
         "function": {"name": str(call["name"]), "arguments": json.dumps(call.get("arguments") or {}, ensure_ascii=False)}}
        for call in calls]}


def subquestion_brief(brief: str, sq: dict[str, Any]) -> str:
    return (f"研究简报：{brief}\n\n你的子问题（{sq['id']}）：{sq['text']}\n"
            f"建议检索式：{sq['query']}\n建议 MeSH：{', '.join(sq['mesh']) or '（无）'}")


class SubResearcher:
    def __init__(self, sq: dict[str, Any], brief: str, *, llm: LLMClient, pubmed: PubMedClient, ledger: Ledger,
                 budget: Budget, progress: Progress, cancel: threading.Event) -> None:
        self.sq = sq
        self.brief = brief
        self.llm = llm
        self.pubmed = pubmed
        self.ledger = ledger
        self.budget = budget
        self.progress = progress
        self.cancel = cancel
        self.searches: list[dict[str, Any]] = []
        self.seen: list[str] = []

    def run(self) -> dict[str, Any]:
        sq = self.sq
        self.progress.sub(sq["id"], status="running", detail="检索中")
        system = researcher_prompt()
        history: list[dict[str, Any]] = [{"role": "user", "content": subquestion_brief(self.brief, sq)}]
        rounds = fixes = 0
        status = "failed"
        parsed: Findings | None = None
        accepted: list[dict[str, Any]] = []
        rejected: list[dict[str, Any]] = []
        problems: list[str] = []
        while True:
            if self.cancel.is_set():
                status = "cancelled"
                problems = ["研究已取消"]
                break
            if self.budget.exhausted():
                status = "budget"
                problems.append("token 预算用完，检索提前结束")
                break
            tools = SUB_TOOLS if rounds < MAX_TOOL_ROUNDS else []
            turn = self.llm.complete(system=system, messages=history, tools=tools, max_tokens=2500)
            self.budget.add(turn.get("usage"))
            self.progress.set(tokens=self.budget.used)
            calls = turn.get("tool_calls") or []
            if calls and tools:
                rounds += 1
                history.append(_assistant(str(turn.get("text") or ""), calls))
                for call in calls:
                    result = self._call(str(call["name"]), call.get("arguments"))
                    history.append({"role": "tool", "tool_call_id": str(call["id"]),
                                    "content": json.dumps(result, ensure_ascii=False)})
                continue
            text = str(turn.get("text") or "")
            parsed, accepted, rejected, problems = self._parse(text)
            if not problems:
                status = "done"
                break
            if fixes >= MAX_FIX_ATTEMPTS:
                status = "done" if parsed is not None else "failed"
                break
            fixes += 1
            history.append({"role": "assistant", "content": text})
            history.append({"role": "user", "content": "输出没有通过程序校验：\n- " + "\n- ".join(problems)
                            + "\n请修正后只输出 JSON 对象。"})
        detail = {"done": f"完成 · 发现 {len(accepted)} 条", "budget": "预算用完，提前结束", "cancelled": "已取消",
                  "failed": "失败：" + "；".join(problems)[:160]}[status]
        self.progress.sub(sq["id"], status=status, findings=len(accepted), detail=detail)
        return {"id": sq["id"], "text": sq["text"], "status": status, "findings": accepted, "rejected": rejected,
                "gaps": parsed.gaps if parsed is not None else [],
                "problems": problems if status != "done" else [], "searches": self.searches, "sids": self.seen}

    def _parse(self, text: str) -> tuple[Findings | None, list[dict], list[dict], list[str]]:
        try:
            parsed = Findings.model_validate(json_object(text))
        except (ValueError, ValidationError) as exc:
            return None, [], [], [f"JSON 不合法：{_validation_text(exc)}"]
        accepted, rejected, problems = check_findings(parsed, self.ledger.by_sid())
        return parsed, accepted, rejected, problems

    def _call(self, name: str, arguments: Any) -> dict[str, Any]:
        args = arguments if isinstance(arguments, dict) else {}
        if name == "mesh_lookup":
            term = args.get("term")
            if not isinstance(term, str) or not term.strip():
                return {"ok": False, "detail": "term 需要是非空字符串"}
            try:
                rows = self.pubmed.mesh_lookup(term)
            except PubMedError as exc:
                return {"ok": False, "detail": str(exc)}
            return {"ok": True, "detail": f"{len(rows)} 个主题词", "descriptors": rows}
        if name != "pubmed_search":
            return {"ok": False, "detail": f"没有工具 {name}"}
        query = args.get("query")
        limit = args.get("max_results", 5)
        if not isinstance(query, str) or not query.strip():
            return {"ok": False, "detail": "query 需要是非空字符串"}
        if type(limit) is not int or not 1 <= limit <= MAX_RESULTS:
            return {"ok": False, "detail": f"max_results 需要是 1–{MAX_RESULTS} 的整数"}
        try:
            return run_search(self.pubmed, self.ledger, self.progress, self.sq["id"], query, limit,
                              self.seen, self.searches)
        except PubMedError as exc:
            return {"ok": False, "detail": str(exc)}


# ---- writing ----------------------------------------------------------------------------------


class EvidenceRow(BaseModel):
    claim: str = Field(min_length=2, max_length=300)
    sids: list[str] = Field(min_length=1, max_length=6)
    note: str = Field(default="", max_length=300)


class WriterOutput(BaseModel):
    report: str = Field(min_length=20, max_length=30000)
    evidence: list[EvidenceRow] = Field(default_factory=list, max_length=20)


class FixOutput(BaseModel):
    report: str = Field(min_length=20, max_length=30000)


_PROGRAM_SECTIONS = re.compile(r"^##\s*(证据表|局限与未核实|参考文献)\s*$", re.MULTILINE)


def strip_program_sections(markdown: str) -> str:
    """模型自己写了程序负责的小节时去掉。"""
    match = _PROGRAM_SECTIONS.search(markdown)
    return markdown[: match.start()].rstrip() if match else markdown.strip()


def writer_input(plan: dict[str, Any], extracts: dict[str, Any], sources: list[dict[str, Any]]) -> str:
    lines = [f"研究简报：{plan['brief']}", "", "来源台账（sid · 等级 · 年份 · 期刊 · 标题 · 文献类型）："]
    for row in sources:
        lines.append(f"- {row['sid']} · {row['level']} · {row['year']} · {row['journal']} · {row['title']} · "
                     f"{', '.join(row['pub_types'])}")
    lines.append("")
    for sq in extracts["subquestions"]:
        lines.append(f"### 子问题 {sq['id']}：{sq['text']}（状态：{sq['status']}）")
        for item in sq["findings"]:
            lines.append(json.dumps({key: item[key] for key in ("claim", "sids", "quote", "population", "effect", "notes")},
                                    ensure_ascii=False))
        lines += [f"缺口：{gap}" for gap in sq["gaps"]]
        if not sq["findings"]:
            lines.append("（没有通过核验的发现）")
    return "\n".join(lines)


def fix_request(body: str, issues: list[verify.Issue], sources: list[dict[str, Any]]) -> str:
    listing = "\n".join(f"- 「{issue.sentence.text}」：{'；'.join(issue.reasons)}" for issue in issues)
    allowed = "\n".join(f"- {row['sid']}：{row['title']}" for row in sources)
    return f"台账来源：\n{allowed}\n\n未通过的句子：\n{listing}\n\n报告：\n{body}"


def _model_json(llm: LLMClient, system: str, user: str, model: type[BaseModel],
                max_tokens: int) -> tuple[BaseModel | None, str, int]:
    """调用一次，不合法时带着校验错误重试一次。返回 (输出, 错误, token)。"""
    history: list[dict[str, Any]] = [{"role": "user", "content": user}]
    tokens = 0
    error = ""
    for _attempt in range(2):
        turn = llm.complete(system=system, messages=history, tools=[], max_tokens=max_tokens)
        tokens += int((turn.get("usage") or {}).get("total_tokens") or 0)
        text = str(turn.get("text") or "")
        try:
            return model.model_validate(json_object(text)), "", tokens
        except (ValueError, ValidationError) as exc:
            error = _validation_text(exc)
            history.append({"role": "assistant", "content": text})
            history.append({"role": "user", "content": f"输出不合法：{error}。请只输出要求的 JSON 对象。"})
    return None, error, tokens


def _issue_rows(issues: list[verify.Issue]) -> list[dict[str, Any]]:
    return [{"sentence": issue.sentence.text[:300], "section": issue.sentence.section, "reasons": issue.reasons}
            for issue in issues]


def empty_body(extracts: dict[str, Any]) -> str:
    return ("## 结论摘要\n\n未检索到能通过核验的 PubMed 证据，本次不给出结论。\n\n## 各子问题证据\n\n"
            + "\n".join(f"- {sq['id']}：{sq['text']} —— 未检索到相关文献。" for sq in extracts["subquestions"]))


def evidence_rows(evidence: list[EvidenceRow], ledger: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for row in evidence:
        sids = [sid for sid in row.sids if sid in ledger]
        rows.append({"claim": row.claim, "sids": sids,
                     "level": grading.best_level([ledger[sid]["level"] for sid in sids]),
                     "note": row.note, "verified": bool(sids),
                     "dropped": [sid for sid in row.sids if sid not in ledger]})
    return rows


def save_draft(folder: RunFolder, *, body: str, rows: list[dict[str, Any]], first: list[verify.Issue],
               final: list[verify.Issue], revised: bool, fix_error: str, tokens: int) -> None:
    folder.write("draft.json", {"body": verify.mark_unverified(body, final) if final else body, "rows": rows,
                                "first_issues": _issue_rows(first), "final_issues": _issue_rows(final),
                                "revised": revised, "fix_error": fix_error, "tokens": tokens})


def step_write(folder: RunFolder, llm: LLMClient, progress: Progress) -> None:
    progress.set(stage="write")
    plan = folder.read("plan.json")
    extracts = folder.read("extracts.json")
    sources = folder.read("sources.json")["sources"]
    ledger = {row["sid"]: row for row in sources}
    tokens = int(extracts["tokens"])
    if not any(sq["findings"] for sq in extracts["subquestions"]):
        save_draft(folder, body=empty_body(extracts), rows=[], first=[], final=[], revised=False, fix_error="",
                   tokens=tokens)
        return
    written, error, used = _model_json(llm, _prompt("writer"), writer_input(plan, extracts, sources), WriterOutput,
                                       WRITER_MAX_TOKENS)
    tokens += used
    if written is None:
        raise PluginError(f"撰写结果不是合法 JSON：{error}")
    assert isinstance(written, WriterOutput)
    body = strip_program_sections(written.report)
    first = verify.verify_report(body, ledger)
    progress.set(stage="verify", tokens=tokens)
    final, revised, fix_error = first, False, ""
    if first:
        fixed, fix_error, used = _model_json(llm, _prompt("fixer"), fix_request(body, first, sources), FixOutput,
                                             WRITER_MAX_TOKENS)
        tokens += used
        if fixed is not None:
            assert isinstance(fixed, FixOutput)
            body = strip_program_sections(fixed.report)
            final = verify.verify_report(body, ledger)
            revised = True
    save_draft(folder, body=body, rows=evidence_rows(written.evidence, ledger), first=first, final=final,
               revised=revised, fix_error=fix_error, tokens=tokens)


# ---- report -----------------------------------------------------------------------------------


def _cell(text: str) -> str:
    return " ".join(str(text).split()).replace("|", "／")


def _reference(row: dict[str, Any]) -> str:
    parts = [f"{row['sid']}.", row["authors"] + "." if row["authors"] else "", row["title"],
             f"*{row['journal']}*." if row["journal"] else "", f"{row['year']}." if row["year"] else "",
             f"PMID: {row['pmid']}.", f"DOI: {row['doi']}." if row["doi"] else "", row["url"],
             f"〔{row['level']} · {grading.LEVEL_LABELS[row['level']]}〕"]
    return " ".join(part for part in parts if part)


def compose_report(plan: dict[str, Any], extracts: dict[str, Any], sources_doc: dict[str, Any],
                   draft: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    """最终 Markdown：标题、核验后的正文、证据表、局限与未核实、参考文献。"""
    ledger = {row["sid"]: row for row in sources_doc["sources"]}
    body, rows = draft["body"], draft["rows"]
    cited = verify.cited_sids(body)
    for row in rows:
        cited += [sid for sid in row["sids"] if sid not in cited]
    cited = [sid for sid in cited if sid in ledger]
    searches = [item for sq in extracts["subquestions"] for item in sq["searches"]]
    header = [f"# {plan['title']}", "",
              f"> 深度研究报告 · {datetime.now():%Y-%m-%d} · 来源：仅 PubMed（检索 {len(searches)} 次，"
              f"收录 {len(ledger)} 篇，引用 {len(cited)} 篇，排除撤稿 {len(sources_doc['excluded'])} 篇）。"
              "证据等级由程序按文献类型判定（A–D / U），不等同 GRADE。"]
    if extracts["budget_stopped"]:
        header += ["", "> **检索因 token 预算提前结束**，以下内容只基于已检索到的资料。"]
    table = ["## 证据表", ""]
    if rows:
        table += ["| # | 主要结论 | 等级 | 来源 | 备注 |", "|---|---|---|---|---|"]
        for index, row in enumerate(rows, 1):
            claim = row["claim"] + ("" if row["verified"] else verify.UNVERIFIED)
            table.append(f"| {index} | {_cell(claim)} | {row['level']} | {' '.join(row['sids']) or '—'} | "
                         f"{_cell(row['note']) or '—'} |")
        table += ["", "等级：" + "；".join(f"{key} = {value}" for key, value in grading.LEVEL_LABELS.items()) + "。"]
    else:
        table.append("没有可列入证据表的结论。")
    limits = ["## 局限与未核实", "", f"- {NO_WEB_NOTE}"]
    for sq in extracts["subquestions"]:
        if sq["status"] == "failed":
            limits.append(f"- 子问题 {sq['id']}（{sq['text']}）未完成：{'；'.join(sq['problems'])[:200]}")
        elif sq["status"] == "budget":
            limits.append(f"- 子问题 {sq['id']}（{sq['text']}）因预算提前结束。")
        limits += [f"- 证据缺口（{sq['id']}）：{gap}" for gap in sq["gaps"]]
        if sq["rejected"]:
            limits.append(f"- 子问题 {sq['id']} 有 {len(sq['rejected'])} 条发现的引语或来源未通过核验，已舍弃。")
    limits += [f"- PubMed 检索出错（{item['query'][:80]}）：{item['error']}" for item in searches if item["error"]]
    limits += [f"- 已排除撤稿文献：PMID {item['pmid']} {item['title']}" for item in sources_doc["excluded"]]
    if sources_doc["full"]:
        limits.append(f"- 来源达到 {MAX_SOURCES} 篇上限，之后检索到的文献没有收录。")
    limits += [f"- 证据表「{row['claim'][:40]}」引用了不存在的来源 {'、'.join(row['dropped'])}，已移除。"
               for row in rows if row["dropped"]]
    if draft["fix_error"]:
        limits.append(f"- 修订输出不合法，未采用：{draft['fix_error'][:160]}")
    if draft["final_issues"]:
        limits.append(f"- 以下 {len(draft['final_issues'])} 句经一次修订后仍未通过核验，已在正文标注{verify.UNVERIFIED}：")
        limits += [f"  - 「{issue['sentence'][:120]}」——{'；'.join(issue['reasons'])}" for issue in draft["final_issues"]]
    else:
        limits.append("- 引用核验：正文所有事实句的来源编号与英文引语均通过程序核验"
                      f"{'（经一次修订）' if draft['revised'] else ''}。")
    references = ["## 参考文献", ""] + [_reference(ledger[sid]) + "  " for sid in cited]
    uncited = len(ledger) - len(cited)
    if uncited > 0:
        references += ["", f"另有 {uncited} 篇检索到但未被引用的文献，见运行目录 sources.json。"]
    markdown = "\n".join([*header, "", body, "", *table, "", *limits, "", *references]) + "\n"
    return markdown, [ledger[sid] for sid in cited]


def _summary_section(body: str) -> str:
    match = re.search(r"^##\s*结论摘要\s*$(.*?)(?=^##\s|\Z)", body, re.MULTILINE | re.DOTALL)
    return (match.group(1) if match else body[:1200]).strip()


def step_publish(folder: RunFolder, sink: Sink, progress: Progress) -> dict[str, Any]:
    progress.set(stage="publish")
    plan = folder.read("plan.json")
    extracts = folder.read("extracts.json")
    sources_doc = folder.read("sources.json")
    draft = folder.read("draft.json")
    markdown, cited = compose_report(plan, extracts, sources_doc, draft)
    (folder.path / "report.md").write_text(markdown, encoding="utf-8")
    saved = sink.save_report(plan["title"], markdown, f"deep_research:{plan['flow_id']}")
    done = sum(1 for sq in extracts["subquestions"] if sq["status"] == "done")
    unverified = len(draft["final_issues"])
    summary = [
        f"深度研究完成：{plan['title']}", "", _summary_section(draft["body"]), "",
        f"子问题完成 {done}/{len(extracts['subquestions'])}；PubMed 收录 {len(sources_doc['sources'])} 篇、"
        f"引用 {len(cited)} 篇、排除撤稿 {len(sources_doc['excluded'])} 篇。"
        + (f"有 {unverified} 句未通过引用核验，已标注{verify.UNVERIFIED}。" if unverified else "引用核验全部通过。")
        + ("检索因预算提前结束。" if extracts["budget_stopped"] else ""),
        "只检索了 PubMed，局限见报告「局限与未核实」一节。",
    ]
    result = {
        "title": plan["title"],
        "summary": "\n".join(summary),
        "rows": [{key: row[key] for key in ("claim", "level", "sids", "note")} for row in draft["rows"]],
        "sources": [{key: row[key] for key in ("sid", "title", "authors", "year", "journal", "pmid", "doi", "url",
                                                "level", "pub_types")} for row in cited],
        "report": saved,
        "unverified": unverified,
        "subquestions_done": done,
        "subquestions_total": len(extracts["subquestions"]),
    }
    folder.write("result.json", result)
    progress.set(stage="done", status="succeeded", tokens=int(draft["tokens"]))
    return result


# ---- runners --------------------------------------------------------------------------------


class _RunnerBase:
    mode = ""

    def __init__(self, root: Path, sink: Sink, pubmed: PubMedClient) -> None:
        self.root = Path(root)
        self.sink = sink
        self.pubmed = pubmed

    def folder(self, run_id: str) -> RunFolder:
        folder = RunFolder(self.root, run_id)
        if not folder.exists():
            raise PluginError(f"找不到研究 {run_id}。")
        return folder

    def status(self, run_id: str) -> dict[str, Any]:
        return self.folder(run_id).read("progress.json")

    def result(self, run_id: str) -> dict[str, Any] | None:
        return self.folder(run_id).read_optional("result.json")

    def report_markdown(self, run_id: str) -> str:
        path = self.folder(run_id).path / "report.md"
        if not path.is_file():
            raise PluginError("报告还没有生成。")
        return path.read_text(encoding="utf-8")


class ThreadRunner(_RunnerBase):
    """server 模式：本进程后台线程执行（需要 LLMClient）。进程退出时未完成的研究会中断。"""

    mode = "server"

    def __init__(self, root: Path, sink: Sink, pubmed: PubMedClient, llm: LLMClient) -> None:
        super().__init__(root, sink, pubmed)
        self.llm = llm
        self._cancel: dict[str, threading.Event] = {}
        self._threads: dict[str, threading.Thread] = {}

    def submit(self, flow_id: str, plan: dict[str, Any]) -> dict[str, Any]:
        folder = new_run(self.root, flow_id, plan, self.mode)
        cancel = threading.Event()
        self._cancel[folder.run_id] = cancel
        thread = threading.Thread(target=self._run, args=(folder, cancel), name=f"research-{folder.run_id}", daemon=True)
        self._threads[folder.run_id] = thread
        thread.start()
        return {"run_id": folder.run_id, "mode": self.mode}

    def join(self, run_id: str, timeout: float | None = None) -> None:
        self._threads[run_id].join(timeout)

    def cancel(self, run_id: str) -> None:
        self.folder(run_id)
        event = self._cancel.get(run_id)
        if event is None:
            raise PluginError("这个研究不在本进程里运行，无法取消。")
        event.set()

    def _run(self, folder: RunFolder, cancel: threading.Event) -> None:
        progress = Progress(folder)
        progress.set(status="running")
        # 后台线程是这里唯一的错误边界：任何异常都记成 failed（带原因），不吞掉、不重试。
        try:
            self._steps(folder, progress, cancel)
        except Exception as exc:  # noqa: BLE001 - 线程边界，失败原因写入 progress.json
            progress.set(status="failed", error=f"{type(exc).__name__}: {str(exc)[:300]}")

    def _steps(self, folder: RunFolder, progress: Progress, cancel: threading.Event) -> None:
        plan = folder.read("plan.json")
        ledger = Ledger()
        budget = Budget(MAX_TOKENS_TOTAL)
        workers = [SubResearcher(sq, plan["brief"], llm=self.llm, pubmed=self.pubmed, ledger=ledger, budget=budget,
                                 progress=progress, cancel=cancel) for sq in plan["subquestions"]]
        with ThreadPoolExecutor(max_workers=MAX_PARALLEL, thread_name_prefix="research") as pool:
            extracts = list(pool.map(lambda worker: worker.run(), workers))
        folder.write("sources.json", ledger.dump())
        folder.write("extracts.json", {"subquestions": extracts, "tokens": budget.used, "budget_stopped": budget.stopped})
        if cancel.is_set():
            progress.set(status="cancelled")
            return
        progress.set(stage="write", tokens=budget.used, budget_stopped=budget.stopped)
        step_write(folder, self.llm, progress)
        if cancel.is_set():
            progress.set(status="cancelled")
            return
        step_publish(folder, self.sink, progress)


class HostRunner(_RunnerBase):
    """host 模式：宿主 agent 逐步调用工具完成研究；程序负责台账、核验和报告拼装。"""

    mode = "host"

    def __init__(self, root: Path, sink: Sink, pubmed: PubMedClient) -> None:
        super().__init__(root, sink, pubmed)
        self._lock = threading.Lock()

    def submit(self, flow_id: str, plan: dict[str, Any]) -> dict[str, Any]:
        folder = new_run(self.root, flow_id, plan, self.mode)
        folder.write("extracts.json", {"subquestions": [
            {"id": sq["id"], "text": sq["text"], "status": "pending", "findings": [], "rejected": [], "gaps": [],
             "problems": [], "searches": [], "sids": []} for sq in plan["subquestions"]],
            "tokens": 0, "budget_stopped": False})
        return {"run_id": folder.run_id, "mode": self.mode}

    def cancel(self, run_id: str) -> None:
        progress = Progress(self.folder(run_id))
        if progress.data["status"] not in TERMINAL:
            progress.set(status="cancelled")

    def _open(self, run_id: str, qid: str | None = None) -> tuple[RunFolder, Progress, dict[str, Any], dict | None]:
        folder = self.folder(run_id)
        progress = Progress(folder)
        if progress.data["mode"] != self.mode:
            raise PluginError("这个研究由服务端执行，不能用宿主工具推进。")
        if progress.data["status"] in TERMINAL:
            raise PluginError(f"研究已经结束（{progress.data['status']}）。")
        extracts = folder.read("extracts.json")
        sq = None
        if qid is not None:
            sq = next((row for row in extracts["subquestions"] if row["id"] == qid), None)
            if sq is None:
                raise PluginError(f"没有子问题 {qid}。可用：{'、'.join(row['id'] for row in extracts['subquestions'])}")
        return folder, progress, extracts, sq

    def search(self, run_id: str, qid: str, query: str, max_results: int = 5) -> dict[str, Any]:
        if not isinstance(query, str) or not query.strip():
            raise PluginError("query 需要是非空字符串。")
        if type(max_results) is not int or not 1 <= max_results <= MAX_RESULTS:
            raise PluginError(f"max_results 需要是 1–{MAX_RESULTS} 的整数。")
        with self._lock:
            folder, progress, extracts, sq = self._open(run_id, qid)
            assert sq is not None
            if sq["status"] == "pending":
                sq["status"] = "running"
                progress.sub(qid, status="running")
            ledger = Ledger(folder.read("sources.json"))
            try:
                return run_search(self.pubmed, ledger, progress, qid, query, max_results, sq["sids"], sq["searches"])
            finally:
                folder.write("sources.json", ledger.dump())
                folder.write("extracts.json", extracts)

    def submit_findings(self, run_id: str, qid: str, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            parsed = Findings.model_validate(payload)
        except ValidationError as exc:
            raise PluginError(f"findings 不合法：{_validation_text(exc)}") from exc
        with self._lock:
            folder, progress, extracts, sq = self._open(run_id, qid)
            assert sq is not None
            prow = next(item for item in progress.data["subquestions"] if item["id"] == qid)
            if prow["submissions"] > MAX_FIX_ATTEMPTS:
                raise PluginError(f"子问题 {qid} 已提交 {MAX_FIX_ATTEMPTS + 1} 次，不能再改。")
            ledger = {src["sid"]: src for src in folder.read("sources.json")["sources"]}
            accepted, rejected, problems = check_findings(parsed, ledger)
            sq.update(status="done", findings=accepted, rejected=rejected, gaps=list(parsed.gaps), problems=[])
            folder.write("extracts.json", extracts)
            progress.sub(qid, status="done", submissions=1, findings=len(accepted),
                         detail=f"完成 · 发现 {len(accepted)} 条")
            prow = next(item for item in progress.data["subquestions"] if item["id"] == qid)
            left = MAX_FIX_ATTEMPTS + 1 - prow["submissions"]
            pending = [item["id"] for item in extracts["subquestions"] if item["status"] != "done"]
        return {"ok": True, "accepted": len(accepted), "rejected": rejected, "problems": problems,
                "resubmissions_left": left, "pending_subquestions": pending,
                "detail": ("全部通过核验。" if not problems else
                           f"{len(rejected)} 条未通过核验已舍弃；可修正后重新提交整个子问题（还可 {left} 次）。")}

    def write(self, run_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        """提交报告正文和证据表。第一次有未通过核验的句子时返回问题清单，允许修订一次；之后直接发布。"""
        try:
            written = WriterOutput.model_validate(payload)
        except ValidationError as exc:
            raise PluginError(f"报告不合法：{_validation_text(exc)}") from exc
        with self._lock:
            folder, progress, extracts, _sq = self._open(run_id)
            pending = [item["id"] for item in extracts["subquestions"] if item["status"] != "done"]
            if pending:
                raise PluginError(f"还有子问题没有提交发现：{'、'.join(pending)}。没有证据的子问题也要提交（findings 为空，写 gaps）。")
            sources = folder.read("sources.json")["sources"]
            ledger = {row["sid"]: row for row in sources}
            attempts = int(progress.data["write_attempts"])
            has_findings = any(sq["findings"] for sq in extracts["subquestions"])
            rows: list[dict[str, Any]] = []
            first_rows: list[dict[str, Any]] = []
            final: list[verify.Issue] = []
            body = empty_body(extracts)
            if has_findings:
                body = strip_program_sections(written.report)
                rows = evidence_rows(written.evidence, ledger)
                final = verify.verify_report(body, ledger)
                if final and attempts == 0:
                    progress.set(stage="verify", write_attempts=1, first_issues=_issue_rows(final))
                    return {"ok": False, "needs_fix": True, "issues": _issue_rows(final),
                            "instructions": _prompt("fixer"),
                            "detail": f"{len(final)} 句没有通过引用核验。只修改这些句子后再调用一次 "
                                      "deep_research_write（报告和证据表都要完整提交）。"}
                first_rows = progress.data.get("first_issues", [])
            folder.write("draft.json", {
                "body": verify.mark_unverified(body, final) if final else body, "rows": rows,
                "first_issues": first_rows, "final_issues": _issue_rows(final), "revised": attempts > 0,
                "fix_error": "", "tokens": 0})
            progress.set(write_attempts=attempts + 1)
            result = step_publish(folder, self.sink, progress)
        return {"ok": True, "result": result, "detail": "报告已发布。回到对话里调用 deep_research_status 交付结果。"}
