"""库从哪来、表由谁建（#492）

- 开发环境：库里已经有 `alembic_version` 就不再 `create_all`（`core/registrar.py: dev_schema_action`）——
  否则 `pnpm dev` 抢先建好新迁移要建的表，`pnpm db:upgrade` 在 `create_table` 上 DuplicateTable，库卡在旧版本
- 生产 migrate 容器：空库不跑迁移（迁移链不能从 base 重放），指向首次安装；`--init` 只在空库上跑
  （`backend/scripts/deploy_migrate.py`）

数据库那几条在测试库上开一个事务、改完就回滚，不留痕迹。🔴 MySQL 的 DDL 不进事务，「删掉版本表」那条只在
PostgreSQL / SQL Server 上跑。真的空库首次安装是在本地专属库上端到端验的（见 `backend/alembic` 分册），
pytest 里不建库。
"""

import asyncio

import pytest

from sqlalchemy import text

from backend.core import registrar
from backend.core.conf import settings
from backend.database.db import create_database_async_engine, get_database_url
from backend.scripts import deploy_migrate


def _on_test_db(prepare: str | None) -> str:
    async def scenario() -> str:
        engine = create_database_async_engine(get_database_url(unittest=True))
        try:
            async with engine.connect() as conn:
                trans = await conn.begin()
                try:
                    if prepare:
                        await conn.execute(text(prepare))
                    return await registrar.dev_schema_action(conn)
                finally:
                    await trans.rollback()
        finally:
            await engine.dispose()

    return asyncio.run(scenario())


def test_dev_does_not_create_all_on_a_stamped_database_at_head() -> None:
    assert _on_test_db(None) == 'up_to_date'


def test_dev_reports_a_database_behind_the_code_instead_of_creating_tables() -> None:
    assert _on_test_db("UPDATE alembic_version SET version_num = 'b0000000baseline'") == 'behind'


def test_dev_reports_a_database_newer_than_the_code_as_unknown() -> None:
    """库里的版本本地脚本里没有（别的分支升过）：不能说「落后、先升级」，方向是反的（#502 评审）"""
    assert _on_test_db("UPDATE alembic_version SET version_num = 'zz_from_another_branch'") == 'unknown'


@pytest.mark.skipif(settings.DATABASE_TYPE == 'mysql', reason='MySQL 的 DDL 会隐式提交，回滚不掉')
def test_dev_still_creates_tables_on_a_database_without_alembic_version() -> None:
    assert _on_test_db('DROP TABLE alembic_version') == 'create_all'


@pytest.mark.parametrize(
    ('action', 'creates', 'logs_error'),
    [('create_all', True, False), ('up_to_date', False, False), ('behind', False, True), ('unknown', False, True)],
)
def test_dev_startup_wiring(
    monkeypatch: pytest.MonkeyPatch,
    action: str,
    creates: bool,  # ruff:ignore[boolean-type-hint-positional-argument]
    logs_error: bool,  # ruff:ignore[boolean-type-hint-positional-argument]
) -> None:
    calls: list[str] = []

    async def fake_action(conn: object) -> str:  # ruff:ignore[unused-async] —— 替身要能被 await
        return action

    async def fake_create_tables() -> None:  # ruff:ignore[unused-async] —— 替身要能被 await
        calls.append('create_all')

    class FakeEngine:
        def connect(self) -> 'FakeEngine':
            return self

        async def __aenter__(self) -> object:
            return object()

        async def __aexit__(self, *exc: object) -> None:
            return None

    errors: list[str] = []
    monkeypatch.setattr(registrar, 'dev_schema_action', fake_action)
    monkeypatch.setattr(registrar, 'create_tables', fake_create_tables)
    monkeypatch.setattr(registrar, 'async_engine', FakeEngine())
    monkeypatch.setattr(registrar.log, 'error', lambda msg, *a, **k: errors.append(msg))
    asyncio.run(registrar._prepare_dev_database())
    assert (calls == ['create_all']) is creates
    assert bool(errors) is logs_error
    if action == 'behind':
        assert 'pnpm db:upgrade' in errors[0]
    if action == 'unknown':
        assert '比代码新' in errors[0]
        assert 'db:upgrade' not in errors[0]


