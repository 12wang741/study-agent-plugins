const topics = field(
  "每行一个学习单元，最多 20 个",
  "解剖 · 心脏瓣膜\n生理 · 心动周期\n诊断 · 心音听诊\n内科 · 瓣膜病",
  1200,
  true,
);
const available = field("每天可用分钟数", "45");
const days = field("可用天数", "7");
for (const x of [available, days]) {
  x.input.type = "number";
  x.input.min = 1;
}
const plan = stack();
function make() {
  const list = topics.input.value
    .split("\n")
    .map((x) => x.trim())
    .filter(Boolean);
  const n = Number(days.input.value),
    amount = Number(available.input.value);
  if (
    list.length < 1 ||
    list.length > 20 ||
    list.some((x) => x.length > 55) ||
    !Number.isInteger(n) ||
    n < 1 ||
    n > 60 ||
    !Number.isInteger(amount) ||
    amount < 10 ||
    amount > 480
  ) {
    plan.replaceChildren(
      note(
        "请输入 1–20 个单元，每个不超过 55 字，1–60 天，每天 10–480 分钟。",
        false,
      ),
    );
    return;
  }
  if (Math.ceil(list.length / n) > Math.floor(amount / 10)) {
    plan.replaceChildren(
      note(
        "每个单元至少留出 10 分钟。请增加天数或每日时长，或减少学习单元。",
        false,
      ),
    );
    return;
  }
  const schedule = Array.from({ length: n }, () => ({
    study: [],
    revisit: [],
  }));
  const studyDays = Math.max(
    Math.ceil(list.length / Math.floor(amount / 10)),
    Math.floor(n * 0.74),
    1,
  );
  list.forEach((topic, i) => {
    const day = Math.floor((i * studyDays) / list.length);
    schedule[day].study.push(topic);
    for (const wait of [1, 3, 7, 14, 28]) {
      if (day + wait < n) schedule[day + wait].revisit.push(topic);
    }
  });
  plan.replaceChildren(
    label("复习草案 · 不写入日历"),
    hint(
      "先用约 1/3 的可用时间闭卷回忆，再学新内容。没有新内容时可整段用于复习。",
    ),
  );
  const outline = [];
  schedule.forEach(({ study, revisit }, i) => {
    const reviewTime =
      study.length && revisit.length
        ? Math.min(amount - study.length * 10, Math.floor(amount / 3))
        : study.length
          ? 0
          : amount;
    const row = el(
      "section",
      "box stack tight",
      label("第 " + (i + 1) + " 天"),
    );
    if (study.length)
      row.append(
        el(
          "b",
          "",
          "新学 " + (amount - reviewTime) + " 分钟 · " + study.join("、"),
        ),
      );
    if (reviewTime > 0)
      row.append(
        el(
          "p",
          "",
          "回忆 " +
            reviewTime +
            " 分钟 · " +
            (revisit.join("、") || "自选薄弱点，重做一道错题"),
        ),
      );
    else if (revisit.length)
      row.append(hint("时间已满，可延后回顾：" + revisit.join("、")));
    outline.push([...row.children].map((x) => x.textContent).join("　"));
    plan.append(row);
  });
  const copy = field(
    "计划文本 · 可选中复制到笔记",
    outline.join("\n"),
    30000,
    true,
  );
  copy.input.readOnly = true;
  plan.prepend(
    el(
      "details",
      "box",
      el("summary", "", "复制复习计划"),
      copy.wrap,
      actions(btn("选择全文", () => copy.input.select())),
    ),
  );
  plan.append(
    el(
      "details",
      "box",
      el("summary", "", "复习方法卡"),
      el("p", "", course.front),
      note(course.back),
      save(course.front, course.back),
    ),
  );
}
app.append(
  title("给每个科目留出回忆时间"),
  hint("按输入顺序安排新内容，在时间窗内建议隔 1、3、7、14、28 天回顾。"),
  topics.wrap,
  el("div", "grid", available.wrap, days.wrap),
  actions(btn("排出计划", make, "primary")),
  plan,
);
for (const f of [topics, available, days])
  f.input.oninput = () => plan.replaceChildren();
make();
