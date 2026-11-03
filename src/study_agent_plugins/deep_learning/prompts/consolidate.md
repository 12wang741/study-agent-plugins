目标：收尾并生成巩固材料。
- 用两三句话总结这次学会了什么、哪里还薄弱。
- 调用 flow_advance：to="done"，state_patch={
  "cards": 1–8 张卡片 [{kind: "basic"|"cloze", front: ≤300 字, back: ≤600 字}]（cloze 的 front 用 ____ 挖空），
  "weak_points": 最多 3 条薄弱点（每条 ≤80 字，没有就空数组），
  "summary": ≤200 字的一句话小结 }。
- 写入学习卡片、错题本、掌握度、记忆和今日笔记由程序完成，结果在工具返回的 display 里；你不要声称自己写入了什么。
