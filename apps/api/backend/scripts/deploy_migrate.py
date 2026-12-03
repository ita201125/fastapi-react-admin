"""生产 migrate 容器的入口（#492）

    python -m backend.scripts.deploy_migrate         # 部署：已有库 → alembic upgrade head；空库 → 报错，指向下一行
    python -m backend.scripts.deploy_migrate --init  # 首次安装：只在空库上建表 + 种子 + 改 admin 密码 + stamp head

**为什么不是裸 `alembic upgrade head`**：迁移链按设计不能从 base 重放（基线是空的，见 `backend/alembic` 分册
「整条迁移链不能从 base 重放」），空库上跑到 `d0000000usertz` 就 `NoSuchTableError: sys_user`。
原来照部署文档首次安装，migrate 必失败、整站起不来，报错又看不出「少了初始化这一步」。

库的三种状态，各走各的：

| 状态 | 默认（部署） | `--init` |
|---|---|---|
| 有 `alembic_version` | `alembic upgrade head` | 拒绝：库已经初始化过 |
| 没有 `alembic_version`、一张业务表都没有（空库） | 退出码 2，告诉人跑 `--init` | 建表 + 种子 + 改密 + stamp head |
| 没有 `alembic_version`、但有业务表 | 退出码 2：不知道它在哪个版本，不替人猜 | 拒绝：`--init` 永远不 drop |

🔴 **`--init` 只在空库上跑、永远不 `drop_all`**。它和 `fba init` 共用 `cli.initialize_database`，
差别只在这一条：部署机上连错库（指到了一个有数据的库）时，宁可拒绝，也不能把它清掉。

管理员密码：环境变量 `FBA_INIT_ADMIN_PASSWORD`，没有就在终端里问（`docker compose run` 默认带 TTY）；
两者都没有时**在碰库之前**就退出 —— MySQL 的 DDL 不进事务，建了一半的表回滚不掉。
"""

import argparse
import asyncio
import os
import subprocess
import sys

from typing import Literal

import cappa

from sqlalchemy import inspect

from backend.common.model import MappedBase
from backend.core.path_conf import BASE_PATH

State = Literal['versioned', 'empty', 'unversioned']

EXIT_NEEDS_INIT = 2

_INIT_HINT = (
    '首次安装要先初始化一次（建表 + 种子数据 + 设置 admin 密码），在部署目录里：\n'
    "    FBA_INIT_ADMIN_PASSWORD='<强口令>' bash prod.sh init\n"
    '（不设这个变量就会在终端里问）然后再 bash prod.sh up。'
)


def classify(table_names: set[str]) -> State:
    """按库里现有的表判断它处在哪种状态（纯函数，测试直接喂表名）"""
    if 'alembic_version' in table_names:
        return 'versioned'
    if table_names & set(MappedBase.metadata.tables):
        return 'unversioned'
    return 'empty'


async def read_state() -> State:
    from backend.database.db import async_engine

    async with async_engine.connect() as conn:
        names = await conn.run_sync(lambda c: set(inspect(c).get_table_names()))
    await async_engine.dispose()
    return classify(names)


def upgrade_head() -> int:
    # 和 `pnpm db:upgrade` / 原来 compose 里那条命令同一份配置：cwd 落在 backend/，读 backend/alembic.ini
    return subprocess.call([sys.executable, '-m', 'alembic', 'upgrade', 'head'], cwd=BASE_PATH)


def _admin_password_available() -> bool:
    return bool(os.environ.get('FBA_INIT_ADMIN_PASSWORD', '').strip()) or sys.stdin.isatty()


async def first_install() -> None:
    from starlette.concurrency import run_in_threadpool

    from backend.cli import _stamp_alembic_head, initialize_database, snowflake_node
    from backend.database.db import async_db_session
    from backend.database.redis import redis_client

    await redis_client.init()
    try:
        async with snowflake_node(redis_client), async_db_session.begin() as db:
            await initialize_database(db, redis_client, drop_existing=False)
    finally:
        await redis_client.aclose()
    # 必须在事务提交之后、事件循环之外（cli._stamp_alembic_head 的说明）
    await run_in_threadpool(_stamp_alembic_head)
    print('已把新库标记到迁移 head', file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='deploy_migrate', description=__doc__.split('\n', 1)[0])
    parser.add_argument(
        '--init', action='store_true', help='首次安装：只在空库上建表 + 种子 + 改 admin 密码 + stamp head'
    )
    args = parser.parse_args(argv)

    state = asyncio.run(read_state())

    if not args.init:
        if state == 'versioned':
            return upgrade_head()
        if state == 'empty':
            print(f'✗ 数据库里一张表都没有：这是一个新库，迁移不能在空库上跑。\n{_INIT_HINT}', file=sys.stderr)
        else:
            print(
                '✗ 数据库里有业务表，但没有 alembic_version：不知道它在哪个版本，不替你猜。\n'
                '  确认它对应哪个版本后 `alembic stamp <修订号>`，再部署（见 backend/alembic 分册「已有环境」）。',
                file=sys.stderr,
            )
        return EXIT_NEEDS_INIT

    if state != 'empty':
        print(
            '✗ --init 只用于空库，这个库里已经有表了（它永远不 drop 任何东西）。\n'
            '  已经初始化过的库直接 bash prod.sh up，迁移会自己跑。',
            file=sys.stderr,
        )
        return 1
    if not _admin_password_available():
        print(
            "✗ 没有管理员密码：设 FBA_INIT_ADMIN_PASSWORD='<强口令>'，或者在有终端的地方跑（会提示输入）。",
            file=sys.stderr,
        )
        return 1
    try:
        asyncio.run(first_install())
    except cappa.Exit as e:
        print(f'✗ {e.message}', file=sys.stderr)
        return e.code if isinstance(e.code, int) else 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
