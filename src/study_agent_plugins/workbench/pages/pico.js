const inputs = [
  field("P　研究人群", "成人高血压患者", 70),
  field("I　干预或暴露", "有氧运动", 70),
  field("C　对照", "常规活动", 70),
  field("O　结局指标", "收缩压变化", 70),
];
const display = stack(),
  results = stack();
const query = field(
  "检索式 · 可编辑",
  "hypertension AND aerobic exercise AND blood pressure",
  300,
);
const run = btn(
  "检索论文",
  async () => {
    const value = query.input.value.trim();
    if (!value) {
      results.replaceChildren(note("请填写检索词。", false));
      return;
    }
    run.disabled = true;
    for (const item of [...inputs, query]) item.input.disabled = true;
    rebuild.disabled = true;
    results.replaceChildren(hint("正在检索…"));
    try {
      const response = await call("search_papers", {
        query: value,
        scope: "all",
        limit: 5,
      });
      const down = response.sources
        .filter((s) => s.status !== "ok")
        .map((s) => s.source);
      results.replaceChildren(
        label("检索结果 · " + response.papers.length + " 条"),
      );
      if (down.length)
        results.append(note("以下来源暂不可用：" + down.join("、"), false));
      if (!response.papers.length)
        results.append(hint("本次未取得论文。可减少限定词或改用英文同义词。"));
      for (const p of response.papers) {
        results.append(
          el(
            "article",
            "stack tight box",
            el("strong", "", p.title),
            hint(
              [
                p.journal,
                p.date,
                p.doi && "DOI " + p.doi,
                p.pmid && "PMID " + p.pmid,
              ]
                .filter(Boolean)
                .join(" · "),
            ),
            el("p", "", p.excerpt || "暂无可读摘要"),
          ),
        );
      }
    } catch (e) {
      results.replaceChildren(note(e.message, false));
    } finally {
      run.disabled = rebuild.disabled = false;
      for (const item of [...inputs, query]) item.input.disabled = false;
    }
  },
  "primary",
);
function build() {
  const [p, i, c, o] = inputs.map((x) => x.input.value.trim());
  if (![p, i, c, o].every(Boolean)) {
    display.replaceChildren(hint("补齐四个要素后生成研究问题。"));
    return;
  }
  const question =
    "在" + p + "中，与" + c + "相比，" + i + "对" + o + "有什么影响？";
  display.replaceChildren(
    note(question),
    save(
      question,
      "研究计划 · 确认纳排标准、研究设计和偏倚风险，再提取效应量与置信区间。当前尚无研究结论。",
      "循证问题",
    ),
  );
}
const rebuild = btn("用人群和干预更新检索式", () => {
  query.input.value = inputs
    .slice(0, 2)
    .map((x) => x.input.value.trim())
    .filter(Boolean)
    .join(" AND ");
  results.replaceChildren();
});
app.append(
  label("PICO · 拆解可检索的问题"),
  el("div", "grid", ...inputs.map((x) => x.wrap)),
  display,
  query.wrap,
  hint(
    "仅在点击检索时将检索式发送给文献源。请使用学术关键词，避免填写个人信息。",
  ),
  actions(rebuild, run),
  results,
);
if (!window.zhixing) {
  run.disabled = true;
  run.textContent = "请在工作台中检索";
}
for (const x of inputs)
  x.input.oninput = () => {
    build();
    query.input.value = "";
    results.replaceChildren();
  };
query.input.oninput = () => results.replaceChildren();
build();
