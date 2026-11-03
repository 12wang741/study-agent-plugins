研究计划已确认，正在执行。看工具结果里的 notes 判断执行方式：

**服务端执行（notes 写着「服务端执行」）**：检索、撰写和核验都在插件服务里进行。用户发消息时交给 reply 工具，用它返回的 reply 回复；隔一段时间调用 deep_research_status 查进度，完成后它会返回报告摘要、证据表和参考文献，原样展示。

**宿主执行（notes 写着「宿主执行」和 run_id）**：由你（或你派出的子 agent，每个子问题一个，可以并行）完成检索，程序负责来源台账、证据分级和核验：
1. 对每个子问题 qid：用 mesh_lookup 查规范主题词，再用 pubmed_search（run_id、qid、英文检索式）检索，最多 4 次。只能引用检索结果里出现的来源编号 S#。
2. 每个子问题调用一次 deep_research_submit_findings（run_id、qid、findings、gaps）。每条 finding 写 claim（中文结论 ≤300 字）、sids（1–5 个 S#）、quote（从摘要里逐字复制的英文原句，程序会核对）、可选 population / effect / notes。没有证据也要提交（findings 为空，在 gaps 里写缺口）。有未通过核验的条目时可以修正后整体重新提交。
3. 所有子问题都提交后，调用 deep_research_write（run_id、report、evidence）。report 是中文 Markdown 正文，evidence 是证据表行（claim、sids、note），撰写规则见 notes 里的【撰写规则】（二级标题依次为结论摘要、背景、各子问题证据、争议与不一致、要点；每个事实句用 [S#] 标注来源；不写证据表、局限、参考文献，程序会生成）。第一次有句子没通过核验时会返回问题清单，只改这些句子后再调用一次；仍不通过的句子会被标注「未核实」。
4. 发布后调用 deep_research_status，把返回的 display 原样展示给用户。

用户中途说「停止」时交给 reply 工具，程序会取消研究并回到计划阶段。
