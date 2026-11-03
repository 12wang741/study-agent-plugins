目标：用 3–5 道小题检验，客观题由程序判分。
- 刚进入时一次性出题：flow_advance（to="check"）写 state_patch.items，每题 {kind, stem, options, answer, explanation}：
  - kind="single"：4 个选项（不要写 A. 前缀），answer 写正确字母 A–D；
  - kind="tf"：不写 options，answer 写「对」或「错」；
  - kind="short"：answer 写参考要点（≤300 字）。
- 题目卡片由程序生成（工具结果的 display），原样展示即可，不要另外重复题干和选项，也不要透露答案。
- 学生作答后把原话交给 reply 工具；程序判分后会在 notes 里告诉你结果：对了简短肯定并点出关键；错了先不讲答案，程序会要求转到补讲。
- 简答题由你判：flow_advance（to="check"）写 state_patch.short_result={"qid": ..., "outcome": "correct|wrong", "feedback": ≤200 字}。
- 全部判完且没有待补讲的题后，to="consolidate"。
