# study-agent-plugins

「深度学习」与「深度研究」两个**流程插件**，与具体 agent 无关：核心是纯 Python 包，通过 MCP（stdio）
接入 DSH、Claude Code、Codex 或任何支持 MCP 的宿主。流程状态、判分、证据分级、引用核验都由程序
完成，模型只负责对话和写作。

- **深度学习**：定范围 → 摸底 → 引导（3–6 个目标）→ 补讲 → 小测（单选 / 判断由程序判分，简答由模型判）→
  巩固（卡片、错题本、掌握度、记忆、日报）。卡片可导出 Markdown、Anki CSV、`.apkg`（可选 genanki）。
- **深度研究**：澄清 → 可编辑的研究计划（用户回复「开始」才执行）→ 按子问题检索 **PubMed** →
  程序判定证据等级（A–D/U）、排除撤稿、核验每句引用与逐字引语 → 中文报告（证据表、局限与未核实、参考文献）。

## 安装

```bash
pipx install git+https://github.com/12wang741/study-agent-plugins.git
# 开发：python -m venv .venv && .venv/bin/pip install -e '.[test]'
study-agent-plugins validate        # 检查插件清单、工具表、技能
```

## 接入宿主

| 宿主 | 做法 | 说明 |
|---|---|---|
| DSH | `dsh plugin add ./adapters/dsh`，再 `study-agent-plugins install-skills` | 配置型 bundle，见 [adapters/dsh](adapters/dsh/README.md) |
| Claude Code | `/plugin install study-agent-plugins --marketplace 12wang741/study-agent-plugins`（较早版本：先 `/plugin marketplace add 12wang741/study-agent-plugins`，再 `/plugin install study-agent-plugins`）；需要已安装 `uv` | 仓库根即插件：`.claude-plugin/`、`.mcp.json`（uv 启动）、`skills/`、`agents/` |
| Codex | 合并 `adapters/codex/config.toml` 与 `AGENTS.md`，`install-skills` | 见 [adapters/codex](adapters/codex/README.md) |
| 其他 MCP 宿主 | 命令 `study-agent-plugins mcp`（stdio） | 技能文件 `skills/*/SKILL.md` 可作为系统提示 |
| med_study_scratch | 暂不接入，只有对应关系说明 | [adapters/med_study_scratch](adapters/med_study_scratch/README.md) |

## 深度研究的两种执行方式

`SAP_RESEARCH_MODE=auto`（默认）：设置了 `SAP_LLM_BASE_URL` 和 `SAP_LLM_MODEL` 时为 **server**，否则为 **host**。

- **server**：插件服务在后台线程里调用 OpenAI 兼容接口，并行跑子研究员（最多 3 个）、撰写、修订一次、发布。
  宿主只需调用 `deep_research_status` 查进度。
- **host**：宿主自己的模型做检索和写作（可用子 agent 并行），额外提供 `pubmed_search`、`mesh_lookup`、
  `deep_research_submit_findings`、`deep_research_write` 四个工具；来源台账、证据分级、撤稿排除、
  引用核验仍由程序完成。核验第一次不通过会返回问题清单，允许修订一次，仍不通过的句子标「〔未核实〕」。

## 环境变量

| 变量 | 作用 |
|---|---|
| `SAP_DATA_DIR` | 数据目录，默认 `~/.study-agent-plugins`（`sessions/`、`cards.json`、`wrong_book.jsonl`、`mastery.json`、`memory.md`、`daily/`、`reports/`、`research_runs/`、`exports/`） |
| `SAP_RESEARCH_MODE` | `auto` / `server` / `host` |
| `SAP_LLM_BASE_URL` `SAP_LLM_MODEL` `SAP_LLM_API_KEY` | server 模式的模型接口 |
| `NCBI_API_KEY` `NCBI_EMAIL` | PubMed E-utilities（可选） |
| `SAP_PUBLIC_RESOLVE_PIN` | `主机=公网IP,…`。本地 DNS 返回假 IP（如 198.18.x）时钉死公网地址；私网 / 环回地址会被拒绝 |

PubMed 请求只访问 NCBI / NLM 白名单主机，连接前做 SSRF 检查（私网、环回、链路本地、假 IP 一律拦截），
不跟随重定向、限制响应大小、拒绝含实体声明的 XML。

## 命令行

```bash
study-agent-plugins mcp                                  # MCP stdio 服务
study-agent-plugins install-skills [--target DIR] [--force]   # 默认 ~/.agents/skills
study-agent-plugins export-cards --format csv --out cards.csv # md / csv / apkg
study-agent-plugins validate
```

## 目录

```
src/study_agent_plugins/
  flow/            流程运行时（spec、runtime、render、stores、sinks）
  deep_learning/   flow.json + prompts/ + handler.py
  deep_research/   flow.json + prompts/ + handler.py + engine.py（执行器）+ pubmed/net/grading/verify/identifiers
  llm/             OpenAI 兼容客户端（server 模式）
  mcp_server.py    MCP 适配器（唯一错误边界）
  cli.py
skills/            宿主通用的 SKILL.md（scripts/sync_skills.py 同步进包内）
adapters/          dsh / codex / med_study_scratch
.claude-plugin/ .mcp.json agents/   Claude Code 插件
docs/contract.md   流程插件合约
```

## 开发

```bash
.venv/bin/pytest                       # 不联网：PubMed 与模型都是假实现
python scripts/sync_skills.py --check  # skills/ 与包内副本一致
```

新增流程插件：在包内建目录放 `flow.json`、`prompts/`、`handler.py`，在 `registry.load_plugins` 里登记，
合约见 [docs/contract.md](docs/contract.md)。

## 限制

- server 模式的研究线程只存在于当前进程：服务重启后进行中的研究无法继续或取消（状态文件保留，显示为未完成）。
- 只检索 PubMed 摘要，不读全文；证据等级按发表类型粗分，不是 GRADE。
- 本项目用于学习，不构成医疗建议。
