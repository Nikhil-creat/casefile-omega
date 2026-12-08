"""The browser what-if calculator must agree with the Python rules engine."""
import json
import random
import shutil
import subprocess
from decimal import Decimal
from pathlib import Path

import pytest

from casefile import rules
from casefile.schemas import ClaimSubmission
from casefile.synth import make_claim

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_js_matches_python_on_random_claims(tmp_path):
    rng = random.Random(11)
    cases, expected = [], []

    def amount(top):
        return f"{rng.randint(0, top * 100) / 100:.2f}"

    for i in range(1500):
        coverage = rng.choice(["collision", "comprehensive", "property_damage_liability"])
        lines = [{"panel": f"p{j}", "description": "x", "parts": amount(4000), "labor_hours": amount(30),
                  "labor_rate": amount(200)} for j in range(rng.randint(1, 4))]
        severity = {l["panel"]: rng.choice(list(rules.SEVERITY_CAP)) for l in lines if rng.random() > .1}
        fault = rng.choice([None, rng.randint(0, 100)])
        claim = make_claim(1, invoice=lines, insured_fault_pct=fault, policy={
            "coverage": coverage, "deductible": amount(2000), "limit": amount(20000) if i % 3 else "500.00",
            "vehicle_acv": f"{rng.randint(500, 30000)}.00", "vehicle_age_years": rng.randint(0, 25),
            "endorsements": rng.choice([[], ["OEM_PARTS"]]), "expires": rng.choice(["2026-12-31", "2026-02-01"])})
        sub = ClaimSubmission.model_validate(claim)
        cap = rng.choice([0, 66, 85])
        r = rules.adjudicate(sub, labor_cap=Decimal(cap), severity_by_panel=severity, insured_fault_pct=fault)
        expected.append([r["decision"], str(r["payable"]), f'{r["subrogation_recoverable"]:.2f}', r["total_loss"]])
        cases.append({"policy": claim["policy"], "invoice": lines, "lossDate": claim["loss_date"], "laborCap": str(cap),
                      "severity": severity, "fault": fault})
    (tmp_path / "cases.json").write_text(json.dumps(cases))
    (tmp_path / "rules.mjs").write_text((ROOT / "web" / "assets" / "rules.js").read_text())
    (tmp_path / "run.mjs").write_text(
        'import {adjudicate} from "./rules.mjs"; import fs from "fs";'
        'const c = JSON.parse(fs.readFileSync(new URL("./cases.json", import.meta.url)));'
        'console.log(JSON.stringify(c.map(x => { const r = adjudicate(x); return [r.decision, r.payable, r.recoverable, r.totalLoss]; })));')
    out = subprocess.run(["node", str(tmp_path / "run.mjs")], capture_output=True, text=True, check=True)
    mismatches = [(c, a, b) for c, a, b in zip(cases, expected, json.loads(out.stdout)) if a != b]
    assert not mismatches, mismatches[:2]
