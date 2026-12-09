"""工具注册表的兼容别名（#513 搬到了 `plugin/mcp/core/registry.py`）。

🔴 **不能删**：插件写工具用 `from backend.plugin.ai.core.registry import ai_tool`（`plugin/workflow/ai_tools.py`、
第三方插件都是），1.0 兼容约定里插件扩展点不改路径，2.0 再删。新代码从 `backend.plugin.mcp.core.registry` 导入。
"""

from backend.plugin.mcp.core.registry import (
    _REGISTRY,
    ai_tool,
    all_tools,
    get_tool,
    load_builtin_tools,
    tools_in_domains,
)

__all__ = ['_REGISTRY', 'ai_tool', 'all_tools', 'get_tool', 'load_builtin_tools', 'tools_in_domains']
