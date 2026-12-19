"""Build a self-contained, unprivileged ZIP from an explicitly supplied study table."""

from __future__ import annotations

import argparse
import re
from hashlib import sha256
from pathlib import Path
from unicodedata import normalize

from study_agent_plugins.workbench import _page_package

_VERSION = re.compile(r"(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _lines(tsv: str) -> list[list[str]]:
    if len(tsv) > 60000 or _CONTROL.search(tsv):
        raise ValueError("请使用最多 6 万字符、不含控制符的制表符分隔文本。")
    return [
        [cell.strip() for cell in line.split("\t")]
        for line in tsv.removeprefix("\ufeff")
        .replace("\r\n", "\n")
        .replace("\r", "\n")
        .split("\n")
        if line.strip()
    ]


def _questions(rows: list[list[str]]) -> dict:
    if not 1 <= len(rows) <= 100:
        raise ValueError("请提供 1–100 道选择题，不需要表头。")
    seen = set()
    for n, row in enumerate(rows, start=1):
        if len(row) != 5 or not all(row):
            raise ValueError(f"第 {n} 题需要五列非空文本，请用制表符分隔。")
        if (
            len(row[0]) > 300
            or len(row[4]) > 440
            or any(len(v) > 150 for v in row[1:4])
        ):
            raise ValueError(
                f"第 {n} 题过长，题干限 300 字，选项 150 字，解析 440 字。"
            )
        if len(set(row[1:4])) != 3:
            raise ValueError(f"第 {n} 题的选项有重复。")
        if row[0] in seen:
            raise ValueError(f"第 {n} 题与前面的题目重复。")
        seen.add(row[0])
    return {"items": rows}


def _comparison(rows: list[list[str]]) -> dict:
    if not 3 <= len(rows) <= 21 or not 3 <= len(rows[0]) <= 6:
        raise ValueError("请提供表头、2–20 个概念和 2–5 个比较维度。")
    for n, row in enumerate(rows, start=1):
        if len(row) != len(rows[0]) or not all(row):
            raise ValueError(f"第 {n} 行缺少内容或列数与表头不符。")
        if len(row[0]) > 60 or any(len(v) > (60 if n == 1 else 240) for v in row):
            raise ValueError(f"第 {n} 行过长，概念和表头限 60 字，正文每格 240 字。")
    if (
        len(set(rows[0])) != len(rows[0])
        or len({r[0] for r in rows[1:]}) != len(rows) - 1
    ):
        raise ValueError("请检查重复的概念名或列名。")
    return {"rows": rows, "fixed": True}


def build(
    *, kind: str, title: str, subject: str, tsv: str, version: str = "1.0.0"
) -> bytes:
    """Pure transformation. No author data is written to the catalog, logs or caches."""
    title = normalize("NFC", title.strip())
    subject = normalize("NFC", subject.strip())
    if (
        not 1 <= len(title) <= 60
        or not 1 <= len(subject) <= 60
        or not (title + subject).isprintable()
    ):
        raise ValueError("请填写单行的插件名称和科目，各限 60 字。")
    if not _VERSION.fullmatch(version):
        raise ValueError("版本号应为三段数字，例如 1.0.0。")
    rows = _lines(tsv)
    if kind == "quiz":
        data = _questions(rows)
        detail = f"{len(rows)} 道选择题 · 随机练习、逐题解析与错题重练"
    elif kind == "compare":
        data = _comparison(rows)
        detail = f"{len(rows) - 1} 个概念 · 选择比较维度，遮挡后逐项回忆"
    else:
        raise ValueError("请使用选择题或概念对照表模板。")

    identity = f"{kind}\0{subject}\0{title}".encode()
    key = "personal-" + sha256(identity).hexdigest()[:24]
    manifest = {
        "format": 1,
        "id": key,
        "name": title,
        "version": version,
        "description": f"{subject} · {detail}",
        "page": {"html": "page.html", "css": "page.css", "javascript": "page.js"},
        "tools": [],
    }
    course = {
        "id": key,
        "name": title,
        "subjects": [subject],
        "engine": kind,
        "data": data,
        "source": "自制学习材料 · 请核对原始教材与适用范围。练习进度只保留到关闭本页。",
    }
    return _page_package(manifest, course, portable=True, literal_text=True)


def main() -> None:
    cli = argparse.ArgumentParser(
        description="把自己的 UTF-8 表格制成无工具权限的学习插件"
    )
    cli.add_argument("kind", choices=["quiz", "compare"])
    cli.add_argument("table", type=Path)
    cli.add_argument("--title", required=True)
    cli.add_argument("--subject", required=True)
    cli.add_argument("--version", default="1.0.0")
    cli.add_argument("--output", type=Path, required=True)
    opts = cli.parse_args()
    try:
        with opts.table.open("rb") as source:
            raw = source.read(204801)
        if len(raw) > 204800:
            raise ValueError("文件超过 200 KiB，请分章制作。")
        package = build(
            kind=opts.kind,
            title=opts.title,
            subject=opts.subject,
            version=opts.version,
            tsv=raw.decode("utf-8-sig"),
        )
        with opts.output.open("xb") as out:
            out.write(package)
    except UnicodeDecodeError:
        cli.error("无法读取表格，请另存为 UTF-8 纯文本。")
    except FileExistsError:
        cli.error("目标文件已存在，请另选一个输出文件名。")
    except (OSError, ValueError) as exc:
        cli.error(str(exc))
    print(f"已生成 {opts.output}")


if __name__ == "__main__":
    main()
