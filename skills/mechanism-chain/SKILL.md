---
name: mechanism-chain
description: 「病理生理机制链」：用户说「机制链 <疾病/现象>」「病理生理 <主题>」「机制图」或「继续机制链」时使用。把发病机制画成程序校验过的因果图（病因→机制→临床表现，检查与治疗挂在旁边），可以对任意节点追问「为什么」展开，然后做程序出题、程序判分的机制链小测，最后保存机制图并生成学习卡片。需要 study_agent MCP 服务。
---

# 病理生理机制链

这个技能依赖 MCP 服务 `study_agent`（命令 `study-agent-plugins mcp`）。工具名在不同宿主里前缀不同：
DSH 是 `mcp__study_agent__<工具>`，Claude Code 是 `mcp__plugin_study-agent-plugins_study-agent__<工具>`
（或 `mcp__study-agent__<工具>`），Codex 直接显示短名。下文只写工具的短名。

## 流程

1. 用户说「机制链 X」：调用 `mechanism_chain_start`，`request` 填原话，记下 `session_id`。
2. 照返回的 `instructions` 做；`display` 原样展示（里面的 Mermaid 图请按宿主能力渲染）。
3. **构图**：用 `mechanism_chain_advance` 提交 `state_patch={"graph": {...}}`：
   - 节点 `{id, label, type, note}`，type 只能是 病因 / 机制 / 临床表现 / 检查 / 治疗；
   - 边 `{from, to, type}`，type 只能是 导致 / 加重 / 表现为 / 检出 / 治疗 / 抑制，程序检查边的方向（如「临床表现」不能「导致」别的节点）、悬空边、孤立节点和环。
   - 返回 `ok: false` 时按 `detail` 列出的问题修改后重交。
4. **追问「为什么」**（可选，最多 3 次）：`to="drill"`，`state_patch={"expand": {"node", "why", "nodes", "edges"}}`，新边必须连到被追问的节点。
5. **小测**：`to="quiz"`，程序从最长的因果链出题（补全中间环节的单选 + 排序题），学生的回答原样交给 `mechanism_chain_reply`，
   判分写在 `notes` 里，以程序为准。
6. **巩固**：答完后 `to="consolidate"`，再 `to="done"` 并提交 `summary`、可选 `cards` / `weak_points`。程序保存机制图报告
   （`reports/`，含 Mermaid）、主干链卡片和错题卡片，更新掌握度。

## 其他工具

- `mechanism_render`：不开流程，直接校验并渲染一张图（Mermaid + JSON + 最长因果链），适合用户只想要一张图的时候。
