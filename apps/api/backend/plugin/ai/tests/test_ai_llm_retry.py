"""供应商「失败重试次数」（#498：原来能存、进审计，两个引擎都不读）。

只在还没吐出内容之前重试（连接失败 / 超时 / 408 · 409 · 429 · 5xx，同 openai SDK 的判据）；
流开始之后不重来 —— 前半截已经推给用户了，再来一遍是重复输出。不连真网关：`_client` 换成 MockTransport。
"""

import asyncio
import json

from collections.abc import AsyncIterator, Callable

import httpx
import pytest

from backend.common.exception import errors
from backend.plugin.ai.engines.pydantic_ai_engine import build_model
from backend.plugin.ai.llm import client as client_mod
from backend.plugin.ai.llm.client import OpenAICompatClient


def _sse(text: str) -> bytes:
    chunk = {'choices': [{'delta': {'content': text}, 'finish_reason': None}]}
    return f'data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n'.encode()


def _client(monkeypatch: pytest.MonkeyPatch, handler: Callable[[httpx.Request], httpx.Response], retries: int):
    monkeypatch.setattr(client_mod.asyncio, 'sleep', _no_sleep)
    c = OpenAICompatClient(base_url='http://gw/v1', api_key='k', model='m', max_retries=retries)
    monkeypatch.setattr(c, '_client', lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    return c


async def _no_sleep(_seconds: float) -> None:  # ruff: ignore[unused-async] - 替身要和 asyncio.sleep 一样是协程
    return None


def _collect(c: OpenAICompatClient) -> str:
    async def go() -> str:
        return ''.join([d.text async for d in c.stream_chat([{'role': 'user', 'content': 'hi'}])])

    return asyncio.run(go())


def test_retries_a_503_then_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []

    def handler(_req: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(503, text='busy') if len(calls) == 1 else httpx.Response(200, content=_sse('好'))

    assert _collect(_client(monkeypatch, handler, retries=1)) == '好'
    assert len(calls) == 2


def test_retries_a_connect_error_then_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) == 1:
            raise httpx.ConnectError('refused', request=req)
        return httpx.Response(200, content=_sse('好'))

    assert _collect(_client(monkeypatch, handler, retries=2)) == '好'
    assert len(calls) == 2


@pytest.mark.parametrize(('status', 'retries', 'expected_calls'), [(503, 0, 1), (503, 2, 3), (400, 3, 1), (401, 3, 1)])
def test_gives_up_after_the_configured_count_and_never_retries_a_client_error(
    monkeypatch: pytest.MonkeyPatch, status: int, retries: int, expected_calls: int
) -> None:
    calls: list[int] = []

    def handler(_req: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(status, text='nope')

    with pytest.raises(errors.ServerError):
        _collect(_client(monkeypatch, handler, retries=retries))
    assert len(calls) == expected_calls


class _BreaksMidStream(httpx.AsyncByteStream):
    async def __aiter__(self) -> AsyncIterator[bytes]:
        yield _sse('前半截').split(b'data: [DONE]')[0]
        raise httpx.ReadTimeout('stalled')


def test_no_retry_once_output_has_started(monkeypatch: pytest.MonkeyPatch) -> None:
    """吐过字之后超时：报超时，不重来（重来会把「前半截」再推一遍）"""
    calls: list[int] = []
    seen: list[str] = []

    def handler(_req: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(200, stream=_BreaksMidStream())

    c = _client(monkeypatch, handler, retries=3)

    async def go() -> None:
        async for d in c.stream_chat([{'role': 'user', 'content': 'hi'}]):  # 逐条收：抛错前收到的要留着
            seen.append(d.text)  # ruff: ignore[manual-list-comprehension]

    with pytest.raises(errors.ServerError):
        asyncio.run(go())
    assert (len(calls), seen) == (1, ['前半截'])


def test_provider_setting_reaches_both_engines(monkeypatch: pytest.MonkeyPatch) -> None:
    """build_client 把配置带进客户端；pydantic-ai 引擎交给 SDK 的 max_retries（原来写死 0）"""
    from types import SimpleNamespace

    from backend.plugin.ai.service import provider_service

    monkeypatch.setattr(provider_service, '_decrypt_api_key', lambda _p: 'k')
    provider = SimpleNamespace(
        base_url='http://gw/v1', model='m', timeout=30, verify_ssl=True, use_proxy=False, max_retries=3
    )
    c = provider_service.AiProviderService.build_client(provider)  # type: ignore[arg-type]
    assert c.max_retries == 3
    assert build_model(c).client.max_retries == 3
