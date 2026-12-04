"""分页列表要有决胜列（#498 小项）

参数配置按 `created_time`、字典数据按 `sort` 排序：种子 / 迁移一次插的那批配置 `created_time` 相同，字典数据的 `sort`
默认都是 0。排序键并列时数据库不保证行序，`OFFSET` 翻页可能一页重复一行、另一页漏一行，不报错。
排序键后面补 `id` 才确定。直接看编译出来的 `ORDER BY`：并列时的乱序在小库上很难稳定复现
"""

import asyncio

from backend.plugin.config.crud.crud_config import config_dao
from backend.plugin.dict.crud.crud_dict_data import dict_data_dao


def _order_by(stmt: object) -> str:
    return str(stmt).split('ORDER BY', 1)[1].strip()


def test_config_list_breaks_ties_by_id() -> None:
    stmt = asyncio.run(config_dao.get_select(name=None, type=None))
    assert _order_by(stmt) == 'sys_config.created_time DESC, sys_config.id DESC'


def test_dict_data_list_breaks_ties_by_id() -> None:
    stmt = asyncio.run(dict_data_dao.get_select(type_code=None, label=None, value=None, status=None, type_id=None))
    assert _order_by(stmt) == 'sys_dict_data.sort ASC, sys_dict_data.id ASC'
