import asyncio

import pytest

from protections import ConcurrencyLimitExceeded, RateLimitExceeded, RequestGuard


def test_rate_limit_rejects_burst():
    async def run():
        guard = RequestGuard(cooldown_seconds=10, max_concurrent_per_user=2)
        async with guard.slot(1):
            pass
        with pytest.raises(RateLimitExceeded):
            async with guard.slot(1):
                pass
    asyncio.run(run())


def test_concurrency_limit_and_release():
    async def run():
        guard = RequestGuard(cooldown_seconds=0, max_concurrent_per_user=1)
        entered = asyncio.Event()
        release = asyncio.Event()
        async def first():
            async with guard.slot(9):
                entered.set()
                await release.wait()
        task = asyncio.create_task(first())
        await entered.wait()
        with pytest.raises(ConcurrencyLimitExceeded):
            async with guard.slot(9):
                pass
        release.set()
        await task
        assert guard.active_total == 0
        async with guard.slot(9):
            assert guard.active_total == 1
    asyncio.run(run())


def test_guard_releases_slot_after_exception():
    async def run():
        guard = RequestGuard(cooldown_seconds=0, max_concurrent_per_user=1)
        with pytest.raises(RuntimeError):
            async with guard.slot(3):
                raise RuntimeError("provider failed")
        assert guard.active_total == 0
    asyncio.run(run())
