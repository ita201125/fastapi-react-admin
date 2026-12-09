"""委托 JWT（#516）：agent 中枢代表当前登录的人现场签短时令牌，网关按令牌里的用户名找人。

全部走真实 HTTP（TestClient → JWT 中间件放行 → 网关鉴权 → dispatcher → 测试库）。
用户、角色、数据范围是这份文件自己灌进测试库的真行，**数据断言读库核对**，不看返回的文字。

- 两个数据范围不同的人调同一个只读工具，各自只拿到自己部门（ID 和库里建的那一行对上）
- 令牌过期 / 签名错 / `aud` 错 / 签得太长 / 签发方没登记 / 算法不对 / 人对不上 / 人停用了，各一条拒绝
- 超管默认挡；写工具只预演 + 发确认链接；审计 channel 是 `mcp:delegated:<iss>`
- 限流按签发方计，不按被代表的人
"""

import asyncio
import json
import time
import uuid

from collections.abc import Iterator
from typing import Any

import bcrypt
import jwt
import pytest

from pydantic import ValidationError
from sqlalchemy import delete, insert, select
from starlette.testclient import TestClient

from backend.app.admin.model import (
    DataRule,
    DataScope,
    Dept,
    Role,
    User,
    data_scope_rule,
    role_data_scope,
    role_menu,
    user_role,
)
from backend.app.admin.utils.password_security import get_hash_password
from backend.common.enums import RoleDataRuleExpressionType as Expr
from backend.common.enums import RoleDataRuleOperatorType as Op
from backend.core import conf
from backend.core.conf import McpDelegationIssuer, Settings, settings
from backend.database.db import create_database_async_engine, create_database_async_session, get_database_url
from backend.plugin.mcp.enums import ToolInvocationStatus
from backend.plugin.mcp.gateway.auth import delegation_issuer_problems
from backend.plugin.mcp.hooks import MCP_PATH
from backend.plugin.mcp.model import AiToolInvocation
from backend.utils.snowflake import snowflake
from backend.utils.timezone import timezone

_URL = MCP_PATH.removeprefix(settings.FASTAPI_API_V1_PATH)
_ISS = 'pytest-hub'
_CHANNEL = f'mcp:delegated:{_ISS}'
_SECRET = 'pytest-delegation-secret-0123456789abcdef'
# 种子里的菜单：`sys:dept:list`（`dept_list` 工具要它）和 `sys:user:list`（「至少有一个菜单」那道闸）
_MENU_DEPT_LIST = 2049629108253622337
_MENU_USER_LIST = 2049629108253622330

_RUN = uuid.uuid4().hex[:6].upper()


def _username(key: str) -> str:
    return f'dlg{_RUN}_{key}'.lower()


class _Graph:
    dept: dict[str, int]
    user: dict[str, int]
    rows: dict[Any, list[int]]


def _run_db(coro_fn: Any) -> Any:
    async def _main() -> Any:
        engine = create_database_async_engine(get_database_url(unittest=True))
        try:
            async with create_database_async_session(engine)() as db:
                return await coro_fn(db)
        finally:
            await engine.dispose()

    return asyncio.run(_main())


