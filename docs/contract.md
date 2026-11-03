# 流程插件合约

一个流程插件 = `flow.json`（阶段图）+ `prompts/*.md`（纯文本提示词）+ `handler.py`（程序规则）。
运行时 `FlowEngine` 只认这三样东西，宿主只通过 `ports.py` 里的 Protocol 提供存储、写入、研究执行。

## flow.json

```json
{
  "name": "deep_learning", "title": "深度学习", "version": "0.1.0", "description": "…",
  "entry": {"commands": ["深度学习"], "resume_command": "继续深度学习"},
  "flow": {
    "system_prompt": "prompts/system.md", "start_phase": "scope", "max_output_tokens": 1200,
    "budget": {"max_turns": 80, "max_tokens": 160000, "fallback_phase": "consolidate"},
    "phases": [{"id": "scope", "title": "定范围", "prompt": "prompts/scope.md", "next": ["diagnose"], "effort": "low"}]
  }
}
```

- `done` 是保留的终止阶段，不能声明；`next` 只能写已声明的阶段或 `done`。
- `effort`（low/medium/high）只是给宿主的推理强度提示，可以忽略。
- 超出 `budget` 时运行时把流程切到 `fallback_phase`，并在 `notes` 里说明。

## handler.py（全部可选，除 PATCH_MODELS / initial_data）

| 名称 | 作用 |
|---|---|
| `PATCH_MODELS: dict[阶段, pydantic.BaseModel]` | 各阶段 `state_patch` 的严格模型；也生成 `state_patch_schema` |
| `initial_data(request) -> dict` | 新会话的插件数据 |
| `apply_patch(data, phase, patch) -> str \| None` | 应用补丁；返回字符串表示拒绝原因 |
| `guard(data, phase, to) -> str \| None` | 转移前检查；返回字符串表示拒绝 |
| `before_turn(turn, message)` / `after_turn(turn)` | 每轮前后；程序判分在这里 |
| `on_enter(turn, to)` / `on_exit(turn) -> str` | 进入阶段 / 用户退出 |
| `poll(turn)` | 宿主查进度（`*_status`） |
| `ACTIONS: dict[名称, (turn, args) -> dict]` | 流程内的附加动作，由 `FlowEngine.act(session_id, plugin, action, args)` 调用（只在流程 active 时）；返回值与 `blocks` 一起回给宿主。例：病例模拟的 `reveal`（披露台账） |
| `render_state(turn) -> str` / `progress(data) -> dict` | 给模型看的状态摘要 / 给用户看的进度 |

`turn` 提供 `data`、`state`、`services`（`sink`、`research`、`cases`）、`notes`、`blocks`、`report`、
`direct_reply` 和 `enter(to, summary)`。

## 工具（MCP 名称）

每个插件 `<name>_start / _reply / _advance / _status / _exit`。返回体字段：

| 字段 | 含义 |
|---|---|
| `session_id` `phase` `phase_title` `state` `next` | 当前状态 |
| `instructions` | 当前阶段的完整提示（系统提示 + 阶段提示 + 状态） |
| `state_patch_schema` | `_advance` 的补丁 JSON Schema |
| `notes` | 本轮程序给模型的提示（判分结果、必须做的事） |
| `compaction` | 换阶段时的小结，可用来压缩上下文 |
| `reply` | 有值时宿主直接把它作为回复 |
| `blocks` | 结构化内容（题目、计划、进度、证据表、参考文献、报告文件、卡片） |
| `display` | `blocks` 的 Markdown 渲染，宿主原样展示 |
| `flow` | 阶段列表与状态（active / interrupted / done / exited）、计数器 |

非法转移、补丁不合法返回 `{"ok": false, "detail": "…"}`（正常结果，不是工具错误）；会话不存在、
参数类型错误等返回 MCP `isError: true`。

## 已弃用的工具名

| 旧名 | 现在 | 说明 |
|---|---|---|
| `cards_due` | `srs_due` | 同一个处理函数和 schema，只为兼容按旧名配置的宿主；后续大版本移除 |

## 卡片模型（插件之间的唯一接口）

所有插件生成的卡片都是 `cards.CardIn`：`{kind: basic | cloze, front ≤300, back ≤600}`，经 `Sink.add_cards(topic, cards, origin)`
写入卡片目录 `cards.json`（每条加上 `id`、`topic`、`origin`、`created_at`、`next_review_at`；同主题同正面去重）。`origin` 约定为
`<插件>:<会话或来源>`，如 `deep_learning:…`、`case_sim:…`、`mechanism_chain:…`、`import:apkg`。

间隔复习（`srs.SrsService`）不复制卡片内容：每次操作先读 `Sink.load_cards()`，把没见过的卡纳入 FSRS 排期
（首次到期 = `next_review_at`），排期状态和复习记录单独存在 `StateStore` 的 `srs-deck` 键下。所以任何插件只要写卡片目录，
卡片就自动进入复习；导入（Markdown / CSV / `.apkg`）也只是写卡片目录。

## 病例库

`ports.CaseLibrary`：`list()` 返回不含答案的摘要，`get(case_id)` 返回完整病例，`match(text)` 按 id / 标题 / 标签匹配。默认实现按顺序读包内 `case_sim/cases/*.json`
和数据目录 `cases/*.json`，后者同 id 覆盖前者。病例格式见 `case_sim/cases.py`（`Case` 模型，含病史条目、查体、检查及
必要 / 不必要 / 有害分类、诊断与同义词、鉴别诊断、处理关键词、评分权重）。

- 病例只能来自病例文件（包内示例或数据目录里人写的文件）。`intake` 阶段的 `state_patch` 只接受 `case_id`，不接受模型写的完整病例：
  扮演病人的模型如果自己写了病例，就知道全部隐藏内容，披露台账和程序评分都失去意义。
- `reviewed`（必填布尔）：是否经过临床审核。内置 3 个示例为 `false`，卡片和评分表会标注「未经临床审核」。
- 已知局限：诊断、鉴别和处理按关键词 / 同义词子串计分，不理解否定（「不考虑主动脉夹层」算作提到）。

## 与 Anki 的关系

现在只做文件级互通：导出 Markdown / CSV / `.apkg`，导入 Markdown / CSV / 旧版兼容 `.apkg`。经 AnkiConnect 的双向同步
**没有实现**——计划中的做法是可选的宿主侧适配器（需要 Anki 桌面端在本机运行），落地前不会提供任何假装同步的工具。

## 错误处理

核心库不吞异常：可预期的错误抛 `PluginError`（中文信息），其余异常原样上抛。唯一的捕获点在适配器
（`mcp_server.Server.call`、`cli.main`、`ThreadRunner._run` 后台线程记录失败）。
