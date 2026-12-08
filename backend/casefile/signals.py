"""Telematics correlation, multi-view spatial fusion and the entity fraud graph."""
from __future__ import annotations

import csv
import io
import math
import re

RANK = {"none": 0, "minor": 1, "moderate": 2, "severe": 3}


def telematics_flags(telematics, panels: list[dict]) -> list[str]:
    if telematics is None:
        return []
    flags = []
    worst = max((RANK[p["severity"]] for p in panels), default=0)
    if worst >= 3 and telematics.peak_g < 4:
        flags.append("severe_visual_damage_but_low_g_force")
    if telematics.airbag_deployed and telematics.peak_g < 8:
        flags.append("airbag_deployed_below_expected_g")
    if telematics.peak_g > 20 and worst <= 1:
        flags.append("high_g_force_but_little_visible_damage")
    views = {p["view"] for p in panels if RANK[p["severity"]] >= 2}
    if views and telematics.impact_direction != "none" and telematics.impact_direction not in views:
        flags.append("impact_direction_mismatch")
    return flags


def fuse_zones(panels: list[dict], telematics) -> tuple[dict[str, float], bool]:
    """Confidence-weighted severity per side; flags possible hidden structural damage."""
    zones: dict[str, float] = {}
    for p in panels:
        score = RANK[p["severity"]] / 3 * p["confidence"]
        zones[p["view"]] = round(max(zones.get(p["view"], 0.0), score), 3)
    hard_hit = telematics is not None and telematics.peak_g >= 20
    structural = any(v >= 0.75 for v in zones.values()) and (hard_hit or sum(v >= .5 for v in zones.values()) >= 2)
    return zones, structural


def fraud_signals(store, tenant: str, claim_id: str, entities: dict[str, list[str]]) -> list[str]:
    signals = []
    for kind, values in entities.items():
        for value in values:
            value = re.sub(r"\s+", " ", value.strip().lower())
            if not value:
                continue
            others = store.link(tenant, claim_id, kind, value)
            # only earlier claim ids count, so re-running a claim gives the same answer
            others = [o for o in others if o < claim_id]
            if others:
                signals.append(f"shared_{kind}:{','.join(others[:5])}")
    return sorted(set(signals))


def parse_obd_csv(text: str) -> dict:
    """Turn a crash log into telematics fields.

    Columns: time_ms, speed_kph, accel_x_g, accel_y_g, airbag (0/1).
    Axis convention: negative x = front impact, positive x = rear, positive y = left, negative y = right.
    """
    if len(text) > 500_000:
        raise ValueError("log too large")
    rows = []
    try:
        for r in csv.DictReader(io.StringIO(text.strip())):
            row = (float(r["time_ms"]), float(r["speed_kph"]), float(r["accel_x_g"]), float(r["accel_y_g"]),
                   int(r["airbag"]))
            if not all(math.isfinite(v) for v in row):
                raise ValueError("non-finite value")
            rows.append(row)
    except (KeyError, TypeError) as exc:
        raise ValueError(f"bad or missing column: {exc}") from exc
    if not rows:
        raise ValueError("log has no samples")
    rows.sort()
    peak = max(range(len(rows)), key=lambda i: math.hypot(rows[i][2], rows[i][3]))
    _, _, x, y, _ = rows[peak]
    g = math.hypot(x, y)
    if g < 1.0:
        direction = "none"
    elif abs(x) >= abs(y):
        direction = "front" if x < 0 else "rear"
    else:
        direction = "left" if y > 0 else "right"
    return {"peak_g": round(g, 2), "speed_kph": round(rows[max(0, peak - 1)][1], 1),
            "airbag_deployed": any(r[4] for r in rows), "impact_direction": direction}
