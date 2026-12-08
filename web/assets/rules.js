// Browser mirror of backend/casefile/rules.py in exact integer arithmetic (BigInt cents).
// tests/test_js_parity.py checks it against the Python engine.
const SEVERITY_CAP = { none: 30000n, minor: 90000n, moderate: 250000n, severe: 2000000n };
export function scaled(value, places) {
  const m = /^(\d+)(?:\.(\d*))?$/.exec(String(value).trim());
  if (!m) throw new Error(`not a non-negative number: ${value}`);
  const frac = (m[2] || "") + "0".repeat(places + 1);
  return BigInt(m[1] + frac.slice(0, places)) + (frac[places] >= "5" ? 1n : 0n);
}
const half = (n, d) => (2n * n + d) / (2n * d);
const min = (a, b) => (a < b ? a : b);
export const dollars = (c) => `${c / 100n}.${String(c % 100n).padStart(2, "0")}`;

export function adjudicate({ policy, invoice, lossDate, laborCap, severity, fault }) {
  const inPeriod = policy.effective <= lossDate && lossDate <= policy.expires;
  const age = BigInt(policy.vehicle_age_years);
  const rate = policy.endorsements.includes("OEM_PARTS") || age <= 5n ? 0n : min(40n, 5n * (age - 5n)); // percent
  const cap = scaled(laborCap, 2);
  let subtotal = 0n;
  const lines = invoice.map((item) => {
    const parts = scaled(item.parts, 2), hours = scaled(item.labor_hours, 2), asked = scaled(item.labor_rate, 2);
    const hourly = cap && asked > cap ? cap : asked;
    const dep = half(parts * rate, 100n);
    let allowed = half((parts - dep) * 100n + hours * hourly, 100n);
    const sev = severity[item.panel];
    if (sev === undefined) allowed = 0n;
    else if (allowed > SEVERITY_CAP[sev]) allowed = SEVERITY_CAP[sev];
    subtotal += allowed;
    return { panel: item.panel, allowed };
  });
  const acv = scaled(policy.vehicle_acv, 2);
  const totalLoss = subtotal >= half(acv * 75n, 100n);
  const base = totalLoss ? min(subtotal, acv) : subtotal;
  const after = base - min(scaled(policy.deductible, 2), base);
  const liability = policy.coverage === "property_damage_liability";
  const known = fault !== null && fault !== undefined;
  const factor = liability ? (known ? BigInt(fault) : 0n) : 100n;
  let payable = min(half(after * factor, 100n), scaled(policy.limit, 2));
  let recoverable = policy.coverage === "collision" && known ? half(payable * (100n - BigInt(fault)), 100n) : 0n;
  let decision;
  if (!inPeriod) { decision = "DENY"; payable = 0n; recoverable = 0n; }
  else if (liability && !known) decision = "REFER";
  else if (payable <= 0n) decision = lines.every((l) => l.allowed > 0n) ? "DENY" : "REFER";
  else if (lines.some((l) => l.allowed === 0n)) decision = "REFER";
  else decision = "PAY";
  return { decision, payable: dollars(payable), recoverable: dollars(recoverable), totalLoss };
}
