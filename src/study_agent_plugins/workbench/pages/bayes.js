let prevalence = 5,
  sensitivity = 90,
  specificity = 95;
const panel = stack();
function render() {
  const tp = prevalence * sensitivity,
    fn = prevalence * (100 - sensitivity);
  const fp = (100 - prevalence) * (100 - specificity),
    tn = (100 - prevalence) * specificity;
  const pct = (a, b) => (b ? ((100 * a) / b).toFixed(1) + "%" : "无定义");
  const ppv = pct(tp, tp + fp),
    npv = pct(tn, tn + fn);
  panel.replaceChildren(
    table([
      ["10,000 人", "有病", "无病", "合计"],
      ["检测阳性", tp, fp, tp + fp],
      ["检测阴性", fn, tn, fn + tn],
      ["合计", tp + fn, fp + tn, 10000],
    ]),
    el(
      "div",
      "grid",
      metric("阳性预测值 · PPV", ppv),
      metric("阴性预测值 · NPV", npv),
    ),
    note(
      "阳性预测值 = 真阳性 ÷ 全部阳性。在这个样本中，" +
        (tp + fp) +
        " 名阳性者中有 " +
        tp +
        " 名真阳性。保持灵敏度与特异度不变，降低患病率再观察。",
    ),
    save(
      "患病率 " +
        prevalence +
        "%，灵敏度 " +
        sensitivity +
        "%，特异度 " +
        specificity +
        "%，阳性预测值是多少？",
      tp + " ÷ " + (tp + fp) + " = " + ppv + "。阴性预测值为 " + npv + "。",
    ),
  );
}
app.append(
  title("一次阳性意味着什么？"),
  hint("这是一个虚拟万人队列，以参照标准判定有病与无病。"),
  el(
    "div",
    "grid",
    slider("患病率", 1, 99, prevalence, "%", (v) => {
      prevalence = v;
      render();
    }),
    slider("灵敏度", 1, 100, sensitivity, "%", (v) => {
      sensitivity = v;
      render();
    }),
    slider("特异度", 1, 100, specificity, "%", (v) => {
      specificity = v;
      render();
    }),
  ),
  panel,
);
render();
