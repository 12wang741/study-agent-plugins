# DSH 适配

这是一个**配置型 bundle**（与 DSH 自带模板 `templates/mcp/` 同格式）：`package.json` 声明
`dsh.bundle.patch`，`cordis.patch.yml` 插入内置的 `@deepseek-ai/dsh-mcp-client`，用 stdio 启动
`study-agent-plugins mcp`。没有 JS 入口文件。

## 安装

```bash
# 1. 安装 Python 包（让 study-agent-plugins 出现在 PATH 上）
pipx install git+https://github.com/12wang741/study-agent-plugins.git   # 或 uv tool install / pip install -e .

# 2. 安装 bundle（在本仓库根目录）
dsh plugin add ./adapters/dsh            # 可加 --profile <名字>

# 3. 安装技能（DSH 与 Codex 共用 ~/.agents/skills）
study-agent-plugins install-skills

# 4. 检查
dsh --dump-config | grep -A12 study-agent-plugins-mcp
```

工具名：`mcp__study_agent__deep_learning_start`、`mcp__study_agent__case_sim_reveal`、`mcp__study_agent__srs_due` 等
（完整列表见根目录 README「MCP 工具」）。旧名 `cards_due` 仍可用，是 `srs_due` 的已弃用别名。技能：`deep-learning`、`deep-research`、`case-sim`、`mechanism-chain`、`spaced-review`。

## 环境变量

DSH 会清掉子进程环境里形如密钥的变量，所以 `cordis.patch.yml` 用 `!!js process.env.X ?? ''`
显式转交下列变量（启动 DSH 前在 shell 里设置即可，不要写进文件）：

| 变量 | 作用 |
|---|---|
| `SAP_DATA_DIR` | 数据目录（卡片、复习排期、错题、报告、自定义病例 `cases/`、待导入文件 `imports/`）。默认 `~/.study-agent-plugins` |
| `SAP_RESEARCH_MODE` | `auto` / `server` / `host`；默认 auto |
| `SAP_LLM_BASE_URL` / `SAP_LLM_MODEL` / `SAP_LLM_API_KEY` | server 模式用的 OpenAI 兼容接口 |
| `NCBI_API_KEY` / `NCBI_EMAIL` | PubMed E-utilities（可选，提高限速） |
| `SAP_PUBLIC_RESOLVE_PIN` | 本地 DNS 返回假 IP（198.18.x）时的公网钉死，如 `eutils.ncbi.nlm.nih.gov=130.14.29.110` |

不设置 LLM 时为 host 模式：DSH 的模型自己调用 `pubmed_search` 等工具检索与撰写，程序负责台账、
分级和引用核验。
