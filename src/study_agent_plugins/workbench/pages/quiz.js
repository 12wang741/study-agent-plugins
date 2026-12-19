// Each item is [prompt, correct, distractor, distractor, rationale].
function start(items, topic, returnToEditor, all = items) {
  const queue = shuffle(items);
  const missed = [];
  let index = 0;
  function show() {
    const [question, answer, b, c, explanation] = queue[index];
    app.replaceChildren(
      el(
        "div",
        "between",
        label(topic + " · 第 " + (index + 1) + " / " + queue.length + " 题"),
        returnToEditor
          ? btn("编辑题库", returnToEditor)
          : btn("重新练习", () => start(all, topic)),
      ),
      progress(index, queue.length),
      choices(
        question,
        [answer, b, c],
        explanation,
        (correct, result) => {
          if (!correct) missed.push(queue[index]);
          result.append(
            actions(
              btn(
                index + 1 === queue.length ? "本轮回顾" : "下一题",
                () => {
                  if (++index === queue.length) finish();
                  else show();
                  window.scrollTo(0, 0);
                },
                "primary",
              ),
            ),
          );
        },
        "",
        returnToEditor ? topic : course.name,
      ),
    );
  }
  function finish() {
    app.replaceChildren(
      label("本轮回顾"),
      progress(queue.length, queue.length),
      title(
        "答对 " + (queue.length - missed.length) + " / " + queue.length + " 题",
      ),
      actions(
        ...(missed.length
          ? [
              btn(
                "重练错题",
                () => start(missed, topic, returnToEditor, all),
                "primary",
              ),
            ]
          : []),
        btn("再练一轮", () => start(all, topic, returnToEditor)),
        ...(returnToEditor ? [btn("编辑题库", returnToEditor)] : []),
      ),
    );
    for (const [q, a, , , why] of missed) {
      app.append(
        el(
          "section",
          "box stack tight",
          el("b", "", q),
          el("p", "", a + "。 " + why),
          save(q, a + "。 " + why, returnToEditor ? topic : course.name),
        ),
      );
    }
  }
  show();
}
if (data.editable) {
  sheet(
    data.items,
    "使用自己的选择题",
    "每行一道题，依次为题干、正确答案、两个干扰项、解析。五列之间用制表符分隔，省略表头。练习时会打乱选项。",
    (rows) => {
      if (rows.length < 1 || rows.length > 100) return "请提供 1–100 道题。";
      const seen = new Set();
      for (const [i, row] of rows.entries()) {
        const where = "第 " + (i + 1) + " 题";
        if (row.length !== 5 || !row.every(Boolean))
          return where + "需要五列非空文本，请检查制表符。";
        if (
          row[0].length > 300 ||
          row.slice(1, 4).some((v) => v.length > 150) ||
          row[4].length > 440
        )
          return where + "过长。题干最多 300 字，选项 150 字，解析 440 字。";
        if (new Set(row.slice(1, 4)).size !== 3)
          return where + "含有重复选项。";
        if (seen.has(row[0])) return where + "与前面题目重复。";
        seen.add(row[0]);
      }
    },
    start,
  );
} else start(data.items, course.subjects[0]);
