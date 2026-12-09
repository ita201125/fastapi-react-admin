"""兼容别名（#513 搬到了 `plugin/mcp/core/dispatcher.py`），2.0 删。

第三方插件可能在 import（1.0 兼容约定：插件扩展点不改路径）；新代码从 `backend.plugin.mcp.core.dispatcher` 导入。
"""

from backend.plugin.mcp.core.dispatcher import DispatchOutcome, tool_dispatcher

__all__ = [
    'DispatchOutcome',
    'tool_dispatcher',
]
