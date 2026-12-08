"""Run the 39-scenario suite end to end; write traces, a cost chart and website data."""
from __future__ import annotations

import json
import os
import statistics
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from casefile.config import Settings  # noqa: E402
from casefile.engine import Casefile  # noqa: E402
from casefile.router import Router  # noqa: E402
from casefile.synth import scenario_suite  # noqa: E402


def chart(rows: list[dict], ceiling: float) -> str:
    top = max([r["cost"] for r in rows] + [0.004])
    bars = "".join(
        f'<rect x="{40 + i * 18}" y="{200 - r["cost"] / top * 170:.1f}" width="12" height="{r["cost"] / top * 170:.1f}" '
        f'fill="#c9a45c"><title>{r["claim_id"]}: ${r["cost"]:.4f}</title></rect>' for i, r in enumerate(rows))
    width = 60 + 18 * len(rows)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} 240" role="img" '
            f'aria-label="Metered cost per claim"><rect width="100%" height="100%" fill="#0b0b10"/>'
            f'<text x="40" y="18" fill="#eee" font-family="sans-serif" font-size="12">Metered cost per claim, USD '
            f'(bar max ${top:.4f}; ceiling ${ceiling:.2f})</text>{bars}<line x1="36" y1="200" x2="{width - 10}" y2="200" '
            f'stroke="#666"/></svg>')


def main() -> int:
    out = ROOT / "reports"
    out.mkdir(exist_ok=True)
    settings = Settings(database_url=os.getenv("SIM_DATABASE_URL", "sqlite:///:memory:"), redis_url=os.getenv("SIM_REDIS_URL", ""))
    app = Casefile(settings)
    app.router = Router(app.infra, providers=[])  # deterministic, offline
    rows, runs, images = [], [], {}
    for name, claim, limits in scenario_suite():
        r = app.submit(claim, tenant=claim["tenant_id"], limits=limits)
        if r["terminal"] == "QUARANTINED_DLQ":
            rows.append({"name": name, "claim_id": claim["claim_id"], "terminal": r["terminal"], "path": [], "cost": 0.0})
            runs.append({"name": name, "claim_id": claim["claim_id"], "terminal": r["terminal"], "reason": r["reason"]})
            continue
        first = r["snapshots"][0]["snapshot_id"]
        replay = app.replay(claim["tenant_id"], first)
        state = r["state"]
        rows.append({"name": name, "claim_id": r["claim_id"], "terminal": r["terminal"], "path": r["path"],
                     "cost": r["usage"]["cost_usd"], "steps": r["usage"]["steps"], "replay_match": replay["match"],
                     "state_hash": r["state_hash"], "spans": r["spans"]})
        for p in (state["investigation"] or {}).get("panels", []):
            for key in (p["gradcam_key"], p["gradcam_key"] + "-src"):
                images[key] = app.store.gradcam(claim["tenant_id"], key)
        runs.append({
            "name": name, "claim_id": r["claim_id"], "terminal": r["terminal"], "reason": r["reason"],
            "path": r["path"], "usage": r["usage"], "limits": state["limits"], "state_hash": r["state_hash"],
            "replay_match": replay["match"], "snapshots": r["snapshots"],
            "spans": [{"name": s["name"], "ms": s["ms"]} for s in r["spans"]],
            "policy": {k: state["submission"]["policy"][k] for k in
                       ("coverage", "deductible", "limit", "vehicle_acv", "vehicle_age_years", "endorsements",
                        "effective", "expires")},
            "loss_date": state["submission"]["loss_date"], "invoice": state["submission"]["invoice"],
            "documents": state["submission"]["documents"], "extracted": state["extracted"],
            "investigation": state["investigation"], "adjudication": state["adjudication"], "rework": state["rework"]})

    terminals = Counter(r["terminal"] for r in rows)
    costs = [r["cost"] for r in rows if r["cost"]]
    millis = sorted(sum(s["ms"] for s in r.get("spans", []) if s["name"].startswith("node.")) for r in rows if r.get("spans"))
    summary = {"runs": len(rows), "terminals": dict(terminals),
               "replays_checked": sum("replay_match" in r for r in rows),
               "replays_matched": sum(bool(r.get("replay_match")) for r in rows),
               "mean_cost_usd": round(statistics.mean(costs), 6), "max_cost_usd": max(costs),
               "reworked": sum(r["path"].count("adjudicator") > 1 for r in rows),
               "node_ms_p50": round(millis[len(millis) // 2], 1), "node_ms_p95": round(millis[int(len(millis) * .95)], 1),
               "vision": json.loads((ROOT / "models" / "metrics.json").read_text())}
    (out / "runs.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    (out / "summary.json").write_text(json.dumps(summary, indent=2))
    (out / "cost_per_claim.svg").write_text(chart(rows, settings.limits.max_budget_usd))
    web = ROOT / "web" / "data"
    web.mkdir(parents=True, exist_ok=True)
    (web / "runs.json").write_text(json.dumps({"summary": summary, "runs": runs}, separators=(",", ":")))
    (web / "images.json").write_text(json.dumps(images, separators=(",", ":")))
    for r in rows:
        print(f"{r['claim_id']}  {r['terminal']:<18} {' > '.join(r['path']):<62} {r['name']}")
    print(json.dumps({k: v for k, v in summary.items() if k != "vision"}))
    return 0 if summary["replays_checked"] == summary["replays_matched"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