async def _build(graph: _Graph) -> None:
    """两个部门 · 一个「只看本部门」的角色 · 四个人（A 部门、B 部门、停用的、超管）"""
    sid = snowflake.generate
    now = timezone.now()
    salt = bcrypt.gensalt()
    pwd = get_hash_password('Dlg!123456', salt)
    common = {'deleted': 0, 'deleted_time': None, 'created_time': now, 'updated_time': None}

    graph.dept = {'A': sid(), 'B': sid()}
    depts = [
        {'id': pk, 'code': f'DLG{_RUN}-{key}', 'name': f'委托测试{key}', 'sort': 0, 'leader_id': None, 'phone': None,
         'email': None, 'status': 1, 'parent_id': None, **common}
        for key, pk in graph.dept.items()
    ]  # fmt: skip
    # 每个部门一个「只看这个部门」的角色（按部门编码）。⚠️ 别用 `__dept_id__ == ${dept_id}`：
    # 它在 Dept 上刻意收紧成「什么都看不到」（`test_data_permission.py` 有断言），两个人都会拿到空 —— 测不出差别
    rules, scopes, roles, s2r, r2s, r2m = [], [], [], [], [], []
    role_of: dict[str, int] = {}
    for key in graph.dept:
        rule_id, scope_id, role_id = sid(), sid(), sid()
        role_of[key] = role_id
        rules.append({
            'id': rule_id,
            'name': f'dlg{_RUN}-{key}',
            'model': 'Dept',
            'column': 'code',
            'operator': int(Op.AND),
            'expression': int(Expr.eq),
            'value': f'DLG{_RUN}-{key}',
            **common,
        })
        scopes.append({'id': scope_id, 'name': f'dlg{_RUN}-{key}', 'status': 1, **common})
        roles.append({
            'id': role_id,
            'code': f'DLG{_RUN}{key}',
            'name': f'dlg{_RUN}-{key}',
            'status': 1,
            'is_filter_scopes': True,
            'remark': None,
            **common,
        })
        s2r.append({'id': sid(), 'data_scope_id': scope_id, 'data_rule_id': rule_id})
        r2s.append({'id': sid(), 'role_id': role_id, 'data_scope_id': scope_id})
        r2m.extend({'id': sid(), 'role_id': role_id, 'menu_id': m} for m in (_MENU_DEPT_LIST, _MENU_USER_LIST))
    people = {'a': ('A', 1, False), 'b': ('B', 1, False), 'off': ('A', 0, False), 'boss': ('A', 1, True)}
    graph.user = {key: sid() for key in people}
    users = [
        {'id': graph.user[key], 'uuid': str(uuid.uuid4()), 'username': _username(key), 'nickname': _username(key),
         'password': pwd, 'salt': salt, 'email': f'{_username(key)}@example.com', 'phone': None, 'avatar': None,
         'timezone': 'Asia/Shanghai', 'status': status, 'is_superuser': superuser, 'is_staff': True, 'join_time': now,
         'last_login_time': now, 'last_password_changed_time': now, 'dept_id': graph.dept[dept], **common}
        for key, (dept, status, superuser) in people.items()
    ]  # fmt: skip
    u2r = [{'id': sid(), 'user_id': graph.user[key], 'role_id': role_of[dept]} for key, (dept, _, _) in people.items()]

    engine = create_database_async_engine(get_database_url(unittest=True))
    try:
        async with engine.begin() as conn:
            await conn.execute(insert(Dept.__table__), depts)
            await conn.execute(insert(DataRule.__table__), rules)
            await conn.execute(insert(DataScope.__table__), scopes)
            await conn.execute(insert(Role.__table__), roles)
            await conn.execute(insert(User.__table__), users)
            await conn.execute(insert(data_scope_rule), s2r)
            await conn.execute(insert(role_data_scope), r2s)
            await conn.execute(insert(role_menu), r2m)
            await conn.execute(insert(user_role), u2r)
    finally:
        await engine.dispose()
    graph.rows = {
        user_role: [r['id'] for r in u2r],
        role_menu: [r['id'] for r in r2m],
        role_data_scope: [r['id'] for r in r2s],
        data_scope_rule: [r['id'] for r in s2r],
        User.__table__: list(graph.user.values()),
        Role.__table__: [r['id'] for r in roles],
        DataScope.__table__: [r['id'] for r in scopes],
        DataRule.__table__: [r['id'] for r in rules],
        Dept.__table__: list(graph.dept.values()),
    }


@pytest.fixture(scope='module')
def graph() -> Iterator[_Graph]:
    g = _Graph()
    asyncio.run(_build(g))
    try:
        yield g
    finally:

        async def _teardown(db: Any) -> None:
            await db.execute(delete(AiToolInvocation).where(AiToolInvocation.channel.like('mcp:delegated:%')))
            for table, ids in g.rows.items():
                await db.execute(delete(table).where(table.c.id.in_(ids)))
            await db.commit()

        _run_db(_teardown)


@pytest.fixture
def hub(monkeypatch: pytest.MonkeyPatch) -> Any:
    """打开网关、登记一个签发方；返回改这个签发方配置的函数"""
    monkeypatch.setattr(settings, 'MCP_ENABLED', True)

    def configure(iss: str = _ISS, **cfg: Any) -> None:
        monkeypatch.setattr(settings, 'MCP_DELEGATION_ISSUERS', {iss: McpDelegationIssuer(secret=_SECRET, **cfg)})

    configure()
    return configure