# ── 生产 migrate 容器 ──────────────────────────────────────────────────────


def test_classify() -> None:
    assert deploy_migrate.classify(set()) == 'empty'
    assert deploy_migrate.classify({'some_unrelated_table'}) == 'empty'
    assert deploy_migrate.classify({'alembic_version', 'sys_user'}) == 'versioned'
    assert deploy_migrate.classify({'sys_user', 'sys_role'}) == 'unversioned'
    # 🔴 照旧文档在空库上跑过一次 upgrade 的库：前两条迁移已提交，只剩一张版本表（停在 c0000000comments）。
    # 它仍然是空库 —— 原来判成 versioned：升级照旧 NoSuchTableError，--init 又拒绝（#502 评审）
    assert deploy_migrate.classify({'alembic_version'}) == 'empty'
    assert deploy_migrate.classify({'alembic_version', 'some_unrelated_table'}) == 'empty'


@pytest.fixture
def plan(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """把真正碰库的三件事换成记录：读状态 / 升级 / 首次安装"""
    done: list[str] = []

    def use_state(state: str, *, has_users: bool = False) -> None:
        async def read_state() -> tuple[str, bool]:  # ruff:ignore[unused-async] —— 替身要能被 await
            return state, has_users

        monkeypatch.setattr(deploy_migrate, 'read_state', read_state)

    async def first_install() -> None:  # ruff:ignore[unused-async] —— 替身要能被 await
        done.append('init')

    def upgrade_head() -> int:
        done.append('upgrade')
        return 0

    monkeypatch.setattr(deploy_migrate, 'first_install', first_install)
    monkeypatch.setattr(deploy_migrate, 'upgrade_head', upgrade_head)
    monkeypatch.setattr(deploy_migrate, 'use_state', use_state, raising=False)
    monkeypatch.delenv('FBA_INIT_ADMIN_PASSWORD', raising=False)
    monkeypatch.setattr('sys.stdin.isatty', lambda: False)
    return done


def test_deploy_upgrades_an_existing_database(plan: list[str]) -> None:
    deploy_migrate.use_state('versioned')
    assert deploy_migrate.main([]) == 0
    assert plan == ['upgrade']


@pytest.mark.parametrize('state', ['empty', 'unversioned'])
def test_deploy_refuses_to_migrate_a_database_it_cannot_place(
    plan: list[str], state: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """🔴 空库原来直接 `alembic upgrade head`，跑到第 3 条 NoSuchTableError、整站起不来，报错看不出少了初始化"""
    deploy_migrate.use_state(state)
    assert deploy_migrate.main([]) == deploy_migrate.EXIT_NEEDS_INIT
    assert plan == []
    if state == 'empty':
        assert 'prod.sh init' in capsys.readouterr().err


@pytest.mark.parametrize(('has_users', 'says'), [(False, 'init 中途失败'), (True, 'alembic stamp')])
def test_unversioned_hint_tells_a_half_finished_init_apart(
    plan: list[str],
    has_users: bool,  # ruff:ignore[boolean-type-hint-positional-argument]
    says: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """有业务表、没版本表：sys_user 一行都没有是 init 半途而废（该清表重跑），有账号才是「不知道在哪个版本」"""
    deploy_migrate.use_state('unversioned', has_users=has_users)
    assert deploy_migrate.main([]) == deploy_migrate.EXIT_NEEDS_INIT
    err = capsys.readouterr().err
    assert says in err
    assert plan == []


@pytest.mark.parametrize('state', ['versioned', 'unversioned'])
def test_init_never_touches_a_database_that_has_tables(
    plan: list[str], state: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """🔴 部署机上连错了库（指到一个有数据的库）时宁可拒绝，也不能清掉它"""
    monkeypatch.setenv('FBA_INIT_ADMIN_PASSWORD', 'Some-strong#1')
    deploy_migrate.use_state(state)
    assert deploy_migrate.main(['--init']) == 1
    assert plan == []


def test_init_without_a_password_stops_before_touching_the_database(plan: list[str]) -> None:
    """MySQL 的 DDL 不进事务：没密码时要在建表之前退出，不然建了一半的表回滚不掉"""
    deploy_migrate.use_state('empty')
    assert deploy_migrate.main(['--init']) == 1
    assert plan == []


def test_init_runs_on_an_empty_database(plan: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv('FBA_INIT_ADMIN_PASSWORD', 'Some-strong#1')
    deploy_migrate.use_state('empty')
    assert deploy_migrate.main(['--init']) == 0
    assert plan == ['init']


def test_init_asks_for_the_password_before_touching_the_database(
    plan: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """🔴 交互式输入要在建表之前问完（两次确认）：MySQL 的 DDL 回滚不掉，建表之后才问时 Ctrl-C 会留下半成品库"""
    answers = iter(['short', 'Long-enough#1', 'typo-in-second', 'Long-enough#2', 'Long-enough#2'])

    def fake_getpass(prompt: str) -> str:
        plan.append('ask')
        return next(answers)

    monkeypatch.setattr('sys.stdin.isatty', lambda: True)
    monkeypatch.setattr(deploy_migrate.getpass, 'getpass', fake_getpass)
    monkeypatch.setattr(deploy_migrate.os, 'environ', {})
    deploy_migrate.use_state('empty')
    assert deploy_migrate.main(['--init']) == 0
    # 太短 → 重来；两次不一致 → 重来；一致 → 才开始建表
    assert plan == ['ask'] * 5 + ['init']
    assert deploy_migrate.os.environ['FBA_INIT_ADMIN_PASSWORD'] == 'Long-enough#2'


def test_ctrl_c_at_the_password_prompt_leaves_the_database_untouched(
    plan: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def interrupted(prompt: str) -> str:
        raise KeyboardInterrupt

    monkeypatch.setattr('sys.stdin.isatty', lambda: True)
    monkeypatch.setattr(deploy_migrate.getpass, 'getpass', interrupted)
    deploy_migrate.use_state('empty')
    assert deploy_migrate.main(['--init']) == 130
    assert plan == []


def _users_on_test_db(prepare: str | None) -> bool:
    async def scenario() -> bool:
        engine = create_database_async_engine(get_database_url(unittest=True))
        try:
            async with engine.connect() as conn:
                trans = await conn.begin()
                try:
                    if prepare:
                        await conn.execute(text(prepare))
                    return await deploy_migrate.has_any_user(conn)
                finally:
                    await trans.rollback()
        finally:
            await engine.dispose()

    return asyncio.run(scenario())


def test_half_finished_init_is_judged_by_an_empty_user_table_not_by_the_admin_row() -> None:
    """🔴 真实旧库里 admin 可能被改名 / 删掉，按 admin 判会把它当成半成品、叫人删表（#502 复审）"""
    assert _users_on_test_db(None) is True
    assert _users_on_test_db("UPDATE sys_user SET username = 'renamed_admin' WHERE username = 'admin'") is True
    assert _users_on_test_db("DELETE FROM sys_user WHERE username = 'admin'") is True
    assert _users_on_test_db('DELETE FROM sys_user') is False


def test_deploy_stamp_purges_an_unknown_version_row() -> None:
    """空库判据只看业务表，版本表里可能有一行本地不认识的版本号；不 purge 的 stamp 会在表和种子都提交之后失败"""
    import inspect

    src = inspect.getsource(deploy_migrate.stamp_head)
    assert "command.stamp(cfg, 'head', purge=True)" in src
    assert 'stamp_head' in inspect.getsource(deploy_migrate.first_install)


def test_first_install_never_drops() -> None:
    """`--init` 和 `fba init` 共用 `initialize_database`；这条路只许 `drop_existing=False`"""
    import inspect

    src = inspect.getsource(deploy_migrate.first_install)
    assert 'drop_existing=False' in src
    assert 'drop_existing=True' not in src
