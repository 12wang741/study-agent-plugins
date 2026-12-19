"""命令行入口 ``study-agent-plugins``。

- ``mcp``                    启动 MCP stdio 服务（DSH / Claude Code / Codex 都用它）
- ``install-skills``         把 SKILL.md 复制到 ``~/.agents/skills``（DSH 与 Codex 共用）或 ``--target`` 指定目录
- ``export-cards``           导出学习卡片（md / csv / apkg），或把间隔复习排期导出为日历（ics）
- ``validate``               检查插件清单、提示词和工具名
"""

from __future__ import annotations

import argparse
import shutil
import sys
from importlib import resources
from pathlib import Path

from study_agent_plugins import __version__
from study_agent_plugins.config import load_settings
from study_agent_plugins.errors import PluginError


def _skills_root() -> Path:
    return Path(str(resources.files("study_agent_plugins").joinpath("skills")))


def cmd_mcp(_args: argparse.Namespace) -> int:
    from study_agent_plugins.mcp_server import serve
    from study_agent_plugins.registry import build_app

    serve(build_app(load_settings()))
    return 0


def cmd_install_skills(args: argparse.Namespace) -> int:
    target = Path(args.target).expanduser()
    source = _skills_root()
    for folder in sorted(path for path in source.iterdir() if path.is_dir()):
        dest = target / folder.name
        if dest.exists() and not args.force:
            print(f"已存在，跳过（--force 覆盖）：{dest}")
            continue
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(folder, dest)
        print(f"已安装：{dest}")
    return 0


def cmd_export_cards(args: argparse.Namespace) -> int:
    from study_agent_plugins.registry import build_app

    settings = load_settings()
    app = build_app(settings)
    out = Path(args.out).expanduser() if args.out else settings.data_dir / "exports" / f"cards.{args.format}"
    if args.format == "ics":
        print(f"已导出 {app.srs.export_ics(out, args.days)} 个复习日（日历事件）：{out}")
    else:
        print(f"已导出 {app.sink.export_cards(args.format, out)} 张卡片：{out}")
    return 0


def cmd_marketplace(args: argparse.Namespace) -> int:
    from study_agent_plugins.workbench import export

    target = Path(args.output).expanduser()
    count = export(target, portable=args.portable)
    if args.showcase:
        from study_agent_plugins.workbench.showcase import build_showcase

        build_showcase(target / "index.html")
    print(f"已构建 {count} 个插件和 catalog.json：{target}")
    return 0


def cmd_validate(_args: argparse.Namespace) -> int:
    from study_agent_plugins.mcp_server import tool_table
    from study_agent_plugins.registry import build_app, load_plugins

    for plugin in load_plugins():
        print(f"插件 {plugin.name}（{plugin.title}）：{len(plugin.flow.phases)} 个阶段，命令 {'/'.join(plugin.commands)}")
    settings = load_settings()
    app = build_app(settings)
    names = [row[0] for row in tool_table(app)]
    print(f"研究执行方式：{settings.effective_research_mode}；MCP 工具 {len(names)} 个：{', '.join(names)}")
    skills = sorted(path.name for path in _skills_root().iterdir() if (path / "SKILL.md").is_file())
    print(f"技能：{', '.join(skills)}")
    from study_agent_plugins.workbench import catalog

    print(f"工作台目录：{len(catalog())} 个完整版、{len(catalog(portable=True))} 个兼容版")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="study-agent-plugins", description="深度学习 / 深度研究 / 病例模拟 / 机制链 / 间隔复习 学习插件")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("mcp", help="启动 MCP stdio 服务").set_defaults(func=cmd_mcp)
    install = sub.add_parser("install-skills", help="安装 SKILL.md 到 ~/.agents/skills（DSH / Codex）")
    install.add_argument("--target", default="~/.agents/skills")
    install.add_argument("--force", action="store_true")
    install.set_defaults(func=cmd_install_skills)
    export = sub.add_parser("export-cards", help="导出学习卡片")
    export.add_argument("--format", choices=["md", "csv", "apkg", "ics"], default="csv")
    export.add_argument("--days", type=int, default=30, help="ics：导出未来几天的排期")
    export.add_argument("--out")
    export.set_defaults(func=cmd_export_cards)
    market = sub.add_parser("marketplace", help="导出知行工作台的插件目录与 ZIP")
    market.add_argument("--output", required=True, help="导出目录")
    market.add_argument("--showcase", action="store_true", help="另生成单文件离线试用市场 index.html")
    market.add_argument("--portable", action="store_true", help="兼容版页面，去掉工作台专属工具")
    market.set_defaults(func=cmd_marketplace)
    sub.add_parser("validate", help="检查插件清单和工具").set_defaults(func=cmd_validate)
    args = parser.parse_args(argv)
    # 命令行的错误边界：PluginError / 配置错误打印中文原因，退出码 2。
    try:
        return int(args.func(args))
    except (PluginError, ValueError, OSError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
