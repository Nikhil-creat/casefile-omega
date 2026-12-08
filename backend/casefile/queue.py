"""Surge intake: encrypted claim queue with retries and dead-lettering."""
from __future__ import annotations

import base64
import hashlib
import json
import uuid
from collections import deque

from cryptography.fernet import Fernet

from .infra import LockBusy, RedisInfra

MAX_ATTEMPTS = 3
HEARTBEAT_SECONDS = 300  # longer than any single claim may run
QUEUE, ACTIVE = "cf:queue", "cf:queue:active"


class ClaimQueue:
    """Payloads still hold raw PII here, so they are encrypted at rest."""

    def __init__(self, core):
        self.core = core
        key = hashlib.sha256(b"queue|" + core.s.vault_key.encode()).digest()
        self.fernet = Fernet(base64.urlsafe_b64encode(key))
        self.redis = core.infra.r if isinstance(core.infra, RedisInfra) else None
        self.local: deque[str] = deque()
        self.worker_id = uuid.uuid4().hex[:12]
        self.active = f"{ACTIVE}:{self.worker_id}"

    def _push(self, job: dict) -> None:
        blob = self.fernet.encrypt(json.dumps(job).encode()).decode()
        self.redis.lpush(QUEUE, blob) if self.redis else self.local.appendleft(blob)

    def put(self, payload: dict, tenant: str) -> str:
        job_id = "job_" + uuid.uuid4().hex[:12]
        self._push({"id": job_id, "tenant": tenant, "payload": payload, "attempts": 0})
        return job_id

    def depth(self) -> int:
        return self.redis.llen(QUEUE) if self.redis else len(self.local)

    def recover(self) -> int:
        """Requeue jobs held by workers whose heartbeat expired. Safe while other workers run."""
        moved = 0
        if not self.redis:
            return moved
        for key in self.redis.scan_iter(f"{ACTIVE}:*"):
            if self.redis.exists(f"cf:worker:{key.rsplit(':', 1)[1]}"):
                continue
            while self.redis.lmove(key, QUEUE, "RIGHT", "LEFT"):
                moved += 1
        return moved

    def work_one(self, timeout: int = 1) -> dict | None:
        if self.redis:
            self.redis.set(f"cf:worker:{self.worker_id}", 1, ex=HEARTBEAT_SECONDS)
            blob = self.redis.blmove(QUEUE, self.active, timeout, "RIGHT", "LEFT")
        else:
            blob = self.local.pop() if self.local else None
        if not blob:
            return None
        job = json.loads(self.fernet.decrypt(blob.encode()))
        try:
            result = self.core.submit(job["payload"], tenant=job["tenant"])
            outcome = {"job_id": job["id"], "terminal": result["terminal"]}
        except LockBusy:
            self._push(job)
            outcome = {"job_id": job["id"], "terminal": "RETRY"}
        except Exception as exc:  # a bad job must never stop the worker
            job["attempts"] += 1
            if job["attempts"] >= MAX_ATTEMPTS:
                self.core.store.dead_letter(job["tenant"], f"worker: {type(exc).__name__}",
                                            hashlib.sha256(blob.encode()).hexdigest())
                outcome = {"job_id": job["id"], "terminal": "QUARANTINED_DLQ"}
            else:
                self._push(job)
                outcome = {"job_id": job["id"], "terminal": "RETRY"}
        if self.redis:
            self.redis.lrem(self.active, 1, blob)
        return outcome
