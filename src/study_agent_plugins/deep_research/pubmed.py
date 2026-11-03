"""PubMed（NCBI E-utilities）与 NLM MeSH 查询客户端。

- 只访问 ``eutils.ncbi.nlm.nih.gov`` 和 ``id.nlm.nih.gov``；每次请求前做 SSRF 检查，
  并在请求期间激活公网解析钉死（见 :mod:`.net`）。
- 拒绝重定向，响应体限 1 MB，XML 拒绝 ``<!ENTITY``。
- 节流：没有 API key 时每秒 3 次，有 key 时每秒 10 次。
- 失败抛 :class:`PubMedError`（中文原因，不含 API key）；不会退回到其它搜索引擎。
"""

from __future__ import annotations

import html
import json
import re
import threading
import time
from typing import Any, Callable
from urllib.parse import urlsplit
from xml.etree import ElementTree

import requests

from study_agent_plugins import __version__
from study_agent_plugins.deep_research import net
from study_agent_plugins.errors import PluginError

EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
MESH_URL = "https://id.nlm.nih.gov/mesh/lookup/descriptor"
_ALLOWED_HOSTS = {"eutils.ncbi.nlm.nih.gov", "id.nlm.nih.gov"}
USER_AGENT = f"study-agent-plugins/{__version__}"
ABSTRACT_LIMIT = 4000
MAX_RESULTS = 8
MAX_QUERY = 300
_MAX_BYTES = 1_000_000
_TIMEOUT = (4.0, 12.0)
_MESH_ID = re.compile(r"/mesh/(D\d{6,9})$")
_YEAR = re.compile(r"(?:19|20)\d{2}")
_SPACE = re.compile(r"\s+")
RETRACTED_TYPES = {"Retracted Publication", "Retraction of Publication"}


class PubMedError(PluginError):
    """PubMed / MeSH 请求失败。"""


# ---- XML helpers ------------------------------------------------------------------------------


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _children(node: ElementTree.Element, name: str) -> list[ElementTree.Element]:
    return [child for child in list(node) if _local(child.tag) == name]


def _first(node: ElementTree.Element | None, name: str) -> ElementTree.Element | None:
    if node is None:
        return None
    found = _children(node, name)
    return found[0] if found else None


def _text(node: ElementTree.Element | None) -> str:
    if node is None:
        return ""
    return _SPACE.sub(" ", "".join(node.itertext())).strip()


def _plain(value: str, limit: int) -> str:
    return html.unescape(_SPACE.sub(" ", value or "").strip())[:limit].strip()


def _year_of(value: str) -> str:
    match = _YEAR.search(value or "")
    return match.group(0) if match else ""


def _doi_of(value: str) -> str:
    text = re.sub(r"(?i)^https?://(?:dx\.)?doi\.org/", "", (value or "").strip())
    text = re.sub(r"(?i)^doi:\s*", "", text).strip()
    if not text or len(text) > 200 or any(ch.isspace() for ch in text) or not text.lower().startswith("10."):
        return ""
    return text


def _author_line(names: list[str]) -> str:
    cleaned = [name for name in (_plain(item, 80) for item in names) if name]
    return ", ".join(cleaned[:6]) + " 等" if len(cleaned) > 6 else ", ".join(cleaned)


def _author_names(author_list: ElementTree.Element | None) -> str:
    if author_list is None:
        return ""
    names: list[str] = []
    for node in _children(author_list, "Author"):
        collective = _text(_first(node, "CollectiveName"))
        if collective:
            names.append(collective)
            continue
        last = _text(_first(node, "LastName"))
        fore = _text(_first(node, "ForeName")) or _text(_first(node, "Initials"))
        if last:
            names.append(f"{last} {fore}" if fore else last)
    return _author_line(names)


def _pub_year(article_body: ElementTree.Element) -> str:
    pubdate = _first(_first(_first(article_body, "Journal"), "JournalIssue"), "PubDate")
    if pubdate is None:
        return ""
    return (_year_of(_text(_first(pubdate, "Year"))) or _year_of(_text(_first(pubdate, "MedlineDate")))
            or _year_of(_text(pubdate)))


