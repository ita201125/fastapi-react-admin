"""兼容别名（#513 搬到了 `plugin/mcp/core/events.py`），2.0 删。

第三方插件可能在 import（1.0 兼容约定：插件扩展点不改路径）；新代码从 `backend.plugin.mcp.core.events` 导入。
"""

from backend.plugin.mcp.core.events import (
    AgentEvent,
    AgentEventBase,
    ConfirmRequiredEvent,
    DeltaEvent,
    DoneEvent,
    ErrorEvent,
    ToolCallEvent,
    ToolResultEvent,
    UsageEvent,
)

__all__ = [
    'AgentEvent',
    'AgentEventBase',
    'ConfirmRequiredEvent',
    'DeltaEvent',
    'DoneEvent',
    'ErrorEvent',
    'ToolCallEvent',
    'ToolResultEvent',
    'UsageEvent',
]
