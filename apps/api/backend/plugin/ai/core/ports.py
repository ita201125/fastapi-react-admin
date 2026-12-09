"""网页对话引擎的端口 + 工具层类型的兼容别名。

工具层的类型（`RunContext` / `ToolSpec` / `ToolSchema` / `ToolCallRequest`）#513 搬到了 `plugin/mcp/core/ports.py`。
🔴 **这里的再导出不能删**：第三方插件在 `from backend.plugin.ai.core.ports import RunContext`
（1.0 兼容约定：插件用到的扩展点不改路径），2.0 再删。新代码从 `backend.plugin.mcp.core.ports` 导入。
"""

from collections.abc import AsyncIterator
from typing import Any, Protocol, runtime_checkable

from backend.plugin.mcp.core.events import AgentEvent
from backend.plugin.mcp.core.ports import RunContext, ToolCallRequest, ToolSchema, ToolSpec

__all__ = ['AgentRuntimePort', 'RunContext', 'ToolCallRequest', 'ToolSchema', 'ToolSpec']


@runtime_checkable
class AgentRuntimePort(Protocol):
    """**唯一的"换脑"点。**

    任何引擎——进程内 OpenAI 兼容循环、Node sidecar 里的 pi、官方 ai 插件——
    只要实现这个协议就能被 `AI_AGENT_ENGINE` 选中，业务代码一行不用改。
    """

    name: str

    def run(
        self,
        history: list[dict[str, Any]],
        tools: list[ToolSchema],
        ctx: RunContext,
    ) -> AsyncIterator[AgentEvent]:
        """驱动一轮对话，产出引擎无关的事件流。

        :param history: OpenAI 形状的消息列表（已含本次用户输入）
        :param tools: **已经按调用者权限过滤过**的工具描述——引擎看不到无权调用的工具，
            也拿不到任何工具的可执行体
        :param ctx: 运行上下文
        """
        ...
