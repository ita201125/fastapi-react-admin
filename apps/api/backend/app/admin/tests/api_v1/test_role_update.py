"""`PUT /sys/roles/{pk}`（#499 补的：这条接口原来没有任何测试打到过）

它会静默坏的三处：

- 改名 / 停用 / 关过滤开关之后，**角色里的人的权限快照**（`fba:user:{id}`）要清 ——
  不清的话停用的角色要等 token 过期（最长一天）才不生效，而界面上显示的已经是「停用」
- 编码不能被改（`UpdateRoleParam` 里没有这个字段），引用它的配置才不会静默指向空
- 改成别的角色已经在用的名字要 409，而不是成功之后出现两个同名角色
"""

import asyncio
import uuid

from collections.abc import Iterator

import pytest

from sqlalchemy import delete, select
from starlette.testclient import TestClient

from backend.app.admin.model import Role
from backend.app.admin.model.m2m import role_data_scope, role_menu, user_role
from backend.common.security.jwt import jwt_decode
from backend.core.conf import settings
from backend.database.db import create_database_async_engine, get_database_url
from backend.database.redis import RedisCli

PREFIX = f'ZRU{uuid.uuid4().hex[:8].upper()}'


def _exists(key: str) -> bool:
    """独立连接查 Redis（全局 `redis_client` 绑在 TestClient 的循环上）"""

    async def _check() -> bool:
        client = RedisCli()
        try:
            return bool(await client.exists(key))
        finally:
            await client.aclose()

    return asyncio.run(_check())


async def _hard_delete(codes: list[str]) -> None:
    """接口的删除是逻辑删除，收尾直连库硬删（连带关联行）"""
    ids = select(Role.id).where(Role.code.in_(codes)).scalar_subquery()
    engine = create_database_async_engine(get_database_url(unittest=True))
    try:
        async with engine.begin() as conn:
            for table in (user_role, role_menu, role_data_scope):
                await conn.execute(delete(table).where(table.c.role_id.in_(ids)))
            await conn.execute(delete(Role.__table__).where(Role.__table__.c.code.in_(codes)))
    finally:
        await engine.dispose()


@pytest.fixture
def roles(client: TestClient, token_headers: dict[str, str]) -> Iterator[dict[str, str]]:
    """两个临时角色（A 被改、B 占着一个名字），admin 挂进 A"""
    codes = [f'{PREFIX}A', f'{PREFIX}B']
    for code in codes:
        res = client.post('/sys/roles', headers=token_headers, json={'name': code, 'code': code, 'status': 1})
        assert res.json()['code'] == 200, res.text
    found = {}
    for code in codes:
        [item] = client.get('/sys/roles', headers=token_headers, params={'code': code}).json()['data']['items']
        found[code] = item['id']
    admin_id = jwt_decode(token_headers['Authorization'].split(' ', 1)[1]).user_id
    res = client.post(f'/sys/roles/{found[codes[0]]}/users', headers=token_headers, json={'users': [admin_id]})
    assert res.json()['code'] == 200, res.text
    try:
        yield {'a': found[codes[0]], 'b_name': codes[1], 'a_code': codes[0], 'admin': str(admin_id)}
    finally:
        client.request(
            'DELETE', f'/sys/roles/{found[codes[0]]}/users', headers=token_headers, json={'users': [admin_id]}
        )
        asyncio.run(_hard_delete(codes))


def test_update_changes_the_role_and_clears_its_members_snapshots(
    client: TestClient, token_headers: dict[str, str], roles: dict[str, str]
) -> None:
    snapshot = f'{settings.JWT_USER_REDIS_PREFIX}:{roles["admin"]}'
    assert client.get('/sys/menus/sidebar', headers=token_headers).status_code == 200
    assert _exists(snapshot), '前提：打过一个认证接口，admin 的快照在 Redis 里'

    body = {'name': f'{roles["a_code"]}改', 'status': 0, 'is_filter_scopes': False, 'remark': 'pytest'}
    res = client.put(f'/sys/roles/{roles["a"]}', headers=token_headers, json=body)
    assert (res.status_code, res.json()['code']) == (200, 200), res.text
    # 先看快照：下面再打一个认证接口就又把它填回去了
    assert not _exists(snapshot), '响应回来时，角色成员的权限快照应该已经清掉'

    detail = client.get(f'/sys/roles/{roles["a"]}', headers=token_headers).json()['data']
    assert {k: detail[k] for k in body} == body, '改的字段没有落库'
    assert detail['code'] == roles['a_code'], '编码被改了'


def test_update_to_a_name_in_use_is_a_conflict(
    client: TestClient, token_headers: dict[str, str], roles: dict[str, str]
) -> None:
    res = client.put(f'/sys/roles/{roles["a"]}', headers=token_headers, json={'name': roles['b_name'], 'status': 1})
    assert res.status_code == 409, res.text
    detail = client.get(f'/sys/roles/{roles["a"]}', headers=token_headers).json()['data']
    assert detail['name'] == roles['a_code'], '冲突之后名字不该变'


def test_update_a_missing_role_is_404(client: TestClient, token_headers: dict[str, str]) -> None:
    res = client.put('/sys/roles/999999999999999999', headers=token_headers, json={'name': f'{PREFIX}X', 'status': 1})
    assert res.status_code == 404, res.text
