"""OpenAI 兼容的 ``/chat/completions`` 客户端（DeepSeek、OpenAI、Qwen、本地 vLLM 等）。

只在 server 模式下使用（``SAP_LLM_BASE_URL`` + ``SAP_LLM_MODEL``）。不重试、不换模型：
HTTP 错误直接抛 :class:`LLMError`，由调用方的错误边界记录。
"""

from __future__ import annotations

import json
from typing import Any

import requests

from study_agent_plugins.errors import PluginError

TIMEOUT = (10, 180)


class LLMError(PluginError):
    pass


class OpenAICompatClient:
    def __init__(self, base_url: str, model: str, api_key: str = "", *, session: requests.Session | None = None) -> None:
        if not base_url or not model:
            raise LLMError("没有配置大模型（SAP_LLM_BASE_URL / SAP_LLM_MODEL）。")
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.model = model
        self.api_key = api_key
        self.session = session or requests.Session()

    def complete(self, *, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]],
                 max_tokens: int) -> dict[str, Any]:
        body: dict[str, Any] = {"model": self.model, "max_tokens": max_tokens,
                                "messages": [{"role": "system", "content": system}, *messages]}
        if tools:
            body["tools"] = tools
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        try:
            response = self.session.post(self.url, json=body, headers=headers, timeout=TIMEOUT)
        except requests.RequestException as exc:
            raise LLMError(f"大模型请求失败：{type(exc).__name__}") from exc
        if response.status_code != 200:
            raise LLMError(f"大模型返回 HTTP {response.status_code}：{response.text[:200]}")
        try:
            payload = response.json()
            message = payload["choices"][0]["message"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LLMError("大模型返回的不是 chat/completions 格式。") from exc
        calls = []
        for call in message.get("tool_calls") or []:
            raw = call["function"].get("arguments") or "{}"
            try:
                arguments = json.loads(raw)
            except json.JSONDecodeError:
                # 交给工具层按参数不合法回给模型，而不是猜测修复。
                arguments = None
            calls.append({"id": call["id"], "name": call["function"]["name"], "arguments": arguments})
        return {"text": message.get("content") or "", "tool_calls": calls,
                "usage": {"total_tokens": int((payload.get("usage") or {}).get("total_tokens") or 0)}}
