"""Versioned Pydantic v2 contracts. Nothing but these objects crosses a node boundary."""
from __future__ import annotations

import hashlib
import json
from datetime import date
from decimal import Decimal
from enum import Enum
from typing import Annotated, Any, Callable, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

SCHEMA_VERSION = "2.0"


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)
    schema_version: str = SCHEMA_VERSION


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Terminal(str, Enum):
    APPROVED_FOR_PAYOUT = "APPROVED_FOR_PAYOUT"
    ESCALATED_HITL = "ESCALATED_HITL"
    REJECTED_DENIED = "REJECTED_DENIED"
    BUDGET_EXCEEDED = "BUDGET_EXCEEDED"
    MAX_STEPS_REACHED = "MAX_STEPS_REACHED"
    TIMEOUT_ESCALATED = "TIMEOUT_ESCALATED"
    QUARANTINED_DLQ = "QUARANTINED_DLQ"


class Role(str, Enum):
    ADJUSTER = "ADJUSTER"
    SENIOR_APPROVER = "SENIOR_APPROVER"
    FRAUD_INVESTIGATOR = "FRAUD_INVESTIGATOR"
    AUDITOR = "AUDITOR"


# ---------------------------------------------------------------- intake
Money = Decimal
Slug = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_\-]{1,40}$")]
ID = Field(min_length=3, max_length=64, pattern=r"^[A-Za-z0-9_\-]+$")


class Claimant(Strict):
    name: str = Field(max_length=120)
    phone: str = Field(default="", max_length=40)
    address: str = Field(default="", max_length=240)


class Policy(Strict):
    policy_number: str = Field(max_length=40)
    effective: date
    expires: date
    coverage: Literal["collision", "comprehensive", "property_damage_liability"]
    deductible: Money = Field(ge=0, le=100_000)
    limit: Money = Field(gt=0, le=10_000_000)
    vehicle_acv: Money = Field(gt=0, le=10_000_000)
    vehicle_age_years: int = Field(ge=0, le=60)
    endorsements: list[Slug] = Field(default_factory=list, max_length=10)


class InvoiceLine(Strict):
    panel: Slug
    description: str = Field(max_length=200)
    parts: Money = Field(ge=0, le=1_000_000)
    labor_hours: Decimal = Field(ge=0, le=500)
    labor_rate: Money = Field(ge=0, le=2_000)


class Document(Strict):
    kind: Literal["fnol", "police_report", "repair_invoice", "note"]
    text: str = Field(max_length=20_000)


class Photo(Strict):
    view: Slug
    panel: Slug
    png_b64: Optional[str] = Field(default=None, max_length=4_000_000)
    synthetic: Optional[dict[str, Any]] = None


class Telematics(Strict):
    peak_g: float = Field(ge=0, le=200)
    speed_kph: float = Field(ge=0, le=400)
    airbag_deployed: bool = False
    impact_direction: Literal["front", "rear", "left", "right", "none"] = "none"


class ClaimSubmission(Contract):
    claim_id: str = ID
    tenant_id: str = ID
    state: str = Field(min_length=2, max_length=2)
    loss_date: date
    claimant: Claimant
    policy: Policy
    vin: str = Field(default="", max_length=24)
    plate: str = Field(default="", max_length=24)
    repair_shop: str = Field(default="", max_length=120)
    witnesses: list[str] = Field(default_factory=list, max_length=10)
    insured_fault_pct: Optional[int] = Field(default=None, ge=0, le=100)
    documents: list[Document] = Field(default_factory=list, max_length=10)
    invoice: list[InvoiceLine] = Field(min_length=1, max_length=60)
    photos: list[Photo] = Field(default_factory=list, max_length=8)
    telematics: Optional[Telematics] = None


# ---------------------------------------------------------------- node outputs
class Provenance(Strict):
    document: str
    start: int
    end: int


class Field_(Strict):
    name: str
    value: str
    confidence: float = Field(ge=0, le=1)
    provenance: Optional[Provenance] = None


class ExtractedClaimContract(Contract):
    claim_id: str
    fields: list[Field_]
    insured_fault_pct: Optional[int] = None
    missing: list[str] = Field(default_factory=list)
    injection_flags: list[str] = Field(default_factory=list)
    pii_tokens: int = 0
    pass_number: int = 1


