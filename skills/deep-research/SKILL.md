---
name: deep-research
description: 「深度研究」文献研究流程：用户说「深度研究 <医学问题>」或「文献研究 <问题>」时使用。澄清问题→可编辑的研究计划（用户回复「开始」才执行）→按子问题检索 PubMed、程序判定证据等级并核验每句引用→中文报告（证据表、局限与未核实、参考文献）。只检索 PubMed。需要 study_agent MCP 服务。
---

# 深度研究

依赖 MCP 服务 `study_agent`（命令 `study-agent-plugins mcp`）。下文写工具短名，宿主里会带前缀
（DSH：`mcp__study_agent__…`；Claude Code：`mcp__plugin_study-agent-plugins_study-agent__…`）。

## 流程

1. 用户说「深度研究 X」：调用 `deep_research_start`，`request` 填原话，记下 `session_id`。
2. 按返回的 `instructions` 进行；用户每句话原样交给 `deep_research_reply`；`display` 原样展示，有 `reply` 时直接用它回复。
3. 澄清（最多一轮）→ 计划：用 `deep_research_advance` 提交完整计划（`state_patch` 按 `state_patch_schema`）。
   **不能自己开始研究**，等用户回复「开始」（交给 `deep_research_reply`，程序会提交）。
4. 执行方式看返回的 `notes`：
   - **服务端执行**：插件服务自己调用大模型检索和撰写。隔一段时间调用 `deep_research_status` 查进度；完成时它返回报告摘要、证据表和参考文献。
   - **宿主执行**：由你完成检索和撰写，程序负责台账、分级和核验。`notes` 里有 `run_id`、子问题和规则：
     1. 每个子问题：`mesh_lookup` → `pubmed_search`（run_id、qid、英文检索式，≤4 次）→ `deep_research_submit_findings`。
        支持子 agent 的宿主可以每个子问题派一个子 agent 并行（Claude Code 里用 `pubmed-subresearcher`）。
        quote 必须是摘要里逐字复制的英文原句；只能引用检索结果里的 S#。
     2. 全部提交后调用 `deep_research_write`（report + evidence）。第一次没通过核验会返回问题清单，只改这些句子再提交一次。
     3. 然后调用 `deep_research_status`，原样展示交付结果。
5. 用户说「停止」：交给 `deep_research_reply`，研究取消并回到计划。说「退出」结束流程。
6. 报告全文：`deep_research_report`（run_id）。报告文件保存在数据目录 `reports/` 下。

不要在聊天里自己回答研究问题、编造文献或换用网页搜索。
