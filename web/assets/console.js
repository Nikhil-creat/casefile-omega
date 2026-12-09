import { adjudicate } from "./rules.js";

const base = document.body.dataset.base;
const $ = (s) => document.querySelector(s);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const tone = (t) => (/APPROVED|PAY$/.test(t) ? "ok" : /DENIED|DENY|DLQ|BUDGET|MAX|TIMEOUT/.test(t) ? "bad" : "warn");
const NODES = ["intake", "extractor", "investigator", "adjudicator", "HITL gate", "payout"];

let recorded = [], runs = [], current = null, live = null, step = 0, poll = null;

function list() {
  const q = $("#filter").value.toLowerCase();
  $("#runs").innerHTML = runs
    .filter((r) => `${r.claim_id} ${r.name} ${r.terminal}`.toLowerCase().includes(q))
    .map((r) => `<li><button data-id="${esc(r.claim_id)}" aria-current="${current?.claim_id === r.claim_id}">${esc(r.claim_id)} · ${esc(r.name || "live claim")}<small>${esc(r.terminal || "in progress")}</small></button></li>`)
    .join("") || "<li><small>No claims match.</small></li>";
}

function timeline() {
  if (!current) return;
  const snaps = current.snapshots || [];
  const snap = snaps[step];
  const seen = snaps.slice(0, step + 1).map((s) => s.node);
  $("#dag").innerHTML = NODES.map((n) => {
    const count = seen.filter((x) => x === n).length;
    const status = current.status || current.terminal;
    const gate = n === "HITL gate" && step === snaps.length - 1 && status === "ESCALATED_HITL";
    const paid = n === "payout" && current.payout;
    const cls = snap?.node === n || gate ? "now" : count || paid ? "done" : "";
    return `<div class="node ${cls}">${n}${count > 1 ? `<b>×${count}</b>` : ""}</div>`;
  }).join("");
  $("#snapinfo").textContent = snap ? `step ${step + 1}/${snaps.length} · ${snap.node} · sha256 ${snap.state_hash}` : "no snapshots";
  const u = snap?.usage || current.usage;
  const l = current.limits;
  if (!u || !l) { $("#gauges").innerHTML = ""; return; }
  $("#gauges").innerHTML = [
    ["Metered cost (USD)", u.cost_usd, l.max_budget_usd], ["Steps", u.steps, l.max_steps],
    ["Tokens", u.tokens, l.max_tokens], ["Rework cycles", u.rework_cycles, l.max_rework_cycles],
  ].map(([k, v, m]) => `<label>${k}: ${v} of ${m}</label><div class="meter" role="meter" aria-label="${k}" aria-valuenow="${v}" aria-valuemin="0" aria-valuemax="${m}"><i style="width:${m ? Math.min(100, (v / m) * 100) : 100}%"></i></div>`).join("");
}

async function imageUrl(key) {
  if (!live) return `${base}data/cam/${key}.png`;
  const res = await api(`/v1/gradcam/${key}`, {}, true);
  return URL.createObjectURL(await res.blob());
}

async function vision() {
  const panels = current.investigation?.panels || [];
  const box = $("#vision");
  box.innerHTML = panels.length ? "" : "<p>No photos were analysed for this claim.</p>";
  for (const p of panels) {
    const [src, cam] = await Promise.all([imageUrl(`${p.gradcam_key}-src`), imageUrl(p.gradcam_key)]);
    const el = document.createElement("div");
    el.innerHTML = `<div class="cam"><img src="${src}" width="96" height="96" alt="Photo of the ${esc(p.panel)} panel"><img class="heat" src="${cam}" width="96" height="96" alt="Grad-CAM heatmap over the ${esc(p.panel)} panel, classified ${esc(p.severity)}"></div><label>Heatmap opacity</label><input type="range" min="0" max="100" value="85" aria-label="Heatmap opacity for ${esc(p.panel)}"><p><b>${esc(p.panel)}</b>: ${esc(p.severity)} (${(p.confidence * 100).toFixed(1)}%)</p>`;
    const heat = el.querySelector(".heat");
    heat.style.opacity = ".85";
    el.querySelector("input").addEventListener("input", (e) => { heat.style.opacity = e.target.value / 100; });
    box.append(el);
  }
}

