"""Supervisor state machine, specialist nodes, HITL gate, replay, what-if and audit packets."""
from __future__ import annotations

import json
import re
import time
import uuid
from decimal import Decimal

from pydantic import ValidationError

from . import rules, signals, telemetry
from .config import Settings
from .guardrails import (CeilingHit, Meter, PiiVault, SecurityViolation, authorise_decision, hmac_hex, sanitise,
                         sign_decision, verify_decision)
from .infra import make_infra
from .rag import RemoteRetriever, Retriever
from .router import Router
from .schemas import (AdjudicationRecommendationContract, Citation, ClaimState, ClaimSubmission,
                      ExtractedClaimContract, Field_, HitlDecisionContract, InvestigationReportContract, PanelFinding,
                      Provenance, ReworkDirective, Role, Terminal, load_state, sha256)
from .store import Store, now
from .vision_io import RemoteVision, check_photo

VISION_COST_USD = 0.0005  # metered compute estimate per image
RETRIEVAL_COST_USD = 0.0001


class Casefile:
    def __init__(self, settings: Settings | None = None, *, store=None, infra=None, vision=None,
                 retriever=None, router=None):
        self.s = settings or Settings()
        self.store = store or Store(self.s.database_url)
        self.infra = infra or make_infra(self.s.redis_url)
        if vision is None and self.s.vision_url:
            vision = RemoteVision(self.s.vision_url, self.s.internal_token)
        elif vision is None:
            from .vision import VisionPipeline  # imports PyTorch only when running vision in-process

            vision = VisionPipeline(self.s.model_path)
        self.vision = vision
        self.retriever = retriever or (RemoteRetriever(self.s.rag_url, self.s.internal_token)
                                       if self.s.rag_url else Retriever(self.s.policy_dir, self.store))
        self.router = router or Router(self.infra)
        self.vault = PiiVault(self.s.vault_key, self.store)

    # ------------------------------------------------------------ intake
    def _protect(self, sub: ClaimSubmission) -> tuple[ClaimSubmission, list[str], int]:
        """Tokenise PII and neutralise injected instructions before anything is stored or processed."""
        data = sub.model_dump(mode="json")
        tenant, flags, count = sub.tenant_id, set(), 0
        known = {"NAME": data["claimant"]["name"], "PHONE": data["claimant"]["phone"],
                 "ADDRESS": data["claimant"]["address"], "VIN": data["vin"], "PLATE": data["plate"]}
        for i, w in enumerate(data["witnesses"]):
            known[f"WITNESS#{i}"] = w

        def clean(text: str) -> str:
            nonlocal count
            text, found = sanitise(text)
            flags.update(found)
            text, n = self.vault.redact(text, tenant, known)
            count += n
            return text

        for doc in data["documents"]:
            doc["text"] = clean(doc["text"])
        for line in data["invoice"]:
            line["description"] = clean(line["description"])
        data["repair_shop"] = clean(data["repair_shop"])
        for key in ("name", "phone", "address"):
            if data["claimant"][key]:
                data["claimant"][key] = self.vault.token(key.upper(), data["claimant"][key], tenant)
        if data["vin"]:
            data["vin"] = self.vault.token("VIN", data["vin"], tenant)
        if data["plate"]:
            data["plate"] = self.vault.token("PLATE", data["plate"], tenant)
        data["witnesses"] = [self.vault.token("WITNESS", w, tenant) for w in data["witnesses"]]
        data["policy"]["policy_number"] = self.vault.token("POLICY", data["policy"]["policy_number"], tenant)
        return ClaimSubmission.model_validate(data), sorted(flags), count

    def submit(self, payload: dict, *, tenant: str, limits: dict | None = None) -> dict:
        started = time.perf_counter()
        try:
            sub = ClaimSubmission.model_validate(payload)
            if sub.tenant_id != tenant:
                raise SecurityViolation("tenant mismatch")
            for photo in sub.photos:
                check_photo(photo.model_dump(mode="json"))
            safe, flags, pii = self._protect(sub)
        except SecurityViolation:
            raise
        except (ValidationError, ValueError, OSError) as exc:
            reason = ("; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()[:4])
                      if isinstance(exc, ValidationError) else str(exc))
            return self._quarantine(tenant, reason, payload)

        merged = {**vars(self.s.limits)}
        for key, value in (limits or {}).items():
            if key not in merged:
                raise ValueError(f"unknown limit {key}")
            merged[key] = min(merged[key], value)  # callers may only tighten
        with self.infra.lock(f"{tenant}:{sub.claim_id}"):
            if self.store.payout(tenant, sub.claim_id):
                raise SecurityViolation("claim already paid; it cannot be re-run")
            run_id = uuid.uuid4().hex[:12]
            state = ClaimState(claim_id=sub.claim_id, tenant_id=tenant, submission=safe, limits=merged)
            self.store.audit(tenant, sub.claim_id, "INTAKE", {
                "run_id": run_id, "payload_sha256": sha256(safe), "pii_replacements": pii, "injection_flags": flags})
            result = self._run(state, run_id, intake={"flags": flags, "pii": pii})
        telemetry.CLAIM_SECONDS.observe(time.perf_counter() - started)
        return result

    def _quarantine(self, tenant: str, reason: str, payload) -> dict:
        did = self.store.dead_letter(tenant, reason, sha256(payload))
        telemetry.CLAIMS.labels(Terminal.QUARANTINED_DLQ.value).inc()
        return {"terminal": Terminal.QUARANTINED_DLQ.value, "dlq_id": did, "reason": reason}

    # ------------------------------------------------------------ supervisor
    def _run(self, state: ClaimState, run_id: str, *, intake: dict, tape: list | None = None,
             start_seq: int = 0, persist: bool = True, recorded: bool = False, offset: int = 0) -> dict:
        key = f"{state.tenant_id}:{run_id}"
        if persist:
            self.infra.reset(key)
        meter = Meter(state.limits, state.usage, self.infra, key)
        spans: list = []
        full_tape = list(tape or [])
        cursor = [offset]

        def external(kind: str, fn):
            """Every non-deterministic result (and what it cost) is recorded, or read back on replay."""
            if recorded:
                if cursor[0] >= len(full_tape) or full_tape[cursor[0]]["kind"] != kind:
                    raise SecurityViolation(f"replay diverged at {kind}")
                entry = full_tape[cursor[0]]
                cursor[0] += 1
                state.usage.cost_usd = round(state.usage.cost_usd + entry["cost"], 6)
                state.usage.tokens += entry["tokens"]
                if "halt" in entry:
                    raise CeilingHit(Terminal(entry["halt"][0]), entry["halt"][1])
                return entry["value"]
            cost, used = state.usage.cost_usd, state.usage.tokens

            def spent():
                return {"cost": round(state.usage.cost_usd - cost, 6), "tokens": state.usage.tokens - used}

            try:
                value = fn()
            except CeilingHit as hit:
                full_tape.append({"kind": kind, "halt": [hit.terminal.value, hit.reason], **spent()})
                raise
            full_tape.append({"kind": kind, "value": value, **spent()})
            return value

        seq = start_seq
        snapshots: list = []

        def snapshot(node: str):
            nonlocal seq
            if persist:
                sid, digest = self.store.save_snapshot(state, run_id, seq, node, full_tape)
                self.store.audit(state.tenant_id, state.claim_id, "NODE", {
                    "node": node, "snapshot_id": sid, "state_hash": digest})
                self.infra.publish(state.tenant_id, {
                    "claim_id": state.claim_id, "node": node, "snapshot_id": sid, "usage": state.usage.model_dump(),
                    "limits": state.limits, "terminal": state.terminal.value if state.terminal else None})
                snapshots.append({"snapshot_id": sid, "node": node, "state_hash": digest, "usage": state.usage.model_dump()})
            seq += 1

        if seq == 0:
            snapshot("intake")
        nodes = {"extractor": self._extract, "investigator": self._investigate, "adjudicator": self._adjudicate}
        def step() -> None:
            node = state.next_node
            try:
                meter.enter_node()
                with telemetry.span(f"node.{node}", spans, claim_id=state.claim_id), \
                        telemetry.NODE_SECONDS.labels(node).time():
                    nodes[node](state, meter, external, spans, intake)
                state.path = state.path + [node]
            except CeilingHit as hit:
                state.terminal, state.terminal_reason, state.next_node = hit.terminal, hit.reason, None
                state.path = state.path + [f"halt:{node}"]
            snapshot(node)

        if self.s.orchestrator == "langgraph":
            from .graph import drive

            drive(list(nodes), lambda: state.next_node, step, int(state.limits["max_steps"]))
        else:
            while state.next_node:
                step()

        telemetry.CLAIMS.labels(state.terminal.value).inc()
        telemetry.CLAIM_COST.observe(state.usage.cost_usd)
        return {"claim_id": state.claim_id, "run_id": run_id, "terminal": state.terminal.value,
                "reason": state.terminal_reason, "state_hash": sha256(state), "path": state.path,
                "usage": state.usage.model_dump(), "snapshots": snapshots, "spans": spans,
                "state": state.model_dump(mode="json")}

    # ------------------------------------------------------------ specialist 1
    def _extract(self, state: ClaimState, meter: Meter, external, spans, intake) -> None:
        sub = state.submission
        previous = state.extracted
        pass_no = previous.pass_number + 1 if previous else 1
        meter.reserve(0.0002, 150)
        fields = [Field_(name="loss_date", value=sub.loss_date.isoformat(), confidence=1.0),
                  Field_(name="state", value=sub.state.upper(), confidence=1.0),
                  Field_(name="coverage", value=sub.policy.coverage, confidence=1.0)]
        fault, missing = sub.insured_fault_pct, []
        if fault is None and pass_no > 1:  # targeted rework: mine the narrative documents
            for i, doc in enumerate(sub.documents):
                m = re.search(r"(?i)insured\s+(?:driver\s+)?fault\D{0,12}?(\d{1,3})\s*%", doc.text)
                if m and int(m.group(1)) <= 100:
                    fault = int(m.group(1))
                    fields.append(Field_(name="insured_fault_pct", value=str(fault), confidence=0.8,
                                         provenance=Provenance(document=f"{i}:{doc.kind}", start=m.start(), end=m.end())))
                    break
        if fault is None:
            missing.append("insured_fault_pct")
        if not sub.photos:
            missing.append("photos")
        state.extracted = ExtractedClaimContract(
            claim_id=state.claim_id, fields=fields, insured_fault_pct=fault, missing=missing,
            injection_flags=previous.injection_flags if previous else intake["flags"],
            pii_tokens=previous.pii_tokens if previous else intake["pii"], pass_number=pass_no)
        state.next_node = "investigator" if not state.investigation else "adjudicator"

    # ------------------------------------------------------------ specialist 2
    def _investigate(self, state: ClaimState, meter: Meter, external, spans, intake) -> None:
        sub = state.submission
        pass_no = state.investigation.pass_number + 1 if state.investigation else 1
        coverage = sub.policy.coverage.replace("_", " ")
        queries = [(f"{coverage} coverage pays", 1), ("policy period effective expiry loss date", 1),
                   ("deductible subtracted from allowed loss", 1),
                   (f"maximum reasonable body labor rate in {sub.state.upper()}", 1)]
        if sub.policy.vehicle_age_years > 5:
            queries.append(("depreciation replacement parts older vehicle", 1))
        citations: dict[str, Citation] = {}
        with telemetry.span("rag.retrieve", spans):
            for query, k in queries:
                meter.reserve(RETRIEVAL_COST_USD)
                hits = external("rag", lambda: self.retriever.search(query, k))
                for h in hits:
                    first = h["body"].split(". ")[0]
                    ok = external("entail", lambda: self.retriever.entails(first, h["chunk_id"]))
                    if ok:
                        citations[h["chunk_id"]] = Citation(chunk_id=h["chunk_id"], source=h["source"],
                                                            quote=h["body"], score=h["score"], entailed=True)
        cap_id = f"LR-{sub.state.upper()}" if f"LR-{sub.state.upper()}" in citations else "LR-DEFAULT"
        if cap_id not in citations:
            hit = external("rag", lambda: self.retriever.search("default body labor rate for any other state", 1))[0]
            citations[hit["chunk_id"]] = Citation(chunk_id=hit["chunk_id"], source=hit["source"], quote=hit["body"],
                                                  score=hit["score"], entailed=True)
            cap_id = hit["chunk_id"]
        found = re.search(r"is (\d+) USD per hour", citations[cap_id].quote)
        labor_cap = Decimal(found.group(1)) if found else Decimal("0")

        panels: list[PanelFinding] = []
        with telemetry.span("vision.gradcam", spans, images=len(sub.photos)):
            for photo in sub.photos:
                meter.reserve(VISION_COST_USD)
                payload = photo.model_dump(mode="json")

                def analyse():
                    r = self.vision.analyse(payload)
                    cam_key = sha256([r["phash"], r["overlay_png"]])[:24]
                    self.store.save_gradcam(state.tenant_id, cam_key, r.pop("overlay_png"))
                    self.store.save_gradcam(state.tenant_id, cam_key + "-src", r.pop("original_png"))
                    return {**r, "gradcam_key": cam_key}

                r = external("vision", analyse)
                panels.append(PanelFinding(panel=photo.panel, view=photo.view, **r))

        with telemetry.span("graph.fraud", spans):
            def graph():
                entities = {"phone": [sub.claimant.phone], "address": [sub.claimant.address],
                            "repair_shop": [sub.repair_shop], "witness": sub.witnesses, "vin": [sub.vin],
                            "plate": [sub.plate], "photo": [p.phash for p in panels]}
                return signals.fraud_signals(self.store, state.tenant_id, state.claim_id, entities)

            fraud = external("fraud", graph)
        for p in panels:
            fraud += [f"image:{flag}:{p.panel}" for flag in p.forensic_flags]
        dumped = [p.model_dump() for p in panels]
        zones, structural = signals.fuse_zones(dumped, sub.telematics)
        photographed = {p.panel for p in panels}
        fault = state.extracted.insured_fault_pct
        subrogation = ([f"third party share {100 - fault}%: recovery opportunity (AP-SUB-1)"]
                       if fault is not None and fault < 100 and sub.policy.coverage == "collision" else [])
        state.investigation = InvestigationReportContract(
            claim_id=state.claim_id, citations=list(citations.values()), panels=panels,
            unsupported_panels=sorted({i.panel for i in sub.invoice} - photographed), fraud_signals=fraud,
            subrogation_signals=subrogation, telematics_flags=signals.telematics_flags(sub.telematics, dumped),
            spatial_zones=zones, structural_review=structural, labor_rate_cap=labor_cap, pass_number=pass_no)
        state.next_node = "adjudicator"

    # ------------------------------------------------------------ specialist 3
    def _rework_needed(self, state: ClaimState) -> ReworkDirective | None:
        cycle = state.usage.rework_cycles + 1
        done = {(r.target, r.reason) for r in state.rework}
        wanted = []
        if (state.submission.policy.coverage == "property_damage_liability"
                and state.extracted.insured_fault_pct is None):
            wanted.append(("extractor", "insured fault share missing", ["search police report for fault allocation"]))
        if state.investigation.unsupported_panels:
            wanted.append(("investigator", "invoiced panels lack evidence",
                           [f"verify evidence for {p}" for p in state.investigation.unsupported_panels]))
        for target, reason, tasks in wanted:
            if (target, reason) not in done:
                return ReworkDirective(target=target, reason=reason, tasks=tasks, cycle=cycle)
        return None

    def _adjudicate(self, state: ClaimState, meter: Meter, external, spans, intake) -> None:
        sub, inv = state.submission, state.investigation
        directive = self._rework_needed(state)
        if directive and state.usage.rework_cycles < state.limits["max_rework_cycles"]:
            meter.reserve(0.0002, 100)
            state.usage.rework_cycles += 1
            state.rework = state.rework + [directive]
            telemetry.REWORKS.inc()
            state.next_node = directive.target
            return
        severity: dict[str, str] = {}
        for p in inv.panels:
            if signals.RANK[p.severity] >= signals.RANK.get(severity.get(p.panel, "none"), 0):
                severity[p.panel] = p.severity
        with telemetry.span("rules.symbolic", spans):
            result = rules.adjudicate(sub, labor_cap=inv.labor_rate_cap, severity_by_panel=severity,
                                      insured_fault_pct=state.extracted.insured_fault_pct)
        risk = min(100, 25 * len(inv.fraud_signals) + 20 * len(inv.telematics_flags)
                   + 30 * len(state.extracted.injection_flags[:1]) + 20 * bool(inv.unsupported_panels)
                   + 15 * any("damage ceiling" in n for line in result["lines"] for n in line.notes)
                   + 10 * inv.structural_review)
        confidence = round(min([p.confidence for p in inv.panels] or [0.3]) * (0.7 if state.extracted.missing else 1.0), 4)
        cites = [c.chunk_id for c in inv.citations]
        facts = (f"Decision {result['decision']}. Payable {result['payable']} USD. Subtotal {result['subtotal']}. "
                 f"Deductible {result['deductible_applied']}. Risk {risk}. Signals: "
                 f"{', '.join(inv.fraud_signals + inv.telematics_flags) or 'none'}. Citations: {', '.join(cites)}.")
        with telemetry.span("llm.narrative", spans):
            narrative = external("llm", lambda: self.router.complete(
                state.tenant_id, facts, meter, complex_case=risk >= 40, fallback=facts))
        state.adjudication = AdjudicationRecommendationContract(
            claim_id=state.claim_id, citations=cites, risk_score=risk, confidence=confidence,
            confidence_interval=[round(max(0, confidence - .08), 4), round(min(1, confidence + .08), 4)],
            narrative=narrative["text"], **result)
        state.next_node = None
        clean_denial = result["decision"] == "DENY" and risk < 50 and any("policy period" in r for r in result["rationale"])
        if clean_denial:
            state.terminal, state.terminal_reason = Terminal.REJECTED_DENIED, "loss outside policy period"
        else:
            state.terminal, state.terminal_reason = Terminal.ESCALATED_HITL, "awaiting signed human decision"

    # ------------------------------------------------------------ HITL gate
    def _latest(self, tenant: str, claim_id: str) -> tuple[dict, ClaimState]:
        record = self.store.claim(tenant, claim_id)
        if not record:
            raise KeyError(claim_id)
        snap = self.store.snapshot(tenant, record["latest_snapshot"])
        state = load_state(snap["state"])
        if sha256(snap["state"]) != snap["state_hash"]:
            raise SecurityViolation("snapshot hash mismatch: stored state was altered")
        return snap, state

    def decide(self, tenant: str, claim_id: str, *, approver_id: str, role: Role, decision: str,
               snapshot_id: str, state_hash: str, rationale: str) -> HitlDecisionContract:
        with self.infra.lock(f"{tenant}:{claim_id}"):
            snap, state = self._latest(tenant, claim_id)
            if snapshot_id != snap["snapshot_id"] or state_hash != snap["state_hash"]:
                raise SecurityViolation("decision must bind to the latest snapshot and its hash")
            if state.terminal != Terminal.ESCALATED_HITL or not state.adjudication:
                raise SecurityViolation(f"claim in {state.terminal.value} is not awaiting approval")
            amount = state.adjudication.payable
            if decision == "APPROVE" and amount <= 0:
                raise SecurityViolation("nothing payable to approve")
            authorise_decision(role, amount, state.adjudication.risk_score, decision)
            if self.store.decision(tenant, claim_id, snapshot_id):
                raise SecurityViolation("a decision already exists for this snapshot")
            record = sign_decision(HitlDecisionContract(
                claim_id=claim_id, tenant_id=tenant, snapshot_id=snapshot_id, sha256_state_hash=state_hash,
                approver_id=approver_id, rbac_role=role, decision=decision, amount=amount, timestamp=now(),
                rationale=sanitise(rationale)[0]), self.s.signing_key)
            self.store.save_decision(record)
            self.store.audit(tenant, claim_id, "HITL", record.model_dump(mode="json"))
            return record

    def _authorised(self, tenant: str, claim_id: str) -> tuple[dict, HitlDecisionContract]:
        snap, _ = self._latest(tenant, claim_id)
        record = self.store.decision(tenant, claim_id, snap["snapshot_id"])
        if record is None:
            raise SecurityViolation("no persisted human decision for the current snapshot")
        if not verify_decision(record, self.s.signing_key):
            raise SecurityViolation("human decision signature is invalid")
        if record.sha256_state_hash != snap["state_hash"] or record.tenant_id != tenant or record.claim_id != claim_id:
            raise SecurityViolation("human decision does not match this state")
        return snap, record

    def terminal_status(self, tenant: str, claim_id: str) -> str:
        snap, state = self._latest(tenant, claim_id)
        record = self.store.decision(tenant, claim_id, snap["snapshot_id"])
        if record and verify_decision(record, self.s.signing_key):
            return (Terminal.APPROVED_FOR_PAYOUT if record.decision == "APPROVE" else Terminal.REJECTED_DENIED).value
        return state.terminal.value

    def payout(self, tenant: str, claim_id: str, idempotency_key: str) -> dict:
        """The only path to a payment instruction. Exactly once per claim."""
        if not 8 <= len(idempotency_key) <= 128:
            raise ValueError("idempotency key must be 8-128 characters")
        with self.infra.lock(f"{tenant}:{claim_id}"):
            snap, record = self._authorised(tenant, claim_id)
            if record.decision != "APPROVE":
                raise SecurityViolation("claim was rejected by the human reviewer")
            key = sha256([tenant, claim_id, idempotency_key])
            created = self.store.insert_payout(key, tenant, claim_id, snap["snapshot_id"], str(record.amount))
            paid = self.store.payout(tenant, claim_id)
            if not paid or (not created and paid["idempotency_key"] != key):
                raise SecurityViolation("claim already has a payment instruction under a different key")
            if created:
                self.store.audit(tenant, claim_id, "PAYOUT_INSTRUCTION", {
                    "amount": str(record.amount), "snapshot_id": snap["snapshot_id"], "idempotency_key": key})
            return {**paid, "duplicate": not created}

    # ------------------------------------------------------------ replay / sandbox / audit
    def replay(self, tenant: str, snapshot_id: str, mode: str = "recorded") -> dict:
        snap = self.store.snapshot(tenant, snapshot_id)
        if not snap:
            raise KeyError(snapshot_id)
        chain = self.store.q("SELECT snapshot_id, node, state_hash, tape FROM snapshots WHERE tenant_id=? AND "
                             "run_id=? ORDER BY seq", (tenant, snap["run_id"]))
        original_hash = chain[-1][2]
        final_tape = json.loads(chain[-1][3])
        state = load_state(snap["state"])
        intake = _intake_facts(self.store, tenant, state.claim_id, snap["run_id"])
        if mode not in ("recorded", "live"):
            raise ValueError("mode must be recorded or live")
        recorded = mode == "recorded"
        if state.next_node is None:
            result = {"state_hash": sha256(state), "terminal": state.terminal.value, "path": state.path}
        else:
            result = self._run(state, f"replay-{uuid.uuid4().hex[:8]}", intake=intake,
                               tape=final_tape if recorded else None, start_seq=1, persist=False,
                               recorded=recorded, offset=len(snap["tape"]) if recorded else 0)
        return {"mode": mode, "from_snapshot": snapshot_id, "original_hash": original_hash,
                "replayed_hash": result["state_hash"], "match": result["state_hash"] == original_hash,
                "terminal": result["terminal"], "path": result["path"]}

    def what_if(self, tenant: str, claim_id: str, changes: dict) -> dict:
        """Read-only: re-runs only the symbolic engine on a copy of the saved state."""
        allowed = {"deductible", "limit", "insured_fault_pct", "coverage", "endorsements"}
        if set(changes) - allowed:
            raise ValueError(f"only {sorted(allowed)} may be changed")
        _, state = self._latest(tenant, claim_id)
        if not state.investigation:
            raise ValueError("claim has no investigation to simulate")
        data = state.submission.model_dump(mode="json")
        for key in allowed - {"insured_fault_pct"}:
            if key in changes:
                data["policy"][key] = changes[key]
        sub = ClaimSubmission.model_validate(data)
        fault = changes.get("insured_fault_pct", state.extracted.insured_fault_pct)
        if fault is not None and not 0 <= int(fault) <= 100:
            raise ValueError("insured_fault_pct must be 0-100")
        severity = {p.panel: p.severity for p in state.investigation.panels}
        r = rules.adjudicate(sub, labor_cap=state.investigation.labor_rate_cap, severity_by_panel=severity,
                             insured_fault_pct=None if fault is None else int(fault))
        return {"simulation": True, "decision": r["decision"], "payable": str(r["payable"]),
                "subrogation_recoverable": str(r["subrogation_recoverable"]),
                "baseline_payable": str(state.adjudication.payable) if state.adjudication else None,
                "rationale": r["rationale"]}

    def audit_packet(self, tenant: str, claim_id: str) -> dict:
        snap, state = self._latest(tenant, claim_id)
        record = self.store.decision(tenant, claim_id, snap["snapshot_id"])
        body = {
            "claim_id": claim_id, "tenant_id": tenant, "status": self.terminal_status(tenant, claim_id),
            "state": snap["state"], "state_hash": snap["state_hash"],
            "snapshots": self.store.snapshots(tenant, claim_id), "audit_trail": self.store.audit_trail(tenant, claim_id),
            "audit_chain_valid": self.store.verify_chain(tenant, claim_id),
            "hitl_decision": record.model_dump(mode="json") if record else None,
            "payout": self.store.payout(tenant, claim_id),
            "gradcam_png_b64": {p.gradcam_key: self.store.gradcam(tenant, p.gradcam_key)
                                for p in (state.investigation.panels if state.investigation else [])},
        }
        digest = sha256(body)
        return {**body, "packet_sha256": digest, "packet_signature": hmac_hex(self.s.signing_key, "packet|" + digest)}

    def audit_markdown(self, tenant: str, claim_id: str) -> str:
        p = self.audit_packet(tenant, claim_id)
        a = p["state"].get("adjudication") or {}
        out = [f"# Audit packet {claim_id}", f"Status: **{p['status']}**  ", f"State hash: `{p['state_hash']}`  ",
               f"Packet hash: `{p['packet_sha256']}`  ", f"Audit chain valid: {p['audit_chain_valid']}", "",
               "## Path", " -> ".join(p["state"]["path"]), "", "## Symbolic breakdown",
               "| Panel | Claimed | Allowed | Notes |", "|---|---|---|---|"]
        out += [f"| {l['panel']} | {l['claimed']} | {l['allowed']} | {'; '.join(l['notes'])} |" for l in a.get("lines", [])]
        out += [f"\nPayable: **{a.get('payable', 'n/a')}**", "", "## Citations"]
        out += [f"- **{c['chunk_id']}** ({c['source']}): {c['quote']}"
                for c in (p["state"].get("investigation") or {}).get("citations", [])]
        out += ["", "## Grad-CAM heatmaps"]
        out += [f"![Grad-CAM heatmap {k}](data:image/png;base64,{v})" for k, v in p["gradcam_png_b64"].items()]
        h = p["hitl_decision"]
        out += ["", "## Human decision",
                f"{h['decision']} by {h['approver_id']} ({h['rbac_role']}) at {h['timestamp']}: {h['rationale']}  \n"
                f"Signature `{h['signature']}`" if h else "No decision recorded."]
        return "\n".join(out) + "\n"


def _intake_facts(store, tenant: str, claim_id: str, run_id: str) -> dict:
    for entry in store.audit_trail(tenant, claim_id):
        if entry["event"] == "INTAKE" and entry["payload"]["run_id"] == run_id:
            return {"flags": entry["payload"]["injection_flags"], "pii": entry["payload"]["pii_replacements"]}
    raise SecurityViolation("intake record missing for run")