def _token(sub: str, *, exp_in: int = 300, iat_in: int = 0, **overrides: Any) -> str:
    """照中枢那边的签法签一张：iss / aud / iat / exp / sub，HS256，5 分钟。

    时间用**相对签发那一刻**的偏移（`exp_in` / `iat_in`）：⚠️ 写成参数化里的 `time.time()` 的话，那是收集用例时的时间，
    整套跑了一个钟头再轮到这条，「签了一小时」那张就只剩不到 5 分钟、被当成好令牌放行（评审发现）
    """
    now = int(time.time())
    secret = overrides.pop('secret', _SECRET)
    algorithm = overrides.pop('algorithm', 'HS256')
    claims = {
        'iss': _ISS,
        'aud': settings.MCP_DELEGATION_AUDIENCE,
        'iat': now + iat_in,
        'exp': now + exp_in,
        'sub': sub,
    }
    claims.update(overrides)
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, secret, algorithm=algorithm)


def _rpc(client: TestClient, method: str, token: str, params: dict | None = None, **headers: str) -> Any:
    return client.post(
        _URL,
        headers={'Accept': 'application/json, text/event-stream', 'Authorization': f'Bearer {token}', **headers},
        json={'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': params or {}},
    )


def _call(client: TestClient, token: str, name: str, arguments: dict | None = None) -> dict[str, Any]:
    response = _rpc(client, 'tools/call', token, {'name': name, 'arguments': arguments or {}})
    assert response.status_code == 200, response.text
    return response.json()['result']


def _dept_ids(result: dict[str, Any]) -> set[str]:
    def walk(nodes: list[dict[str, Any]]) -> Iterator[str]:
        for node in nodes:
            yield node['id']
            yield from walk(node.get('children') or [])

    assert result['isError'] is False, result
    return set(walk(json.loads(result['content'][0]['text'])))


class TestReadsFollowTheRealUser:
    def test_each_user_sees_only_their_own_dept(self, client: TestClient, graph: _Graph, hub: Any) -> None:
        """🔴 同一个签发方、同一个工具，代表谁就按谁的数据范围 —— 和库里建的那两行部门 ID 对上"""

        async def dept_of(db: Any, username: str) -> str:
            return str((await db.execute(select(User.dept_id).where(User.username == username))).scalar_one())

        expected_a = _run_db(lambda db: dept_of(db, _username('a')))
        expected_b = _run_db(lambda db: dept_of(db, _username('b')))
        assert expected_a != expected_b

        assert _dept_ids(_call(client, _token(_username('a')), 'dept_list')) == {expected_a}
        assert _dept_ids(_call(client, _token(_username('b')), 'dept_list')) == {expected_b}

    def test_audited_as_delegated_with_the_real_user(self, client: TestClient, graph: _Graph, hub: Any) -> None:
        _call(client, _token(_username('a')), 'dept_list')

        async def rows(db: Any) -> list[tuple[int, int]]:
            q = select(AiToolInvocation.user_id, AiToolInvocation.status).where(
                AiToolInvocation.channel == _CHANNEL, AiToolInvocation.tool_name == 'dept_list'
            )
            return [tuple(r) for r in await db.execute(q)]

        assert (graph.user['a'], ToolInvocationStatus.SUCCESS.value) in _run_db(rows)

    def test_tool_list_is_the_users_and_read_only_by_default(self, client: TestClient, graph: _Graph, hub: Any) -> None:
        response = _rpc(client, 'tools/list', _token(_username('a')))
        assert response.status_code == 200, response.text
        names = {t['name'] for t in response.json()['result']['tools']}
        assert 'dept_list' in names  # 先断言「有」
        assert 'dept_create' not in names
        assert 'role_list' not in names, '他没有角色管理的权限码'

    def test_matching_acting_user_header_is_fine_a_different_one_is_not(
        self, client: TestClient, graph: _Graph, hub: Any
    ) -> None:
        token = _token(_username('a'))
        assert _rpc(client, 'tools/list', token, **{'X-Acting-User': _username('a')}).status_code == 200
        response = _rpc(client, 'tools/list', token, **{'X-Acting-User': _username('b')})
        assert response.status_code == 400, response.text