function detail() {
  const c = current, a = c.adjudication, i = c.investigation, x = c.extracted;
  const status = c.status || c.terminal || "in progress";
  $("#title").textContent = `${c.claim_id}: ${c.name || "live claim"}`;
  $("#badges").innerHTML = `<span class="badge ${tone(status)}">${esc(status)}</span>${a ? `<span class="badge ${tone(a.decision)}">engine says ${esc(a.decision)}</span><span class="badge">risk ${a.risk_score}/100</span>` : ""}${c.replay_match !== undefined ? `<span class="badge ${c.replay_match ? "ok" : "bad"}">replay hash ${c.replay_match ? "matched" : "differs"}</span>` : ""}`;
  $("#reason").textContent = c.reason || "";
  const slider = $("#scrub");
  slider.max = Math.max(0, (c.snapshots?.length || 1) - 1);
  step = Number(slider.max);
  slider.value = step;
  timeline();
  $("#money").innerHTML = a ? `<div class="table"><table><thead><tr><th>Panel</th><th>Claimed</th><th>Allowed</th><th>Notes</th></tr></thead><tbody>${a.lines.map((l) => `<tr><td>${esc(l.panel)}</td><td>${esc(l.claimed)}</td><td>${esc(l.allowed)}</td><td>${esc(l.notes.join("; "))}</td></tr>`).join("")}</tbody></table></div><p>Subtotal ${esc(a.subtotal)} · deductible ${esc(a.deductible_applied)} · <b>payable USD ${esc(a.payable)}</b></p>${a.rationale.map((r) => `<p>${esc(r)}</p>`).join("")}` : "<p>This run stopped before adjudication, so no amount was calculated.</p>";
  const signals = [...(i?.fraud_signals || []), ...(i?.telematics_flags || []), ...(i?.subrogation_signals || []),
    ...(x?.injection_flags || []).map((f) => `injection blocked: ${f}`), ...(i?.structural_review ? ["structural review advised"] : []),
    ...(c.rework || []).map((r) => `rework to ${r.target}: ${r.reason}`)];
  $("#signals").innerHTML = signals.length ? `<ul>${signals.map((s) => `<li>${esc(s)}</li>`).join("")}</ul>` : "<p>No risk signals raised.</p>";
  $("#cites").innerHTML = i?.citations?.map((z) => `<p><b>${esc(z.chunk_id)}</b> ${esc(z.quote)}</p>`).join("") || "<p>No citations retrieved.</p>";
  $("#docs").innerHTML = c.documents?.map((d) => `<p><b>${esc(d.kind)}</b> <span class="mono">${esc(d.text)}</span></p>`).join("") || "<p>No documents.</p>";
  const form = $("#whatif");
  form.querySelector("button").disabled = !a;
  if (a) {
    form.deductible.value = c.policy.deductible;
    form.limit.value = c.policy.limit;
    form.fault.value = x.insured_fault_pct ?? "";
  }
  $("#simout").textContent = a ? `Baseline payable: USD ${a.payable}` : "Needs an adjudicated claim.";
  const canDecide = !!live && status === "ESCALATED_HITL";
  $("#approve").disabled = !canDecide || !a || Number(a.payable) <= 0;
  $("#reject").disabled = !canDecide;
  $("#pay").disabled = !(live && status === "APPROVED_FOR_PAYOUT" && !c.payout);
  $("#packet").disabled = !live;
  $("#hitlnote").textContent = live ? (c.payout ? `Payment instruction recorded: USD ${c.payout.amount}` : `Current status: ${status}`) : "You are viewing recorded runs, which are read-only. Connect a running API to sign decisions.";
  vision().catch(report);
  list();
}

function blank() {
  $("#title").textContent = "No claim selected";
  for (const id of ["#badges", "#reason", "#dag", "#snapinfo", "#gauges", "#vision", "#money", "#signals", "#cites", "#docs", "#simout", "#hitlnote"]) $(id).textContent = "";
  for (const el of document.querySelectorAll("#approve, #reject, #pay, #packet, #whatif button")) el.disabled = true;
}

function report(error) { $("#livemsg").textContent = error.message || String(error); }