def _doi_from(article: ElementTree.Element, article_body: ElementTree.Element) -> str:
    for node in _children(article_body, "ELocationID"):
        if (node.attrib.get("EIdType") or "").lower() == "doi" and _doi_of(_text(node)):
            return _doi_of(_text(node))
    id_list = _first(_first(article, "PubmedData"), "ArticleIdList")
    for node in _children(id_list, "ArticleId") if id_list is not None else []:
        if (node.attrib.get("IdType") or "").lower() == "doi" and _doi_of(_text(node)):
            return _doi_of(_text(node))
    return ""


def _list_texts(node: ElementTree.Element, list_name: str, item_name: str) -> list[str]:
    holder = _first(node, list_name)
    return [] if holder is None else [_text(item) for item in _children(holder, item_name) if _text(item)]


def _mesh_terms(medline: ElementTree.Element) -> list[str]:
    holder = _first(medline, "MeshHeadingList")
    if holder is None:
        return []
    terms = [_text(_first(heading, "DescriptorName")) for heading in _children(holder, "MeshHeading")]
    return [term for term in terms if term][:20]


def _retraction_notice(medline: ElementTree.Element) -> bool:
    holder = _first(medline, "CommentsCorrectionsList")
    return holder is not None and any(
        node.attrib.get("RefType") == "RetractionIn" for node in _children(holder, "CommentsCorrections"))


def _full_abstract(article_body: ElementTree.Element) -> str:
    abstract = _first(article_body, "Abstract")
    if abstract is None:
        return ""
    parts = []
    for node in _children(abstract, "AbstractText"):
        text = _text(node)
        if text:
            label = node.attrib.get("Label") or ""
            parts.append(f"{label}: {text}" if label else text)
    return _plain(" ".join(parts), ABSTRACT_LIMIT)


def parse_records(body: bytes) -> list[dict[str, Any]]:
    """EFetch XML → 记录列表（保持 PubMed 返回的顺序）。"""
    if b"<!ENTITY" in body.upper().replace(b" ", b"").replace(b"\t", b""):
        raise PubMedError("PubMed 返回的 XML 含实体声明，已拒绝解析。")
    try:
        root = ElementTree.fromstring(body)
    except ElementTree.ParseError as exc:
        raise PubMedError("PubMed 返回的 XML 无法解析。") from exc
    articles = [root] if _local(root.tag) == "PubmedArticle" else _children(root, "PubmedArticle")
    records = []
    for article in articles:
        medline = _first(article, "MedlineCitation")
        article_body = _first(medline, "Article")
        if medline is None or article_body is None:
            continue
        pmid = _text(_first(medline, "PMID"))
        title = _plain(_text(_first(article_body, "ArticleTitle")), 300)
        if not pmid.isdigit() or not title:
            continue
        pub_types = _list_texts(article_body, "PublicationTypeList", "PublicationType")
        records.append({
            "pmid": pmid,
            "doi": _doi_from(article, article_body),
            "url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
            "title": title,
            "authors": _author_names(_first(article_body, "AuthorList")),
            "year": _pub_year(article_body),
            "journal": _plain(_text(_first(_first(article_body, "Journal"), "Title")), 160),
            "pub_types": pub_types,
            "mesh": _mesh_terms(medline),
            "abstract": _full_abstract(article_body),
            "retracted": bool(RETRACTED_TYPES & set(pub_types)) or _retraction_notice(medline),
        })
    return records


def _json(body: bytes) -> Any:
    try:
        return json.loads(body.decode("utf-8", errors="replace"))
    except json.JSONDecodeError as exc:
        raise PubMedError("文献检索返回的不是 JSON。") from exc


# ---- client -----------------------------------------------------------------------------------


