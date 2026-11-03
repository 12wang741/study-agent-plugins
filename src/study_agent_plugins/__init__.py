"""与宿主无关的「深度学习」「深度研究」流程插件。

核心库不依赖任何宿主：状态存储、写入目标和大模型都通过 :mod:`study_agent_plugins.ports`
里的 Protocol 注入。适配器（MCP、DSH、Claude Code、Codex）只做协议转换。
"""

__version__ = "0.1.0"
