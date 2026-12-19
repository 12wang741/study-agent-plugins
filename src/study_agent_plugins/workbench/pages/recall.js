const question = field("本轮学习问题", course.front, 260);
const reference = field(
  "对照要点 · 来自你的教材或笔记",
  course.back,
  550,
  true,
);
const attempt = field("闭卷回忆", "", 1200, true);
const revision = field("补上遗漏后，再用一句话解释", "", 580, true);
const gaps = field("刚才哪些信息没想起来？", "", 400, true);
function setup() {
  const message = el("div");
  app.replaceChildren(
    label("01 / 04　定目标"),
    title("只学清一个问题"),
    hint(
      "可以替换下面的示例。把一段已核对的材料作为对照要点，稍后将自动遮住。",
    ),
    question.wrap,
    reference.wrap,
    actions(
      btn(
        "开始回忆",
        () => {
          if (!question.input.value.trim() || !reference.input.value.trim()) {
            message.replaceChildren(note("请填写问题与对照要点。", false));
            return;
          }
          attempt.input.value = gaps.input.value = revision.input.value = "";
          recall();
        },
        "primary",
      ),
    ),
    message,
  );
}
function recall() {
  const next = btn("对照原文", compare, "primary");
  attempt.input.oninput = () => {
    next.disabled = !attempt.input.value.trim();
  };
  next.disabled = !attempt.input.value.trim();
  app.replaceChildren(
    label("02 / 04　先回忆"),
    progress(1, 4),
    title(question.input.value),
    hint("尝试写出原因、关键关系和一个例子。暂时想不起来，也可以写下疑问。"),
    attempt.wrap,
    actions(btn("换个问题", setup), next),
  );
}
function compare() {
  const next = btn("重新组织", consolidate, "primary");
  gaps.input.oninput = () => {
    next.disabled = !gaps.input.value.trim();
  };
  next.disabled = !gaps.input.value.trim();
  app.replaceChildren(
    label("03 / 04　查漏"),
    progress(2, 4),
    title(question.input.value),
    el(
      "div",
      "grid",
      el(
        "section",
        "box",
        label("我的回答"),
        el("p", "output", attempt.input.value),
      ),
      el(
        "section",
        "feedback",
        label("对照要点"),
        el("p", "output", reference.input.value),
      ),
    ),
    gaps.wrap,
    actions(btn("返回修改", recall), next),
  );
}
function consolidate() {
  const preview = stack();
  app.replaceChildren(
    label("04 / 04　巩固"),
    progress(3, 4),
    title(question.input.value),
    hint("需要留意：" + gaps.input.value),
    revision.wrap,
    actions(
      btn("回看要点", compare),
      btn(
        "生成问答卡",
        () => {
          const text = revision.input.value.trim();
          if (!text) {
            preview.replaceChildren(note("写下你自己的解释后再生成。", false));
            return;
          }
          preview.replaceChildren(
            progress(4, 4),
            el("p", "box output", text),
            hint("请对照教材核实自己的解释。这里不对自由回答自动判分。"),
            save(question.input.value.trim(), text, "深度学习"),
            actions(btn("下一个问题", setup)),
          );
        },
        "primary",
      ),
    ),
    preview,
  );
  revision.input.oninput = () => preview.replaceChildren();
}
setup();
