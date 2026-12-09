from datetime import datetime
from typing import Annotated

from pydantic import ConfigDict, Field, StringConstraints

from backend.common.schema import SchemaBase, SnowflakeIdIn


class CreateConversationParam(SchemaBase):
    """新建会话参数"""

    title: str = Field('新对话', description='会话标题', max_length=128)
    provider_id: SnowflakeIdIn | None = Field(None, description='指定供应商；不传则用默认供应商')


class UpdateConversationParam(SchemaBase):
    """重命名会话"""

    title: str = Field(description='会话标题', max_length=128)


class GetConversationDetail(SchemaBase):
    """会话详情"""

    model_config = ConfigDict(from_attributes=True)

    id: int = Field(description='会话 ID')
    title: str = Field(description='会话标题')
    provider_id: SnowflakeIdIn | None = Field(None, description='供应商 ID')
    created_time: datetime = Field(description='创建时间')
    updated_time: datetime | None = Field(None, description='更新时间')


class GetMessageDetail(SchemaBase):
    """消息详情"""

    model_config = ConfigDict(from_attributes=True)

    id: int = Field(description='消息 ID')
    role: str = Field(description='角色（user/assistant/tool）')
    content: str = Field(description='文本内容')
    tool_calls: str | None = Field(None, description='工具调用 JSON')
    created_time: datetime = Field(description='创建时间')


class ChatParam(SchemaBase):
    """发起一轮对话"""

    conversation_id: SnowflakeIdIn = Field(description='会话 ID')
    # 先去掉首尾空白再判空：原来 `min_length=1` 放行了纯空格，一句「   」照样发给模型、计费、落库
    content: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=8000)] = Field(
        description='用户输入'
    )
