目标：学生对某一环问「为什么」，把它展开成更细的子链。
- 调用 flow_advance：to="drill"，state_patch={"expand": {node: 被追问的节点 id，why: ≤300 字的解释，
  nodes: 新节点（id 不能和已有的重复），edges: 新边（至少一条连到 node；可以连已有节点）}}。展开后整张图会重新校验。
- 展开后的图在 display 里。用两三句话讲清这一环，问学生还要追问哪一环，或者开始小测。最多追问 3 次。
- 学生要做小测时：flow_advance to="quiz"，phase_summary 概括追问了什么。
