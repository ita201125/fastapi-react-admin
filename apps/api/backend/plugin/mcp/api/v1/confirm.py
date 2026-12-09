"""写操作的本人确认（#513 从 `plugin/ai/api/v1/chat.py` 搬来，路径没变：`/api/v1/ai/chat/tools/confirm`）。

网页对话的确认卡片和 MCP 发起的确认链接（`AI_WEB_BASE_URL/ai/confirm?token=…`）都打这两条。
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Request
from starlette.responses import StreamingResponse

from backend.common.response.response_schema import ResponseSchemaModel, response_base
from backend.common.security.permission import RequestPermission
from backend.common.security.rbac import DependsRBAC
from backend.plugin.mcp.schema.tool import ConfirmToolParam
from backend.plugin.mcp.service.confirm_service import confirm_stream, get_pending_confirm

router = APIRouter()

# SSE 的响应头在第一个字节发出时就定死了，流中途失败**改不了状态码**，错误一律走 `type: "error"` 事件帧
_SSE_HEADERS = {
    'Cache-Control': 'no-cache',
    'Connection': 'keep-alive',
    # 关掉 nginx 的响应缓冲，不然结果攒够一块才转发
    'X-Accel-Buffering': 'no',
}


@router.post(
    '',
    summary='确认执行一个变更类工具（SSE 流式）',
    dependencies=[Depends(RequestPermission('ai:chat:use')), DependsRBAC],
)
async def confirm_tool(request: Request, obj: ConfirmToolParam) -> StreamingResponse:
    return StreamingResponse(
        confirm_stream(user=request.user, token=obj.token),
        media_type='text/event-stream',
        headers=_SSE_HEADERS,
    )


@router.get(
    '/{token}',
    summary='查看一个待确认的变更（只读，不消费令牌）',
    # 和确认同一个权限：看得到却点不了确认，等于一个死胡同
    dependencies=[Depends(RequestPermission('ai:chat:use')), DependsRBAC],
)
async def get_pending(
    request: Request, token: Annotated[str, Path(description='确认令牌')]
) -> ResponseSchemaModel[dict[str, Any]]:
    return response_base.success(data=await get_pending_confirm(user=request.user, token=token))
