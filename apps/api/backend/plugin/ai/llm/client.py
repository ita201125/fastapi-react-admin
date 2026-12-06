"""转发到 `backend.common.llm.client`（#511 搬到公共层）。

AI 插件自己的引擎 / 供应商还在 import 这个路径；AI 插件删掉（#514）时这个文件一起删。
新代码直接 import `backend.common.llm.client`。
"""

# 测试里 `monkeypatch.setattr(client_mod.asyncio, 'sleep', …)` 改的是 asyncio 模块本身，转发后照样生效
import asyncio  # ruff: ignore[unused-import]

from backend.common.llm.client import (
    CONNECT_FAILED,
    OpenAICompatClient,
    StreamDelta,
    _parse_sse_line,
    accumulate_tool_calls,
    user_facing_error,
)

__all__ = [
    'CONNECT_FAILED',
    'OpenAICompatClient',
    'StreamDelta',
    '_parse_sse_line',
    'accumulate_tool_calls',
    'user_facing_error',
]
