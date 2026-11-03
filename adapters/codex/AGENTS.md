<!-- 把下面这一节合并进项目的 AGENTS.md（或 ~/.codex/AGENTS.md）。 -->

## 学习与文献研究流程（study_agent MCP）

本环境接入了 MCP 服务 `study_agent`（`study-agent-plugins mcp`），提供两个由程序控制状态的流程：

- 用户说「深度学习 <主题>」：调用 `deep_learning_start`，之后按返回的 `instructions` 进行。
- 用户说「深度研究 <医学问题>」或「文献研究 <问题>」：调用 `deep_research_start`。

通用规则：

1. 用户每句话原样交给对应的 `*_reply`；返回里的 `display` 原样展示，有 `reply` 时直接用它回复。
2. 状态只能通过 `*_advance` 修改（`state_patch` 按返回的 `state_patch_schema`，换阶段写 `phase_summary`）。
   `ok: false` 表示被程序拒绝，按 `detail` 改正后重试，不要绕过。
3. 选择题和判断题由程序判分，不要自己判。
4. 深度研究只检索 PubMed（`pubmed_search`），不要用网页搜索；研究计划要等用户回复「开始」。
5. 用户说「退出」交给 `*_reply` 或调用 `*_exit`。

详细步骤见技能 `deep-learning`、`deep-research`（`study-agent-plugins install-skills` 安装到 `~/.agents/skills`）。
