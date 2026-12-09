"""MCP 两页的菜单路径改到 /mcp 下

Revision ID: ay000000mcppaths
Revises: ax000000mcpmenu
Create Date: 2026-12-09 15:00:00+08:00

#522：前端页面搬到 `/mcp/client`、`/mcp/tool-log`（旧地址留着重定向，书签 / 旧标签页照样能开）。
插件种子同步改了，新库由种子带上。

- 按业务键 `sys_menu.name` 定位，🔴 只改**还是旧值**的那一行（管理员自己改过路径的不覆盖）
- 一条普通 UPDATE，三个方言同一句；行不存在就是 0 行，天然幂等
- ⚠️ 旧版桌面端（前端打在安装包里）没有 `/mcp/*` 这两个路由，侧边栏会跳过这两项（死链），要升级桌面端 —— 写进发版说明
"""

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision = 'ay000000mcppaths'
down_revision = 'ax000000mcpmenu'
branch_labels = None
depends_on = None

_PATHS = {'AiMcpClient': ('/ai/mcp-client', '/mcp/client'), 'AiToolLog': ('/ai/tool-log', '/mcp/tool-log')}
_SQL = sa.text('UPDATE sys_menu SET path = :new WHERE name = :name AND path = :old')


def upgrade() -> None:
    for name, (old, new) in _PATHS.items():
        op.execute(_SQL.bindparams(new=new, name=name, old=old))


def downgrade() -> None:
    for name, (old, new) in _PATHS.items():
        op.execute(_SQL.bindparams(new=old, name=name, old=new))
