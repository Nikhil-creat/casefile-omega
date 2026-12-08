CREATE TABLE IF NOT EXISTS claims (
  tenant_id TEXT NOT NULL, claim_id TEXT NOT NULL, terminal TEXT, state_hash TEXT NOT NULL,
  latest_snapshot TEXT NOT NULL, summary TEXT NOT NULL, updated_at TEXT NOT NULL,
  PRIMARY KEY (tenant_id, claim_id));
CREATE TABLE IF NOT EXISTS snapshots (
  snapshot_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, claim_id TEXT NOT NULL, run_id TEXT NOT NULL,
  seq INTEGER NOT NULL, node TEXT NOT NULL, state_hash TEXT NOT NULL, state TEXT NOT NULL, tape TEXT NOT NULL,
  created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_snap ON snapshots (tenant_id, claim_id, run_id, seq);
CREATE TABLE IF NOT EXISTS audit_log (
  entry_hash TEXT PRIMARY KEY, prev_hash TEXT NOT NULL, tenant_id TEXT NOT NULL, claim_id TEXT NOT NULL,
  seq INTEGER NOT NULL, event TEXT NOT NULL, payload TEXT NOT NULL, created_at TEXT NOT NULL,
  UNIQUE (tenant_id, claim_id, seq));
CREATE TABLE IF NOT EXISTS hitl_decisions (
  tenant_id TEXT NOT NULL, claim_id TEXT NOT NULL, snapshot_id TEXT NOT NULL, state_hash TEXT NOT NULL,
  body TEXT NOT NULL, created_at TEXT NOT NULL,
  PRIMARY KEY (tenant_id, claim_id, snapshot_id));
CREATE TABLE IF NOT EXISTS payouts (
  idempotency_key TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, claim_id TEXT NOT NULL, snapshot_id TEXT NOT NULL,
  amount TEXT NOT NULL, created_at TEXT NOT NULL,
  UNIQUE (tenant_id, claim_id),
  FOREIGN KEY (tenant_id, claim_id, snapshot_id) REFERENCES hitl_decisions (tenant_id, claim_id, snapshot_id));
CREATE TABLE IF NOT EXISTS dlq (
  id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, reason TEXT NOT NULL, payload_sha256 TEXT NOT NULL,
  created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS vault (
  tenant_id TEXT NOT NULL, token TEXT NOT NULL, ciphertext TEXT NOT NULL, PRIMARY KEY (tenant_id, token));
CREATE TABLE IF NOT EXISTS entities (
  tenant_id TEXT NOT NULL, kind TEXT NOT NULL, value TEXT NOT NULL, claim_id TEXT NOT NULL,
  PRIMARY KEY (tenant_id, kind, value, claim_id));
CREATE TABLE IF NOT EXISTS gradcams (
  tenant_id TEXT NOT NULL, key TEXT NOT NULL, png_b64 TEXT NOT NULL, PRIMARY KEY (tenant_id, key));
