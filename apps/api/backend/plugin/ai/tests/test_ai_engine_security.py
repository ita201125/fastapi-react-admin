"""网页对话那一侧的安全守卫（#513 从 `plugin/mcp/tests/test_ai_security.py` 拆出来，工具层的那些留在那边）

- 流式工具调用的分片累积：写错的表现是「模型调用了 20 次工具、每次参数都是残缺 JSON」，
  而错误会被当成「模型参数填错了」，永远查不到流式解析这一层
- 密钥不能出现在任何响应 schema 里
- 🔴 引擎拿到的工具清单里不能有可执行体
"""

import ast
import dataclasses
import typing

from pathlib import Path
from typing import Any

import pytest

from backend.plugin.ai.core.ports import AgentRuntimePort, ToolSchema
from backend.plugin.ai.llm.client import _parse_sse_line, accumulate_tool_calls
from backend.plugin.ai.schema.provider import GetAiProviderDetail
from backend.plugin.mcp.core.dispatcher import tool_dispatcher
from backend.plugin.mcp.core.registry import load_builtin_tools
from backend.plugin.mcp.tests.test_ai_security import _user


class TestStreamParsing:
    def test_tool_call_fragments_are_concatenated(self) -> None:
        """🔴 OpenAI 把一次工具调用拆成多个 delta 发，arguments 是被切碎的字符串。

        每个 delta 当成一次独立调用的话，表现是"模型调用了 N 次工具、
        每次参数都是残缺 JSON"，而错误会被当成模型的锅。
        """
        buffer: dict[int, dict[str, Any]] = {}
        accumulate_tool_calls(
            buffer, [{'index': 0, 'id': 'call_1', 'function': {'name': 'role_list', 'arguments': '{"a"'}}]
        )
        accumulate_tool_calls(buffer, [{'index': 0, 'function': {'arguments': ':1}'}}])
        assert buffer[0] == {'id': 'call_1', 'name': 'role_list', 'arguments': '{"a":1}'}

    def test_parallel_tool_calls_keep_separate_slots(self) -> None:
        buffer: dict[int, dict[str, Any]] = {}
        accumulate_tool_calls(
            buffer,
            [
                {'index': 0, 'id': 'a', 'function': {'name': 'role_list', 'arguments': '{}'}},
                {'index': 1, 'id': 'b', 'function': {'name': 'dept_list', 'arguments': '{}'}},
            ],
        )
        assert buffer[0]['name'] == 'role_list'
        assert buffer[1]['name'] == 'dept_list'

    @pytest.mark.parametrize('line', ['', ': ping', 'data: [DONE]', 'event: message'])
    def test_non_data_lines_are_skipped(self, line: str) -> None:
        """空行 / 心跳 / [DONE] 当 JSON 解析会在对话中途抛异常，而上一秒还在正常出字"""
        assert _parse_sse_line(line) is None

    def test_malformed_json_is_skipped_not_raised(self) -> None:
        assert _parse_sse_line('data: {not json') is None


class TestSecretsNeverLeak:
    def test_provider_detail_has_no_key_fields(self) -> None:
        """🔴 响应 schema 里既没有明文也没有密文，只有掩码。

        密文一旦出现在响应里，它就和明文一样值钱了（密文 + 一次代码泄露 = 明文）。
        """
        fields = set(GetAiProviderDetail.model_fields)
        assert 'api_key' not in fields
        assert 'api_key_cipher' not in fields
        assert 'api_key_mask' in fields

    def test_mask_keeps_short_keys_fully_hidden(self) -> None:
        from backend.plugin.ai.service.provider_service import mask_key

        assert mask_key('12345678') == '*' * 8
        masked = mask_key('sk-1234567890abcdef')
        assert masked.startswith('sk-123') and masked.endswith('cdef') and '*' in masked


class TestEnginesNeverHoldExecutables:
    """🔴 引擎拿到的工具清单里**不能有可执行体**，否则「引擎只是建议者」只是约定。

    原来 `AgentRuntimePort.run` 收的是 `ToolSpec`，里面带着 `handler`。pydantic-ai
    spike 实测过这个洞：适配器里写一句 `Tool(spec.handler)`，框架就直接执行了，
    权限码 / 二次确认 / 审计全部跳过，**不报任何错**，对话照样正常。
    所以端口只给 `ToolSchema`（纯数据），执行只能回到 `tool_dispatcher.dispatch()`。
    """

    ENGINES_DIR = Path(__file__).resolve().parents[1] / 'engines'
    # 引擎里出现这些就能绕过 dispatcher 拿到可执行体
    FORBIDDEN_ATTRS = frozenset({'handler', 'visible_tools'})
    # 兼容别名（`plugin/ai/core/registry.py`）一样拿得到可执行体，两个路径都禁
    FORBIDDEN_MODULES = frozenset({'backend.plugin.mcp.core.registry', 'backend.plugin.ai.core.registry'})

    def test_port_takes_schemas_not_specs(self) -> None:
        hints = typing.get_type_hints(AgentRuntimePort.run)
        assert hints['tools'] == list[ToolSchema], f'引擎端口收的是 {hints["tools"]}，应为 list[ToolSchema]'

    def test_schema_has_no_callables(self) -> None:
        load_builtin_tools()
        schemas = tool_dispatcher.visible_schemas(_user(superuser=True))
        assert schemas, '前置：超管应当看得到工具'
        for schema in schemas:
            assert isinstance(schema, ToolSchema)
            for f in dataclasses.fields(schema):
                assert not callable(getattr(schema, f.name)), f'{schema.name}.{f.name} 是可执行的'

    def test_engines_do_not_reach_for_handlers(self) -> None:
        offenders = []
        for path in sorted(self.ENGINES_DIR.glob('*.py')):
            for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
                if isinstance(node, ast.Attribute) and node.attr in self.FORBIDDEN_ATTRS:
                    offenders.append(f'{path.name}:{node.lineno} .{node.attr}')
                elif isinstance(node, ast.ImportFrom) and node.module in self.FORBIDDEN_MODULES:
                    offenders.append(f'{path.name}:{node.lineno} from {node.module}')
                elif isinstance(node, ast.Import):
                    offenders += [
                        f'{path.name}:{node.lineno} import {a.name}'
                        for a in node.names
                        if a.name in self.FORBIDDEN_MODULES
                    ]
        assert not offenders, f'引擎绕过 dispatcher 拿可执行体：{offenders}'
