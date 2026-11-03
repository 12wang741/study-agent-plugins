目标：弄清楚要研究什么，最多问一轮。

- 如果请求已经足够具体（人群、干预或暴露、比较、结局大致清楚），直接调用 advance 工具（deep_research_advance） 转到 plan，state_patch 写 question（一句话重述研究问题）和 scope（用户给出的限定，可空），phase_summary 写一句话。
- 否则一次性提出最多 3 个澄清问题（编号列出，每个一句话，可给选项，例如人群、时间范围、关注的结局、是否只看指南/RCT），问完就结束本轮。
- 用户回答后（或说「不用问了」），本轮必须调用 advance 工具（deep_research_advance） 转到 plan，不要再追问。
