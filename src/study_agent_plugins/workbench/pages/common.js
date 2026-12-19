// Trusted templates contain markup. User text and returned data are always text nodes.
const app = document.getElementById("app");
const foot = document.getElementById("foot");
const data = course.data || {};
function el(tag, cls, ...children) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  node.append(...children);
  return node;
}
function btn(text, click, cls = "") {
  const button = el("button", cls, text);
  button.type = "button";
  button.addEventListener("click", click);
  return button;
}
const stack = (...nodes) => el("div", "stack tight", ...nodes);
const actions = (...nodes) => el("div", "actions", ...nodes);
const hint = (text) => el("p", "muted", text);
const title = (text) => el("h2", "", text);
const label = (text) => el("div", "eyebrow", text);
function select(items, change) {
  const picker = el("select");
  items.forEach((text, i) => picker.add(new Option(text, String(i))));
  picker.onchange = () => change(Number(picker.value));
  return picker;
}
function note(text, good = true) {
  const node = el("div", good ? "feedback" : "warning", text);
  node.setAttribute("role", "status");
  return node;
}
function field(text, value = "", max = 300, multi = false) {
  const input = el(multi ? "textarea" : "input");
  input.maxLength = max;
  input.value = value;
  return { input, wrap: el("label", "", text, input) };
}
function shuffle(items) {
  const list = [...items];
  for (let i = list.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [list[i], list[j]] = [list[j], list[i]];
  }
  return list;
}
function progress(current, total) {
  const fill = el("div", "bar");
  fill.style.width = (100 * current) / total + "%";
  return el("div", "track", fill);
}
const call = (name, args = {}) => window.zhixing.callTool(name, args);
function save(front, back, topic = course.name, onSaved) {
  if (course.portable) {
    const summary = el("summary", "", "查看问答卡");
    return el(
      "details",
      "card-note",
      summary,
      el("p", "output", front + "\n" + back),
    );
  }
  const msg = el("span", "card-note");
  msg.setAttribute("role", "status");
  const button = btn("加入复习", async () => {
    button.disabled = true;
    msg.className = "card-note";
    msg.textContent = "等待确认…";
    try {
      const result = await call("save_card", { topic, front, back });
      msg.textContent = result.added ? "已加入工作台复习" : "已在复习列表中";
      button.textContent = "已加入";
      if (onSaved) onSaved(result);
    } catch (e) {
      button.disabled = false;
      msg.className = "card-note error";
      msg.textContent = e.message;
    }
  });
  return actions(button, msg);
}
function choices(
  question,
  answers,
  explanation,
  after,
  extra = "",
  topic = course.name,
) {
  const buttons = stack();
  const result = stack();
  const options = shuffle(answers);
  options.forEach((answer, i) => {
    const button = btn(
      "",
      () => {
        const correct = answer === answers[0];
        for (const [index, node] of [...buttons.children].entries()) {
          node.disabled = true;
          if (options[index] === answers[0]) {
            node.classList.add("right");
            node.firstChild.textContent = "✓";
          } else if (node === button) {
            node.classList.add("wrong");
            node.firstChild.textContent = "×";
          }
        }
        const feedback = note(
          stack(
            el("strong", "", correct ? "答对了" : "参考答案 · " + answers[0]),
            el("p", "", explanation),
          ),
          correct,
        );
        result.replaceChildren(
          feedback,
          save(
            extra.slice(0, Math.max(0, 300 - question.length)) + question,
            answers[0] + "。 " + explanation,
            topic,
          ),
        );
        after(correct, result);
        feedback.tabIndex = -1;
        feedback.focus({ preventScroll: true });
        feedback.scrollIntoView({ block: "nearest" });
      },
      "option",
    );
    button.append(
      el("span", "badge", String.fromCharCode(65 + i)),
      el("span", "", answer),
    );
    buttons.append(button);
  });
  return stack(title(question), buttons, result);
}
function slider(text, min, max, start, unit, onInput, step = 1) {
  const control = el("input");
  Object.assign(control, { type: "range", min, max, step, value: start });
  const readout = el("strong", "eyebrow", start + unit);
  control.oninput = () => {
    readout.textContent = control.value + unit;
    onInput(Number(control.value));
  };
  return el("label", "", el("span", "between", text, readout), control);
}
function metric(name, value) {
  return el("div", "box", hint(name), el("strong", "number", value));
}
function table(rows) {
  const t = el("table", "table");
  rows.forEach((cells, i) => {
    const row = el("tr");
    cells.forEach((value, j) => {
      const cell = el(i && j ? "td" : "th", "", String(value));
      if (!i || !j) cell.scope = i ? "row" : "col";
      row.append(cell);
    });
    t.append(row);
  });
  return t;
}
foot.textContent =
  course.source || "教学练习 · 请对照课程教材核对，练习结果不计入正式成绩。";
