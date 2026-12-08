"""FastAPI gateway: authenticated REST, SSE and WebSocket streams, Prometheus metrics."""
from __future__ import annotations

import asyncio
import base64
import json
from typing import Any, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse, Response, StreamingResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel, Field

from .config import Settings
from .engine import Casefile
from .guardrails import SecurityViolation, read_token
from .infra import LockBusy
from .media import MediaUnavailable, ocr, video_frames
from .queue import ClaimQueue
from .signals import parse_obd_csv
from .schemas import Role
from .synth import make_claim

MAX_BODY = 8_000_000


class DecisionIn(BaseModel):
    snapshot_id: str
    state_hash: str
    decision: Literal["APPROVE", "REJECT"]
    rationale: str = Field(min_length=10, max_length=2000)


class ObdIn(BaseModel):
    csv: str = Field(min_length=1, max_length=500_000)


class OcrIn(BaseModel):
    image_b64: str = Field(max_length=4_000_000)


class VideoIn(BaseModel):
    video_b64: str = Field(max_length=6_800_000)
    frames: int = Field(default=4, ge=1, le=8)


class ReplayIn(BaseModel):
    snapshot_id: str
    mode: Literal["recorded", "live"] = "recorded"


def create_app(core: Casefile | None = None) -> FastAPI:
    settings = core.s if core else Settings()
    core = core or Casefile(settings)
    app = FastAPI(title="Casefile Omega API", version="2.0.0")
    app.state.core = core
    queue = ClaimQueue(core)
    app.state.queue = queue
    app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
                       allow_methods=["GET", "POST"], allow_headers=["authorization", "content-type", "idempotency-key"])

    @app.middleware("http")
    async def harden(request: Request, call_next):
        if int(request.headers.get("content-length") or 0) > MAX_BODY:
            return JSONResponse({"detail": "payload too large"}, 413)
        response = await call_next(request)
        response.headers["x-content-type-options"] = "nosniff"
        response.headers["cache-control"] = "no-store"
        return response

    @app.exception_handler(SecurityViolation)
    async def violation(_, exc):
        return JSONResponse({"detail": str(exc), "error": "SECURITY_VIOLATION"}, 403)

    @app.exception_handler(LockBusy)
    async def busy(_, exc):
        return JSONResponse({"detail": "claim is being processed"}, 409)

    @app.exception_handler(KeyError)
    async def missing(_, exc):
        return JSONResponse({"detail": "not found"}, 404)

    @app.exception_handler(ValueError)
    async def invalid(_, exc):
        return JSONResponse({"detail": str(exc)}, 422)

    def user(authorization: str = Header(default="")) -> dict:
        if not authorization.startswith("Bearer "):
            raise HTTPException(401, "bearer token required")
        try:
            claims = read_token(settings.signing_key, authorization[7:])
        except SecurityViolation as exc:
            raise HTTPException(401, str(exc)) from exc
        if not core.infra.allow(f"{claims['tenant']}:{claims['sub']}", settings.rate_limit_per_minute):
            raise HTTPException(429, "rate limit exceeded")
        return claims

    def writer(u: dict = Depends(user)) -> dict:
        if u["role"] == Role.AUDITOR.value:
            raise SecurityViolation("AUDITOR is read-only")
        return u

    @app.get("/healthz")
    def healthz():
        core.store.q("SELECT 1")
        core.infra.ping()
        return {"status": "ok"}

    @app.get("/metrics")
    def metrics():
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    @app.get("/v1/sample-claim")
    def sample(n: int = 1, severity: Literal["none", "minor", "moderate", "severe"] = "moderate", u=Depends(user)):
        return make_claim(max(1, min(n, 899)), severity=severity, tenant=u["tenant"])

    @app.post("/v1/claims")
    def submit(payload: dict[str, Any], u=Depends(writer)):
        result = core.submit(payload, tenant=u["tenant"])
        result.pop("state", None)
        return JSONResponse(result, 202 if result["terminal"] == "QUARANTINED_DLQ" else 201)

    @app.post("/v1/claims/async", status_code=202)
    def submit_async(payload: dict[str, Any], u=Depends(writer)):
        if not queue.redis:
            raise HTTPException(503, "queued intake needs REDIS_URL and a running worker")
        if payload.get("tenant_id") != u["tenant"]:
            raise SecurityViolation("tenant mismatch")
        return {"job_id": queue.put(payload, u["tenant"]), "queued": queue.depth()}

    @app.exception_handler(MediaUnavailable)
    async def unavailable(_, exc):
        return JSONResponse({"detail": str(exc)}, 503)

    @app.post("/v1/documents/ocr")
    def read_document(body: OcrIn, u=Depends(writer)):
        return {"text": ocr(body.image_b64)}

    @app.post("/v1/video/frames")
    def frames(body: VideoIn, u=Depends(writer)):
        return {"frames_png_b64": video_frames(body.video_b64, body.frames)}

    @app.post("/v1/telematics/parse")
    def telematics(body: ObdIn, u=Depends(user)):
        return parse_obd_csv(body.csv)

    @app.get("/v1/claims")
    def claims(u=Depends(user)):
        return core.store.claims(u["tenant"])

    @app.get("/v1/claims/{claim_id}")
    def claim(claim_id: str, u=Depends(user)):
        record = core.store.claim(u["tenant"], claim_id)
        if not record:
            raise KeyError(claim_id)
        snap = core.store.snapshot(u["tenant"], record["latest_snapshot"])
        return {**record, "status": core.terminal_status(u["tenant"], claim_id), "state": snap["state"],
                "snapshots": core.store.snapshots(u["tenant"], claim_id), "payout": core.store.payout(u["tenant"], claim_id)}

    @app.get("/v1/gradcam/{key}")
    def gradcam(key: str, u=Depends(user)):
        png = core.store.gradcam(u["tenant"], key)
        if not png:
            raise KeyError(key)
        return Response(base64.b64decode(png), media_type="image/png")

    @app.post("/v1/claims/{claim_id}/decision")
    def decide(claim_id: str, body: DecisionIn, u=Depends(user)):
        return core.decide(u["tenant"], claim_id, approver_id=u["sub"], role=Role(u["role"]), **body.model_dump())

    @app.post("/v1/claims/{claim_id}/payout")
    def payout(claim_id: str, idempotency_key: str = Header(), u=Depends(user)):
        if u["role"] not in (Role.SENIOR_APPROVER.value, Role.ADJUSTER.value):
            raise SecurityViolation("role cannot issue payment instructions")
        if settings.two_person_payout:
            record = core.store.claim(u["tenant"], claim_id)
            decision = record and core.store.decision(u["tenant"], claim_id, record["latest_snapshot"])
            if decision and decision.approver_id == u["sub"]:
                raise SecurityViolation("two-person rule: the approver cannot also issue the payment")
        return core.payout(u["tenant"], claim_id, idempotency_key)

    @app.post("/v1/replay")
    def replay(body: ReplayIn, u=Depends(user)):
        return core.replay(u["tenant"], body.snapshot_id, body.mode)

    @app.post("/v1/claims/{claim_id}/what-if")
    def what_if(claim_id: str, changes: dict[str, Any], u=Depends(user)):
        return core.what_if(u["tenant"], claim_id, changes)

    @app.get("/v1/claims/{claim_id}/audit-packet")
    def packet(claim_id: str, format: Literal["json", "md"] = "json", u=Depends(user)):
        if format == "md":
            return PlainTextResponse(core.audit_markdown(u["tenant"], claim_id), media_type="text/markdown")
        return core.audit_packet(u["tenant"], claim_id)

    @app.get("/v1/dlq")
    def dlq(u=Depends(user)):
        return core.store.dead_letters(u["tenant"])

    @app.get("/v1/events")
    async def events(after: str = "0", follow: bool = True, u=Depends(user)):
        async def stream():
            cursor = after
            while True:
                for event_id, data in core.infra.read(u["tenant"], cursor):
                    cursor = event_id
                    yield f"id: {event_id}\ndata: {json.dumps(data)}\n\n"
                if not follow:
                    return
                yield ": keep-alive\n\n"
                await asyncio.sleep(1)

        return StreamingResponse(stream(), media_type="text/event-stream")

    @app.websocket("/ws")
    async def ws(socket: WebSocket):
        await socket.accept()
        try:
            hello = await asyncio.wait_for(socket.receive_json(), 5)
            claims_ = read_token(settings.signing_key, str(hello.get("token", "")))
        except Exception:
            await socket.close(code=4401)
            return
        cursor = "0"
        try:
            while True:
                for cursor, data in core.infra.read(claims_["tenant"], cursor):
                    await socket.send_json(data)
                await asyncio.sleep(0.5)
        except (WebSocketDisconnect, RuntimeError):
            return

    return app
