"""
分片上传（#122 第三期）：init → 逐片 PUT → complete，可续传、可取消。

- **会话在 Redis**（`FILE_MULTIPART_REDIS_PREFIX:{upload_id}` 一个 JSON + `…:parts` 一个集合），
  **分片落在目标存储的私有子树里**（`_multipart/{upload_id}/{n:05d}`）：多副本下第 2 片可能打到另一台机器，
  放本机内存或本机临时目录就拼不起来（ContiNew 的本地分片默认落 `/tmp`，就是这个坑）
- 🔴 **init 和 complete 都过一遍和普通上传同一份的校验**（`verify_upload`：扩展名白名单 + 分类大小上限 +
  公开件只收图片）。ContiNew 的 GHSA-j7qm-qprw-c53w（CVSS 8.5）就是分片入口漏了权限和白名单；complete 时再校验一次，
  挡的是「init 之后管理员把上限调低了」和「声明的大小和实际不一致」
- 每一片的大小在写入时就卡死（除最后一片外必须正好 `chunk_size`）：Starlette 先把整个 body 收完才轮到普通上传的
  大小校验，而这里是边收边数，超了当场断 —— 拿分片接口灌 2 GB 也灌不进来
- complete 把各片**按顺序流式拼**成最终对象（边拼边算 sha256），S3 上 OpenDAL 的 writer 自己再切成 multipart 传。
  代价是对象存储上的字节要读写两遍（同 Rails ActiveStorage 的 compose）—— OpenDAL 没有暴露 UploadPart / ListParts
- 会话 24 小时没有动静就过期（每传一片续一次期）；过期会话留下的分片由 `maintenance.purge_stale_multipart` 清掉
"""

import asyncio
import contextlib
import dataclasses
import hashlib
import json
import math
import re
import uuid

from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

from redis.asyncio.lock import Lock
from redis.exceptions import LockNotOwnedError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.admin.crud.crud_file import file_dao
from backend.app.admin.model import File
from backend.app.admin.service.file_service import FileService
from backend.app.admin.service.storage_service import storage_service
from backend.common.enums import FileType
from backend.common.exception import errors
from backend.common.i18n import t
from backend.common.log import log
from backend.core.conf import settings
from backend.database.redis import redis_client
from backend.utils.dynamic_config import load_file_config
from backend.utils.file_ops import (
    build_date_dir,
    build_stored_name,
    ext_of,
    sanitize_display_name,
    strip_path,
    verify_name_and_size,
)
from backend.utils.storage_ops import (
    StorageError,
    StorageTarget,
    builtin_target,
    content_type_from_key,
    delete_object,
    iter_read,
    stat_size,
    write_stream,
)
from backend.utils.timezone import timezone

#: upload_id 的形状：32 位小写 hex。🔴 它会被拼进 Redis key 和存储里的对象 key，不校验就是注入面
UPLOAD_ID_RE = re.compile(r'^[0-9a-f]{32}$')

#: 分片目录。放在目标存储的**私有**子树里（公开子树被 `/uploads` 挂出去，半截文件不该能被读到）
PARTS_DIR = '_multipart'


def part_key(upload_id: str, part: int) -> str:
    return f'{PARTS_DIR}/{upload_id}/{part:05d}'


def verify_upload(name: str, size: int, *, public: bool) -> FileType:
    """和普通上传同一份校验：扩展名白名单 + 分类大小上限 + 公开件只收图片"""
    file_type = verify_name_and_size(name, size)
    if public:
        FileService.verify_public(file_type, ext_of(name))
    return file_type


@dataclasses.dataclass
class MultipartSession:
    upload_id: str
    user_id: int
    storage_id: int | None
    public: bool
    name: str
    size: int
    chunk_size: int
    total_parts: int
    created_at: str

    @property
    def key(self) -> str:
        return f'{settings.FILE_MULTIPART_REDIS_PREFIX}:{self.upload_id}'

    def expected_size(self, part: int) -> int:
        """第 `part` 片应有的字节数：最后一片是余数，其余都是 chunk_size"""
        if part < self.total_parts:
            return self.chunk_size
        return self.size - self.chunk_size * (self.total_parts - 1)


def _parts_key(upload_id: str) -> str:
    return f'{settings.FILE_MULTIPART_REDIS_PREFIX}:{upload_id}:parts'


