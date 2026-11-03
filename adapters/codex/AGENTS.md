<!-- 把下面这一节合并进项目的 AGENTS.md（或 ~/.codex/AGENTS.md）。 -->

## 学习与文献研究流程（study_agent MCP）

本环境接入了 MCP 服务 `study_agent`（`study-agent-plugins mcp`），提供以下由程序控制状态的流程和工具：

- 用户说「深度学习 <主题>」：调用 `deep_learning_start`，之后按返回的 `instructions` 进行。
- 用户说「深度研究 <医学问题>」或「文献研究 <问题>」：调用 `deep_research_start`。
- 用户说「病例模拟」「病历模拟」「OSCE」：调用 `case_sim_start`；你扮演病人，病例事实**只能**通过 `case_sim_reveal` 取出。
- 用户说「机制链 <疾病>」「病理生理 <主题>」：调用 `mechanism_chain_start`；只想要一张图时用 `mechanism_render`。
- 用户说「复习」「今天要复习什么」：调用 `srs_due`，逐张出题，用户自评 1–4 后调用 `srs_review`。（`cards_due` 是 `srs_due` 的已弃用别名，不要再用。）

通用规则：

1. 用户每句话原样交给对应的 `*_reply`；返回里的 `display` 原样展示，有 `reply` 时直接用它回复。
2. 状态只能通过 `*_advance` 修改（`state_patch` 按返回的 `state_patch_schema`，换阶段写 `phase_summary`）。
   `ok: false` 表示被程序拒绝，按 `detail` 改正后重试，不要绕过。
3. 选择题和判断题由程序判分，不要自己判。
4. 深度研究只检索 PubMed（`pubmed_search`），不要用网页搜索；研究计划要等用户回复「开始」。
5. 病例模拟中不要凭自己的知识补充病例没有给出的结果；`case_sim_reveal` 没取到的就说「不清楚 / 未提供」。不要自己编病例（只能用病例库里的）。评分以程序为准。
6. 用户说「退出」交给 `*_reply` 或调用 `*_exit`。

详细步骤见技能 `deep-learning`、`deep-research`、`case-sim`、`mechanism-chain`、`spaced-review`（`study-agent-plugins install-skills` 安装到 `~/.agents/skills`）。
