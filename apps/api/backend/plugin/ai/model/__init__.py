from backend.plugin.ai.model.conversation import AiConversation, AiMessage
from backend.plugin.ai.model.provider import AiProvider

# 兼容别名（#513 搬到了 plugin/mcp/model），2.0 删。模型收集按「类定义在哪个模块」认（`get_model_objects`），
# 这里再导出不会让它们被当成 AI 插件的模型收两遍
from backend.plugin.mcp.model import AiMcpClient, AiToolInvocation

__all__ = ['AiConversation', 'AiMcpClient', 'AiMessage', 'AiProvider', 'AiToolInvocation']
