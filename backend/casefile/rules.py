"""Symbolic adjudication. All currency arithmetic is Decimal; no model output is consulted."""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from .schemas import ClaimSubmission, LineResult

CENT = Decimal("0.01")
SEVERITY_CAP = {"none": Decimal("300"), "minor": Decimal("900"), "moderate": Decimal("2500"), "severe": Decimal("20000")}


def money(x) -> Decimal:
    return Decimal(x).quantize(CENT, rounding=ROUND_HALF_UP)


def depreciation_rate(age: int, endorsements: list[str]) -> Decimal:
    if "OEM_PARTS" in endorsements or age <= 5:
        return Decimal("0")
    return min(Decimal("0.40"), Decimal("0.05") * (age - 5))


def adjudicate(sub: ClaimSubmission, *, labor_cap: Decimal, severity_by_panel: dict[str, str],
               insured_fault_pct: int | None) -> dict:
    pol = sub.policy
    rationale: list[str] = []
    in_period = pol.effective <= sub.loss_date <= pol.expires
    rate = depreciation_rate(pol.vehicle_age_years, pol.endorsements)
    lines, subtotal = [], Decimal("0")
    for item in sub.invoice:
        notes = []
        hourly = item.labor_rate
        if labor_cap and hourly > labor_cap:
            hourly = labor_cap
            notes.append(f"labor rate capped at {money(labor_cap)}")
        claimed = money(item.parts + item.labor_hours * item.labor_rate)
        dep = money(item.parts * rate)
        allowed = money(item.parts - dep + item.labor_hours * hourly)
        severity = severity_by_panel.get(item.panel)
        if severity is None:
            allowed, dep = Decimal("0.00"), Decimal("0.00")
            notes.append("held: no photo evidence for this panel")
        elif allowed > SEVERITY_CAP[severity]:
            allowed = money(SEVERITY_CAP[severity])
            notes.append(f"limited to {severity} damage ceiling")
        lines.append(LineResult(panel=item.panel, claimed=claimed, allowed=allowed, depreciation=dep, notes=notes))
        subtotal += allowed

    total_loss = subtotal >= money(pol.vehicle_acv * Decimal("0.75"))
    base = min(subtotal, pol.vehicle_acv) if total_loss else subtotal
    deductible = min(pol.deductible, base)
    after = base - deductible

    factor, recoverable = Decimal("1"), Decimal("0")
    needs_fault = pol.coverage == "property_damage_liability"
    if needs_fault:
        factor = Decimal(insured_fault_pct) / 100 if insured_fault_pct is not None else Decimal("0")
        rationale.append(f"comparative negligence: insured share {factor}" if insured_fault_pct is not None
                         else "insured fault share unknown: nothing payable until established")
    payable = money(min(after * factor, pol.limit))
    if pol.coverage == "collision" and insured_fault_pct is not None:
        recoverable = money(payable * (100 - insured_fault_pct) / 100)

    if not in_period:
        decision, payable, recoverable = "DENY", Decimal("0.00"), Decimal("0.00")
        rationale.append("loss date is outside the policy period (AP-PER-1)")
    elif needs_fault and insured_fault_pct is None:
        decision = "REFER"
    elif payable <= 0:
        decision = "DENY" if all(line.allowed > 0 for line in lines) else "REFER"
        rationale.append("allowed loss does not exceed the deductible or liability share")
    elif any(line.allowed == 0 for line in lines):
        decision = "REFER"
    else:
        decision = "PAY"
    if total_loss:
        rationale.append("total loss threshold reached (AP-TL-1)")
    return dict(decision=decision, lines=lines, subtotal=money(subtotal), deductible_applied=money(deductible),
                liability_factor=factor, payable=payable, subrogation_recoverable=recoverable,
                total_loss=total_loss, rationale=rationale)
