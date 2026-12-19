# study-agent-plugins

这个仓库提供知行工作台的医学学习插件和可独立运行的 MCP 服务。0.2.1 版提供 **53 个学习插件，15 种练习方式**。可以离线读心电图、推演生理机制、用自己的表格出题，再将难点加入工作台复习。

**[下载离线试用包和全部兼容 ZIP](adapters/med_study_scratch/medical-library.zip?raw=true)**。解压后双击 `index.html` 即可使用，表格示例也在包中。

[工作台安装与扩展指南](adapters/med_study_scratch/README.md) · [自建题库示例](adapters/med_study_scratch/quiz.tsv) · [概念对照表示例](adapters/med_study_scratch/compare.tsv)

还可以把任何科目的表格做成自己的插件。用[工作台制作器或本地命令行](adapters/med_study_scratch/README.md#把课程表格制成可重复使用的插件)生成可重复练习的 ZIP，支持安装和更新。

![离线插件库](adapters/med_study_scratch/market.png)

### 先试学

在此仓库根目录使用 Python 3.10 或更高版本执行以下命令。打开生成的 `market/index.html` 可试学全部页面，按需下载兼容 ZIP。目录不包含用户学习记录，试学不需要配置模型或启动服务器。

```bash
python -m pip install .
python -m study_agent_plugins marketplace --output market --portable --showcase
```

支持医学插件市场的工作台可从「插件 → 发现」安装完整版，先核对工具权限。内置题组是教学示例，未经临床专家统一审核。

## 五个核心学习插件

Python 核心通过 MCP（stdio）接入 DSH、Claude Code、Codex 等宿主。以下说明针对独立 MCP 服务，工作台中的复习排期由工作台管理。

- **深度学习**：定范围 → 摸底 → 引导（3–6 个目标）→ 补讲 → 小测（单选 / 判断由程序判分，简答由模型判）→
  巩固（卡片、错题本、掌握度、记忆、日报）。卡片可导出 Markdown、Anki CSV、`.apkg`（可选 genanki）。
- **深度研究**：澄清 → 可编辑的研究计划（用户回复「开始」才执行）→ 按子问题检索 **PubMed** →
  程序判定证据等级（A–D/U）、排除撤稿、核验每句引用与逐字引语 → 中文报告（证据表、局限与未核实、参考文献）。
- **病例模拟（OSCE）**：模型扮演标准化病人，学生问诊 → 查体 → 开检查 → 诊断与鉴别 → 处理 → 复盘。
  病例事实只能通过 `case_sim_reveal` 的**披露台账**取出（学生原话必须出现、阶段对得上、没问到的就是「不清楚 / 未提供」），
  模型看不到查体和检查清单；复盘时由程序按病例里的评分表打分（必要项命中、鉴别诊断、处理关键词，不必要 / 有害检查扣分）。
  病例只来自病例库：内置 3 个**未经临床审核**的教学示例（`reviewed: false`，建议换成有出处的病例），数据目录 `cases/*.json`
  可放人写的病例（同 id 覆盖内置）。**不接受模型现场生成的病例**——扮演病人的模型自己写的病例它全知道答案，台账和评分就没有意义。
- **病理生理机制链**：把发病机制画成**程序校验**的有向无环因果图（节点类型 病因 / 机制 / 临床表现 / 检查 / 治疗，
  边类型 导致 / 加重 / 表现为 / 检出 / 治疗 / 抑制，检查方向、悬空边、孤立节点和环），渲染为 Mermaid / JSON；
  对任意节点追问「为什么」展开（最多 3 次）；从最长因果链**程序出题、程序判分**（补全中间环节单选 + 排序题）；
  最后保存机制图报告并生成卡片。
- **间隔复习（FSRS）**：基于 py-fsrs 6.3.2。所有插件写入卡片目录（`cards.json`）的卡片自动纳入排期；
  1 重来 / 2 困难 / 3 良好 / 4 简单 评分，统计记忆保持率和未来到期量；Markdown / CSV / `.apkg` 导入，
  `.ics` 日历导出；复习记录满 50 条后可选优化参数（`srs_optimize`）。优化器是**可选依赖**：默认安装不含 torch，
  需要时 `pip install 'study-agent-plugins[optimizer]'`；没装时 `srs_optimize` 返回明确的错误，其余功能不受影响。
  与 Anki 的双向同步（AnkiConnect）**尚未实现**，只支持文件导入导出。

## 安装

```bash
pipx install git+https://github.com/12wang741/study-agent-plugins.git
# 开发：python -m venv .venv && .venv/bin/pip install -e '.[test]'
# 可选：.[anki]（genanki，导出 .apkg）、.[optimizer]（FSRS 参数优化，含 torch）
study-agent-plugins validate        # 检查插件清单、工具表、技能
```

## 接入宿主

| 宿主 | 做法 | 说明 |
|---|---|---|
| DSH | `dsh plugin add ./adapters/dsh`，再 `study-agent-plugins install-skills` | 配置型 bundle，见 [adapters/dsh](adapters/dsh/README.md) |
| Claude Code | `/plugin install study-agent-plugins --marketplace 12wang741/study-agent-plugins`（较早版本：先 `/plugin marketplace add 12wang741/study-agent-plugins`，再 `/plugin install study-agent-plugins`）；需要已安装 `uv` | 仓库根即插件：`.claude-plugin/`、`.mcp.json`（uv 启动）、`skills/`、`agents/` |
| Codex | 合并 `adapters/codex/config.toml` 与 `AGENTS.md`，`install-skills` | 见 [adapters/codex](adapters/codex/README.md) |
| 其他 MCP 宿主 | 命令 `study-agent-plugins mcp`（stdio） | 技能文件 `skills/*/SKILL.md` 可作为系统提示 |
| med_study_scratch | 从插件市场安装完整版，或将兼容 ZIP 导入支持插件页的旧工作台 | [adapters/med_study_scratch](adapters/med_study_scratch/README.md) |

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
| `SAP_DATA_DIR` | 数据目录，默认 `~/.study-agent-plugins`（`sessions/`、`cards.json`、`wrong_book.jsonl`、`mastery.json`、`memory.md`、`daily/`、`reports/`、`research_runs/`、`exports/`、`srs/`（FSRS 排期与复习记录）、`cases/`（自定义病例）、`imports/`（待导入的卡片文件）） |
| `SAP_RESEARCH_MODE` | `auto` / `server` / `host` |
| `SAP_LLM_BASE_URL` `SAP_LLM_MODEL` `SAP_LLM_API_KEY` | server 模式的模型接口 |
| `NCBI_API_KEY` `NCBI_EMAIL` | PubMed E-utilities（可选） |
| `SAP_PUBLIC_RESOLVE_PIN` | `主机=公网IP,…`。本地 DNS 返回假 IP（如 198.18.x）时钉死公网地址；私网 / 环回地址会被拒绝 |

PubMed 请求只访问 NCBI / NLM 白名单主机，连接前做 SSRF 检查（私网、环回、链路本地、假 IP 一律拦截），
不跟随重定向、限制响应大小、拒绝含实体声明的 XML。

## 命令行

```bash
study-agent-plugins marketplace --output bundles             # 完整版 ZIP 与目录
study-agent-plugins marketplace --output demo --portable --showcase
study-agent-plugins mcp                                  # MCP stdio 服务
study-agent-plugins install-skills [--target DIR] [--force]   # 默认 ~/.agents/skills
study-agent-plugins export-cards --format csv --out cards.csv # md / csv / apkg / ics（--days 30）
study-agent-plugins validate
```

## 目录

```
src/study_agent_plugins/
  workbench/       课程数据、交互练习、可复现 ZIP 和离线试用页
  flow/            流程运行时（spec、runtime、render、stores、sinks）
  deep_learning/   flow.json + prompts/ + handler.py
  deep_research/   flow.json + prompts/ + handler.py + engine.py（执行器）+ pubmed/net/grading/verify/identifiers
  case_sim/        flow.json + prompts/ + handler.py（披露台账、评分）+ cases.py + cases/*.json
  mechanism_chain/ flow.json + prompts/ + handler.py + graph.py（校验、渲染、出题）
  srs/             service.py（FSRS 排期、统计、导入、.ics、优化）
  cards.py         通用卡片模型 CardIn 与 Markdown / CSV / .apkg 解析
  llm/             OpenAI 兼容客户端（server 模式）
  mcp_server.py    MCP 适配器（唯一错误边界）
  cli.py
skills/            宿主通用的 SKILL.md（scripts/sync_skills.py 同步进包内）
adapters/          dsh / codex / med_study_scratch
.claude-plugin/ .mcp.json agents/   Claude Code 插件
docs/contract.md   流程插件合约
```

## MCP 工具

流程工具（每个流程插件都有 `*_start` / `*_reply` / `*_advance` / `*_status` / `*_exit`）：`deep_learning_*`、`deep_research_*`、
`case_sim_*`、`mechanism_chain_*`。其他：`deep_research_report`、`case_sim_reveal`、`case_sim_cases`、`mechanism_render`、
`srs_due`、`srs_review`、`srs_stats`、`srs_import`、`srs_optimize`、`cards_export`；host 模式另有 `pubmed_search`、`mesh_lookup`、
`deep_research_submit_findings`、`deep_research_write`。共 31 个（server 模式）/ 35 个（host 模式），含下面的别名。
`cards_due` 是 `srs_due` 的**已弃用别名**（参数和返回完全相同），留给按旧名配置的宿主；新配置请用 `srs_due`，别名会在后续大版本移除。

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
- 病例模拟仍按关键词和别名的提及计分。`negation_review` 会提示部分紧邻否定词的命中，例如“不考虑主动脉夹层”，用于复盘核对。它不自动改分，不能可靠判断跨句否定、转折或双重否定。每次查体或检查建议只问一个项目。
- 内置的 3 个病例和机制链小测都是教学示例，未经临床专家审核（病例文件里 `reviewed: false`）；正式使用请换成有出处、经过审核的病例。
- `.apkg` 只读「兼容旧版 Anki」导出（`collection.anki2/anki21`）；新版 `anki21b` 需在导出时勾选兼容选项。
- 本项目用于学习，不构成医疗建议。
