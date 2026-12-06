"""转发到 `backend.common.llm.client`（#511 搬到公共层）。

AI 插件自己的引擎 / 供应商还在 import 这个路径；AI 插件删掉（#514）时这个文件一起删。
新代码直接 import `backend.common.llm.client`。
"""

# 测试里 `monkeypatch.setattr(client_mod.asyncio, 'sleep', …)` 改的是 asyncio 模块本身，转发后照样生效
import asyncio  # ruff: ignore[unused-import]

# 原模块的每一个顶层名字都转发（含下划线开头的）：插件扩展点在 1.0 兼容约定里，下游插件 import 过什么我们看不到
from backend.common.llm.client import (
    CONNECT_FAILED,
    _OPENAI_CONNECT,
    _OPENAI_TIMEOUT,
    OpenAICompatClient,
    StreamDelta,
    _RetryableError,
    _chain,
    _explain_http_error,
    _parse_sse_line,
    _retry_delay,
    _retryable_status,
    accumulate_tool_calls,
    user_facing_error,
)

__all__ = [
    'CONNECT_FAILED',
    '_OPENAI_CONNECT',
    '_OPENAI_TIMEOUT',
    'OpenAICompatClient',
    'StreamDelta',
    '_RetryableError',
    '_chain',
    '_explain_http_error',
    '_parse_sse_line',
    '_retry_delay',
    '_retryable_status',
    'accumulate_tool_calls',
    'user_facing_error',
]
