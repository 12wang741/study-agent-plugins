const figure = el("div", "box");
const canvas = el("div");
canvas.style.cssText = "position:relative;max-width:520px;margin:auto";
canvas.innerHTML = data.image; // Authored inline illustration, no learner input.
figure.append(canvas);
const panel = stack();
let round = 0;
let order = [];
const controls = [];
data.points.forEach(([x, y, name], i) => {
  const point = btn(String(i + 1), () => check(i));
  point.setAttribute("aria-label", "区域 " + (i + 1));
  point.style.cssText =
    "position:absolute;left:" +
    x +
    "%;top:" +
    y +
    "%;transform:translate(-50%,-50%);padding:0;width:38px;height:38px;min-height:38px;border-radius:50%;border:2px solid var(--accent);font-weight:bold";
  controls.push(point);
  canvas.append(point);
});
function practice() {
  round = 0;
  order = shuffle(data.points.map((_, i) => i));
  ask();
}
function ask() {
  for (const point of controls) {
    point.disabled = false;
    point.className = "";
    point.style.opacity = "1";
  }
  const target = data.points[order[round]];
  panel.replaceChildren(
    label("定位 " + (round + 1) + " / " + order.length),
    title("请指出" + target[2]),
    hint(target[3]),
    progress(round, order.length),
  );
}
function check(index) {
  const target = order[round];
  controls.forEach((b, i) => {
    b.disabled = true;
    if (i === target) b.className = "right";
    else if (i === index) b.className = "wrong";
    else b.style.opacity = ".55";
  });
  const [, , name, clue, fact] = data.points[target];
  panel.append(
    note(
      (index === target
        ? "定位正确。"
        : "你选了" + data.points[index][2] + "。") +
        (target + 1) +
        " 号是" +
        name +
        "。" +
        fact,
      index === target,
    ),
    save(name + "的定位与功能？", clue + " " + fact),
    actions(
      btn(
        round + 1 < order.length ? "下一处" : "再练一轮",
        () => {
          if (++round === order.length) practice();
          else ask();
        },
        "primary",
      ),
    ),
  );
}
app.append(label(data.caption), el("div", "grid", figure, panel));
practice();
