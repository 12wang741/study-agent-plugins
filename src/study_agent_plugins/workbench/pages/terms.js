// Two-way retrieval with specific subject decks. No remote dictionaries.
let reverse = false,
  topic = 0;
const area = stack();
const selector = select(["全部主题", ...data.sets.map((s) => s[0])], (i) => {
  topic = i;
  restart();
});
const change = btn("英 → 中", () => {
  reverse = !reverse;
  change.textContent = reverse ? "中 → 英" : "英 → 中";
  restart();
});
app.append(
  el("div", "between", el("label", "", "词表", selector), change),
  area,
);
function restart() {
  const rows = topic ? data.sets[topic - 1][1] : data.sets.flatMap((s) => s[1]);
  const queue = shuffle(rows);
  const mistakes = [];
  let i = 0;
  function render() {
    const [term, meaning, context] = queue[i];
    const front = reverse ? meaning : term,
      answer = reverse ? term : meaning;
    const alternatives = shuffle(rows.filter((r) => r[0] !== term))
      .slice(0, 3)
      .map((r) => r[reverse ? 0 : 1]);
    area.replaceChildren(
      el(
        "div",
        "between",
        label("第 " + (i + 1) + " / " + queue.length + " 个词"),
        hint(reverse ? "选择英文" : "选择中文含义"),
      ),
      progress(i, queue.length),
      choices(front, [answer, ...alternatives], context, (ok, result) => {
        if (!ok) mistakes.push(queue[i]);
        result.append(
          actions(
            btn(
              i + 1 < queue.length ? "下一个" : "本轮回顾",
              () => {
                if (++i < queue.length) render();
                else {
                  area.replaceChildren(
                    title(
                      "答对 " +
                        (queue.length - mistakes.length) +
                        " / " +
                        queue.length +
                        " 个词",
                    ),
                    progress(1, 1),
                    actions(btn("重新洗牌", restart, "primary")),
                  );
                  for (const [en, cn, note] of mistakes)
                    area.append(
                      el(
                        "div",
                        "box",
                        el("b", "", en + " · " + cn),
                        hint(note),
                      ),
                    );
                }
              },
              "primary",
            ),
          ),
        );
      }),
    );
  }
  render();
}
restart();
