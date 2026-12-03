"""生产 migrate 容器的入口（#492）

    python -m backend.scripts.deploy_migrate         # 部署：已有库 → alembic upgrade head；空库 → 报错，指向下一行
    python -m backend.scripts.deploy_migrate --init  # 首次安装：只在空库上建表 + 种子 + 改 admin 密码 + stamp head

**为什么不是裸 `alembic upgrade head`**：迁移链按设计不能从 base 重放（基线是空的，见 `backend/alembic` 分册
「整条迁移链不能从 base 重放」），空库上跑到 `d0000000usertz` 就 `NoSuchTableError: sys_user`。
原来照部署文档首次安装，migrate 必失败、整站起不来，报错又看不出「少了初始化这一步」。

库的三种状态，各走各的：

| 状态 | 默认（部署） | `--init` |
|---|---|---|
| 一张业务表都没有（**有没有版本表都算空库**） | 退出 2，指向 `--init` | 建表 + 种子 + 改密 + stamp head |
| 有业务表、有 `alembic_version` | `alembic upgrade head` | 拒绝：库已经初始化过 |
| 有业务表、没有 `alembic_version` | 退出 2，不替人猜版本（sys_user 一行都没有 = init 半途而废） | 拒绝：永远不 drop |

🔴 **「空」按业务表算，不按 `alembic_version` 算**（#502 评审）。照旧文档在空库上跑过一次 `alembic upgrade head` 的库，
`transaction_per_migration` 让前两条（空基线 + 全程容错的注释同步）已经提交，库里**只有** `alembic_version`
（停在 `c0000000comments`）。按版本表判就是「已初始化」：升级照旧 `NoSuchTableError`，`--init` 又拒绝 —— 两头都走不通。
`--init` 最后 stamp head 会覆盖那行旧版本号。

🔴 **`--init` 只在空库上跑、永远不 `drop_all`**。它和 `fba init` 共用 `cli.initialize_database`，
差别只在这一条：部署机上连错库（指到了一个有数据的库）时，宁可拒绝，也不能把它清掉。

管理员密码：环境变量 `FBA_INIT_ADMIN_PASSWORD`，没有就在终端里问（`docker compose run` 默认带 TTY）。
🔴 **问密码在读完库状态之后、建表之前**，问完（两次确认）再往下走 —— MySQL 的 DDL 不进事务，
原来 `fba init` 的交互是建表灌种子之后才问，那时 Ctrl-C 会留下「有业务表、没有 `alembic_version`」的半成品库。
"""

import argparse
import asyncio
import getpass
import os
import subprocess
import sys

from typing import Literal

import cappa

from sqlalchemy import inspect
from sqlalchemy.ext.asyncio import AsyncConnection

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
    if not table_names & set(MappedBase.metadata.tables):
        return 'empty'
    if 'alembic_version' in table_names:
        return 'versioned'
    return 'unversioned'


async def has_any_user(conn: AsyncConnection) -> bool:
    from sqlalchemy import text

    return bool(await conn.scalar(text('SELECT COUNT(*) FROM sys_user')))


async def read_state() -> tuple[State, bool]:
    """返回（状态，sys_user 里有没有行）。只在 unversioned 时用来区分「init 中途失败」

    按「一个账号都没有」判，不按「有没有叫 admin 的账号」：真实的旧库里 admin 可能早被改名或删掉，
    按 admin 判会把它当成半成品、提示人删表（#502 复审）。init 半途而废的库，种子没灌进去，sys_user 是空的
    """
    from backend.database.db import async_engine

    has_users = False
    async with async_engine.connect() as conn:
        names = await conn.run_sync(lambda c: set(inspect(c).get_table_names()))
        state = classify(names)
        if state == 'unversioned' and 'sys_user' in names:
            has_users = await has_any_user(conn)
    await async_engine.dispose()
    return state, has_users


def upgrade_head() -> int:
    # 和 `pnpm db:upgrade` / 原来 compose 里那条命令同一份配置：cwd 落在 backend/，读 backend/alembic.ini
    return subprocess.call([sys.executable, '-m', 'alembic', 'upgrade', 'head'], cwd=BASE_PATH)


