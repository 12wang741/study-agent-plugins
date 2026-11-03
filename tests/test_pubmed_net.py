"""PubMed 客户端与 SSRF 防护：全部用假 session / 假解析器，不联网。"""

from __future__ import annotations

import ipaddress
import json

import pytest

from conftest import FIXTURES
from study_agent_plugins.deep_research import net
from study_agent_plugins.deep_research.pubmed import PubMedClient, PubMedError, parse_records

PUBLIC = [ipaddress.ip_address("130.14.29.110")]


class FakeResponse:
    def __init__(self, body: bytes, status: int = 200, headers: dict | None = None) -> None:
        self.body, self.status_code, self.headers, self.closed = body, status, headers or {}, False

    def iter_content(self, chunk_size: int = 8192):
        for i in range(0, len(self.body), chunk_size):
            yield self.body[i:i + chunk_size]

    def close(self) -> None:
        self.closed = True


class FakeSession:
    def __init__(self, responses: list[FakeResponse]) -> None:
        self.responses, self.calls = responses, []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.responses.pop(0)


def client(responses, **kwargs) -> tuple[PubMedClient, FakeSession]:
    session = FakeSession(responses)
    return PubMedClient(session=session, resolver=lambda host: PUBLIC, sleep=lambda s: None, **kwargs), session


def test_parse_records_fixture():
    rows = parse_records((FIXTURES / "efetch.xml").read_bytes())
    assert [r["pmid"] for r in rows] == ["11111111", "22222222"]
    first, second = rows
    assert first["doi"] == "10.1000/test.1" and first["year"] == "2021" and first["journal"] == "The Lancet"
    assert first["pub_types"] == ["Meta-Analysis"] and first["mesh"] == ["Heart Failure"]
    assert "30%" in first["abstract"] and first["retracted"] is False
    assert second["retracted"] is True


def test_entity_declaration_rejected():
    evil = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><PubmedArticleSet/>'
    with pytest.raises(PubMedError, match="实体声明"):
        parse_records(evil)
    with pytest.raises(PubMedError, match="无法解析"):
        parse_records(b"<not xml")


def test_search_esearch_then_efetch():
    esearch = FakeResponse(json.dumps({"esearchresult": {"idlist": ["11111111", "22222222"]}}).encode())
    efetch = FakeResponse((FIXTURES / "efetch.xml").read_bytes())
    pubmed, session = client([esearch, efetch], api_key="k")
    rows = pubmed.search("  SGLT2   heart failure ", retmax=50)
    assert len(rows) == 2
    (url1, kw1), (url2, kw2) = session.calls
    assert url1.endswith("/esearch.fcgi") and kw1["params"]["term"] == "SGLT2 heart failure"
    assert kw1["params"]["retmax"] == "8" and kw1["params"]["api_key"] == "k"
    assert kw1["allow_redirects"] is False and kw1["stream"] is True
    assert kw2["params"]["id"] == "11111111,22222222"
    assert esearch.closed and efetch.closed


def test_search_errors():
    pubmed, _ = client([FakeResponse(b"", status=503)])
    with pytest.raises(PubMedError, match="HTTP 503"):
        pubmed.search("x")
    pubmed, _ = client([FakeResponse(b"x", headers={"Content-Length": str(10**8)})])
    with pytest.raises(PubMedError, match="过大"):
        pubmed.search("x")
    pubmed, _ = client([FakeResponse(b"<html>")])
    with pytest.raises(PubMedError, match="不是 JSON"):
        pubmed.search("x")
    pubmed, _ = client([FakeResponse(json.dumps({"esearchresult": {"idlist": []}}).encode())])
    assert pubmed.search("x") == []
    with pytest.raises(PubMedError, match="不能为空"):
        pubmed.search("   ")


def test_mesh_lookup():
    body = json.dumps([{"resource": "http://id.nlm.nih.gov/mesh/D006333", "label": "Heart Failure"}, "junk"]).encode()
    pubmed, _ = client([FakeResponse(body)])
    assert pubmed.mesh_lookup("heart failure") == [{"id": "D006333", "label": "Heart Failure"}]
    with pytest.raises(PubMedError, match="match"):
        pubmed.mesh_lookup("x", match="regex")


def test_fake_ip_resolution_blocks_before_connect():
    session = FakeSession([])
    pubmed = PubMedClient(session=session, resolver=lambda host: [ipaddress.ip_address("198.18.0.5")])
    with pytest.raises(PubMedError, match="假 IP"):
        pubmed.search("x")
    assert session.calls == []


def test_public_pin_bypasses_fake_dns():
    esearch = FakeResponse(json.dumps({"esearchresult": {"idlist": []}}).encode())
    session = FakeSession([esearch])

    def broken_resolver(host):
        raise AssertionError("pinned host must not be resolved")

    pubmed = PubMedClient(session=session, resolver=broken_resolver, sleep=lambda s: None,
                          resolve_pin="eutils.ncbi.nlm.nih.gov=130.14.29.110")
    assert pubmed.search("x") == []


@pytest.mark.parametrize("url, fragment", [
    ("file:///etc/passwd", "http 或 https"),
    ("http://localhost/x", "不能访问"),
    ("http://10.0.0.1/", "不能访问"),
    ("http://[::ffff:127.0.0.1]/", "不能访问"),
    ("http://user:pw@example.com/", "账号"),
    ("http://example.com:8080/", "80 或 443"),
    ("http://svc.internal/", "不能访问"),
])
def test_ssrf_rejections(url, fragment):
    assert fragment in net.ssrf_block_reason(url, resolver=lambda host: PUBLIC)


def test_ssrf_resolution_and_pins():
    assert net.ssrf_block_reason("https://example.com/", resolver=lambda h: PUBLIC) is None
    private = net.ssrf_block_reason("https://example.com/", resolver=lambda h: [ipaddress.ip_address("192.168.1.2")])
    assert private == net.SSRF_RESOLUTION_BLOCKED
    assert net.ssrf_block_reason("https://example.com/", "example.com=127.0.0.1") == net.SSRF_PIN_REJECTED
    public, rejected = net.parse_resolve_pins("a.com=1.1.1.1, b.com=10.0.0.1, c.com=nope, 1.2.3.4=5.6.7.8, junk")
    assert public == {"a.com": "1.1.1.1"} and rejected == {"b.com": "blocked", "c.com": "invalid"}


def test_pin_hook_rewrites_only_inside_context(monkeypatch):
    import urllib3.util.connection as conn

    seen = []
    monkeypatch.setattr(conn, "create_connection", lambda address, *a, **k: seen.append(address))
    monkeypatch.setattr(net, "_ORIGINAL_CREATE_CONNECTION", None)
    with net.armed_pin("eutils.ncbi.nlm.nih.gov", "eutils.ncbi.nlm.nih.gov=130.14.29.110"):
        conn.create_connection(("eutils.ncbi.nlm.nih.gov", 443))
        conn.create_connection(("other.example", 443))
    conn.create_connection(("eutils.ncbi.nlm.nih.gov", 443))
    assert seen == [("130.14.29.110", 443), ("other.example", 443), ("eutils.ncbi.nlm.nih.gov", 443)]


def test_throttle_waits_between_calls():
    sleeps = []
    clock = iter([0.0, 0.1, 0.1]).__next__
    pubmed = PubMedClient(session=FakeSession([]), clock=clock, sleep=sleeps.append)
    pubmed._throttle()
    pubmed._throttle()
    assert sleeps and abs(sleeps[0] - 0.24) < 1e-9
