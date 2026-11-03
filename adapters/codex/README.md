# Codex 适配

1. `pipx install git+https://github.com/12wang741/study-agent-plugins.git`
2. 把 `config.toml` 的内容追加到 `~/.codex/config.toml`。
3. `study-agent-plugins install-skills`（技能装到 `~/.agents/skills/`，Codex 与 DSH 都会读取）。
4. 把 `AGENTS.md` 那一节合并进项目的 `AGENTS.md`。

技能共 5 个：`deep-learning`、`deep-research`、`case-sim`、`mechanism-chain`、`spaced-review`。

Codex 没有子 agent 并行检索时，host 模式下按子问题依次检索即可；也可以配置 `SAP_LLM_*` 走 server 模式。
