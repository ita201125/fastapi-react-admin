"""AI 辅助（#111 第 1、3 条：设计器生成 · 发起时填单）共用的几件事：取客户端、等模型前还连接、调一次模型、记一行调用。

和预审（`ai_review_service`）分开：预审在 Celery 里跑、失败原因要存语言包 key 留到读的时候翻；
这两个是同步接口，失败当场翻成当前请求的语言抛给前端。
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from backend.common.exception import errors
from backend.common.i18n import t
from backend.common.llm.client import user_facing_error
from backend.common.llm.config import LlmNotConfiguredError, configured_client
from backend.common.log import log
from backend.plugin.workflow.model import WfAiAssist

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession


async def build_client(db: AsyncSession) -> Any:  # ruff: ignore[unused-async] —— 调用方和测试替身都按 async 用
    """按 `LLM_*` 配置取模型客户端（#511：不再经过 AI 插件的「模型供应商」）。单独一个函数：测试里替换掉它，不打真模型。

    `db` 现在用不到。保留它是因为测试的替身靠它核对「等模型时会话里没开着事务」（`test_ai_fill.py` 的 `_Model`），
    去掉这个参数那道守卫就悄悄没了
    """
    try:
        return configured_client()
    except LlmNotConfiguredError as e:
        # 缺了哪几项只进日志：这句话会回给每一个点「AI 填单」的普通员工
        log.warning(f'审批 AI 功能取不到模型：{e}')
        raise errors.RequestError(msg=t('error.workflow.ai_no_provider')) from e


def explain_failure(e: BaseException) -> str:
    """模型调用失败时给人看的那句话：交给 `user_facing_error`（不带上游响应体 / 地址，#317）。
    调用方先 `log.exception` 留全文"""
    return user_facing_error(e)


async def release(db: AsyncSession) -> None:
    """等模型之前把连接还回池。

    🔴 「接口用 `CurrentSession`、不开着事务等模型」只做了一半：前面读角色 / 供应商 / 流程定义时会话已经 autobegin 了，
    不收掉的话这个事务（和它占着的连接）一直开到模型回来 —— 设计器两轮最多 180 秒、填单 90 秒。池子一共 30 个连接，
    十几个人同时点「AI 生成」，别的接口就开始等连接超时。读到的东西都已经在局部变量里了，回滚不丢任何东西
    """
    if db.in_transaction():
        await db.rollback()


async def complete(client: Any, messages: list[dict[str, Any]]) -> tuple[str, dict[str, int] | None]:
    """流式接口拼成整段（客户端只有流式这一种）。

    🔴 开 JSON 模式（服务端约束解码）：不开的话 Qwen3-VL 在采购那个例子上连着两次少一个 `}`，
    把解析器的原话回给它修也没修好；开了之后两个模型都是合法 JSON
    """
    parts: list[str] = []
    usage = None
    async for delta in client.stream_chat(messages, temperature=0, response_format={'type': 'json_object'}):
        parts.append(delta.text)
        usage = delta.usage or usage
    return ''.join(parts), usage


async def record(db: AsyncSession, **values: Any) -> None:
    """调用记录单独一个事务：生成失败也要留下这一行"""
    if db.in_transaction():
        await db.rollback()
    async with db.begin():
        db.add(WfAiAssist(**values))
