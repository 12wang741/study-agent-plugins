let exposed = 20,
  baseline = 8;
const panel = stack();
function render() {
  const rr = exposed / baseline;
  const or = (exposed * (100 - baseline)) / (baseline * (100 - exposed));
  const difference = exposed - baseline;
  panel.replaceChildren(
    table([
      ["模拟队列", "发病", "未发病", "总人数"],
      ["暴露", exposed, 100 - exposed, 100],
      ["非暴露", baseline, 100 - baseline, 100],
    ]),
    el(
      "div",
      "grid",
      metric("相对危险度 RR", rr.toFixed(2)),
      metric("比值比 OR", or.toFixed(2)),
      metric("风险差 RD", difference + " 个百分点"),
    ),
    note(
      "RR = " +
        exposed +
        "% ÷ " +
        baseline +
        "%。OR = (" +
        exposed +
        " × " +
        (100 - baseline) +
        ") ÷ (" +
        (100 - exposed) +
        " × " +
        baseline +
        ")。两组发病风险都较低时，OR 更接近 RR。",
    ),
    save(
      "同一随访期暴露组和非暴露组发病风险为 " +
        exposed +
        "%、" +
        baseline +
        "%。RR 和 OR 各是多少？",
      "RR 为两组风险之比，约 " +
        rr.toFixed(2) +
        "；OR 为两组优势之比，约 " +
        or.toFixed(2) +
        "。风险相差 " +
        difference +
        " 个百分点。",
    ),
  );
}
app.append(
  title("风险比与比值比"),
  hint("两组各 100 人，随访时长相同且无失访。观察结局变常见时两个指标的距离。"),
  el(
    "div",
    "grid",
    slider("暴露组发病风险", 1, 99, exposed, "%", (v) => {
      exposed = v;
      render();
    }),
    slider("非暴露组发病风险", 1, 99, baseline, "%", (v) => {
      baseline = v;
      render();
    }),
  ),
  panel,
);
render();
