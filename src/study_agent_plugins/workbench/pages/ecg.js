// 1 small grid square = 0.04 s = 8 SVG units at a paper speed of 25 mm/s.
let interval = 20;
const graph = el("div");
const task = stack();
const ns = "http://www.w3.org/2000/svg";
function draw() {
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 640 208");
  svg.setAttribute("role", "img");
  svg.setAttribute(
    "aria-label",
    "模拟单导联心电图，相邻 R 峰间隔 " + interval + " 小格",
  );
  function line(path, color, width, opacity = 1) {
    const node = document.createElementNS(ns, "path");
    for (const [key, value] of Object.entries({
      d: path,
      stroke: color,
      "stroke-width": width,
      fill: "none",
      opacity,
    }))
      node.setAttribute(key, value);
    svg.append(node);
  }
  for (let i = 0; i <= 80; i++) {
    const grid =
      "M" + i * 8 + " 0v208" + (i <= 26 ? "M0 " + i * 8 + "h640" : "");
    line(grid, "#db8189", i % 5 ? 0.7 : 1.2, i % 5 ? 0.28 : 0.65);
  }
  const rr = interval * 8;
  for (let r = 80 - rr; r < 680; r += rr) {
    const start = "M" + (r - 42) + " 120";
    line(
      start +
        " h4 q6 -15 12 0 h17 l4 7 5 -87 5 94 5 -14 h8 q14 -31 28 0 H" +
        (r + rr - 42),
      "var(--ink)",
      2.25,
    );
  }
  line("M80 30V16h" + rr + "v14", "var(--accent)", 2.5);
  graph.replaceChildren(svg);
  const rate = Math.round(1500 / interval);
  const answers = [
    rate,
    Math.round(300 / interval),
    Math.round(3000 / interval),
  ].map((n) => n + " 次/分");
  task.replaceChildren(
    choices(
      "这段规则节律的心率约为多少？",
      answers,
      "R–R 为 " +
        interval +
        " 小格，即 " +
        (interval * 0.04).toFixed(2) +
        " 秒。心率 ≈ 60 ÷ R–R（秒）= 1500 ÷ " +
        interval +
        " ≈ " +
        rate +
        " 次/分。",
      () => {},
      "纸速 25 mm/s，R–R " + interval + " 小格。",
    ),
  );
}
app.append(
  el(
    "div",
    "between",
    label("模拟单导联 · 规则节律"),
    hint("25 mm/s　10 mm/mV"),
  ),
  graph,
  slider("相邻 R 峰的间距", 12, 38, interval, " 小格", (value) => {
    interval = value;
    draw();
  }),
  hint(
    "上方标尺跨过一个 R–R 间期。改变间距，观察节律，再估算每分钟的心搏次数。",
  ),
  task,
);
draw();
