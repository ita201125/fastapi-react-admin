from backend.common.enums import IntEnum


class ToolInvocationStatus(IntEnum):
    """工具调用的最终状态

    ⚠️ `DENIED` 和 `FAILED` 必须分开：前者是**权限不足被拦下**（安全事件，要能单独查），
    后者是执行过程中出错（业务/系统故障）。合成一个的话，「有人一直在让 AI 试探他没有
    权限的操作」这件事就淹没在普通报错里了。
    """

    SUCCESS = 0
    FAILED = 1
    DENIED = 2
    PENDING_CONFIRM = 3
    CANCELLED = 4
