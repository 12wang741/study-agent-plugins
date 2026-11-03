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
| `render_state(turn) -> str` / `progress(data) -> dict` | 给模型看的状态摘要 / 给用户看的进度 |

`turn` 提供 `data`、`state`、`services`（`sink`、`research`）、`notes`、`blocks`、`report`、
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

## 错误处理

核心库不吞异常：可预期的错误抛 `PluginError`（中文信息），其余异常原样上抛。唯一的捕获点在适配器
（`mcp_server.Server.call`、`cli.main`、`ThreadRunner._run` 后台线程记录失败）。
