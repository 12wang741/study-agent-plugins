const panel = stack();
const status = el("p", "eyebrow");
status.setAttribute("role", "status");
const front = field("正面", "", 300),
  back = field("背面", "", 600, true);
const manual = el("details", "box", el("summary", "", "自制复习卡"));
const preview = stack();
manual.append(
  stack(
    front.wrap,
    back.wrap,
    btn("预览卡片", () => {
      const q = front.input.value.trim(),
        a = back.input.value.trim();
      if (!q || !a) {
        preview.replaceChildren(note("请先补齐问题与答案。", false));
        return;
      }
      preview.replaceChildren(
        el("b", "", q),
        el("p", "", a),
        save(q, a, "自制复习卡", (result) => {
          if (result.added) {
            status.textContent = "已加入工作台复习 · 队列已更新";
            front.input.value = back.input.value = "";
            manual.open = false;
            preview.replaceChildren();
            load();
            window.scrollTo(0, 0);
          }
        }),
      );
    }),
    preview,
  ),
);
for (const input of [front.input, back.input])
  input.oninput = () => preview.replaceChildren();
app.append(status, panel, manual);
async function load() {
  panel.replaceChildren(hint("读取复习队列…"));
  try {
    const { total, due, reviewed, current, intervals, next_review_at } =
      await call("srs_due");
    const stats = el(
      "div",
      "grid",
      metric("今日待复习", due),
      metric("今日已复习", reviewed),
      metric("卡片总数", total),
    );
    const controls = actions(btn("刷新队列", load));
    const forecast = el("div");
    const more = btn("未来七天", async () => {
      more.disabled = true;
      try {
        const { days } = await call("srs_stats");
        forecast.replaceChildren(
          ...days.map(({ day, count }) =>
            el("div", "between", hint(day), el("strong", "", count + " 张")),
          ),
        );
      } catch (e) {
        forecast.replaceChildren(note(e.message, false));
      } finally {
        more.disabled = false;
      }
    });
    controls.append(more);
    panel.replaceChildren(stats);
    if (!current) {
      panel.append(
        title(total ? "今天的复习已完成" : "还没有卡片"),
        hint(
          next_review_at
            ? "下一批卡片将在 " + next_review_at + " 到期。"
            : "从任一学科练习中加入复习，或在下方创建卡片。",
        ),
      );
    } else {
      const area = stack();
      const question = el(
        "section",
        "box stack",
        label(current.topic),
        title(current.front),
        area,
      );
      panel.append(question);
      area.append(
        btn(
          "查看答案",
          () => {
            const grades = actions();
            const error = el("div");
            let saving = false;
            for (const [rating, name] of [
              ["again", "重来"],
              ["hard", "困难"],
              ["good", "良好"],
              ["easy", "简单"],
            ]) {
              const interval = intervals[rating];
              const button = btn(name + " · " + interval + " 天", async () => {
                if (saving) return;
                saving = true;
                for (const b of [...grades.children, ...controls.children])
                  b.disabled = true;
                try {
                  const result = await call("srs_review", {
                    card_id: current.id,
                    expected_review_count: current.review_count,
                    rating,
                  });
                  status.textContent =
                    "已记录自评 · 下次复习 " + result.next_review_at;
                  await load();
                } catch (e) {
                  error.replaceChildren(note(e.message, false));
                  saving = false;
                  for (const b of [...grades.children, ...controls.children])
                    b.disabled = false;
                }
              });
              grades.append(button);
            }
            area.replaceChildren(
              el("p", "output", current.back),
              hint(current.source || "工作台复习卡"),
              hint("根据这次实际回忆选择难度。确认后才会调整排期。"),
              grades,
              error,
            );
          },
          "primary",
        ),
      );
    }
    panel.append(controls, forecast);
  } catch (e) {
    panel.replaceChildren(note(e.message, false), actions(btn("重试", load)));
  }
}
if (course.portable) {
  status.textContent = "兼容模式 · 本页可临时回忆，四级排期需新版工作台。";
  const [question, answer] = [course.front, course.back];
  const hintBox = stack();
  panel.append(
    title(question),
    btn("查看答案", () => hintBox.replaceChildren(note(answer))),
    hintBox,
  );
} else load();
