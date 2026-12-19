const topic = field("科目或章节", "生理学 · 心动周期", 80);
const passage = field(
  "笔记正文",
  "心室等容收缩期，房室瓣[[关闭]]，动脉瓣[[关闭]]。\n心室射血期，动脉瓣[[开放]]。",
  5000,
  true,
);
const result = stack();
function build() {
  const lines = passage.input.value
    .split("\n")
    .map((s) => s.trim())
    .filter(Boolean);
  result.replaceChildren();
  const deck = [];
  for (const line of lines) {
    const matches = [...line.matchAll(/\[\[([^\[\]]+)\]\]/g)];
    const q = line.replace(/\[\[[^\[\]]+\]\]/g, "______");
    if (
      !matches.length ||
      /\[\[|\]\]/.test(q) ||
      matches.some((m) => !m[1].trim()) ||
      !q.replaceAll("______", "").trim() ||
      line.length > 300
    ) {
      result.replaceChildren(
        note(
          "每行需有上下文和完整的 [[关键词]]，长度不超过 300 字。请检查第 " +
            (deck.length + 1) +
            " 行。",
          false,
        ),
      );
      return;
    }
    deck.push([q, matches.map((m) => m[1].trim()).join(" ； ")]);
  }
  if (!topic.input.value.trim() || deck.length < 1 || deck.length > 32) {
    result.replaceChildren(note("请填写科目和 1–32 行笔记。", false));
    return;
  }
  for (const [q, a] of deck) {
    const response = stack();
    result.append(el("section", "box stack tight", el("b", "", q), response));
    response.append(
      btn("揭晓", () =>
        response.replaceChildren(note(a), save(q, a, topic.input.value.trim())),
      ),
    );
  }
}
app.append(
  title("把笔记变成填空题"),
  hint("每行一题，用双层方括号标出要隐藏的部分。先回忆，再选择要收藏的卡片。"),
  topic.wrap,
  passage.wrap,
  actions(btn("生成练习", build, "primary")),
  result,
);
for (const i of [topic.input, passage.input])
  i.oninput = () => result.replaceChildren();
build();