def _lock_key(upload_id: str) -> str:
    return f'{settings.FILE_MULTIPART_REDIS_PREFIX}:{upload_id}:lock'


#: 合并锁的 TTL 和续期间隔：进程崩在合并途中时，锁最多这么久就自动放开
_LOCK_TTL = 60
_LOCK_RENEW_EVERY = _LOCK_TTL / 3
#: 续期的总上限。合并卡死在一个永不返回的 await 上（NAS 挂载卡住、存储一直挂着）时，事件循环照转、续期照续，
#: 锁就永远不放、用户一直 409；到上限就不再续，锁 TTL 后自然放开（原来固定 600 秒，这里给大文件留足余量）
_LOCK_MAX_HOLD = 30 * 60


async def _keep_lock(lock: Lock, upload_id: str) -> None:
    """合并期间给锁续期，直到被取消。

    🔴 只有「锁已经不是自己的了」（`LockNotOwnedError`）才停；Redis 抖一下（连接错误 / 超时）记一条、下一轮接着续 ——
    60 秒 TTL、每 20 秒续一次，能扛两次失败。原来只接 `LockError`：一次网络抖动续期就此停掉，
    而这个异常还会从 `finally` 的 `await keeper` 冒出去，把一次成功的合并变成 500、
    挡住后面的 `release()`（PR #508 评审实测）
    """
    held = 0.0
    while held < _LOCK_MAX_HOLD:
        await asyncio.sleep(_LOCK_RENEW_EVERY)
        held += _LOCK_RENEW_EVERY
        try:
            await lock.reacquire()
        except LockNotOwnedError as e:
            log.warning(f'分片合并 {upload_id} 的锁已经不是自己的了（可能过期被别人拿走），停止续期：{e}')
            return
        except Exception as e:
            log.warning(f'分片合并 {upload_id} 的锁续期失败，下一轮再试：{e!r}')
    log.error(f'分片合并 {upload_id} 已持锁 {_LOCK_MAX_HOLD} 秒仍未结束，停止续期（锁 {_LOCK_TTL} 秒后自然放开）')


async def _stop_keeper(keeper: asyncio.Task[None]) -> None:
    """取消续期任务并等它收尾。不把它的异常抛出去，也不吞掉**外层**请求的取消（`asyncio.wait` 不传播取消）"""
    keeper.cancel()
    await asyncio.wait([keeper])
    if not keeper.cancelled() and keeper.exception() is not None:
        log.warning(f'分片合并锁的续期任务异常结束：{keeper.exception()!r}')


