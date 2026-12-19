// Deliberate practice with staged fictional vignettes. No patient facts from the agent case bank.
let current = 0,
  stage = 0,
  mistakes = [];
const picker = select(
  data.cases.map((item) => item[0]),
  (value) => {
    current = value;
    reset();
  },
);
const panel = stack();
app.append(el("label", "", "选择教学情境", picker), panel);
function reset() {
  stage = 0;
  mistakes = [];
  render();
}
function render() {
  const [name, opening, rounds, debrief] = data.cases[current];
  const transcript = el(
    "div",
    "stack tight box",
    label("教学情境 · " + name),
    el("p", "", opening),
  );
  for (let i = 0; i <= Math.min(stage, rounds.length - 1); i++) {
    if (rounds[i][0])
      transcript.append(
        el("p", "", el("strong", "", "线索 " + (i + 1) + "　"), rounds[i][0]),
      );
  }
  panel.replaceChildren(progress(stage, rounds.length), transcript);
  if (stage < rounds.length) {
    const [, q, a, b, c, why] = rounds[stage];
    const history = [
      opening,
      ...rounds.slice(0, stage + 1).map((r) => r[0]),
    ].filter(Boolean);
    panel.append(
      label("第 " + (stage + 1) + " / " + rounds.length + " 步"),
      choices(
        q,
        [a, b, c],
        why,
        (correct, result) => {
          if (!correct) mistakes.push(q);
          result.append(
            actions(
              btn(
                stage + 1 === rounds.length ? "复盘" : "查看下一条线索",
                () => {
                  stage++;
                  render();
                  window.scrollTo(0, 0);
                },
                "primary",
              ),
            ),
          );
        },
        history.join(" ") + "\n",
      ),
    );
  } else {
    panel.append(
      title("情境复盘"),
      note(debrief),
      hint(
        "本次答对 " +
          (rounds.length - mistakes.length) +
          " / " +
          rounds.length +
          " 步",
      ),
    );
    if (mistakes.length)
      panel.append(
        stack(label("建议回看"), ...mistakes.map((q) => el("p", "", q))),
      );
    panel.append(
      actions(
        btn("重新推理", reset),
        btn(
          "下一个情境",
          () => {
            current = (current + 1) % data.cases.length;
            picker.value = String(current);
            reset();
          },
          "primary",
        ),
      ),
    );
  }
}
reset();
