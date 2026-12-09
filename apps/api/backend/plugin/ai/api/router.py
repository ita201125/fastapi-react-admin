from fastapi import APIRouter

from backend.core.conf import settings
from backend.plugin.ai.api.v1.chat import router as chat_router
from backend.plugin.ai.api.v1.conversation import router as conversation_router
from backend.plugin.ai.api.v1.provider import router as provider_router

# 工具 / MCP 凭据 / 写操作确认的接口在 MCP 插件里（#513），路径同样在 `/api/v1/ai` 下
v1 = APIRouter(prefix=f'{settings.FASTAPI_API_V1_PATH}/ai')

v1.include_router(chat_router, prefix='/chat', tags=['AI 对话'])
v1.include_router(conversation_router, prefix='/conversations', tags=['AI 会话'])
v1.include_router(provider_router, prefix='/providers', tags=['AI 模型供应商'])