async function api(path, options = {}, raw = false) {
  const res = await fetch(live.url + path, { ...options, headers: { authorization: `Bearer ${live.token}`, "content-type": "application/json", ...(options.headers || {}) } });
  if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || `request failed (${res.status})`);
  return raw ? res : res.json();
}

async function select(id) {
  if (!live) current = runs.find((r) => r.claim_id === id);
  else {
    const d = await api(`/v1/claims/${encodeURIComponent(id)}`);
    const s = d.state;
    const snaps = d.snapshots.map((n, k) => ({ ...n, usage: k === d.snapshots.length - 1 ? s.usage : null }));
    current = { ...s, name: "live claim", status: d.status, terminal: d.status, snapshots: snaps, payout: d.payout, reason: s.terminal_reason, policy: s.submission.policy, invoice: s.submission.invoice, documents: s.submission.documents, loss_date: s.submission.loss_date, latest: d.latest_snapshot, hash: d.state_hash };
  }
  detail();
}

async function refresh(keep) {
  runs = await api("/v1/claims");
  list();
  const id = keep || current?.claim_id;
  if (runs.some((r) => r.claim_id === id)) await select(id);
  else if (runs[0]) await select(runs[0].claim_id);
}

$("#runs").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) select(b.dataset.id).catch(report); });
$("#filter").addEventListener("input", list);
$("#scrub").addEventListener("input", (e) => { step = Number(e.target.value); timeline(); });
$("#play").addEventListener("click", () => {
  clearInterval(poll);
  step = 0; $("#scrub").value = 0; timeline();
  poll = setInterval(() => {
    if (step >= Number($("#scrub").max)) { clearInterval(poll); return; }
    $("#scrub").value = ++step; timeline();
  }, 700);
});

$("#whatif").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target, out = $("#simout");
  if (!current?.adjudication) return;
  try {
    const fault = f.fault.value === "" ? null : Number(f.fault.value);
    if (fault !== null && !(Number.isInteger(fault) && fault >= 0 && fault <= 100)) throw new Error("fault share must be a whole number from 0 to 100");
    let r;
    if (live) {
      const changes = { deductible: f.deductible.value, limit: f.limit.value, ...(fault === null ? {} : { insured_fault_pct: fault }) };
      r = await api(`/v1/claims/${current.claim_id}/what-if`, { method: "POST", body: JSON.stringify(changes) });
    } else {
      const severity = Object.fromEntries(current.investigation.panels.map((p) => [p.panel, p.severity]));
      r = adjudicate({ policy: { ...current.policy, deductible: f.deductible.value, limit: f.limit.value }, invoice: current.invoice, lossDate: current.loss_date, laborCap: current.investigation.labor_rate_cap, severity, fault });
    }
    out.textContent = `Simulation: ${r.decision}, payable USD ${r.payable} (baseline USD ${current.adjudication.payable}). Nothing was saved.`;
  } catch (error) { out.textContent = error.message; }
});

async function decide(decision) {
  const rationale = $("#rationale").value.trim();
  if (rationale.length < 10) throw new Error("Write a rationale of at least 10 characters.");
  await api(`/v1/claims/${current.claim_id}/decision`, { method: "POST", body: JSON.stringify({ snapshot_id: current.latest, state_hash: current.hash, decision, rationale }) });
  $("#livemsg").textContent = `Decision ${decision} signed and stored.`;
  await refresh();
}
$("#approve").addEventListener("click", () => decide("APPROVE").catch(report));
$("#reject").addEventListener("click", () => decide("REJECT").catch(report));
$("#pay").addEventListener("click", async () => {
  try {
    await api(`/v1/claims/${current.claim_id}/payout`, { method: "POST", headers: { "idempotency-key": `ui-${current.claim_id}-${current.latest}` } });
    await refresh();
  } catch (error) { report(error); }
});
$("#packet").addEventListener("click", async () => {
  try {
    const data = await api(`/v1/claims/${current.claim_id}/audit-packet`);
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }));
    a.download = `audit-${current.claim_id}.json`;
    a.click();
    URL.revokeObjectURL(a.href);
  } catch (error) { report(error); }
});

