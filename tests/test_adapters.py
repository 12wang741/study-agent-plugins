"""各宿主适配文件的静态检查（不需要安装 DSH / Claude / Codex）。"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
ENV_KEYS = {"SAP_DATA_DIR", "SAP_RESEARCH_MODE", "SAP_LLM_BASE_URL", "SAP_LLM_MODEL", "SAP_LLM_API_KEY",
            "NCBI_API_KEY", "NCBI_EMAIL", "SAP_PUBLIC_RESOLVE_PIN"}

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    tomllib = None


class _JsLoader(yaml.SafeLoader):
    pass


_JsLoader.add_constructor("tag:yaml.org,2002:js", lambda loader, node: ("js", loader.construct_scalar(node)))


def test_dsh_bundle() -> None:
    folder = ROOT / "adapters" / "dsh"
    package = json.loads((folder / "package.json").read_text(encoding="utf-8"))
    patch_path = folder / package["dsh"]["bundle"]["patch"]
    assert patch_path.is_file()
    for name in package["files"]:
        if "*" not in name:
            assert (folder / name).is_file(), name
    for locale in ("zh", "en"):
        meta = json.loads((folder / "locale" / f"{locale}.json").read_text(encoding="utf-8"))["meta"]
        assert meta["title"] and meta["description"]
    patch = yaml.load(patch_path.read_text(encoding="utf-8"), Loader=_JsLoader)
    rows = patch[0]["insert"]
    assert len(rows) == 1
    row = rows[0]
    assert row["name"] == "@deepseek-ai/dsh-mcp-client"
    config = row["config"]
    assert re.fullmatch(r"[A-Za-z0-9_-]{1,32}", config["serverName"])
    assert config["transport"] == "stdio"
    assert config["command"] == "study-agent-plugins" and config["args"] == ["mcp"]
    assert set(config["env"]) == ENV_KEYS
    assert all(value[0] == "js" and "process.env." in value[1] for value in config["env"].values())


def test_claude_plugin() -> None:
    plugin = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    assert re.fullmatch(r"[a-z0-9-]+", plugin["name"])
    market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
    assert market["plugins"][0]["name"] == plugin["name"]
    assert market["plugins"][0]["source"] == "./"
    servers = json.loads((ROOT / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]
    server = servers["study-agent"]
    assert "${CLAUDE_PLUGIN_ROOT}" in server["args"] and server["args"][-1] == "mcp"
    agent = (ROOT / "agents" / "pubmed-subresearcher.md").read_text(encoding="utf-8")
    front = yaml.safe_load(agent.split("---")[1])
    prefix = f"mcp__plugin_{plugin['name']}_study-agent__"
    tools = [name.strip() for name in front["tools"].split(",")]
    assert tools and all(name.startswith(prefix) for name in tools)
    assert {name[len(prefix):] for name in tools} == {"mesh_lookup", "pubmed_search", "deep_research_submit_findings"}


@pytest.mark.parametrize("name", ["deep-learning", "deep-research", "case-sim", "mechanism-chain", "spaced-review"])
def test_skill_frontmatter(name: str) -> None:
    text = (ROOT / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
    front = yaml.safe_load(text.split("---")[1])
    assert front["name"] == name
    assert len(front["description"]) > 20


def test_skills_in_sync() -> None:
    result = subprocess.run([sys.executable, str(ROOT / "scripts" / "sync_skills.py"), "--check"],
                            capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.skipif(tomllib is None, reason="需要 Python 3.11+ 的 tomllib")
def test_codex_config() -> None:
    config = tomllib.loads((ROOT / "adapters" / "codex" / "config.toml").read_text(encoding="utf-8"))
    server = config["mcp_servers"]["study_agent"]
    assert server["command"] == "study-agent-plugins" and server["args"] == ["mcp"]
    assert set(server["env_vars"]) == ENV_KEYS


def test_codex_agents_mentions_tools() -> None:
    text = (ROOT / "adapters" / "codex" / "AGENTS.md").read_text(encoding="utf-8")
    for tool in ("deep_learning_start", "deep_research_start", "case_sim_start", "case_sim_reveal",
                 "mechanism_chain_start", "mechanism_render", "srs_due", "srs_review"):
        assert tool in text