class TestRejected:
    @pytest.mark.parametrize(
        'overrides',
        [
            {'exp_in': -120, 'iat_in': -400},
            {'secret': 'someone-else-secret-0123456789abcdef'},
            {'aud': 'some-other-system'},
            {'aud': None},
            {'exp_in': 3600},
            {'iss': 'unknown-hub'},
            {'iat': None},
            {'algorithm': 'HS512'},
        ],
        ids=['expired', 'bad-signature', 'wrong-aud', 'no-aud', 'ttl-too-long', 'unknown-iss', 'no-iat', 'alg'],
    )
    def test_bad_tokens_are_401_before_protocol(
        self, client: TestClient, graph: _Graph, hub: Any, overrides: dict[str, Any]
    ) -> None:
        # 先确认同一个人用一张好令牌是通的：否则下面的 401 可能只是因为人本身就不行
        assert _rpc(client, 'tools/list', _token(_username('a'))).status_code == 200
        response = _rpc(client, 'tools/list', _token(_username('a'), **overrides))
        assert response.status_code == 401, response.text
        assert 'jsonrpc' not in response.text

    @pytest.mark.parametrize('claim', ['exp', 'iat'])
    def test_numeric_string_times_are_401_not_500(
        self, client: TestClient, graph: _Graph, hub: Any, claim: str
    ) -> None:
        """🔴 PyJWT 放行 `"1796802330"` 这种数字字符串（只看 `int()` 转不转得过去），
        减法一碰就 TypeError → 500（评审发现）"""
        now = int(time.time())
        value = str(now + 300) if claim == 'exp' else str(now)
        response = _rpc(client, 'tools/list', _token(_username('a'), **{claim: value}))
        assert response.status_code == 401, response.text

    def test_alg_none_is_rejected(self, client: TestClient, graph: _Graph, hub: Any) -> None:
        now = int(time.time())
        claims = {'iss': _ISS, 'aud': settings.MCP_DELEGATION_AUDIENCE, 'iat': now, 'exp': now + 60,
                  'sub': _username('a')}  # fmt: skip
        token = jwt.encode(claims, None, algorithm='none') + 'x'  # 三段，最后一段是空签名 + 垃圾
        assert _rpc(client, 'tools/list', token.rstrip('x')).status_code == 401
        assert _rpc(client, 'tools/list', token).status_code == 401

    @pytest.mark.parametrize('who', ['nobody', 'off'], ids=['unknown-user', 'disabled-user'])
    def test_user_that_cannot_log_in_cannot_be_represented(
        self, client: TestClient, graph: _Graph, hub: Any, who: str
    ) -> None:
        """对不上的人 401、不自动建；停用的人和网页登录同一个判据"""
        response = _rpc(client, 'tools/list', _token(_username(who)))
        assert response.status_code == 401, response.text

        async def exists(db: Any) -> bool:
            return (await db.execute(select(User.id).where(User.username == _username('nobody')))).first() is not None

        assert _run_db(exists) is False, '对不上的人不能被自动建出来'

    def test_no_issuer_configured_means_jwt_is_not_accepted(
        self, client: TestClient, graph: _Graph, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(settings, 'MCP_ENABLED', True)
        monkeypatch.setattr(settings, 'MCP_DELEGATION_ISSUERS', {})
        assert _rpc(client, 'tools/list', _token(_username('a'))).status_code == 401

    def test_superuser_needs_explicit_permission(self, client: TestClient, graph: _Graph, hub: Any) -> None:
        response = _rpc(client, 'tools/list', _token(_username('boss')))
        assert response.status_code == 403, response.text
        assert '超级管理员' in response.json()['error']
        hub(allow_superuser=True)
        assert _rpc(client, 'tools/list', _token(_username('boss'))).status_code == 200


class TestWritesStillNeedTheRealPerson:
    def test_issuer_without_allow_write_gets_no_write_tools(self, client: TestClient, graph: _Graph, hub: Any) -> None:
        """要用一个**自己有写权限**的人来测：没有 `sys:dept:add` 的人清单里本来就没有 `dept_create`，测不出这道闸"""
        hub(allow_superuser=True)  # allow_write 默认 False
        token = _token(_username('boss'))
        names = {t['name'] for t in _rpc(client, 'tools/list', token).json()['result']['tools']}
        assert 'dept_list' in names
        assert 'dept_create' not in names
        result = _call(client, token, 'dept_create', {'name': '不该有确认链接', 'code': f'DLG{_RUN}_RO'})
        assert result['isError'] is True
        assert 'confirm?token=' not in result['content'][0]['text']

    def test_write_only_previews_and_returns_a_confirm_link(self, client: TestClient, graph: _Graph, hub: Any) -> None:
        """令牌是中枢签的，证明不了本人点过头：写工具照样只预演 + 网页确认（#314）"""
        hub(allow_superuser=True, allow_write=True)
        code = f'DLG{_RUN}_NEW'
        result = _call(client, _token(_username('boss')), 'dept_create', {'name': '委托不该直接建', 'code': code})
        assert result['isError'] is False, result
        assert '/mcp/confirm?token=cf_' in result['content'][0]['text']

        async def created(db: Any) -> bool:
            return (await db.execute(select(Dept.id).where(Dept.code == code))).first() is not None

        assert _run_db(created) is False


class TestRateLimit:
    def test_quota_is_per_issuer_not_per_user(
        self, client: TestClient, graph: _Graph, hub: Any, rate_limiter: None
    ) -> None:
        """中枢轮换着代表不同的人，不能每换一个人就换来一份新额度（同 M2M 凭据）"""
        iss = f'rl-{uuid.uuid4().hex[:8]}'  # 计数窗口在 Redis 里活一分钟，固定名字会漏进下一轮
        hub(iss, rate_per_minute=2)
        assert _rpc(client, 'tools/list', _token(_username('a'), iss=iss)).status_code == 200
        assert _rpc(client, 'tools/list', _token(_username('b'), iss=iss)).status_code == 200
        assert _rpc(client, 'tools/list', _token(_username('b'), iss=iss)).status_code == 429


class TestConfig:
    def test_issuers_are_read_from_env_as_json(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv('MCP_DELEGATION_ISSUERS', json.dumps({'yuxi': {'secret': _SECRET, 'allow_write': True}}))
        issuer = Settings().MCP_DELEGATION_ISSUERS['yuxi']
        assert issuer.secret == _SECRET
        assert issuer.allow_write is True
        assert issuer.allow_superuser is False

    @pytest.mark.parametrize('rate', [0, -5, 10001])
    def test_issuer_rate_has_the_same_bounds_as_credentials(self, rate: int) -> None:
        """同 M2M 凭据的 `ge=1, le=10000`：负数额度交给限流器，表现是一直 429 或报错，看不出是配置写错了"""
        with pytest.raises(ValidationError):
            McpDelegationIssuer(secret=_SECRET, rate_per_minute=rate)

    def test_tool_allowlist_problems_are_reported(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """`.env` 里没有「保存」那一步能拦：拼错的工具名、没开 allow_write 却放了写工具，启动时要报出来"""
        monkeypatch.setattr(
            settings,
            'MCP_DELEGATION_ISSUERS',
            {
                'ok': McpDelegationIssuer(secret=_SECRET, tools=['dept_list'], allow_write=False),
                'ok-write': McpDelegationIssuer(secret=_SECRET, tools=['dept_create'], allow_write=True),
                'typo': McpDelegationIssuer(secret=_SECRET, tools=['dept_lsit']),
                'ro': McpDelegationIssuer(secret=_SECRET, tools=['dept_list', 'dept_create']),
            },
        )
        problems = delegation_issuer_problems()
        assert len(problems) == 2, problems
        assert any('typo' in p and 'dept_lsit' in p for p in problems)
        assert any('ro' in p and 'dept_create' in p and 'allow_write' in p for p in problems)

    def test_plugin_startup_logs_the_problems(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """只写了检查函数、没接进启动的话，配错了照样没人知道"""
        from types import SimpleNamespace

        from backend.plugin.mcp import hooks

        async def _no_snapshots() -> int:  # ruff: ignore[unused-async]
            return 0

        errors_logged: list[str] = []
        monkeypatch.setattr(hooks, 'clear_stale_user_snapshots', _no_snapshots)
        monkeypatch.setattr(hooks.log, 'error', errors_logged.append)
        monkeypatch.setattr(
            settings, 'MCP_DELEGATION_ISSUERS', {'typo': McpDelegationIssuer(secret=_SECRET, tools=['dept_lsit'])}
        )

        async def _start() -> None:
            async with hooks.lifespan(SimpleNamespace(state=SimpleNamespace())):  # type: ignore[arg-type]
                pass

        asyncio.run(_start())
        assert any('dept_lsit' in e for e in errors_logged), errors_logged

    def test_short_secret_is_rejected_at_startup(self) -> None:
        with pytest.raises(ValidationError):
            McpDelegationIssuer(secret='too-short')

    def test_issuer_name_must_fit_the_audit_channel(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """channel 列宽 64：签发方名字超长的话，每次调用的审计都写不进去"""
        monkeypatch.setenv('MCP_DELEGATION_ISSUERS', json.dumps({'x' * 51: {'secret': _SECRET}}))
        with pytest.raises(ValidationError):
            Settings()
        monkeypatch.setenv('MCP_DELEGATION_ISSUERS', json.dumps({'x' * 50: {'secret': _SECRET}}))
        assert len(f'{conf.MCP_DELEGATED_CHANNEL_PREFIX}{"x" * 50}') == 64
        Settings()