class MultipartService:
    """分片上传"""

    @staticmethod
    async def policy(db: AsyncSession) -> dict[str, int]:
        """前端据此决定走单次上传还是分片，以及每片多大（参数配置「文件上传」组可改，`.env` 是默认值）"""
        await load_file_config(db)
        return {'chunk_threshold': settings.FILE_CHUNK_THRESHOLD, 'chunk_size': settings.FILE_CHUNK_SIZE}

    @staticmethod
    async def _parts_target(db: AsyncSession, storage_id: int | None) -> StorageTarget:
        """分片落在哪：最终对象所在存储的**私有**子树"""
        if storage_id is None:
            return builtin_target(public=False)
        storage = await storage_service.get(db=db, pk=storage_id)
        return storage_service.row_target(storage, public=False)

    @staticmethod
    async def _final_target(db: AsyncSession, session: MultipartSession) -> StorageTarget:
        if session.storage_id is None:
            return builtin_target(public=session.public)
        storage = await storage_service.get(db=db, pk=session.storage_id)
        return storage_service.row_target(storage, public=session.public)

    @staticmethod
    async def _load(upload_id: str, user_id: int) -> MultipartSession:
        """取会话。不存在、过期、不是这个人的，一律 404（403 等于告诉对方这个 upload_id 存在）"""
        if not UPLOAD_ID_RE.match(upload_id or ''):
            raise errors.NotFoundError(msg=t('error.file.upload_session_not_found'))
        raw = await redis_client.get(f'{settings.FILE_MULTIPART_REDIS_PREFIX}:{upload_id}')
        if not raw:
            raise errors.NotFoundError(msg=t('error.file.upload_session_not_found'))
        session = MultipartSession(**json.loads(raw))
        if session.user_id != user_id:
            raise errors.NotFoundError(msg=t('error.file.upload_session_not_found'))
        return session

    @staticmethod
    async def _uploaded(upload_id: str) -> list[int]:
        members = await redis_client.smembers(_parts_key(upload_id))
        return sorted(int(m) for m in members)

    @staticmethod
    async def _touch(session: MultipartSession) -> None:
        """续期：会话和分片集合一起续，传得慢的大文件不会传到一半过期"""
        ttl = settings.FILE_MULTIPART_EXPIRE_SECONDS
        await redis_client.expire(session.key, ttl)
        await redis_client.expire(_parts_key(session.upload_id), ttl)

    @staticmethod
    def detail(session: MultipartSession, uploaded: list[int]) -> dict[str, Any]:
        return {
            'upload_id': session.upload_id,
            'name': session.name,
            'size': session.size,
            'chunk_size': session.chunk_size,
            'total_parts': session.total_parts,
            'uploaded_parts': uploaded,
        }

    @staticmethod
    async def init(*, db: AsyncSession, user_id: int, name: str, size: int, public: bool) -> dict[str, Any]:
        """
        开一个分片上传会话

        :param db: 数据库会话
        :param user_id: 上传人
        :param name: 客户端给的文件名（会过 strip_path + 控制字符清洗）
        :param size: 声明的总大小（complete 时按实际字节数再核一次）
        :param public: 落公开子树（同普通上传，只收图片）
        :return:
        """
        display = sanitize_display_name(strip_path(name))
        # 🔴 和普通上传同一份校验：扩展名白名单 + 分类大小上限 + 公开件只收图片
        verify_upload(display, size, public=public)
        if size <= 0:
            raise errors.RequestError(msg=t('error.file.empty'))
        # 落哪个存储在 init 时就定下来：传到一半有人切了默认存储，这个文件仍然完整地落在原来那个里
        target = await storage_service.upload_target(db=db, public=public)
        # 每片多大在这一刻定下来、记进会话：之后管理员改了配置，传到一半的文件照旧按原来的大小续传
        await load_file_config(db)
        chunk = settings.FILE_CHUNK_SIZE
        session = MultipartSession(
            upload_id=uuid.uuid4().hex,
            user_id=user_id,
            storage_id=target.storage_id,
            public=public,
            name=display,
            size=size,
            chunk_size=chunk,
            total_parts=max(1, math.ceil(size / chunk)),
            created_at=timezone.to_iso(timezone.now()),
        )
        await redis_client.set(
            session.key, json.dumps(dataclasses.asdict(session)), ex=settings.FILE_MULTIPART_EXPIRE_SECONDS
        )
        return MultipartService.detail(session, [])

    @staticmethod
    async def status(*, upload_id: str, user_id: int) -> dict[str, Any]:
        """续传用：已经传到了哪几片"""
        session = await MultipartService._load(upload_id, user_id)
        return MultipartService.detail(session, await MultipartService._uploaded(upload_id))

    @staticmethod
    async def put_part(
        *,
        db: AsyncSession,
        upload_id: str,
        part: int,
        user_id: int,
        body: AsyncIterator[bytes],
        content_length: int | None,
    ) -> dict[str, Any]:
        """
        写一片。边收边数：超过这一片应有的大小当场断开，不等收完

        :param db: 数据库会话
        :param upload_id: 会话
        :param part: 片号（从 1 开始）
        :param user_id: 当前用户
        :param body: 请求体的字节流
        :param content_length: 请求头里声明的长度（有就先拿它挡一次）
        :return:
        """
        session = await MultipartService._load(upload_id, user_id)
        if not 1 <= part <= session.total_parts:
            raise errors.RequestError(msg=t('error.file.part_out_of_range', total=session.total_parts))
        expected = session.expected_size(part)
        if content_length is not None and content_length != expected:
            raise errors.RequestError(msg=t('error.file.part_size_mismatch', part=part, expected=expected))

        received = 0

        class _TooBigError(Exception):
            pass

        async def counted() -> AsyncIterator[bytes]:
            nonlocal received
            async for chunk in body:
                received += len(chunk)
                if received > expected:
                    raise _TooBigError
                yield chunk

        target = await MultipartService._parts_target(db, session.storage_id)
        key = part_key(upload_id, part)
        try:
            await write_stream(target, key, counted())
        except StorageError as e:
            # write_stream 把生成器里抛出的异常也包成 StorageError；超长要报成「大小不对」，不是「上传失败」
            await delete_object(target, key)
            if isinstance(e.__cause__, _TooBigError):
                raise errors.RequestError(msg=t('error.file.part_size_mismatch', part=part, expected=expected)) from e
            raise errors.RequestError(msg=t('error.file.upload_failed')) from e
        if received != expected:
            await delete_object(target, key)
            raise errors.RequestError(msg=t('error.file.part_size_mismatch', part=part, expected=expected))

        await redis_client.sadd(_parts_key(upload_id), str(part))
        await MultipartService._touch(session)
        return {'part': part, 'size': received}

    @staticmethod
    async def complete(*, db: AsyncSession, upload_id: str, user_id: int) -> File:
        """
        按顺序把各片流式拼成最终对象、落库、清掉分片和会话

        :param db: 数据库会话
        :param upload_id: 会话
        :param user_id: 当前用户
        :return:
        """
        session = await MultipartService._load(upload_id, user_id)
        uploaded = await MultipartService._uploaded(upload_id)
        missing = sorted(set(range(1, session.total_parts + 1)) - set(uploaded))
        if missing:
            raise errors.RequestError(msg=t('error.file.parts_missing', n=len(missing)))
        # 🔴 complete 时再校验一次：init 之后管理员可能调低了上限 / 收紧了白名单
        file_type = verify_upload(session.name, session.size, public=session.public)

        # 两个请求同时 complete（双击、网络重试）只让一个去拼：另一个拼出来的是第二份对象和第二条记录。
        # 🔴 锁要在合并期间续期（#493）：原来固定 ex=600，大文件拼超过 10 分钟锁就过期，客户端超时重试能再进来拼一份，
        # 两边都查不到对方没提交的记录 —— 落两份对象、两条记录。带令牌的锁 + 后台续期：进程崩了最多 TTL 秒就自动放开，
        # 只有持锁的这个请求续得了、放得了（别人的锁不会被这里的 finally 误删）
        lock = redis_client.lock(_lock_key(upload_id), timeout=_LOCK_TTL)
        if not await lock.acquire(blocking=False):
            raise errors.ConflictError(msg=t('error.file.upload_finalizing'))
        keeper = asyncio.create_task(_keep_lock(lock, upload_id))
        try:
            record, discard = await MultipartService._assemble(db, session, file_type.value, user_id)
            # 🔴 先提交、再删分片和会话（#493）：反过来的话提交失败（连接抖动、死锁牺牲）时记录回滚了，
            # 会话和分片却已经没了 —— 重试 complete 只能拿到 404。和 #394 修的「先动对象、后提交」同一个形状。
            # 路由因此用 `CurrentSession`，事务在这里收。
            try:
                await db.commit()
            except Exception:
                # 合并出来的新对象没有记录认领就删掉（重试会按新文件名再拼一份）。🔴 但提交结果可能是**不确定**的：
                # COMMIT 在库里生效了、应答丢在路上，这里照样拿到异常。那时删对象就是「记录指向空文件」，
                # 比留一个孤儿糟得多（`storage_ops.delete_object` 的原则）—— 所以用新会话确认记录真不在才删。
                # 先回滚再确认：SQL Server 默认读已提交且锁等待无上限，事务还开着（提交前的钩子 / 最后一次 flush 出错）
                # 时另一条连接读这一行会被自己没放的行锁挡住，请求卡死。pk 要先取 —— 回滚会把新对象移出会话。
                # rollback 自己的异常吞掉（连接已断时它也会抛），不能盖掉原异常
                pk = record.id
                with contextlib.suppress(Exception):
                    await db.rollback()
                if discard is not None and not await MultipartService._committed(db, pk):
                    await discard()
                raise
            # 清理放在锁里：先放锁的话，双击 / 重试的第二个请求能进来读正在被删的分片，拿到一个误导的「上传失败」
            await MultipartService._drop(await MultipartService._parts_target(db, session.storage_id), session)
        finally:
            try:
                await _stop_keeper(keeper)
            finally:
                with contextlib.suppress(Exception):
                    # 只放自己的锁（令牌对不上抛 LockNotOwnedError）；Redis 连不上也不能盖掉合并本身的结果 / 异常
                    await lock.release()
        return record

    @staticmethod
    async def _assemble(
        db: AsyncSession, session: MultipartSession, file_type: str, user_id: int
    ) -> tuple[File, Callable[[], Awaitable[None]] | None]:
        """拼出最终对象并建记录（不提交）。第二项：提交失败时删掉新对象的回调；命中秒传时为 None"""
        parts_target = await MultipartService._parts_target(db, session.storage_id)
        final_target = await MultipartService._final_target(db, session)
        stored = build_stored_name(session.name)
        relative = f'{build_date_dir()}/{stored}'
        digest = hashlib.sha256()
        size = 0

        async def chained() -> AsyncIterator[bytes]:
            nonlocal size
            for n in range(1, session.total_parts + 1):
                # 先 stat：流式读取里「不存在」是第一次 read 时才抛的裸 OSError（storage_ops 的注释）
                await stat_size(parts_target, part_key(session.upload_id, n))
                async for chunk in iter_read(parts_target, part_key(session.upload_id, n)):
                    digest.update(chunk)
                    size += len(chunk)
                    yield chunk

        try:
            await write_stream(final_target, relative, chained(), content_type=content_type_from_key(stored))
        except StorageError as e:
            await delete_object(final_target, relative)
            log.error(f'合并分片 {session.upload_id} 失败：{e.reason}')
            raise errors.RequestError(msg=t('error.file.upload_failed')) from e
        if size != session.size:
            # 理论上每片写入时都卡过大小，这里对不上说明有分片被人动过 —— 宁可失败也不要落一个截断的文件
            await delete_object(final_target, relative)
            raise errors.RequestError(msg=t('error.file.size_mismatch', expected=session.size, actual=size))

        sha256 = digest.hexdigest()
        # 秒传口径同普通上传：同一人 + 同名 + 同内容 + 同存储 + 同子树
        existing = await file_dao.get_by_sha256(
            db, sha256, user_id, session.name, is_public=session.public, storage_id=session.storage_id
        )
        if existing:
            await delete_object(final_target, relative)
            return existing, None

        async def discard() -> None:
            await delete_object(final_target, relative)

        try:
            record = await file_dao.create(
                db,
                {
                    'name': stored,
                    'original_name': session.name,
                    'ext': stored.rsplit('.', 1)[-1].lower(),
                    'content_type': content_type_from_key(stored),
                    'size': size,
                    'sha256': sha256,
                    'type': file_type,
                    'path': relative,
                    'is_public': session.public,
                    'storage_id': session.storage_id,
                    'created_by': user_id,
                },
            )
        except Exception:
            await discard()
            raise
        return record, discard

    @staticmethod
    async def _committed(db: AsyncSession, pk: int) -> bool:
        """提交报错之后，记录到底落没落库。查不出结论就当落了（宁可留孤儿对象）"""
        try:
            async with AsyncSession(db.bind) as fresh:
                if fresh.bind.dialect.name == 'mssql':
                    # 兜底：万一还有别人的未提交写挡着，3 秒后报错 → 按「已落库」保留对象，而不是无限等
                    await fresh.execute(text('SET LOCK_TIMEOUT 3000'))
                return await fresh.get(File, pk) is not None
        except Exception as e:
            log.warning(f'确认分片合并记录 {pk} 是否已提交失败，保留合并出的对象：{e}')
            return True

    @staticmethod
    async def _drop(parts_target: StorageTarget, session: MultipartSession) -> None:
        """删分片对象和会话。分片删不掉只记日志（定时清理会再扫一遍）"""
        for n in range(1, session.total_parts + 1):
            await delete_object(parts_target, part_key(session.upload_id, n))
        await redis_client.delete(session.key, _parts_key(session.upload_id))

    @staticmethod
    async def abort(*, db: AsyncSession, upload_id: str, user_id: int) -> None:
        """取消：删分片和会话"""
        session = await MultipartService._load(upload_id, user_id)
        await MultipartService._drop(await MultipartService._parts_target(db, session.storage_id), session)


multipart_service: MultipartService = MultipartService()
