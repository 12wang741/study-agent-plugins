---
name: deep-learning
description: 「深度学习」学习流程：用户说「深度学习 <知识点>」「带我学 <知识点>」或「继续深度学习」时使用。按 定范围→摸底→引导讲解→小测（程序判分）→补讲→巩固 带用户学透一个医学知识点，最后写入学习卡片、错题本、掌握度和今日笔记。需要 study_agent MCP 服务。
---

# 深度学习

这个技能依赖 MCP 服务 `study_agent`（命令 `study-agent-plugins mcp`）。工具名在不同宿主里前缀不同：
DSH 是 `mcp__study_agent__deep_learning_start`，Claude Code 是 `mcp__plugin_study-agent-plugins_study-agent__deep_learning_start`
（或 `mcp__study-agent__…`），Codex 直接显示 `deep_learning_start`。下文只写工具的短名。

## 流程

1. 用户说「深度学习 X」「带我学 X」：调用 `deep_learning_start`，`request` 填 X 的原话。记下返回的 `session_id`。
2. 认真读返回的 `instructions`：它是本阶段的角色和规则（导师、只问一个问题、不替学生作答……），照做。
3. 返回里有 `display` 时，把它**原样**展示给用户（题目卡片、学习卡片、写入结果）；有 `reply` 时这一轮直接用它回复。
4. 用户之后说的**每一句话**都原样交给 `deep_learning_reply`（`session_id` + `message`）。单选 / 判断题由程序判分，
   结果写在 `notes`【程序判分与提醒】里，以它为准。
5. 需要换阶段或记录状态时调用 `deep_learning_advance`（`to` + `state_patch` + `phase_summary`），`state_patch`
   按返回的 `state_patch_schema` 填。返回 `ok: false` 时按 `detail` 修正，阶段没有变。
6. 返回里有 `compaction` 时，可以用它替换上一阶段的对话以节省上下文。
7. 用户说「退出」「结束学习」：交给 `deep_learning_reply`，程序会结束流程。
8. 用户临时问别的事、想之后继续：之后说「继续深度学习」时交给 `deep_learning_reply`。忘了 session_id 时，
   调用 `deep_learning_status` 需要 session_id —— 所以请在对话里保留它。

## 其他工具

- `srs_due` / `srs_review`：间隔复习（FSRS），本流程写入的卡片会自动纳入排期，详见技能 spaced-review。
- `cards_export`：把卡片导出为 Markdown、Anki CSV、.apkg 或复习日程 .ics（数据目录 `exports/` 下）。

数据默认在 `~/.study-agent-plugins/`（环境变量 `SAP_DATA_DIR` 可改）。