def obtain_admin_password() -> str | None:
    """环境变量优先；否则有终端就问两遍；都没有返回 None。**必须在碰库之前调**（见模块说明）"""
    from backend.core.conf import settings

    env_password = os.environ.get('FBA_INIT_ADMIN_PASSWORD', '').strip()
    if env_password:
        return env_password
    if not sys.stdin.isatty():
        return None
    print('种子数据里的管理员密码是 123456，现在先设一个新的（建表之前问，问完才动库）', file=sys.stderr)
    while True:
        password = getpass.getpass('设置 admin 的新密码：').strip()
        if len(password) < settings.USER_PASSWORD_MIN_LENGTH:
            print(f'至少 {settings.USER_PASSWORD_MIN_LENGTH} 位，重来', file=sys.stderr)
            continue
        if password == getpass.getpass('再输一次确认：').strip():
            return password
        print('两次输入不一致，重来', file=sys.stderr)


def stamp_head() -> None:
    """把刚建好的库标到 head —— 和 `cli._stamp_alembic_head` 一样，只多一个 `purge=True`

    🔴 空库判据只看业务表，`alembic_version` 里可能躺着一行**本地脚本不认识**的版本号（别的分支升过）。
    不带 purge 的 stamp 要先解析那一行，`Can't locate revision` 失败 —— 那时表和种子已经提交了，
    留下的就是「有业务表、没有可用版本号」的坏库（#502 复审）。purge 先清空版本表再写 head。
    `fba init` 那条不动：它前面是 `drop_all`，不会遇到这种库。
    """
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(BASE_PATH / 'alembic.ini'))
    cfg.set_main_option('script_location', str(BASE_PATH / 'alembic'))
    command.stamp(cfg, 'head', purge=True)


async def first_install() -> None:
    from starlette.concurrency import run_in_threadpool

    from backend.cli import initialize_database, snowflake_node
    from backend.database.db import async_db_session
    from backend.database.redis import redis_client

    await redis_client.init()
    try:
        async with snowflake_node(redis_client), async_db_session.begin() as db:
            await initialize_database(db, redis_client, drop_existing=False)
    finally:
        await redis_client.aclose()
    # 必须在事务提交之后、事件循环之外（cli._stamp_alembic_head 的说明）
    await run_in_threadpool(stamp_head)
    print('已把新库标记到迁移 head', file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='deploy_migrate', description=__doc__.split('\n', 1)[0])
    parser.add_argument(
        '--init', action='store_true', help='首次安装：只在空库上建表 + 种子 + 改 admin 密码 + stamp head'
    )
    args = parser.parse_args(argv)

    state, has_users = asyncio.run(read_state())

    if not args.init:
        if state == 'versioned':
            return upgrade_head()
        if state == 'empty':
            print(f'✗ 数据库里一张业务表都没有：这是一个新库，迁移不能在空库上跑。\n{_INIT_HINT}', file=sys.stderr)
        elif not has_users:
            print(
                '✗ 数据库里有业务表，但没有 alembic_version，账号表也是空的：像 init 中途失败留下的半成品。\n'
                '  确认里面没有要留的数据后，删掉这些表（或整个库重建），再跑一次 bash prod.sh init。',
                file=sys.stderr,
            )
        else:
            print(
                '✗ 数据库里有业务表，但没有 alembic_version：不知道它在哪个版本，不替你猜。\n'
                '  确认它对应哪个版本后 `alembic stamp <修订号>`，再部署（见 backend/alembic 分册「已有环境」）。\n'
                '  如果这是刚跑过 init、卡在最后一步的新库，`alembic stamp head` 即可。',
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
    try:
        password = obtain_admin_password()
    except KeyboardInterrupt:
        print('\n已取消，库没有动过', file=sys.stderr)
        return 130
    if password is None:
        print(
            "✗ 没有管理员密码：设 FBA_INIT_ADMIN_PASSWORD='<强口令>'，或者在有终端的地方跑（会提示输入）。",
            file=sys.stderr,
        )
        return 1
    # 交给 cli._set_admin_password：它先读这个环境变量，后面就不会再在建表之后问一遍
    os.environ['FBA_INIT_ADMIN_PASSWORD'] = password
    try:
        asyncio.run(first_install())
    except cappa.Exit as e:
        print(f'✗ {e.message}', file=sys.stderr)
        return e.code if isinstance(e.code, int) else 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
