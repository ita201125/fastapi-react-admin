from datetime import datetime

from sqlalchemy import BigInteger
from sqlalchemy.orm import Mapped, mapped_column

from backend.common.model import DataClassBase, TimeZone, UniversalStr, UniversalText, id_key
from backend.utils.timezone import timezone


# 🔴 这是「AI 到底对系统做了什么」的唯一凭据。被拒绝（`DENIED`）的调用**也要落库** ——
# 「有人在反复让 AI 试探他没有权限的操作」只能从这里看出来。
class AiToolInvocation(DataClassBase):
    """AI 工具调用审计表"""

    __tablename__ = 'ai_tool_invocation'

    id: Mapped[id_key] = mapped_column(init=False)
    conversation_id: Mapped[int | None] = mapped_column(
        BigInteger, index=True, comment='网页对话的会话 ID（MCP 等没有会话的入口为空）'
    )
    user_id: Mapped[int] = mapped_column(BigInteger, index=True, comment='发起人用户 ID')
    tool_name: Mapped[str] = mapped_column(UniversalStr(64), index=True, comment='工具名')
    status: Mapped[int] = mapped_column(comment='状态（0：成功、1：失败、2：无权限、3：待确认、4：已取消）')
    # 已脱敏。原始入参可能夹带手机号/邮箱/密钥（"把张三的手机号改成 xxx"），
    # 原样落库等于让审计表自己变成一个泄露面（同操作日志那条纪律）。
    params_redacted: Mapped[str | None] = mapped_column(UniversalText, default=None, comment='脱敏后的入参 JSON')
    result_summary: Mapped[str | None] = mapped_column(UniversalText, default=None, comment='执行结果摘要')
    permission_code: Mapped[str | None] = mapped_column(UniversalStr(64), default=None, comment='工具声明的权限码')
    error: Mapped[str | None] = mapped_column(UniversalText, default=None, comment='失败原因')
    duration_ms: Mapped[int | None] = mapped_column(default=None, comment='执行耗时（毫秒）')
    # 调用从哪个入口进来。NULL = 网页对话（加这一列之前的存量行也是）；`mcp:<client id>` = 外部系统。
    # 🔴 MCP 的身份是外部系统**声明**的，审计里必须看得出「这次是 X 系统替张三调的」，
    # 否则出了事只能查到张三，查不到是谁替他发起的
    channel: Mapped[str | None] = mapped_column(UniversalStr(64), default=None, comment='调用入口（NULL=网页对话）')
    created_time: Mapped[datetime] = mapped_column(
        TimeZone, init=False, default_factory=timezone.now, index=True, comment='创建时间'
    )
