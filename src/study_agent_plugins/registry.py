"""把配置装配成运行时：插件、状态存储、写入目标、PubMed 客户端、研究执行器。

宿主自己集成时可以不用这里，直接构造 :class:`~study_agent_plugins.flow.runtime.FlowEngine`
并传入自己的 StateStore / Sink / ResearchRunner。
"""

from __future__ import annotations

from dataclasses import dataclass
from importlib import resources
from pathlib import Path

from study_agent_plugins.config import Settings
from study_agent_plugins.deep_learning import handler as deep_learning_handler
from study_agent_plugins.deep_research import handler as deep_research_handler
from study_agent_plugins.deep_research.engine import HostRunner, ThreadRunner
from study_agent_plugins.deep_research.pubmed import PubMedClient
from study_agent_plugins.flow.runtime import FlowEngine, Services
from study_agent_plugins.flow.sinks import FileSink
from study_agent_plugins.flow.spec import Plugin, load_plugin
from study_agent_plugins.flow.stores import JsonFileStore
from study_agent_plugins.llm.openai_compat import OpenAICompatClient
from study_agent_plugins.ports import LLMClient


def _folder(package: str) -> Path:
    return Path(str(resources.files(package)))


def load_plugins() -> list[Plugin]:
    return [
        load_plugin(_folder("study_agent_plugins.deep_learning"), deep_learning_handler),
        load_plugin(_folder("study_agent_plugins.deep_research"), deep_research_handler),
    ]


@dataclass
class App:
    settings: Settings
    engine: FlowEngine
    sink: FileSink
    pubmed: PubMedClient
    research: ThreadRunner | HostRunner


def build_app(settings: Settings, *, llm: LLMClient | None = None, pubmed: PubMedClient | None = None) -> App:
    root = settings.data_dir
    sink = FileSink(root)
    client = pubmed or PubMedClient(api_key=settings.ncbi_api_key, email=settings.ncbi_email,
                                    resolve_pin=settings.resolve_pin)
    research: ThreadRunner | HostRunner
    if settings.effective_research_mode == "server":
        model = llm or OpenAICompatClient(settings.llm_base_url, settings.llm_model, settings.llm_api_key)
        research = ThreadRunner(root, sink, client, model)
    else:
        research = HostRunner(root, sink, client)
    engine = FlowEngine(load_plugins(), JsonFileStore(root / "sessions"), Services(sink=sink, research=research))
    return App(settings=settings, engine=engine, sink=sink, pubmed=client, research=research)
