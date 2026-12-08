"""Locks, atomic budget counters, rate limiting, cache and pub/sub: Redis or in-process."""
from __future__ import annotations

import json
import random
import threading
import time
import uuid
from collections import defaultdict, deque
from contextlib import contextmanager


class LockBusy(Exception):
    pass


class MemoryInfra:
    def __init__(self):
        self._mutex = threading.Lock()
        self._locks: set[str] = set()
        self._spend: dict[str, float] = {}
        self._hits: dict[str, deque] = defaultdict(deque)
        self._kv: dict[str, list] = defaultdict(list)
        self.events: dict[str, deque] = defaultdict(lambda: deque(maxlen=500))
        self._seq = 0

    @contextmanager
    def lock(self, name: str, ttl: int = 120):
        with self._mutex:
            if name in self._locks:
                raise LockBusy(name)
            self._locks.add(name)
        try:
            yield
        finally:
            with self._mutex:
                self._locks.discard(name)

    def reset(self, key: str) -> None:
        self._spend.pop(key, None)

    def reserve(self, key: str, amount: float, ceiling: float, already: float = 0.0) -> bool:
        with self._mutex:
            current = max(self._spend.get(key, 0.0), already)
            if current + amount > ceiling + 1e-12:
                return False
            self._spend[key] = current + amount
            return True

    def allow(self, key: str, per_minute: int) -> bool:
        now = time.monotonic()
        with self._mutex:
            q = self._hits[key]
            while q and now - q[0] > 60:
                q.popleft()
            if len(q) >= per_minute:
                return False
            q.append(now)
            return True

    def cache_entries(self, scope: str) -> list:
        return list(self._kv[scope])

    def cache_add(self, scope: str, entry: dict) -> None:
        self._kv[scope] = (self._kv[scope] + [entry])[-200:]

    def publish(self, channel: str, event: dict) -> None:
        with self._mutex:
            self._seq += 1
            self.events[channel].append((self._seq, event))

    def read(self, channel: str, after: str = "0") -> list[tuple[str, dict]]:
        return [(str(i), e) for i, e in list(self.events[channel]) if i > int(after.split("-")[0] or 0)]

    def ping(self) -> bool:
        return True


class RedisInfra:
    _RELEASE = "if redis.call('get',KEYS[1])==ARGV[1] then return redis.call('del',KEYS[1]) end return 0"
    _RESERVE = """
local cur = tonumber(redis.call('get', KEYS[1]) or '0')
local already = tonumber(ARGV[3])
if already > cur then cur = already end
if cur + tonumber(ARGV[1]) > tonumber(ARGV[2]) + 1e-12 then return 0 end
redis.call('set', KEYS[1], cur + tonumber(ARGV[1]), 'EX', 86400)
return 1
"""

    def __init__(self, url: str):
        import redis

        self.r = redis.Redis.from_url(url, decode_responses=True, socket_timeout=10)

    @contextmanager
    def lock(self, name: str, ttl: int = 120):
        token = uuid.uuid4().hex
        if not self.r.set(f"cf:lock:{name}", token, nx=True, ex=ttl):
            raise LockBusy(name)
        try:
            yield
        finally:
            self.r.eval(self._RELEASE, 1, f"cf:lock:{name}", token)

    def reset(self, key: str) -> None:
        self.r.delete(f"cf:budget:{key}")

    def reserve(self, key, amount, ceiling, already=0.0) -> bool:
        return bool(self.r.eval(self._RESERVE, 1, f"cf:budget:{key}", amount, ceiling, already))

    def allow(self, key: str, per_minute: int) -> bool:
        bucket = f"cf:rate:{key}:{int(time.time() // 60)}"
        pipe = self.r.pipeline()
        pipe.incr(bucket)
        pipe.expire(bucket, 120)
        return pipe.execute()[0] <= per_minute

    def cache_entries(self, scope):
        return [json.loads(x) for x in self.r.lrange(f"cf:cache:{scope}", 0, 199)]

    def cache_add(self, scope, entry):
        key = f"cf:cache:{scope}"
        self.r.lpush(key, json.dumps(entry))
        self.r.ltrim(key, 0, 199)
        self.r.expire(key, 86400)

    def publish(self, channel, event):
        self.r.xadd(f"cf:events:{channel}", {"e": json.dumps(event)}, maxlen=500, approximate=True)

    def read(self, channel, after="0"):
        rows = self.r.xrange(f"cf:events:{channel}", min=f"({after}" if after != "0" else "-")
        return [(i, json.loads(f["e"])) for i, f in rows]

    def ping(self):
        return bool(self.r.ping())


def make_infra(url: str):
    return RedisInfra(url) if url else MemoryInfra()


class CircuitBreaker:
    def __init__(self, threshold: int = 3, cooldown: float = 30.0, clock=time.monotonic):
        self.threshold, self.cooldown, self.clock = threshold, cooldown, clock
        self.failures, self.opened_at = 0, None

    @property
    def open(self) -> bool:
        return self.opened_at is not None and self.clock() - self.opened_at < self.cooldown

    def record(self, ok: bool) -> None:
        if ok:
            self.failures, self.opened_at = 0, None
        else:
            self.failures += 1
            if self.failures >= self.threshold:
                self.opened_at = self.clock()


def retry(fn, attempts: int = 3, base: float = 0.2, sleep=time.sleep):
    for i in range(attempts):
        try:
            return fn()
        except Exception:
            if i == attempts - 1:
                raise
            sleep(base * 2**i * (1 + random.random()))
