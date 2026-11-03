# med_study_scratch 说明（只写说明，不改该项目）

这些插件最初在 med_study_scratch 里实现（`flow` 合约 + `deep_learning` / `deep_research` 插件）。
本仓库把它们抽成与宿主无关的包，med_study_scratch **暂时不依赖本仓库**，两边代码目前并存。

对应关系：

| med_study_scratch | 本仓库 |
|---|---|
| 流程合约（flow.json / 阶段提示词 / flow_advance 工具） | `study_agent_plugins.flow`（`FlowSpec`、`FlowEngine`） |
| 学习卡片、错题本、掌握度、记忆、日报写入 | `ports.Sink` 协议；默认实现 `flow.sinks.FileSink` |
| 会话状态存储 | `ports.StateStore`；默认 `JsonFileStore` |
| 深度研究后台任务 | `ports.ResearchRunner`；`ThreadRunner`（server）/ `HostRunner`（host） |
| PubMed 客户端、SSRF 与公网解析钉死 | `deep_research.pubmed` / `deep_research.net` |

如果以后让 med_study_scratch 改用本包，需要在那边实现 `Sink`（写入它自己的数据库）和
`StateStore`，再用 `FlowEngine(load_plugins(), store, Services(sink=..., research=...))` 组装。
这一步没有做，也不在本仓库范围内。
