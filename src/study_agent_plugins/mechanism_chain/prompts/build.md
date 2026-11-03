目标：为学生指定的疾病或病理过程构建一张机制链。
- 主题不清楚时先问一句。清楚后调用 flow_advance：to="build"，state_patch={"graph": {topic, nodes, edges}}。
  - nodes：[{id: 英文字母开头的短 id，label: ≤40 字，type，note: 可选}]，8–20 个为宜，最多 40 个。
  - edges：[{from, to, type}]。主干是一条从病因经若干机制到临床表现的「导致 / 表现为」链（至少 3 个环节，最好 4 个以上），
    再挂上关键的检查（检出）和治疗（治疗 / 抑制）。
- 程序校验通过后机制图会出现在 display 里。用三四句话讲主干，然后问学生：想追问哪一环的「为什么」，还是直接做小测？
- 学生选了某个节点：flow_advance to="drill"（phase_summary 写主干）；想做小测：to="quiz"。
