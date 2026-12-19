const { mean, sd, levels } = data;
let n = 25;
let level = 1;
let samples = [];
const panel = stack();
const picker = select(
  levels.map(([p]) => p + "%"),
  (i) => {
    level = i;
    render();
  },
);
picker.value = "1";
function repeat() {
  // Under the normal model, the standardised sample mean has a standard normal distribution.
  samples = Array.from(
    { length: 30 },
    () =>
      Math.sqrt(-2 * Math.log(1 - Math.random())) *
      Math.cos(2 * Math.PI * Math.random()),
  );
  render();
}
function render() {
  const [confidence, z] = levels[level];
  const se = sd / Math.sqrt(n),
    margin = z * se;
  const values = samples.map((u) => mean + u * se);
  const covered = samples.filter((u) => Math.abs(u) <= z).length;
  const span = Math.max(
    27,
    Math.max(...samples.map(Math.abs)) * se + margin + 1,
  );
  const x = (v) => 300 + ((v - mean) * 270) / span;
  const intervals = values
    .map((value, i) => {
      const y = 21 + 10 * i;
      const hit = Math.abs(samples[i]) <= z;
      const stroke = hit ? "var(--accent)" : "var(--warn)";
      return (
        '<g stroke="' +
        stroke +
        '" stroke-width="2"><line x1="' +
        x(value - margin) +
        '" x2="' +
        x(value + margin) +
        '" y1="' +
        y +
        '" y2="' +
        y +
        '"' +
        (hit ? "" : ' stroke-dasharray="5 2"') +
        '/><circle cy="' +
        y +
        '" cx="' +
        x(value) +
        '" r="2.2" fill="' +
        stroke +
        '"/></g>'
      );
    })
    .join("");
  const figure = el("div");
  figure.innerHTML =
    '<svg role="img" viewBox="0 0 600 356" aria-label="30 个区间，覆盖总体均值的有 ' +
    covered +
    ' 个"><path stroke="var(--muted)" stroke-dasharray="4 5" d="M300 8V323"/>' +
    intervals +
    '<g fill="var(--muted)" font-size="17" text-anchor="middle">' +
    [-1, 0, 1]
      .map(
        (f) =>
          '<text x="' +
          (300 + f * 245) +
          '" y="347">' +
          (mean + ((f * 245) / 270) * span).toFixed(1) +
          "</text>",
      )
      .join("") +
    "</g></svg>";
  panel.replaceChildren(
    el(
      "div",
      "grid",
      metric("标准误 σ / √n", se.toFixed(2)),
      metric("区间半宽", margin.toFixed(2)),
      metric("覆盖总体均值", covered + " / 30"),
    ),
    figure,
    hint(
      "每条横线表示一次抽样的区间，点是样本均值。未覆盖竖线 μ 的区间用虚线表示。",
    ),
    note(
      "第一组样本的 " +
        confidence +
        "% 置信区间为 " +
        values[0].toFixed(2) +
        " ± " +
        margin.toFixed(2) +
        "，即 [" +
        (values[0] - margin).toFixed(2) +
        ", " +
        (values[0] + margin).toFixed(2) +
        "]。",
    ),
    el(
      "p",
      "",
      "同一方法重复抽样，长期约有 " +
        confidence +
        "% 的区间覆盖固定的总体均值。每批 30 次的结果会波动。滑动样本量时保留同一组标准化偏差，便于比较区间宽度。",
    ),
    save(
      "正态总体 σ = " +
        sd +
        "，n = " +
        n +
        " 时，均值的 " +
        confidence +
        "% 置信区间半宽是多少？",
      "z × σ / √n ≈ " +
        z.toFixed(3) +
        " × " +
        sd +
        " / √" +
        n +
        " ≈ " +
        margin.toFixed(2) +
        "。已知总体标准差，采用双侧区间。",
    ),
  );
}
app.append(
  title("区间能覆盖总体均值吗？"),
  hint(
    "设定正态总体 μ = " +
      mean +
      "，σ = " +
      sd +
      "。独立抽样 30 次，观察每次为总体均值构造的双侧区间。",
  ),
  el(
    "div",
    "grid",
    slider(
      "每组样本量 n",
      10,
      200,
      n,
      "",
      (value) => {
        n = value;
        render();
      },
      5,
    ),
    el("label", "", "置信水平", picker),
  ),
  actions(btn("重新抽样 30 次", repeat, "primary")),
  panel,
);
repeat();
