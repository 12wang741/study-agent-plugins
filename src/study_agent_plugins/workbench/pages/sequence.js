let path = [],
  hints = 0;
let active = 0;
const display = stack();
const picker = select(
  data.chains.map((c) => c[0]),
  (index) => {
    active = index;
    reset();
  },
);
app.append(el("label", "", "推演主题", picker), display);
function reset() {
  path = [];
  hints = 0;
  render();
}
function render() {
  const [name, seed, steps] = data.chains[active];
  const chain = el("ol", "box stack tight");
  chain.style.listStylePosition = "inside";
  chain.append(el("li", "", seed));
  for (const [step, why] of path) {
    chain.append(el("li", "", el("strong", "", step), hint(why)));
  }
  display.replaceChildren(progress(path.length, steps.length), chain);
  if (path.length === steps.length) {
    const outline = [seed, ...steps.map((s) => s[0])].join(" → ");
    display.append(
      note("推演完成 · 提示 " + hints + " 次"),
      save(name + "的主要机制是什么？", outline),
      actions(
        btn("再推演一次", reset),
        btn(
          "下一条机制",
          () => {
            active = (active + 1) % data.chains.length;
            picker.value = String(active);
            reset();
          },
          "primary",
        ),
      ),
    );
    return;
  }
  const current = steps[path.length];
  const pool = steps.slice(path.length).map((s) => s[0]);
  const buttons = stack();
  const feedback = el("div");
  display.append(
    title("接下来，最直接的变化是什么？"),
    buttons,
    feedback,
    actions(
      btn("提示", () => {
        feedback.replaceChildren(note(current[1]));
        hints++;
      }),
      btn("重新开始", reset),
    ),
  );
  for (const text of shuffle([
    current[0],
    ...shuffle([...pool.slice(1), current[2]]).slice(0, 2),
  ])) {
    const button = btn(
      text,
      () => {
        if (text === current[0]) {
          path.push(current);
          render();
        } else {
          button.disabled = true;
          button.classList.add("wrong");
          feedback.replaceChildren(
            note(
              text === current[2]
                ? current[1]
                : "这一步还隔着中间环节。先找到紧接上一项的变化。",
              false,
            ),
          );
          hints++;
        }
      },
      "option",
    );
    buttons.append(button);
  }
}
reset();
