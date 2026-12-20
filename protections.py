"""Per-process abuse protection for paid provider requests."""
import asyncio
import time
from contextlib import asynccontextmanager


class RateLimitExceeded(Exception):
    def __init__(self, retry_after):
        super().__init__(f"⏳ تمهل قليلاً قبل إرسال طلب جديد (حوالي {retry_after:.1f} ثانية).")


class ConcurrencyLimitExceeded(Exception):
    def __init__(self):
        super().__init__("⚠️ لديك طلبات قيد التنفيذ بالفعل. انتظر انتهاء أحدها ثم أعد المحاولة.")


class RequestGuard:
    def __init__(self, cooldown_seconds=2.0, max_concurrent_per_user=2):
        if cooldown_seconds < 0 or max_concurrent_per_user < 1:
            raise ValueError("Invalid request guard configuration")
        self.cooldown_seconds = cooldown_seconds
        self.max_concurrent_per_user = max_concurrent_per_user
        self._lock = asyncio.Lock()
        self._last_request = {}
        self._active = {}
        self.active_total = 0

    @asynccontextmanager
    async def slot(self, user_id, enforce_cooldown=True):
        async with self._lock:
            now = time.monotonic()
            previous = self._last_request.get(user_id)
            if enforce_cooldown and previous is not None and now - previous < self.cooldown_seconds:
                raise RateLimitExceeded(self.cooldown_seconds - (now - previous))
            active = self._active.get(user_id, 0)
            if active >= self.max_concurrent_per_user:
                raise ConcurrencyLimitExceeded()
            self._last_request[user_id] = now
            self._active[user_id] = active + 1
            self.active_total += 1
        try:
            yield
        finally:
            async with self._lock:
                remaining = self._active.get(user_id, 1) - 1
                if remaining:
                    self._active[user_id] = remaining
                else:
                    self._active.pop(user_id, None)
                self.active_total -= 1
