from backend.common.enums import StrEnum


class ProviderType(StrEnum):
    """模型供应商类型

    全部走 **OpenAI 兼容** 的 `/chat/completions`，所以这个枚举只影响默认值与界面展示，
    不影响协议——内网自建网关（`CUSTOM`）和 DeepSeek 在代码路径上是同一条。
    """

    OPENAI = 'openai'
    DEEPSEEK = 'deepseek'
    QWEN = 'qwen'
    GLM = 'glm'
    CUSTOM = 'custom'


class MessageRole(StrEnum):
    """会话消息角色

    和 OpenAI 的 role 对齐，`TOOL` 存的是一次工具调用的返回值。
    """

    USER = 'user'
    ASSISTANT = 'assistant'
    TOOL = 'tool'
