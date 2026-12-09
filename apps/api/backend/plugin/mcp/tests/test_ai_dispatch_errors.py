"""工具执行里的 TypeError：模型填错参数 vs 工具自己的 bug（#498）。

原来 dispatch 把**所有** TypeError 都回给模型「参数不正确：…」、不记日志。而参数早就按工具 schema（从函数签名生成）
查过了，之后冒出来的 TypeError 几乎都是代码 bug —— 模型拿同样的参数重试到轮数上限，像模型笨、不像代码坏。
"""

import asyncio

from collections.abc import Iterator
from contextlib import asynccontextmanager
from typing import Any

import pytest

from backend.plugin.mcp.core.dispatcher import tool_dispatcher
from backend.plugin.mcp.core.ports import RunContext, ToolCallRequest
from backend.plugin.mcp.core.registry import _REGISTRY, ai_tool
from backend.plugin.mcp.tests.test_ai_security import _noop_audit, _user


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


@pytest.fixture
def typed_tool() -> Iterator[list[Any]]:
    seen: list[Any] = []

    @ai_tool(name='_typed', description='收一个 ID', domain='system', perm=None)
    async def _typed(dept_id: str) -> str:  # ruff: ignore[unused-async]
        seen.append(dept_id)
        return str(int(dept_id))

    try:
        yield seen
    finally:
        _REGISTRY.pop('_typed', None)


@pytest.mark.parametrize('bad', [None, ['1'], {'id': '1'}])
def test_null_or_wrong_shape_is_bad_arguments_not_an_internal_error(typed_tool: list[Any], bad: Any) -> None:
    """PR #509 评审：必填 ID 传 null / 传成数组时，工具里的 `int(...)` 抛 TypeError ——
    那是模型填错了，要回「参数不正确」让它改，不能被当成代码 bug。调用前先按签名生成的模型校验一遍。
    变异：去掉调用前的校验 → 红。
    """
    outcome = _dispatch('_typed', {'dept_id': bad})
    assert outcome.kind == 'failed'
    assert outcome.payload.startswith('参数不正确'), outcome.payload
    assert typed_tool == [], '校验没过不该进工具'


def test_numeric_id_for_a_str_param_still_works(typed_tool: list[Any]) -> None:
    """模型常把 ID 当数字传：原来能用，校验不能把它拦掉（`coerce_numbers_to_str`）。工具收到的还是原值"""
    outcome = _dispatch('_typed', {'dept_id': 2048601264366944256})
    assert outcome.kind == 'ok', outcome.payload
    assert typed_tool == [2048601264366944256]
