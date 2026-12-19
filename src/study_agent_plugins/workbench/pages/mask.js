// The image stays in this frame. Cards contain only the question and the answer the learner chose.
const opening = el(
  "div",
  "between",
  label("读图遮挡 · 点选标注位置"),
  hint("PNG / JPEG / WebP · 最大 8 MiB"),
);
const picker = el("input");
picker.type = "file";
picker.accept = "image/png,image/jpeg,image/webp";
const imageWrap = el("div");
imageWrap.style.cssText =
  "position:relative;overflow:hidden;border-radius:12px;border:1px solid var(--rule);cursor:crosshair";
const img = el("img");
img.alt = "练习图，示例为模拟心电图基本波形";
img.style.cssText =
  "display:block;width:100%;height:auto;max-height:none;user-select:none;pointer-events:none";
img.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(data.demo);
const layer = el("div");
imageWrap.append(img, layer);
let marks = data.marks,
  active = 0,
  practice = true,
  revealed = false,
  fileUrl = "";
let position = { x: 50, y: 45, w: 20, h: 12 };
const panel = stack(),
  error = el("div"),
  notice = el("div");
const prompt = field("回忆问题", "", 300);
const answer = field("参考答案", "", 600);
const panelTitle = el("div", "eyebrow");
const fileStatus = hint(
  "图片仅在当前页显示，离开后清除。收藏时只保存你确认的文字问答。",
);
const tool = stack(
  opening,
  el("label", "", "选择自己的课件图片", picker),
  fileStatus,
  error,
);
app.append(tool, panelTitle, imageWrap, notice, panel);
function draw() {
  layer.replaceChildren();
  marks.forEach((mark, i) => {
    if (practice && i === active && revealed) return;
    const block = el("div", "", String(i + 1));
    block.style.cssText =
      "display:grid;place-items:center;color:white;background:" +
      (practice && i === active ? "#116c63" : "#385063") +
      ";font-size:clamp(10px,2.5vw,16px);font-weight:700;border:1px solid white;border-radius:4px";
    locate(block, mark);
  });
  if (!practice) {
    const cursor = el("div");
    cursor.style.cssText = "border:2px dashed #a44424;background:#ff8a4926";
    locate(cursor, position);
  }
}
function locate(block, mark) {
  block.style.position = "absolute";
  block.style.left = mark.x - mark.w / 2 + "%";
  block.style.top = mark.y - mark.h / 2 + "%";
  block.style.width = mark.w + "%";
  block.style.height = mark.h + "%";
  block.style.pointerEvents = "none";
  layer.append(block);
}
function edit() {
  practice = false;
  notice.replaceChildren();
  panelTitle.textContent = "点选要遮挡的位置，或用滑块调整红色选框";
  function adjust(text, key, min, max) {
    return slider(text, min, max, position[key], "%", (v) => {
      position[key] = v;
      draw();
    });
  }
  const saveMark = btn(
    "添加遮挡",
    () => {
      const q = prompt.input.value.trim(),
        a = answer.input.value.trim();
      if (!q || !a) {
        notice.replaceChildren(note("请先填写回忆问题和参考答案。", false));
        return;
      }
      if (marks.length >= 16) {
        notice.replaceChildren(note("本次最多标记 16 处。", false));
        return;
      }
      marks.push({ ...position, q, a });
      prompt.input.value = answer.input.value = "";
      edit();
    },
    "primary",
  );
  const undo = btn("撤销上一处", () => {
    marks.pop();
    edit();
  });
  const go = btn("练习 " + marks.length + " 处", () => {
    active = 0;
    show();
  });
  go.disabled = undo.disabled = !marks.length;
  panel.replaceChildren(
    el(
      "div",
      "grid",
      adjust("水平位置", "x", 0, 100),
      adjust("垂直位置", "y", 0, 100),
      adjust("遮挡宽度", "w", 4, 70),
      adjust("遮挡高度", "h", 3, 48),
    ),
    prompt.wrap,
    answer.wrap,
    actions(saveMark, undo, go),
  );
  draw();
}
imageWrap.onclick = (e) => {
  if (practice) return;
  const r = imageWrap.getBoundingClientRect();
  position.x = Math.round((100 * (e.clientX - r.left)) / r.width);
  position.y = Math.round((100 * (e.clientY - r.top)) / r.height);
  edit();
};
function show() {
  practice = true;
  revealed = false;
  const { q, a } = marks[active];
  notice.replaceChildren();
  panelTitle.textContent =
    "第 " + (active + 1) + " / " + marks.length + " 处 · " + q;
  const reveal = btn(
    "揭晓标记",
    () => {
      revealed = true;
      draw();
      notice.replaceChildren(note(a), save(q, a, "读图遮挡"));
      reveal.disabled = true;
    },
    "primary",
  );
  panel.replaceChildren(
    actions(
      reveal,
      btn(active + 1 === marks.length ? "再练一轮" : "下一处", () => {
        active = (active + 1) % marks.length;
        show();
      }),
      btn("编辑遮挡", edit),
    ),
  );
  draw();
}
picker.onchange = async () => {
  const file = picker.files[0];
  picker.value = "";
  if (!file) return;
  if (
    !["image/png", "image/jpeg", "image/webp"].includes(file.type) ||
    file.size > 8 * 1024 * 1024
  ) {
    error.replaceChildren(
      note("请使用不超过 8 MiB 的 PNG、JPEG 或 WebP。", false),
    );
    return;
  }
  const url = URL.createObjectURL(file);
  const candidate = new Image();
  picker.disabled = true;
  try {
    candidate.src = url;
    await candidate.decode();
    if (candidate.naturalWidth * candidate.naturalHeight > 24000000)
      throw Error();
    if (fileUrl) URL.revokeObjectURL(fileUrl);
    fileUrl = url;
    img.src = url;
    img.alt = "当前页所选的学习图片";
    prompt.input.value = answer.input.value = "";
    marks = [];
    active = 0;
    error.replaceChildren();
    edit();
  } catch {
    URL.revokeObjectURL(url);
    error.replaceChildren(
      note("图片无法读取或超过 2400 万像素，请先裁切。", false),
    );
  } finally {
    picker.disabled = false;
  }
};
show();
