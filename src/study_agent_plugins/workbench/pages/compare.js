function compare([headers, ...rows], topic, edit) {
  const display = stack();
  const details = stack();
  const subject = label(topic + " · " + headers[0]);
  const dimension = select(headers.slice(1), show);
  app.replaceChildren(
    edit ? el("div", "between", subject, btn("编辑表格", edit)) : subject,
    el("label", "", "选择要遮住的一列", dimension),
    hint("先回忆每个概念的这一项特征，再逐个揭晓。"),
    display,
    details,
  );
  function show(n) {
    const col = n + 1;
    const grid = table([headers, ...rows]);
    const container = el("div", "comparison", grid);
    for (const row of grid.rows) {
      for (const cell of row.cells) {
        if (cell.cellIndex !== 0 && cell.cellIndex !== col)
          cell.classList.add("secondary-dimension");
      }
    }
    container.style.overflowX = "auto";
    container.tabIndex = 0;
    grid.style.setProperty("--grid-size", headers.length * 115 + "px");
    grid.style.tableLayout = "fixed";
    const uncovered = [];
    details.replaceChildren();
    const expand = btn(
      "显示其他列",
      () => {
        const expanded = container.classList.toggle("expanded");
        expand.textContent = expanded ? "隐藏其他列" : "显示其他列";
        expand.setAttribute("aria-pressed", String(expanded));
      },
      "expand-columns",
    );
    const actionsRow = actions(
      btn("全部揭晓", () => {
        for (const cell of uncovered) if (cell.isConnected) cell.click();
      }),
      btn("重新遮挡", () => show(n)),
      expand,
    );
    display.replaceChildren(container, actionsRow);
    for (const [i, row] of rows.entries()) {
      const cell = grid.rows[i + 1].cells[col];
      const button = btn("揭晓", () => {
        cell.replaceChildren(row[col]);
        cell.className = "right";
        const question = row[0] + "的「" + headers[col] + "」是什么？";
        details.append(
          el(
            "div",
            "box stack tight",
            el("b", "", question),
            el("p", "", row[col]),
            save(question, row[col], topic),
          ),
        );
      });
      button.setAttribute("aria-label", "揭晓" + row[0] + "的" + headers[col]);
      cell.replaceChildren(button);
      uncovered.push(button);
    }
    container.scrollLeft = Math.max(0, (col + 1) * 115 - container.clientWidth);
  }
  show(0);
}
if (data.fixed) compare(data.rows, course.subjects[0]);
else
  sheet(
    data.rows,
    "用同一组维度区分易混概念",
    "第一行写列名，第一列写概念名。放入 2–20 个概念和 2–5 个比较维度，列之间用制表符分隔。",
    (rows) => {
      if (
        rows.length < 3 ||
        rows.length > 21 ||
        rows[0].length < 3 ||
        rows[0].length > 6
      )
        return "请填写表头、2–20 个概念和 2–5 个比较维度。";
      for (const [i, row] of rows.entries()) {
        if (row.length !== rows[0].length || !row.every(Boolean))
          return "第 " + (i + 1) + " 行缺少内容或列数不匹配。";
        if (
          row[0].length > 60 ||
          row.some((cell) => cell.length > (i === 0 ? 60 : 240))
        )
          return "概念和表头最多 60 字，正文每格最多 240 字。";
      }
      if (
        new Set(rows[0]).size !== rows[0].length ||
        new Set(rows.slice(1).map((row) => row[0])).size !== rows.length - 1
      )
        return "请检查重复的概念或列名。";
    },
    compare,
  );
