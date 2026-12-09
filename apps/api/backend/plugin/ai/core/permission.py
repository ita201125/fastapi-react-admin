"""兼容别名（#513 搬到了 `plugin/mcp/core/permission.py`），2.0 删。

第三方插件可能在 import（1.0 兼容约定：插件扩展点不改路径）；新代码从 `backend.plugin.mcp.core.permission` 导入。
"""

from backend.plugin.mcp.core.permission import collect_allowed_perms, user_can, user_can_mutate

__all__ = [
    'collect_allowed_perms',
    'user_can',
    'user_can_mutate',
]
