"""Webhook 投递的单飞锁（#473 的后续）：同一时刻只跑一轮，抢不到锁的登记补跑，不丢「提交后踢一脚」。

用真 Redis，经 `client.portal.call` 跑在 TestClient 的循环上 —— 共享的 `redis_client` 不能进 `asyncio.run()` 的
一次性循环（`webhook_config.py` 开头那条）。`deliver_pending` 本身打桩：这里只测锁，不测投递。
"""

import asyncio

from collections.abc import Iterator
from typing import Any

import pytest

from redis.exceptions import ConnectionError as RedisConnectionError
from starlette.testclient import TestClient

from backend.database.redis import redis_client
from backend.plugin.open.service import event_service, webhook_delivery
from backend.plugin.open.service.webhook_delivery import (
    MAX_RERUNS,
    RERUN_KEY,
    SINGLE_FLIGHT_KEY,
    deliver_pending_single_flight,
)


@pytest.fixture
def clean_keys(client: TestClient) -> Iterator[None]:
    async def _clear() -> None:
        await redis_client.delete(SINGLE_FLIGHT_KEY, RERUN_KEY)

    client.portal.call(_clear)
    yield
    client.portal.call(_clear)


class FakeRun:
    """替身 `deliver_pending`：记调用次数和最大并发；`during` 在每一轮中途执行（模拟这时别人来踢）"""

    def __init__(self, seconds: float = 0.0, during: Any = None) -> None:
        self.calls = 0
        self.running = 0
        self.max_running = 0
        self.seconds = seconds
        self.during = during

    async def __call__(self) -> dict[str, int]:
        self.calls += 1
        self.running += 1
        self.max_running = max(self.max_running, self.running)
        try:
            if self.during is not None:
                await self.during()
            await asyncio.sleep(self.seconds)
        finally:
            self.running -= 1
        return {'success': 1}


