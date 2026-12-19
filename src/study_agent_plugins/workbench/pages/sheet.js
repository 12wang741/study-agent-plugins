// Only tab-separated text is accepted. Never interpret formulas, tags, or URLs.
function sheet(example, heading, instructions, validate, begin) {
  const subject = field("科目或章节", "", 70);
  subject.input.placeholder = "选填，例如组织学";
  const sample = example.map((row) => row.join("\t")).join("\n");
  const text = field("表格文本", sample, 60000, true);
  text.input.rows = 6;
  text.input.wrap = "off";
  text.input.style.overflowX = "auto";
  const file = el("input");
  file.type = "file";
  file.accept = ".tsv,.txt,text/plain,text/tab-separated-values";
  const msg = stack();
  const error = (message) => msg.replaceChildren(note(message, false));
  const parse = (source) =>
    source
      .split(/\r?\n/)
      .filter((line) => line.trim())
      .map((line) => line.split("\t").map((cell) => cell.trim()));
  const start = btn(
    "开始练习",
    () => {
      const rows = parse(text.input.value);
      const problem = validate(rows);
      if (problem) return error(problem);
      msg.replaceChildren();
      begin(rows, subject.input.value.trim() || course.name, form);
      window.scrollTo(0, 0);
    },
    "primary",
  );
  const reset = btn("恢复示例", () => {
    text.input.value = sample;
    subject.input.value = "";
    msg.replaceChildren();
  });
  file.onchange = async () => {
    const selection = file.files[0];
    file.value = "";
    if (!selection) return;
    if (selection.size > 200 * 1024)
      return error("文件超过 200 KiB。可按章节分成多个文件。");
    start.disabled =
      reset.disabled =
      text.input.disabled =
      file.disabled =
        true;
    try {
      const source = new TextDecoder("utf-8", { fatal: true }).decode(
        await selection.arrayBuffer(),
      );
      if (source.length > 60000 || source.includes("\0"))
        return error("请使用 6 万字符以内的纯文本。");
      const cleaned = source.replace(/\r\n?/g, "\n");
      const problem = validate(parse(cleaned));
      if (problem) return error(problem);
      text.input.value = cleaned;
      msg.replaceChildren(note("已载入表格，请先核对内容。"));
    } catch {
      error("无法读取文件。请另存为 UTF-8 制表符分隔的纯文本。");
    } finally {
      start.disabled =
        reset.disabled =
        text.input.disabled =
        file.disabled =
          false;
    }
  };
  text.input.oninput = () => msg.replaceChildren();
  function form() {
    app.replaceChildren(
      title(heading),
      hint(instructions),
      subject.wrap,
      text.wrap,
      el("label", "", "或载入 UTF-8 文件（TSV / TXT）", file),
      hint(
        "可从电子表格直接复制。表格只在本页临时使用，离开后清空。" +
          (course.portable ? "" : "只有手动确认的问答会进入复习。"),
      ),
      actions(start, reset),
      msg,
    );
    window.scrollTo(0, 0);
  }
  form();
}
