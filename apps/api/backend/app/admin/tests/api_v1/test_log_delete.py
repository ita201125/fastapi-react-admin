"""登录日志 / 操作日志的删除和清空（#499 补的：这四条接口原来没有任何测试打到过）

每条都先垫两组日志（「要删的」和「旁边的」），再断言**删掉的没了、旁边的还在** ——
只断言「删完列表是空的」的话，接口什么都没做时也可能成立（垫数据失败、筛选写错），
而「旁边的还在」守的是另一半：批量删除不能变成清空。
"""

import asyncio
import uuid

from collections.abc import Iterator
from typing import Any

import pytest

from sqlalchemy import delete, insert
from starlette.testclient import TestClient

from backend.app.admin.model import LoginLog, OperaLog
from backend.database.db import create_database_async_engine, get_database_url
from backend.utils.snowflake import snowflake
from backend.utils.timezone import timezone

RUN = uuid.uuid4().hex[:6].upper()
TARGET = f'pytest-del-{RUN}'
NEIGHBOR = f'pytest-keep-{RUN}'


def _login_row(username: str) -> dict[str, Any]:
    now = timezone.now()
    return {
        'id': snowflake.generate(),
        'user_uuid': str(uuid.uuid4()),
        'username': username,
        'status': 1,
        'ip': '127.0.0.1',
        'country': None,
        'region': None,
        'city': None,
        'user_agent': None,
        'os': None,
        'browser': None,
        'device': None,
        'msg': 'pytest',
        'login_time': now,
        'created_time': now,
    }


def _opera_row(username: str) -> dict[str, Any]:
    now = timezone.now()
    return {
        'id': snowflake.generate(),
        'trace_id': uuid.uuid4().hex,
        'username': username,
        'method': 'GET',
        'title': 'pytest',
        'path': '/api/v1/pytest',
        'ip': '127.0.0.1',
        'country': None,
        'region': None,
        'city': None,
        'user_agent': None,
        'os': None,
        'browser': None,
        'device': None,
        'args': None,
        'request_headers': None,
        'response_headers': None,
        'response_body': None,
        'status': 1,
        'code': '200',
        'msg': 'pytest',
        'cost_time': 1.5,
        'opera_time': now,
        'created_time': now,
    }


async def _run(*statements: Any) -> None:
    """独立引擎上执行（不能复用绑在 TestClient 循环上的会话）"""
    engine = create_database_async_engine(get_database_url(unittest=True))
    try:
        async with engine.begin() as conn:
            for stmt in statements:
                await conn.execute(stmt)
    finally:
        await engine.dispose()


KINDS = {
    'login': ('/logs/login', LoginLog, _login_row),
    'opera': ('/logs/opera', OperaLog, _opera_row),
}


@pytest.fixture(params=list(KINDS))
def kind(request: pytest.FixtureRequest) -> Iterator[tuple[str, Any]]:
    """每种日志垫「要删的」两行 + 「旁边的」一行，收尾按用户名硬删"""
    path, model, row = KINDS[request.param]
    rows = [row(TARGET), row(TARGET), row(NEIGHBOR)]
    asyncio.run(_run(insert(model.__table__).values(rows)))
    try:
        yield path, [str(r['id']) for r in rows[:2]]
    finally:
        asyncio.run(_run(delete(model).where(model.username.in_([TARGET, NEIGHBOR]))))


def _ids(client: TestClient, headers: dict[str, str], path: str, username: str) -> set[str]:
    res = client.get(path, headers=headers, params={'username': username, 'page': 1, 'size': 20})
    assert res.json()['code'] == 200, res.text
    return {item['id'] for item in res.json()['data']['items']}


def test_batch_delete_removes_only_the_given_rows(
    client: TestClient, token_headers: dict[str, str], kind: tuple[str, list[str]]
) -> None:
    path, pks = kind
    assert _ids(client, token_headers, path, TARGET) == set(pks), '前提：垫的两行在列表里'
    assert len(_ids(client, token_headers, path, NEIGHBOR)) == 1

    res = client.request('DELETE', path, headers=token_headers, json={'pks': pks})
    assert (res.status_code, res.json()['code']) == (200, 200), res.text
    assert _ids(client, token_headers, path, TARGET) == set()
    assert len(_ids(client, token_headers, path, NEIGHBOR)) == 1, '批量删除删到了没点名的行'

    # 一行都没删到（已经删过了）：接口按「0 行 = 失败」回信封，不能报成功
    again = client.request('DELETE', path, headers=token_headers, json={'pks': pks})
    assert again.status_code == 200
    assert again.json()['code'] != 200


def test_clear_all_removes_every_row(client: TestClient, token_headers: dict[str, str], kind: tuple[str, Any]) -> None:
    path, _ = kind
    assert _ids(client, token_headers, path, TARGET) and _ids(client, token_headers, path, NEIGHBOR), '前提：两组都在'

    res = client.delete(f'{path}/all', headers=token_headers)
    assert (res.status_code, res.json()['code']) == (200, 200), res.text
    assert _ids(client, token_headers, path, TARGET) == set()
    assert _ids(client, token_headers, path, NEIGHBOR) == set()
