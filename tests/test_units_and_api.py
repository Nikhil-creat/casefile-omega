from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from casefile import rules
from casefile.api import create_app
from casefile.guardrails import mint_token
from casefile.infra import CircuitBreaker, LockBusy
from casefile.rag import Retriever
from casefile.router import Router
from casefile.schemas import ClaimSubmission
from casefile.synth import SEVERITIES, make_claim, render_photo, png_b64

T = "tenant-a"


def calc(**over):
    sub = ClaimSubmission.model_validate(make_claim(1, **over))
    panel = sub.invoice[0].panel
    return rules.adjudicate(sub, labor_cap=Decimal("68"), severity_by_panel={panel: "severe"},
                            insured_fault_pct=sub.insured_fault_pct)


LINE = [{"panel": "hood", "description": "x", "parts": "1000.00", "labor_hours": "10", "labor_rate": "100.00"}]


def test_money_arithmetic_is_exact():
    r = calc(invoice=LINE, policy={"vehicle_age_years": 8})
    # parts 1000 - 15% depreciation = 850; labor 10 x capped 68 = 680; minus 500 deductible
    assert r["subtotal"] == Decimal("1530.00") and r["payable"] == Decimal("1030.00")


def test_limit_liability_total_loss_and_period():
    assert calc(invoice=LINE, policy={"limit": "100.00"})["payable"] == Decimal("100.00")
    r = calc(invoice=LINE, policy={"coverage": "property_damage_liability", "deductible": "0", "vehicle_age_years": 1},
             insured_fault_pct=25)
    assert r["payable"] == Decimal("420.00")
    assert calc(invoice=LINE, policy={"vehicle_acv": "2000"})["total_loss"]
    assert calc(loss_date=date(2027, 1, 1).isoformat())["decision"] == "DENY"


def test_retrieval_and_entailment():
    r = Retriever(str(__import__("pathlib").Path(__file__).resolve().parents[1] / "data" / "policies"))
    assert r.search("maximum body labor rate in CA", 1)[0]["chunk_id"] == "LR-CA"
    assert r.search("total loss actual cash value", 1)[0]["chunk_id"] == "AP-TL-1"
    assert r.entails("maximum reasonable body labor rate in CA is 85 USD per hour", "LR-CA")
    assert not r.entails("maximum reasonable body labor rate in CA is 95 USD per hour", "LR-CA")
    assert not r.entails("the insurer always pays flood damage twice", "AP-DED-1")


def test_cnn_and_gradcam_on_unseen_synthetic_images(vision):
    for i, severity in enumerate(SEVERITIES):
        out = vision.analyse({"png_b64": png_b64(render_photo(severity, 424_242 + i))})
        assert out["severity"] == severity
        assert out["overlay_png"]


def test_circuit_breaker_and_fallback(app):
    clock = [0.0]
    b = CircuitBreaker(2, 10, clock=lambda: clock[0])
    b.record(False), b.record(False)
    assert b.open
    clock[0] = 11
    assert not b.open

    def transport(provider, *_):
        if provider["name"] == "bad":
            raise RuntimeError("down")
        return "from good"

    base = {"url": "x", "key": "k", "fast": "m", "reasoning": "m", "price": 0.0}
    app.router = Router(app.infra, providers=[{**base, "name": "bad"}, {**base, "name": "good"}], transport=transport)
    result = app.submit(make_claim(2), tenant=T)
    assert result["state"]["adjudication"]["narrative"] == "from good"


def test_locks_are_exclusive(app):
    with app.infra.lock("x"):
        with pytest.raises(LockBusy):
            with app.infra.lock("x"):
                pass


def test_api_auth_tenancy_hitl_payout_and_streams(app):
    client = TestClient(create_app(app))

    def auth(role="SENIOR_APPROVER", tenant=T):
        return {"authorization": "Bearer " + mint_token(app.s.signing_key, "u1", tenant, role)}

    assert client.get("/healthz").status_code == 200
    assert client.get("/v1/claims").status_code == 401
    assert client.post("/v1/claims", json=make_claim(3), headers=auth("AUDITOR")).status_code == 403
    assert client.post("/v1/claims", json=make_claim(3), headers=auth(tenant="tenant-b")).status_code == 403
    created = client.post("/v1/claims", json=make_claim(3), headers=auth())
    assert created.status_code == 201
    cid, snap = created.json()["claim_id"], created.json()["snapshots"][-1]
    assert client.get(f"/v1/claims/{cid}", headers=auth(tenant="tenant-b")).status_code == 404
    assert client.post(f"/v1/claims/{cid}/payout", headers={**auth(), "idempotency-key": "api-key-01"}).status_code == 403
    before = client.get(f"/v1/claims/{cid}", headers=auth()).json()
    sim = client.post(f"/v1/claims/{cid}/what-if", json={"deductible": "0"}, headers=auth()).json()
    assert Decimal(sim["payable"]) == Decimal(sim["baseline_payable"]) + 500
    assert client.get(f"/v1/claims/{cid}", headers=auth()).json() == before
    body = {"snapshot_id": snap["snapshot_id"], "state_hash": snap["state_hash"], "decision": "APPROVE",
            "rationale": "Reviewed photos and invoice."}
    assert client.post(f"/v1/claims/{cid}/decision", json=body, headers=auth()).status_code == 200
    paid = client.post(f"/v1/claims/{cid}/payout", headers={**auth(), "idempotency-key": "api-key-01"})
    assert paid.status_code == 200 and not paid.json()["duplicate"]
    packet = client.get(f"/v1/claims/{cid}/audit-packet", headers=auth("AUDITOR")).json()
    assert packet["audit_chain_valid"] and packet["packet_signature"] and packet["gradcam_png_b64"]
    assert "Human decision" in client.get(f"/v1/claims/{cid}/audit-packet?format=md", headers=auth()).text
    assert "data:" in client.get("/v1/events?follow=false", headers=auth()).text
    assert client.get("/v1/events?follow=false", headers=auth(tenant="tenant-b")).text == ""
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"token": auth()["authorization"][7:]})
        assert ws.receive_json()["claim_id"] == cid
    assert "casefile_claims_total" in client.get("/metrics").text


def test_standalone_token_script_matches_api(tmp_path):
    import os, subprocess, sys
    from pathlib import Path
    from casefile.guardrails import read_token
    key = "k" * 48
    script = Path(__file__).resolve().parents[1] / "scripts" / "mint_token.py"
    out = subprocess.run([sys.executable, str(script), "nikhil"], env={**os.environ, "CASEFILE_SIGNING_KEY": key},
                         capture_output=True, text=True, check=True).stdout.strip()
    claims = read_token(key, out)
    assert claims["sub"] == "nikhil" and claims["role"] == "SENIOR_APPROVER"
