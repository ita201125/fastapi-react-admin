from fastapi import APIRouter

from backend.core.conf import settings
from backend.plugin.mcp.api.v1.confirm import router as confirm_router
from backend.plugin.mcp.api.v1.mcp_client import router as mcp_client_router
from backend.plugin.mcp.api.v1.tool import router as tool_router
from backend.plugin.mcp.core.registry import load_builtin_tools

# ⚠️ 路径暂时还在 `/api/v1/ai/...` 下（#513 只搬代码不改路径，已经接上的前端 / 外部系统不受影响）；
# 换成 `/api/v1/mcp/...`、旧路径并存一个 minor 是 #521 的事
v1 = APIRouter(prefix=f'{settings.FASTAPI_API_V1_PATH}/ai')

v1.include_router(tool_router, prefix='/tools', tags=['MCP 工具'])
v1.include_router(mcp_client_router, prefix='/mcp-clients', tags=['MCP 凭据'])
v1.include_router(confirm_router, prefix='/chat/tools/confirm', tags=['写操作确认'])

# 在路由装配时把内置工具注册进来。
# ⚠️ 放这里而不是某个 startup 钩子：插件加载器一定会 import 这个模块，
# 而"没被 import 的工具等于不存在"的表现是「我没有这个能力」——不报错。
load_builtin_tools()