def test_an_uncontended_run_delivers_once_and_leaves_nothing_behind(
    client: TestClient, clean_keys: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeRun()
    monkeypatch.setattr(webhook_delivery, 'deliver_pending', fake)
    assert client.portal.call(deliver_pending_single_flight) == {'success': 1}
    assert fake.calls == 1

    async def _left() -> int:
        return await redis_client.exists(SINGLE_FLIGHT_KEY, RERUN_KEY)

    assert client.portal.call(_left) == 0  # 锁放了、登记清了：下一次 beat 不会被挡住，也不会白补一轮


def test_concurrent_runs_never_overlap_and_the_loser_is_made_up_for(
    client: TestClient, clean_keys: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """beat 和提交后的那一脚撞在一起：只有一轮在跑；被挡下的那一脚由持锁的一方跑完后补一轮兑现"""
    fake = FakeRun(seconds=0.3)
    monkeypatch.setattr(webhook_delivery, 'deliver_pending', fake)

    async def _both() -> list[Any]:
        first = asyncio.create_task(deliver_pending_single_flight())
        await asyncio.sleep(0.1)  # 第一轮已经持锁、正在跑
        second = asyncio.create_task(deliver_pending_single_flight())
        return list(await asyncio.gather(first, second))

    holder, loser = client.portal.call(_both)
    assert fake.max_running == 1
    assert loser is None
    # 持锁的一方：自己一轮 + 补的一轮
    assert fake.calls == 2
    assert holder == {'success': 2}


def test_a_run_held_elsewhere_is_skipped_but_registered(
    client: TestClient, clean_keys: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeRun()
    monkeypatch.setattr(webhook_delivery, 'deliver_pending', fake)

    async def _scenario() -> tuple[Any, Any]:
        await redis_client.set(SINGLE_FLIGHT_KEY, 'another-worker', ex=30)
        result = await deliver_pending_single_flight()
        return result, await redis_client.get(RERUN_KEY)

    result, rerun = client.portal.call(_scenario)
    assert result is None
    assert fake.calls == 0
    assert rerun is not None  # 登记留着，持锁的那个 worker 跑完会补


def test_reruns_are_capped(client: TestClient, clean_keys: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """一直有提交进来（每一轮中途都有人登记）也不会无限跑下去，剩下的交给 beat"""

    async def _kick_during_run() -> None:
        await redis_client.set(RERUN_KEY, '1', ex=30)

    fake = FakeRun(during=_kick_during_run)
    monkeypatch.setattr(webhook_delivery, 'deliver_pending', fake)
    assert client.portal.call(deliver_pending_single_flight) == {'success': 1 + MAX_RERUNS}
    assert fake.calls == 1 + MAX_RERUNS

    async def _flag() -> Any:
        return await redis_client.get(RERUN_KEY)

    # 最后一轮期间的那次登记不取走，留给下一个持锁的
    assert client.portal.call(_flag) is not None


def test_redis_down_still_delivers(client: TestClient, clean_keys: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """锁不可用时照旧投递：重叠只是多试几次死端点，停发才是事故"""
    fake = FakeRun()
    monkeypatch.setattr(webhook_delivery, 'deliver_pending', fake)

    async def _down(*_a: Any, **_kw: Any) -> None:
        await asyncio.sleep(0)
        raise RedisConnectionError('pytest: redis down')

    monkeypatch.setattr(redis_client, 'set', _down)
    assert client.portal.call(deliver_pending_single_flight) == {'success': 1}
    assert fake.calls == 1


def test_a_run_that_blows_up_releases_the_lock_and_hands_registered_kicks_on(
    client: TestClient, clean_keys: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """这一轮抛了：锁要放、异常照抛，期间登记过的那一脚另派一个任务兑现（它自己已经返回 None 了）"""
    kicked: list[int] = []

    async def _kick() -> None:
        await asyncio.sleep(0)
        kicked.append(1)

    async def _boom() -> dict[str, int]:
        await redis_client.set(RERUN_KEY, '1', ex=30)  # 跑的期间有人来踢
        raise RuntimeError('pytest: 投递中途炸了')

    monkeypatch.setattr(event_service, 'kick', _kick)
    monkeypatch.setattr(webhook_delivery, 'deliver_pending', _boom)
    with pytest.raises(RuntimeError, match='中途炸了'):
        client.portal.call(deliver_pending_single_flight)
    assert kicked == [1]

    async def _lock_left() -> int:
        return await redis_client.exists(SINGLE_FLIGHT_KEY)

    assert client.portal.call(_lock_left) == 0


def test_redis_failing_after_the_lock_is_taken_still_delivers_and_frees_the_lock(
    client: TestClient, clean_keys: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeRun()
    monkeypatch.setattr(webhook_delivery, 'deliver_pending', fake)
    real_delete = redis_client.delete
    calls: list[int] = []

    async def _flaky_delete(*keys: Any) -> Any:
        calls.append(1)
        if len(calls) == 1:  # 拿到锁之后清自己登记的那一下
            raise RedisConnectionError('pytest: redis blip')
        return await real_delete(*keys)

    monkeypatch.setattr(redis_client, 'delete', _flaky_delete)
    assert client.portal.call(deliver_pending_single_flight) == {'success': 1}
    assert fake.calls == 1
    monkeypatch.undo()

    async def _lock_left() -> int:
        return await redis_client.exists(SINGLE_FLIGHT_KEY)

    assert client.portal.call(_lock_left) == 0  # 不能挡着后面的 beat 直到 TTL 过期


def test_a_failing_release_does_not_turn_a_good_round_into_a_failed_task(
    client: TestClient, clean_keys: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from redis.asyncio.lock import Lock

    fake = FakeRun()
    monkeypatch.setattr(webhook_delivery, 'deliver_pending', fake)

    async def _broken_release(_self: Any) -> None:
        await asyncio.sleep(0)
        raise RedisConnectionError('pytest: redis down on release')

    monkeypatch.setattr(Lock, 'release', _broken_release)
    assert client.portal.call(deliver_pending_single_flight) == {'success': 1}