class PubMedClient:
    def __init__(
        self,
        *,
        api_key: str = "",
        email: str = "",
        resolve_pin: str = "",
        session: requests.Session | None = None,
        resolver: Callable[[str], list] | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.api_key = api_key.strip()
        self.email = email.strip()
        self.resolve_pin = resolve_pin
        self.session = session or requests.Session()
        self.resolver = resolver
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._last: float | None = None

    @property
    def min_interval(self) -> float:
        return 0.11 if self.api_key else 0.34

    def _throttle(self) -> None:
        with self._lock:
            if self._last is not None:
                wait = self.min_interval - (self._clock() - self._last)
                if wait > 0:
                    self._sleep(wait)
            self._last = self._clock()

    def _params(self) -> dict[str, str]:
        params = {"tool": "study_agent_plugins", "db": "pubmed"}
        if self.email and "@" in self.email and len(self.email) <= 120 and " " not in self.email:
            params["email"] = self.email
        if self.api_key:
            params["api_key"] = self.api_key
        return params

    def _get(self, url: str, params: dict[str, str], accept: str) -> bytes:
        host = (urlsplit(url).hostname or "").lower()
        if host not in _ALLOWED_HOSTS:
            raise PubMedError("该地址不能访问。")
        reason = net.ssrf_block_reason(url, self.resolve_pin, resolver=self.resolver)
        if reason:
            raise PubMedError(f"文献检索被拦截：{reason}")
        self._throttle()
        with net.armed_pin(host, self.resolve_pin):
            try:
                response = self.session.get(url, params=params, timeout=_TIMEOUT, allow_redirects=False,
                                            stream=True, headers={"User-Agent": USER_AGENT, "Accept": accept})
            except requests.exceptions.RequestException as exc:
                raise PubMedError(f"文献检索暂时不可用（{type(exc).__name__}）。") from exc
        try:
            if response.status_code != 200:
                raise PubMedError(f"文献检索暂时不可用（HTTP {response.status_code}）。")
            body = net.read_limited(response, _MAX_BYTES)
        finally:
            response.close()
        if body is None:
            raise PubMedError("文献检索返回内容过大。")
        return body

    def search(self, query: str, retmax: int = 5) -> list[dict[str, Any]]:
        """ESearch + EFetch：返回带摘要、发表类型、MeSH、撤稿标记的记录。"""
        text = _SPACE.sub(" ", query.strip())[:MAX_QUERY]
        if not text:
            raise PubMedError("检索式不能为空。")
        params = self._params()
        body = self._get(f"{EUTILS}/esearch.fcgi",
                         {**params, "term": text, "retmode": "json",
                          "retmax": str(max(1, min(retmax, MAX_RESULTS))), "sort": "relevance"},
                         "application/json")
        data = _json(body)
        if not isinstance(data, dict):
            raise PubMedError("PubMed 检索返回格式异常。")
        ids = [str(item) for item in data.get("esearchresult", {}).get("idlist", []) if str(item).isdigit()]
        if not ids:
            return []
        fetched = self._get(f"{EUTILS}/efetch.fcgi",
                            {**params, "id": ",".join(ids), "retmode": "xml", "rettype": "abstract"},
                            "application/xml, text/xml;q=0.9")
        return parse_records(fetched)

    def mesh_lookup(self, term: str, match: str = "contains") -> list[dict[str, str]]:
        """NLM MeSH 主题词查询：``[{"id": "D006333", "label": "Heart Failure"}]``。"""
        if match not in {"exact", "contains", "startswith"}:
            raise PubMedError("match 只能是 exact / contains / startswith。")
        body = self._get(MESH_URL, {"label": term.strip()[:120], "match": match, "limit": "5"}, "application/json")
        rows = []
        data = _json(body)
        if not isinstance(data, list):
            raise PubMedError("MeSH 查询返回格式异常。")
        for item in data:
            if not isinstance(item, dict):
                continue
            found = _MESH_ID.search(str(item.get("resource") or ""))
            if found and item.get("label"):
                rows.append({"id": found.group(1), "label": str(item["label"])[:120]})
        return rows