$("#connect").addEventListener("submit", async (e) => {
  e.preventDefault();
  live = { url: e.target.url.value.replace(/\/+$/, ""), token: e.target.token.value.trim() };
  try {
    await api("/v1/claims");
    $("#livemsg").textContent = "Connected. Showing live claims.";
    $("#newclaim").disabled = false;
    clearInterval(poll);
    current = null;
    blank();
    await refresh();
  } catch (error) {
    live = null; runs = recorded;
    report(new Error(`Could not connect: ${error.message}`));
  }
});
const VIEWS = { front_bumper: "front", hood: "front", rear_bumper: "rear", trunk: "rear", left_door: "left", right_door: "right" };

const toBase64 = (file) => new Promise((resolve, reject) => {
  const reader = new FileReader();
  reader.onload = () => resolve(String(reader.result).split(",")[1] || "");
  reader.onerror = () => reject(new Error(`could not read ${file.name}`));
  reader.readAsDataURL(file);
});

// Phone photos are large, so shrink them in the browser before sending.
async function shrink(file, side) {
  const bitmap = await createImageBitmap(file).catch(() => { throw new Error(`${file.name} is not a readable image`); });
  const scale = Math.min(1, side / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(bitmap.width * scale));
  canvas.height = Math.max(1, Math.round(bitmap.height * scale));
  canvas.getContext("2d").drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  return canvas.toDataURL("image/jpeg", 0.92).split(",")[1];
}

const post = (path, body) => api(path, { method: "POST", body: JSON.stringify(body) });

async function attach(claim) {
  const panel = $("#panel").value, view = VIEWS[panel];
  const photos = [...$("#photofiles").files], video = $("#videofile").files[0];
  const doc = $("#docfile").files[0], obd = $("#obdfile").files[0];
  if (photos.length > 4) throw new Error("Choose at most 4 photos.");
  if (video && video.size > 5_000_000) throw new Error("The video must be under 5 MB.");
  if (obd && obd.size > 500_000) throw new Error("The crash log must be under 500 KB.");
  claim.invoice = [{ ...claim.invoice[0], panel, description: `Repair ${panel.replace("_", " ")}` }];
  claim.documents = [{ kind: "fnol", text: `Vehicle struck while stationary. Damage to ${panel.replace("_", " ")}.` }];
  claim.photos = claim.photos.map((p) => ({ ...p, panel, view }));
  if (claim.telematics) claim.telematics.impact_direction = view;
  const mine = [];
  for (const file of photos) mine.push(await shrink(file, 640));
  if (video) mine.push(...(await post("/v1/video/frames", { video_b64: await toBase64(video), frames: 4 })).frames_png_b64);
  if (mine.length) claim.photos = mine.slice(0, 8).map((png_b64) => ({ view, panel, png_b64 }));
  if (doc) {
    const { text } = await post("/v1/documents/ocr", { image_b64: await shrink(doc, 1800) });
    if (!text) throw new Error("No text could be read from the document photo.");
    claim.documents.push({ kind: "note", text });
  }
  if (obd) claim.telematics = await post("/v1/telematics/parse", { csv: await obd.text() });
  return claim;
}

$("#newclaim").addEventListener("click", async () => {
  const button = $("#newclaim");
  button.disabled = true;
  $("#livemsg").textContent = "Submitting…";
  try {
    const n = 1 + Math.floor(Math.random() * 898);
    const claim = await attach(await api(`/v1/sample-claim?n=${n}&severity=${$("#severity").value}`));
    const result = await post("/v1/claims", claim);
    if (result.terminal === "QUARANTINED_DLQ") throw new Error(`Claim quarantined: ${result.reason}`);
    await refresh(result.claim_id);
    $("#livemsg").textContent = `Submitted ${result.claim_id}.`;
  } catch (error) { report(error); }
  finally { button.disabled = false; }
});

try {
  const res = await fetch(`${base}data/runs.json`);
  if (!res.ok) throw new Error(`recorded runs unavailable (${res.status})`);
  recorded = (await res.json()).runs;
  runs = recorded;
  await select((recorded.find((r) => r.name.startsWith("rework: fault only")) || recorded[0]).claim_id);
} catch (error) { report(error); }