class Citation(Strict):
    chunk_id: str
    source: str
    quote: str
    score: float
    entailed: bool


class PanelFinding(Strict):
    panel: str
    view: str
    severity: Literal["none", "minor", "moderate", "severe"]
    confidence: float
    bbox: list[int]
    gradcam_key: str
    phash: str
    forensic_flags: list[str] = Field(default_factory=list)


class InvestigationReportContract(Contract):
    claim_id: str
    citations: list[Citation]
    panels: list[PanelFinding]
    unsupported_panels: list[str] = Field(default_factory=list)
    fraud_signals: list[str] = Field(default_factory=list)
    subrogation_signals: list[str] = Field(default_factory=list)
    telematics_flags: list[str] = Field(default_factory=list)
    spatial_zones: dict[str, float] = Field(default_factory=dict)
    structural_review: bool = False
    labor_rate_cap: Money = Decimal("0")
    pass_number: int = 1


class ReworkDirective(Contract):
    target: Literal["extractor", "investigator"]
    reason: str
    tasks: list[str]
    cycle: int


class LineResult(Strict):
    panel: str
    claimed: Money
    allowed: Money
    depreciation: Money
    notes: list[str]


class AdjudicationRecommendationContract(Contract):
    claim_id: str
    decision: Literal["PAY", "DENY", "REFER"]
    lines: list[LineResult]
    subtotal: Money
    deductible_applied: Money
    liability_factor: Decimal
    payable: Money
    subrogation_recoverable: Money
    total_loss: bool
    rationale: list[str]
    citations: list[str]
    risk_score: int = Field(ge=0, le=100)
    confidence: float
    confidence_interval: list[float]
    narrative: str = ""


class HitlDecisionContract(Contract):
    claim_id: str
    tenant_id: str
    snapshot_id: str
    sha256_state_hash: str
    approver_id: str
    rbac_role: Role
    decision: Literal["APPROVE", "REJECT"]
    amount: Money
    timestamp: str
    rationale: str = Field(min_length=10, max_length=2000)
    signature: str = ""


class Usage(Strict):
    steps: int = 0
    tokens: int = 0
    cost_usd: float = 0.0
    rework_cycles: int = 0


class ClaimState(Contract):
    claim_id: str
    tenant_id: str
    submission: ClaimSubmission  # already PII-tokenised and sanitised
    limits: dict[str, float]
    extracted: Optional[ExtractedClaimContract] = None
    investigation: Optional[InvestigationReportContract] = None
    adjudication: Optional[AdjudicationRecommendationContract] = None
    rework: list[ReworkDirective] = Field(default_factory=list)
    path: list[str] = Field(default_factory=list)
    usage: Usage = Field(default_factory=Usage)
    next_node: Optional[str] = "extractor"
    terminal: Optional[Terminal] = None
    terminal_reason: str = ""


# ---------------------------------------------------------------- hashing / upcasting
def canonical(obj: Any) -> str:
    if isinstance(obj, BaseModel):
        obj = obj.model_dump(mode="json")
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)


def sha256(obj: Any) -> str:
    return hashlib.sha256(canonical(obj).encode()).hexdigest()


def _v1_to_v2(snapshot: dict) -> dict:
    """1.0 snapshots predate terminal_reason and rework tracking."""
    snapshot = json.loads(json.dumps(snapshot))
    snapshot.setdefault("terminal_reason", "")
    snapshot.setdefault("rework", [])
    snapshot.get("usage", {}).setdefault("rework_cycles", 0)

    def bump(node: Any) -> None:
        if isinstance(node, dict):
            if node.get("schema_version") == "1.0":
                node["schema_version"] = "2.0"
            for child in node.values():
                bump(child)
        elif isinstance(node, list):
            for child in node:
                bump(child)

    bump(snapshot)
    return snapshot


UPCASTERS: dict[str, Callable[[dict], dict]] = {"1.0": _v1_to_v2}


def load_state(data: dict) -> ClaimState:
    version = data.get("schema_version", "1.0")
    while version != SCHEMA_VERSION:
        if version not in UPCASTERS:
            raise ValueError(f"no upcaster for schema_version {version!r}")
        data = UPCASTERS[version](data)
        version = data["schema_version"]
    return ClaimState.model_validate(data)
