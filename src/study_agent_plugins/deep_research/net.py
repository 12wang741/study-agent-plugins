"""出站请求的 SSRF 防护与公网解析钉死（DNS public-resolve pin）。

- 只允许 http/https、80/443 端口；拒绝带账号的链接、localhost / metadata / ``.local`` / ``.internal``。
- 主机解析到私网、环回、链路本地、保留、组播或未指定地址时拒绝；解析到 198.18.0.0/15
  （Clash / sing-box 一类代理的假 IP）时给出专门的提示。
- 运维可以用 ``SAP_PUBLIC_RESOLVE_PIN=主机名=公网IP[,主机名=公网IP]`` 把主机钉到公网 IP。
  钉死只在一次请求期间对该主机生效；私网等不可访问地址不能写入钉死（会被拒绝，并且不回显该值）。
"""

from __future__ import annotations

import contextvars
import ipaddress
import socket
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from urllib.parse import urlsplit

import requests

PIN_ENV = "SAP_PUBLIC_RESOLVE_PIN"
MAX_URL = 2000
_ALLOWED_PORTS = {80, 443}
_BLOCKED_HOSTS = {"localhost", "localhost.localdomain", "metadata", "metadata.google.internal"}
_BENCHMARK_NET = ipaddress.ip_network("198.18.0.0/15")

SSRF_FAKE_IP_BLOCKED = (
    "因 SSRF/解析被拦：主机解析到了不可访问的地址（本地 DNS 假 IP，例如 198.18.x）。"
    f"本次没有发起连接。可配置公网解析钉死 {PIN_ENV}=主机名=公网IP；"
    "私网、环回和链路本地地址不能写入钉死。"
)
SSRF_RESOLUTION_BLOCKED = (
    "因 SSRF/解析被拦：主机解析到了不可访问的地址。本次没有发起连接。"
    f"若该主机应走公网，可配置 {PIN_ENV}=主机名=公网IP；私网地址不能写入钉死。"
)
SSRF_PIN_REJECTED = (
    "因 SSRF/解析被拦：解析钉死指向了不可访问的地址，已拒绝连接。"
    f"请把 {PIN_ENV} 改成该主机的公网 IP。"
)

IP = ipaddress.IPv4Address | ipaddress.IPv6Address

_CONNECT_PIN: contextvars.ContextVar[dict[str, str] | None] = contextvars.ContextVar("sap_resolve_pin", default=None)
_ORIGINAL_CREATE_CONNECTION: Any = None
_PIN_HOOK_LOCK = threading.Lock()


def _host_is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def ip_blocked(ip: IP) -> bool:
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None and ip_blocked(mapped):
        return True
    return bool(ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved
                or ip.is_multicast or ip.is_unspecified)


def _fake_ip(ip: IP) -> bool:
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None:
        return _fake_ip(mapped)
    return ip.version == 4 and ip in _BENCHMARK_NET


def parse_resolve_pins(spec: str) -> tuple[dict[str, str], dict[str, str]]:
    """返回 (公网钉死, 被拒绝的钉死)。被拒绝的值不回显。"""
    public: dict[str, str] = {}
    rejected: dict[str, str] = {}
    for part in (spec or "").split(","):
        item = part.strip()
        if not item or "=" not in item:
            continue
        host, ip_text = item.split("=", 1)
        host = host.strip().lower().rstrip(".")
        ip_text = ip_text.strip()
        if not host or _host_is_ip(host) or not ip_text:
            continue
        try:
            parsed = ipaddress.ip_address(ip_text)
        except ValueError:
            rejected[host] = "invalid"
            continue
        if ip_blocked(parsed):
            rejected[host] = "blocked"
            continue
        public[host] = str(parsed)
    return public, rejected


def resolve_addresses(host: str) -> list[IP]:
    found: list[IP] = []
    for info in socket.getaddrinfo(host, None):
        sockaddr = info[4]
        if sockaddr:
            found.append(ipaddress.ip_address(sockaddr[0]))
    return found


def ssrf_block_reason(url: str, pins: str = "", *, resolver=None) -> str | None:
    """``url`` 不能访问时返回中文原因；返回 None 表示允许。"""
    if not isinstance(url, str):
        return "链接无效。"
    raw = url.strip()
    if not raw or len(raw) > MAX_URL or any(ord(ch) < 32 or ord(ch) == 127 for ch in raw):
        return "链接无效。"
    parts = urlsplit(raw)
    if (parts.scheme or "").lower() not in {"http", "https"}:
        return "只允许 http 或 https 链接。"
    if parts.username or parts.password:
        return "链接里不能带账号。"
    host = (parts.hostname or "").strip().lower().rstrip(".")
    if not host or host in _BLOCKED_HOSTS or host.endswith((".local", ".internal", ".localhost")):
        return "该地址不能访问。"
    try:
        port = parts.port
    except ValueError:
        return "链接无效。"
    if port is not None and port not in _ALLOWED_PORTS:
        return "只允许访问 80 或 443 端口。"
    literal = ipaddress.ip_address(host) if _host_is_ip(host) else None
    if literal is not None:
        return "该地址不能访问。" if ip_blocked(literal) else None
    public_pins, rejected_pins = parse_resolve_pins(pins)
    if host in rejected_pins:
        return SSRF_PIN_REJECTED
    if host in public_pins:
        return None
    try:
        addresses = (resolver or resolve_addresses)(host)
    except socket.gaierror:
        return "无法解析该主机。"
    if not addresses:
        return "无法解析该主机。"
    blocked = [ip for ip in addresses if ip_blocked(ip)]
    if blocked:
        return SSRF_FAKE_IP_BLOCKED if any(_fake_ip(ip) for ip in blocked) else SSRF_RESOLUTION_BLOCKED
    return None


def _pinned_create_connection(address, *args, **kwargs):
    pins = _CONNECT_PIN.get()
    key = str(address[0] or "").lower().rstrip(".")
    if pins and key in pins:
        address = (pins[key], *tuple(address[1:]))
    return _ORIGINAL_CREATE_CONNECTION(address, *args, **kwargs)


def _install_resolve_pin_hook() -> None:
    """只在钉死被激活的请求里改写 TCP 目标地址。"""
    global _ORIGINAL_CREATE_CONNECTION
    import urllib3.util.connection as urllib3_connection

    with _PIN_HOOK_LOCK:
        current = urllib3_connection.create_connection
        if getattr(current, "_sap_resolve_pin", False):
            return
        _ORIGINAL_CREATE_CONNECTION = current
        _pinned_create_connection._sap_resolve_pin = True  # type: ignore[attr-defined]
        urllib3_connection.create_connection = _pinned_create_connection


@contextmanager
def armed_pin(host: str, pins: str) -> Iterator[None]:
    key = host.lower().rstrip(".")
    ip = parse_resolve_pins(pins)[0].get(key)
    if not ip:
        yield
        return
    _install_resolve_pin_hook()
    token = _CONNECT_PIN.set({key: ip})
    try:
        yield
    finally:
        _CONNECT_PIN.reset(token)


def read_limited(response: requests.Response, max_bytes: int) -> bytes | None:
    """读取响应体；超过 ``max_bytes`` 返回 None。"""
    declared = response.headers.get("Content-Length")
    if declared and declared.isdigit() and int(declared) > max_bytes:
        return None
    chunks: list[bytes] = []
    total = 0
    for chunk in response.iter_content(chunk_size=8192):
        if not chunk:
            continue
        total += len(chunk)
        if total > max_bytes:
            return None
        chunks.append(chunk)
    return b"".join(chunks)
