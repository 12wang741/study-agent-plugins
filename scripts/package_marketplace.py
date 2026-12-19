"""Build the downloadable offline edition from the installed checkout, without user files."""

from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from study_agent_plugins.workbench import export
from study_agent_plugins.workbench.showcase import build_showcase

ADAPTER = Path(__file__).resolve().parents[1] / "adapters" / "med_study_scratch"


def main() -> None:
    output = ADAPTER / "medical-library.zip"
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        export(root / "packages", portable=True)
        build_showcase(root / "index.html")
        for name in ("quiz.tsv", "compare.tsv"):
            source = ADAPTER / name
            (root / name).write_bytes(
                source.read_text(encoding="utf-8").encode("utf-8")
            )
        (root / "使用说明.txt").write_bytes(
            (
                "解压后用浏览器打开 index.html，可断网试学。练习内容在离开页面后清空。\n"
                "旧工作台在「插件 → 导入插件」中选择 packages 目录下的单个 ZIP。\n"
                "新版工作台请从插件市场安装完整版，以使用复习队列和对话流程。\n"
                "自建题库的示例是 quiz.tsv，概念对照表的示例是 compare.tsv。\n"
                "示例只供学习，未统一经过临床审核。请按课程教材核实，不要导入病人身份信息。\n"
                "https://github.com/12wang741/study-agent-plugins\n"
            ).encode()
        )
        with ZipFile(output, "w") as archive:
            for path in sorted(root.rglob("*")):
                if path.is_file():
                    entry = ZipInfo(
                        path.relative_to(root).as_posix(),
                        date_time=(2026, 1, 1, 0, 0, 0),
                    )
                    entry.create_system = 3
                    entry.external_attr = 0o100644 << 16
                    archive.writestr(
                        entry,
                        path.read_bytes(),
                        compress_type=ZIP_DEFLATED,
                        compresslevel=9,
                    )
    print(f"已生成离线版 {output}")


if __name__ == "__main__":
    main()
