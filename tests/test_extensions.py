import os

import pytest
from fastapi.testclient import TestClient

from casefile.api import create_app
from casefile.guardrails import mint_token
from casefile.queue import ClaimQueue
from casefile.signals import parse_obd_csv
from casefile.synth import make_claim

T = "tenant-a"
LOG = "time_ms,speed_kph,accel_x_g,accel_y_g,airbag\n0,48,0.0,0.1,0\n10,47,-1.2,0.2,0\n20,12,-22.5,3.0,1\n30,0,-4.0,0.5,1\n"


def test_obd_log_parsing():
    assert parse_obd_csv(LOG) == {"peak_g": 22.7, "speed_kph": 47.0, "airbag_deployed": True, "impact_direction": "front"}
    for bad in ("", "time_ms,speed_kph\n0,1", "time_ms,speed_kph,accel_x_g,accel_y_g,airbag\n0,nan,0,0,0"):
        with pytest.raises(ValueError):
            parse_obd_csv(bad)


def test_queue_processes_encrypted_jobs_and_survives_bad_ones(app):
    queue = ClaimQueue(app)
    queue.put(make_claim(1, claimant={"name": "Priya Raman"}), T)
    stored = queue.redis.lrange("cf:queue", 0, -1) if queue.redis else list(queue.local)
    assert "Priya" not in "".join(stored)
    assert queue.work_one()["terminal"] == "ESCALATED_HITL"
    queue.put(make_claim(2), "tenant-b")  # wrong tenant raises on every attempt
    outcomes = [queue.work_one()["terminal"] for _ in range(3)]
    assert outcomes == ["RETRY", "RETRY", "QUARANTINED_DLQ"]
    assert queue.depth() == 0 and queue.work_one() is None


def test_two_person_rule_and_new_routes(app):
    app.s.two_person_payout = True
    client = TestClient(create_app(app))

    def auth(sub):
        return {"authorization": "Bearer " + mint_token(app.s.signing_key, sub, T, "SENIOR_APPROVER")}

    made = client.post("/v1/claims", json=make_claim(3), headers=auth("a")).json()
    snap, cid = made["snapshots"][-1], made["claim_id"]
    client.post(f"/v1/claims/{cid}/decision", headers=auth("a"), json={
        "snapshot_id": snap["snapshot_id"], "state_hash": snap["state_hash"], "decision": "APPROVE",
        "rationale": "Evidence reviewed in full."})
    assert client.post(f"/v1/claims/{cid}/payout", headers={**auth("a"), "idempotency-key": "two-key-01"}).status_code == 403
    assert client.post(f"/v1/claims/{cid}/payout", headers={**auth("b"), "idempotency-key": "two-key-01"}).status_code == 200
    assert client.post("/v1/telematics/parse", json={"csv": LOG}, headers=auth("a")).json()["impact_direction"] == "front"
    queued = client.post("/v1/claims/async", json=make_claim(4), headers=auth("a"))
    assert queued.status_code == (202 if os.getenv("TEST_REDIS_URL") else 503)


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="needs PostgreSQL with pgvector")
def test_dense_search_runs_in_pgvector(app):
    assert app.retriever.pg is not None
    assert app.retriever.search("maximum body labor rate in CA", 1)[0]["chunk_id"] == "LR-CA"
