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


@pytest.mark.skipif(settings.DATABASE_TYPE == 'mysql', reason='MySQL 的 DDL 会隐式提交，回滚不掉')
def test_dev_still_creates_tables_on_a_database_without_alembic_version() -> None:
    assert _on_test_db('DROP TABLE alembic_version') == 'create_all'


@pytest.mark.parametrize(
    ('action', 'creates', 'logs_error'),
    [('create_all', True, False), ('up_to_date', False, False), ('behind', False, True)],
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
    if logs_error:
        assert 'pnpm db:upgrade' in errors[0]


# ── 生产 migrate 容器 ──────────────────────────────────────────────────────


def test_classify() -> None:
    assert deploy_migrate.classify(set()) == 'empty'
    assert deploy_migrate.classify({'some_unrelated_table'}) == 'empty'
    assert deploy_migrate.classify({'alembic_version', 'sys_user'}) == 'versioned'
    assert deploy_migrate.classify({'alembic_version'}) == 'versioned'
    assert deploy_migrate.classify({'sys_user', 'sys_role'}) == 'unversioned'


@pytest.fixture
def plan(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """把真正碰库的三件事换成记录：读状态 / 升级 / 首次安装"""
    done: list[str] = []

    def use_state(state: str) -> None:
        async def read_state() -> str:  # ruff:ignore[unused-async] —— 替身要能被 await
            return state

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


def test_first_install_never_drops() -> None:
    """`--init` 和 `fba init` 共用 `initialize_database`；这条路只许 `drop_existing=False`"""
    import inspect

    src = inspect.getsource(deploy_migrate.first_install)
    assert 'drop_existing=False' in src
    assert 'drop_existing=True' not in src
