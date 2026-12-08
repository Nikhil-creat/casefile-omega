"""Persistence over SQLite (local) or PostgreSQL (production). Every read is tenant-scoped."""
from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .schemas import HitlDecisionContract, canonical, sha256

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Store:
    def __init__(self, url: str):
        self.pg = url.startswith(("postgres://", "postgresql://"))
        self._mutex = threading.RLock()
        if self.pg:
            import psycopg

            self._connect = lambda: psycopg.connect(url, autocommit=True)
        else:
            path = url.removeprefix("sqlite:///") or ":memory:"

            def connect():
                c = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
                c.execute("PRAGMA foreign_keys=ON")
                return c

            self._connect = connect
        self.conn = self._connect()
        self.migrate()

    def migrate(self) -> None:
        base = (MIGRATIONS / "001_init.sql").read_text()
        if self.pg:
            self.conn.execute("SELECT pg_advisory_lock(727274)")
            try:
                self.conn.execute(base)
                self.conn.execute((MIGRATIONS / "002_append_only.postgres.sql").read_text())
            finally:
                self.conn.execute("SELECT pg_advisory_unlock(727274)")
        else:
            self.conn.executescript(base)
            for table in ("audit_log", "hitl_decisions", "snapshots"):
                for op in ("UPDATE", "DELETE"):
                    self.conn.execute(
                        f"CREATE TRIGGER IF NOT EXISTS {table}_{op.lower()}_ro BEFORE {op} ON {table} "
                        f"BEGIN SELECT RAISE(ABORT, '{table} is append-only'); END")

    def q(self, sql: str, args: tuple = ()) -> list[tuple]:
        if self.pg:
            sql = sql.replace("?", "%s")
        with self._mutex:
            if self.pg and (self.conn.closed or self.conn.broken):
                self.conn = self._connect()
            cur = self.conn.execute(sql, args)
            return cur.fetchall() if cur.description else []

    # snapshots -------------------------------------------------------
    def save_snapshot(self, state, run_id: str, seq: int, node: str, tape: list) -> tuple[str, str]:
        digest = sha256(state)
        sid = f"snap_{run_id}_{seq:02d}"
        self.q("INSERT INTO snapshots VALUES (?,?,?,?,?,?,?,?,?,?)",
               (sid, state.tenant_id, state.claim_id, run_id, seq, node, digest, canonical(state), json.dumps(tape), now()))
        summary = {
            "coverage": state.submission.policy.coverage,
            "payable": str(state.adjudication.payable) if state.adjudication else None,
            "risk": state.adjudication.risk_score if state.adjudication else None,
            "cost_usd": state.usage.cost_usd, "steps": state.usage.steps,
        }
        self.q("INSERT INTO claims VALUES (?,?,?,?,?,?,?) ON CONFLICT (tenant_id, claim_id) DO UPDATE SET "
               "terminal=excluded.terminal, state_hash=excluded.state_hash, latest_snapshot=excluded.latest_snapshot, "
               "summary=excluded.summary, updated_at=excluded.updated_at",
               (state.tenant_id, state.claim_id, state.terminal.value if state.terminal else None, digest, sid,
                json.dumps(summary), now()))
        return sid, digest

    def snapshot(self, tenant: str, sid: str) -> dict | None:
        rows = self.q("SELECT snapshot_id, claim_id, run_id, seq, node, state_hash, state, tape FROM snapshots "
                      "WHERE tenant_id=? AND snapshot_id=?", (tenant, sid))
        if not rows:
            return None
        r = rows[0]
        return dict(snapshot_id=r[0], claim_id=r[1], run_id=r[2], seq=r[3], node=r[4], state_hash=r[5],
                    state=json.loads(r[6]), tape=json.loads(r[7]))

    def snapshots(self, tenant: str, claim: str) -> list[dict]:
        latest = self.claim(tenant, claim)
        if not latest:
            return []
        run = self.snapshot(tenant, latest["latest_snapshot"])["run_id"]
        rows = self.q("SELECT snapshot_id, seq, node, state_hash FROM snapshots WHERE tenant_id=? AND claim_id=? "
                      "AND run_id=? ORDER BY seq", (tenant, claim, run))
        return [dict(snapshot_id=a, seq=b, node=c, state_hash=d) for a, b, c, d in rows]

    def claim(self, tenant: str, claim: str) -> dict | None:
        rows = self.q("SELECT claim_id, terminal, state_hash, latest_snapshot, summary FROM claims "
                      "WHERE tenant_id=? AND claim_id=?", (tenant, claim))
        return self._claim(rows[0]) if rows else None

    def claims(self, tenant: str, limit: int = 100) -> list[dict]:
        return [self._claim(r) for r in self.q(
            "SELECT claim_id, terminal, state_hash, latest_snapshot, summary FROM claims WHERE tenant_id=? "
            "ORDER BY updated_at DESC LIMIT ?", (tenant, limit))]

    @staticmethod
    def _claim(r) -> dict:
        return dict(claim_id=r[0], terminal=r[1], state_hash=r[2], latest_snapshot=r[3], **json.loads(r[4]))

    # audit hash chain ------------------------------------------------
    def audit(self, tenant: str, claim: str, event: str, payload: dict) -> str:
        with self._mutex:
            for attempt in range(5):
                rows = self.q("SELECT seq, entry_hash FROM audit_log WHERE tenant_id=? AND claim_id=? "
                              "ORDER BY seq DESC LIMIT 1", (tenant, claim))
                seq, prev = (rows[0][0] + 1, rows[0][1]) if rows else (1, "0" * 64)
                body = canonical(payload)
                digest = sha256([prev, tenant, claim, seq, event, body])
                try:
                    self.q("INSERT INTO audit_log VALUES (?,?,?,?,?,?,?,?)",
                           (digest, prev, tenant, claim, seq, event, body, now()))
                    return digest
                except Exception:
                    if attempt == 4:
                        raise

    def audit_trail(self, tenant: str, claim: str) -> list[dict]:
        rows = self.q("SELECT seq, event, payload, prev_hash, entry_hash, created_at FROM audit_log "
                      "WHERE tenant_id=? AND claim_id=? ORDER BY seq", (tenant, claim))
        return [dict(seq=a, event=b, payload=json.loads(c), prev_hash=d, entry_hash=e, at=f) for a, b, c, d, e, f in rows]

    def verify_chain(self, tenant: str, claim: str) -> bool:
        prev = "0" * 64
        for e in self.audit_trail(tenant, claim):
            if e["prev_hash"] != prev or e["entry_hash"] != sha256(
                    [prev, tenant, claim, e["seq"], e["event"], canonical(e["payload"])]):
                return False
            prev = e["entry_hash"]
        return True

    # HITL / payouts ---------------------------------------------------
    def save_decision(self, d: HitlDecisionContract) -> None:
        self.q("INSERT INTO hitl_decisions VALUES (?,?,?,?,?,?)",
               (d.tenant_id, d.claim_id, d.snapshot_id, d.sha256_state_hash, d.model_dump_json(), now()))

    def decision(self, tenant: str, claim: str, sid: str) -> HitlDecisionContract | None:
        rows = self.q("SELECT body FROM hitl_decisions WHERE tenant_id=? AND claim_id=? AND snapshot_id=?",
                      (tenant, claim, sid))
        return HitlDecisionContract.model_validate_json(rows[0][0]) if rows else None

    def insert_payout(self, key: str, tenant: str, claim: str, sid: str, amount: str) -> bool:
        """True only for the single caller that actually created the payment instruction."""
        rows = self.q("INSERT INTO payouts VALUES (?,?,?,?,?,?) ON CONFLICT DO NOTHING RETURNING idempotency_key",
                      (key, tenant, claim, sid, amount, now()))
        return bool(rows)

    def payout(self, tenant: str, claim: str) -> dict | None:
        rows = self.q("SELECT idempotency_key, snapshot_id, amount, created_at FROM payouts WHERE tenant_id=? "
                      "AND claim_id=?", (tenant, claim))
        return dict(zip(("idempotency_key", "snapshot_id", "amount", "created_at"), rows[0])) if rows else None

    # misc --------------------------------------------------------------
    def dead_letter(self, tenant: str, reason: str, payload_hash: str) -> str:
        did = "dlq_" + uuid.uuid4().hex[:12]
        self.q("INSERT INTO dlq VALUES (?,?,?,?,?)", (did, tenant, reason[:500], payload_hash, now()))
        return did

    def dead_letters(self, tenant: str) -> list[dict]:
        return [dict(id=a, reason=b, payload_sha256=c, created_at=d) for a, b, c, d in self.q(
            "SELECT id, reason, payload_sha256, created_at FROM dlq WHERE tenant_id=? ORDER BY created_at DESC LIMIT 100",
            (tenant,))]

    def vault_put(self, tenant, token, cipher):
        self.q("INSERT INTO vault VALUES (?,?,?) ON CONFLICT DO NOTHING", (tenant, token, cipher))

    def vault_get(self, tenant, token):
        rows = self.q("SELECT ciphertext FROM vault WHERE tenant_id=? AND token=?", (tenant, token))
        return rows[0][0] if rows else None

    def link(self, tenant: str, claim: str, kind: str, value: str) -> list[str]:
        self.q("INSERT INTO entities VALUES (?,?,?,?) ON CONFLICT DO NOTHING", (tenant, kind, value, claim))
        return [r[0] for r in self.q("SELECT claim_id FROM entities WHERE tenant_id=? AND kind=? AND value=? "
                                     "AND claim_id<>? ORDER BY claim_id", (tenant, kind, value, claim))]

    def save_gradcam(self, tenant, key, png_b64):
        self.q("INSERT INTO gradcams VALUES (?,?,?) ON CONFLICT DO NOTHING", (tenant, key, png_b64))

    def gradcam(self, tenant, key):
        rows = self.q("SELECT png_b64 FROM gradcams WHERE tenant_id=? AND key=?", (tenant, key))
        return rows[0][0] if rows else None
