let half = 4,
  time = 8;
const viewport = stack();
const summary = el("div", "grid");
const output = stack();
function render() {
  const remaining = 100 * Math.pow(2, -time / half);
  const x = (h) => 56 + 22 * h;
  const y = (h) => 196 - 160 * Math.pow(2, -h / half);
  const points = Array.from(
    { length: 241 },
    (_, i) => x(i / 10) + "," + y(i / 10),
  ).join(" ");
  const grid = [0, 25, 50, 75, 100]
    .map(
      (p) =>
        '<path d="M56 ' +
        (196 - 1.6 * p) +
        'h528" stroke="var(--rule)"/><text x="48" text-anchor="end" y="' +
        (201 - 1.6 * p) +
        '">' +
        p +
        "%</text>",
    )
    .join("");
  const ticks = [0, 4, 8, 12, 16, 20, 24]
    .map(
      (t) =>
        '<text text-anchor="middle" x="' + x(t) + '" y="218">' + t + "h</text>",
    )
    .join("");
  // All substitutions below are numeric coordinates derived from the two sliders.
  viewport.innerHTML =
    '<svg role="img" aria-label="模拟药物浓度随时间的衰减曲线" viewBox="0 0 620 230" fill="var(--muted)" font-size="15">' +
    grid +
    ticks +
    '<polyline fill="none" stroke="var(--accent)" stroke-width="3" points="' +
    points +
    '"/>' +
    '<path fill="none" stroke="var(--other)" stroke-dasharray="5 4" d="M' +
    x(time) +
    " 196 V" +
    y(time) +
    ' H56"/>' +
    '<circle r="6" fill="var(--other)" cx="' +
    x(time) +
    '" cy="' +
    y(time) +
    '"/></svg>';
  summary.replaceChildren(
    metric("经历半衰期", (time / half).toFixed(2) + " 个"),
    metric(
      "相对浓度",
      remaining < 0.01 ? "<0.01%" : remaining.toFixed(2) + "%",
    ),
  );
  output.replaceChildren(
    note(
      "剩余百分比 = 100% × (½)ᴺ，N 为经过的半衰期数。每过一个半衰期，剩余量再减半。",
    ),
    save(
      "一级消除时，经过 " +
        time +
        " 小时，半衰期为 " +
        half +
        " 小时，相对浓度是多少？",
      "100% × (½)^(" +
        time +
        "/" +
        half +
        ") ≈ " +
        remaining.toPrecision(3) +
        "%。假定瞬时分布，无后续输入。",
    ),
  );
}
app.append(
  label("一级消除模型 · 初始浓度归一到 100%"),
  summary,
  viewport,
  el(
    "div",
    "grid",
    slider("消除半衰期", 1, 12, half, " 小时", (v) => {
      half = v;
      render();
    }),
    slider("观察时间", 0, 24, time, " 小时", (v) => {
      time = v;
      render();
    }),
  ),
  output,
);
render();
