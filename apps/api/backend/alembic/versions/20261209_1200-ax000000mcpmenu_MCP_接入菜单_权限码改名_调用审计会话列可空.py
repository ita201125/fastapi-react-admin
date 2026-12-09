"""MCP 接入菜单 · 权限码改名 · 调用审计的会话列可空

Revision ID: ax000000mcpmenu
Revises: av000000userpasskey
Create Date: 2026-12-09 12:00:00+08:00

#521（MCP 网关独立成插件的兼容层与迁移，#513 搬了代码）。插件种子 `plugin/mcp/sql/*/init_snowflake.sql`
同步改了，新库由种子带上，`fba init` 末尾 `stamp head` 不会执行这里。

1. **`ai_tool_invocation.conversation_id` 可空**：MCP 调用没有会话，原来写 0 占位。存量的 0 改成 NULL。
   NOT NULL → NULL 在 SQL Server 上不被索引挡；反方向（downgrade）要先删索引（alembic 分册「被索引的列的可空性」）
2. **权限码改名**（`ai:mcp:*` → `mcp:client:*`、`ai:log:list` → `mcp:log:list`）：按业务键 `sys_menu.name` 定位、
   🔴 只改**还是旧值**的那几行（管理员自己改过的不覆盖）。菜单 ID 不变，角色的授权跟着走。
   旧码留在新值里给旧桌面端，见 `_PERMS`
3. **「MCP 接入」顶层菜单**：「MCP 凭据」「调用日志」从「AI 助手」下面挪过去（只挪还在「AI 助手」下面的）。
   只在雪花主键模式下补（`add_menu` 要照抄种子里的 ID）；自增模式下这两项留在原处，照样能用

⚠️ 用户快照（`fba:user:<id>`）里缓存着旧权限码，迁移碰不到 Redis —— MCP 插件启动时清一次
（`plugin/mcp/hooks.py: clear_stale_user_snapshots`）。
"""

import sqlalchemy as sa

from alembic import op

from backend.plugin.core import check_plugin_installed
from backend.utils.data_migration import add_menu, delete_by_key, scalar, seeded_pk_mode

# revision identifiers, used by Alembic.
revision = 'ax000000mcpmenu'
down_revision = 'av000000userpasskey'
branch_labels = None
depends_on = None

_OLD_COMMENT = '会话 ID'
_NEW_COMMENT = '网页对话的会话 ID（MCP 等没有会话的入口为空）'

#: 菜单 name → (旧权限码, 新权限码)。🔴 新值里**带着旧码**（`perms` 按逗号切，`split_perms`）：
#: 桌面端把前端打进了安装包，旧版本拿 `ai:mcp:*` 判按钮和路由守卫，只留新码的话旧桌面端的 MCP 两页直接 403。
#: 后端只认新码；旧码 2.0 删
_PERMS = {
    'QueryAiToolLog': ('ai:log:list', 'mcp:log:list,ai:log:list'),
    'QueryAiMcpClient': ('ai:mcp:list', 'mcp:client:list,ai:mcp:list'),
    'AddAiMcpClient': ('ai:mcp:add', 'mcp:client:add,ai:mcp:add'),
    'EditAiMcpClient': ('ai:mcp:edit', 'mcp:client:edit,ai:mcp:edit'),
    'DeleteAiMcpClient': ('ai:mcp:del', 'mcp:client:del,ai:mcp:del'),
}
_MOVED = ('AiToolLog', 'AiMcpClient')
_TOP = 'McpAccess'

_SET_PERMS = sa.text('UPDATE sys_menu SET perms = :new WHERE name = :name AND perms = :old')
_SET_PARENT = sa.text('UPDATE sys_menu SET parent_id = :new WHERE name = :name AND parent_id = :old')


def _set_nullable(*, nullable: bool) -> None:
    if not nullable:
        op.drop_index(op.f('ix_ai_tool_invocation_conversation_id'), table_name='ai_tool_invocation')
    op.alter_column(
        'ai_tool_invocation',
        'conversation_id',
        existing_type=sa.BigInteger(),
        nullable=nullable,
        comment=_NEW_COMMENT if nullable else _OLD_COMMENT,
        existing_comment=_OLD_COMMENT if nullable else _NEW_COMMENT,
    )
    if not nullable:
        op.create_index(
            op.f('ix_ai_tool_invocation_conversation_id'), 'ai_tool_invocation', ['conversation_id'], unique=False
        )


def _reparent(conn: sa.Connection, *, from_name: str, to_name: str) -> None:
    old_parent = scalar(conn, 'sys_menu', 'id', name=from_name)
    new_parent = scalar(conn, 'sys_menu', 'id', name=to_name)
    if old_parent is None or new_parent is None:
        return
    for name in _MOVED:
        conn.execute(_SET_PARENT.bindparams(new=new_parent, name=name, old=old_parent))


def upgrade() -> None:
    _set_nullable(nullable=True)
    op.execute(sa.text('UPDATE ai_tool_invocation SET conversation_id = NULL WHERE conversation_id = 0'))

    conn = op.get_bind()
    for name, (old, new) in _PERMS.items():
        conn.execute(_SET_PERMS.bindparams(new=new, name=name, old=old))

    # 「AI 助手」下面根本没有这两项（没装过 AI 插件 / 被删了）时不建：建出来是侧边栏里一个空目录
    has_children = any(scalar(conn, 'sys_menu', 'id', name=name) is not None for name in _MOVED)
    if seeded_pk_mode() and check_plugin_installed('mcp') and has_children:
        add_menu(
            conn,
            menu_id=2210000000000000016,
            name=_TOP,
            title='MCP 接入',
            path='/mcp',
            icon='mdi:connection',
            menu_type=0,
            sort=9,
            display=1,
        )
        _reparent(conn, from_name='AiAssistant', to_name=_TOP)


def downgrade() -> None:
    conn = op.get_bind()
    _reparent(conn, from_name=_TOP, to_name='AiAssistant')
    if seeded_pk_mode():
        delete_by_key(conn, 'sys_menu', name=_TOP)
    for name, (old, new) in _PERMS.items():
        conn.execute(_SET_PERMS.bindparams(new=old, name=name, old=new))

    # 改回非空之前把 NULL 填回原来的占位 0，否则 ALTER 撞上 NULL 当场失败
    op.execute(sa.text('UPDATE ai_tool_invocation SET conversation_id = 0 WHERE conversation_id IS NULL'))
    _set_nullable(nullable=False)
