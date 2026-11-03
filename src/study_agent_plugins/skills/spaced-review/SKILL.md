---
name: spaced-review
description: 「间隔复习」：用户说「复习」「今天要复习什么」「背卡片」「导入 Anki 卡组」「复习统计」或想把复习计划放进日历时使用。所有插件生成的学习卡片自动进入 FSRS 排期（py-fsrs），按 1 重来 / 2 困难 / 3 良好 / 4 简单 评分，支持 Markdown / CSV / .apkg 导入和 .ics 日历导出。需要 study_agent MCP 服务。
---

# 间隔复习（FSRS）

这个技能依赖 MCP 服务 `study_agent`（命令 `study-agent-plugins mcp`）。工具名在不同宿主里前缀不同：
DSH 是 `mcp__study_agent__<工具>`，Claude Code 是 `mcp__plugin_study-agent-plugins_study-agent__<工具>`
（或 `mcp__study-agent__<工具>`），Codex 直接显示短名。下文只写工具的短名。

## 复习一轮

1. 调用 `srs_due`（可选 `limit`、`topic`）取到期卡片。深度学习、病例模拟、机制链写入的卡片会自动纳入排期。
   旧名 `cards_due` 是 `srs_due` 的已弃用别名，效果相同，新代码请用 `srs_due`。
2. 一次只出一张：先只展示**正面**，等用户作答或说「看答案」，再展示背面。
3. 请用户自评 1 重来 / 2 困难 / 3 良好 / 4 简单（不要替用户评分），然后调用 `srs_review`（`card_id`、`rating`），
   把返回的下次复习时间告诉用户，再出下一张。
4. 用户说停就停，进度已经逐张保存。

## 其他工具

- `srs_stats`：各状态张数、近 30 天真实记忆保持率、未来每天到期张数。
- `srs_import`：导入卡片。`format` 为 md / csv / apkg；md、csv 可以直接把文本放进 `content`；文件（包括 .apkg）先放到
  数据目录的 `imports/` 下，再用 `filename` 指定。.apkg 只支持「兼容旧版 Anki」格式的导出。
- `cards_export`：导出 md / csv / apkg，或 `format="ics"`（`days` 天内每天到期张数的全天日历事件）。
- `srs_optimize`：复习记录满 50 条后，用自己的记录优化 FSRS 参数（需要安装可选依赖 `study-agent-plugins[optimizer]`，含 torch；默认安装不带它，没装时工具返回错误说明，照实告诉用户）。

## 说明

- 和 Anki 的双向同步（AnkiConnect）**还没有做**；现在只能用 CSV / .apkg 单向导入导出。不要声称已同步到 Anki。
