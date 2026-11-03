"""从环境变量读取配置。只读一次，显式传给各组件。"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ENV_DATA_DIR = "SAP_DATA_DIR"
ENV_LLM_BASE_URL = "SAP_LLM_BASE_URL"
ENV_LLM_API_KEY = "SAP_LLM_API_KEY"
ENV_LLM_MODEL = "SAP_LLM_MODEL"
ENV_RESEARCH_MODE = "SAP_RESEARCH_MODE"
ENV_NCBI_API_KEY = "NCBI_API_KEY"
ENV_NCBI_EMAIL = "NCBI_EMAIL"
ENV_RESOLVE_PIN = "SAP_PUBLIC_RESOLVE_PIN"

RESEARCH_MODES = ("auto", "server", "host")


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    llm_base_url: str
    llm_api_key: str
    llm_model: str
    research_mode: str
    ncbi_api_key: str
    ncbi_email: str
    resolve_pin: str

    @property
    def llm_configured(self) -> bool:
        return bool(self.llm_base_url and self.llm_model)

    @property
    def effective_research_mode(self) -> str:
        """server：本服务自己调用大模型跑子研究员；host：由宿主 agent（或它的子 agent）检索和撰写。"""
        if self.research_mode == "auto":
            return "server" if self.llm_configured else "host"
        return self.research_mode


def _env(environ: dict[str, str], name: str) -> str:
    # DSH 会把含 KEY/TOKEN 的变量从子进程环境里删掉，适配器显式传入时未设置的值是空串；空串视为未设置。
    return environ.get(name, "").strip()


def load_settings(environ: dict[str, str] | None = None) -> Settings:
    env = dict(os.environ if environ is None else environ)
    data_dir = _env(env, ENV_DATA_DIR)
    mode = _env(env, ENV_RESEARCH_MODE) or "auto"
    if mode not in RESEARCH_MODES:
        raise ValueError(f"{ENV_RESEARCH_MODE} 只能是 {'/'.join(RESEARCH_MODES)}，现在是 {mode!r}")
    return Settings(
        data_dir=Path(data_dir).expanduser() if data_dir else Path.home() / ".study-agent-plugins",
        llm_base_url=_env(env, ENV_LLM_BASE_URL).rstrip("/"),
        llm_api_key=_env(env, ENV_LLM_API_KEY),
        llm_model=_env(env, ENV_LLM_MODEL),
        research_mode=mode,
        ncbi_api_key=_env(env, ENV_NCBI_API_KEY),
        ncbi_email=_env(env, ENV_NCBI_EMAIL),
        resolve_pin=_env(env, ENV_RESOLVE_PIN),
    )
