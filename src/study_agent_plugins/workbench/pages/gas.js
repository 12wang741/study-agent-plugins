// Mutually consistent, fixed teaching examples; no real patient input.
const samples = [
  [
    7.27,
    60,
    26,
    0,
    "PaCO₂ 升高使 pH 下降。HCO₃⁻ 略升，与急性呼吸性变化的方向一致。",
  ],
  [7.55, 25, 21, 1, "PaCO₂ 明显降低，碳酸减少，pH 升高；HCO₃⁻ 轻度下降。"],
  [
    7.29,
    26,
    12,
    2,
    "HCO₃⁻ 明显下降。预计 PaCO₂ ≈ 1.5 × 12 + 8 ± 2 = 26 ± 2 mmHg，符合呼吸代偿。",
  ],
  [7.51, 47, 36, 3, "HCO₃⁻ 明显升高，与 pH 同向；PaCO₂ 升高的方向与代偿一致。"],
  [
    7.22,
    70,
    28,
    0,
    "低 pH 与高 PaCO₂ 指向呼吸性酸中毒。实测 HCO₃⁻ 高于中点 24，不能仅凭一项判断病程。",
  ],
  [7.49, 30, 22, 1, "碱血症合并 PaCO₂ 降低，符合呼吸性碱中毒的主要改变。"],
  [7.32, 32, 16, 2, "HCO₃⁻ 下降。预计 PaCO₂ 为 32 ± 2 mmHg，实测值在范围内。"],
  [
    7.48,
    44,
    32,
    3,
    "HCO₃⁻ 升高可解释碱血症；PaCO₂ 相比 40 mmHg 略高，代偿方向合理。",
  ],
];
const types = ["呼吸性酸中毒", "呼吸性碱中毒", "代谢性酸中毒", "代谢性碱中毒"];
let next = [];
function show() {
  if (!next.length) next = shuffle(samples);
  const [ph, co2, hco3, answer, why] = next.pop();
  const intro =
    "pH " + ph + "，PaCO₂ " + co2 + " mmHg，HCO₃⁻ " + hco3 + " mmol/L。";
  const question = stack();
  app.replaceChildren(
    label("动脉血气 · 虚构成人样本"),
    el(
      "div",
      "grid",
      metric("pH", ph),
      metric("PaCO₂ · mmHg", co2),
      metric("HCO₃⁻ · mmol/L", hco3),
    ),
    hint(
      "教学参考范围　pH 7.35–7.45　·　PaCO₂ 35–45 mmHg　·　HCO₃⁻ 22–26 mmol/L",
    ),
    question,
  );
  question.append(
    choices(
      "第一步，先判断血液酸碱状态。",
      ph < 7.35 ? ["酸血症", "碱血症"] : ["碱血症", "酸血症"],
      "pH 低于 7.35 提示酸血症，高于 7.45 提示碱血症。",
      (_, result) => {
        result.append(
          choices(
            "第二步，哪种原发改变最能解释该样本？",
            [types[answer], ...types.filter((_, i) => i !== answer)],
            why,
            (_, end) => end.append(actions(btn("下一份样本", show, "primary"))),
            intro,
          ),
        );
      },
      intro,
    ),
  );
}
show();
