"""工具执行里的 TypeError：模型填错参数 vs 工具自己的 bug（#498）。

原来 dispatch 把**所有** TypeError 都回给模型「参数不正确：…」、不记日志。而参数早就按工具 schema（从函数签名生成）
查过了，之后冒出来的 TypeError 几乎都是代码 bug —— 模型拿同样的参数重试到轮数上限，像模型笨、不像代码坏。
"""

import asyncio

from collections.abc import Iterator
from contextlib import asynccontextmanager
from typing import Any

import pytest

from backend.plugin.ai.core.dispatcher import tool_dispatcher
from backend.plugin.ai.core.ports import RunContext, ToolCallRequest
from backend.plugin.ai.core.registry import _REGISTRY, ai_tool
from backend.plugin.ai.tests.test_ai_security import _noop_audit, _user


def _broken_helper(*, dept_id: str) -> str:
    return dept_id


@pytest.fixture
def tools() -> Iterator[None]:
    @ai_tool(name='_bug_inside', description='内部调错了函数', domain='system', perm=None)
    async def _bug_inside(dept_id: str) -> str:  # ruff: ignore[unused-async]
        return _broken_helper(dept_id=dept_id, leader='x')  # type: ignore[call-arg]

    @ai_tool(name='_no_args', description='不收参数', domain='system', perm=None)
    async def _no_args() -> str:  # ruff: ignore[unused-async]
        return 'ok'

    try:
        yield
    finally:
        _REGISTRY.pop('_bug_inside', None)
        _REGISTRY.pop('_no_args', None)


def _dispatch(name: str, arguments: dict[str, Any]) -> Any:
    class Session:
        @asynccontextmanager
        async def begin_nested(self):
            yield

        async def flush(self) -> None:
            return

    async def go() -> Any:
        call = ToolCallRequest(call_id='c1', name=name, arguments=arguments)
        ctx = RunContext(user=_user(superuser=True), conversation_id=1, db=Session(), provider=None)  # type: ignore[arg-type]
        original = tool_dispatcher._audit
        tool_dispatcher._audit = _noop_audit  # type: ignore[method-assign]
        try:
            return await tool_dispatcher.dispatch(call, ctx)
        finally:
            tool_dispatcher._audit = original  # type: ignore[method-assign]

    return asyncio.run(go())


def test_typeerror_inside_the_tool_is_an_internal_error_not_bad_arguments(tools: None) -> None:
    """模型的参数是对的（过了 schema），工具自己调错了函数：不能叫模型重填，也不把 Python 原文给它"""
    outcome = _dispatch('_bug_inside', {'dept_id': '1'})
    assert outcome.kind == 'failed'
    assert '参数不正确' not in outcome.payload
    assert '工具内部出错' in outcome.payload
    assert 'unexpected keyword' not in outcome.payload


def test_arguments_to_a_tool_that_takes_none_are_still_bad_arguments(tools: None) -> None:
    """工具不收参数、模型硬塞了：schema 是空的，`_argument_problem` 查不出多余项 —— 这才是模型该重填的"""
    outcome = _dispatch('_no_args', {'x': 1})
    assert outcome.kind == 'failed'
    assert outcome.payload.startswith('参数不正确')


def test_well_formed_call_still_works(tools: None) -> None:
    assert _dispatch('_no_args', {}).kind == 'ok'
