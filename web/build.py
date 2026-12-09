"""Static site generator (standard library only). Usage: SITE_URL=https://domain python web/build.py"""
from __future__ import annotations

import base64
import html
import json
import os
import shutil
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

WEB = Path(__file__).resolve().parent
ROOT = WEB.parent
OUT = ROOT / "site"
CFG = json.loads((WEB / "site.json").read_text())
SITE = (os.getenv("SITE_URL") or CFG["site_url"]).rstrip("/")
BASE = urlparse(SITE).path.rstrip("/") + "/"
REPO, ME = CFG["repo_url"], CFG["author"]
DATA = json.loads((WEB / "data" / "runs.json").read_text())
S = DATA["summary"]
e = html.escape
KEYWORDS = ("insurance claims automation, multi-agent AI, agentic AI, LangGraph, hybrid RAG, Grad-CAM, computer vision, "
            "PyTorch, FastAPI, human-in-the-loop, neuro-symbolic AI, OpenTelemetry, Nikhil Chary Sriramoju")

NAV = [("", "Overview"), ("command-center/", "Command center"), ("architecture/", "Architecture"),
       ("ship-gates/", "Ship gates"), ("about/", "About the builder")]


def url(slug: str) -> str:
    return f"{SITE}/{slug}"


def link(slug: str, text: str, cls: str = "") -> str:
    return f'<a href="{BASE}{slug}"{f" class=" + chr(34) + cls + chr(34) if cls else ""}>{text}</a>'


def cards(items, cls="card tilt") -> str:
    return '<div class="grid">' + "".join(f'<article class="{cls}"><h3>{t}</h3><p>{d}</p></article>' for t, d in items) + "</div>"


def jsonld(slug: str, title: str, desc: str, crumb: str | None) -> str:
    person = {"@type": "Person", "@id": url("about/#person"), "name": ME["name"], "url": url("about/"),
              "email": "mailto:" + ME["email"], "sameAs": [ME["github"], ME["linkedin"]],
              "address": {"@type": "PostalAddress", "addressLocality": ME["locality"], "addressRegion": ME["region"],
                          "addressCountry": ME["country"]},
              "affiliation": {"@type": "CollegeOrUniversity", "name": "Vaagdevi College of Engineering"}}
    graph = [person,
             {"@type": "WebSite", "@id": url("#website"), "url": url(""), "name": "Casefile Omega", "inLanguage": "en"},
             {"@type": "WebPage", "url": url(slug), "name": title, "description": desc,
              "isPartOf": {"@id": url("#website")}, "author": {"@id": person["@id"]}}]
    if not slug:
        graph.append({"@type": "SoftwareSourceCode", "name": "Casefile Omega", "codeRepository": REPO,
                      "programmingLanguage": ["Python", "JavaScript"], "author": {"@id": person["@id"]},
                      "description": desc, "license": "https://opensource.org/licenses/MIT"})
    if crumb:
        graph.append({"@type": "BreadcrumbList", "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "Overview", "item": url("")},
            {"@type": "ListItem", "position": 2, "name": crumb, "item": url(slug)}]})
    lb = CFG["local_business"]
    if lb["enabled"] and not slug:
        missing = [k for k in ("name", "street", "locality", "region", "postal_code", "telephone") if not lb[k]]
        if missing:
            raise SystemExit(f"local_business is enabled but these are empty: {missing}")
        graph.append({"@type": "LocalBusiness", "name": lb["name"], "description": lb["description"], "url": url(""),
                      "telephone": lb["telephone"], "openingHours": lb["opening_hours"], "image": url("assets/og/home.png"),
                      "address": {"@type": "PostalAddress", "streetAddress": lb["street"], "addressLocality": lb["locality"],
                                  "addressRegion": lb["region"], "postalCode": lb["postal_code"], "addressCountry": lb["country"]}})
    return json.dumps({"@context": "https://schema.org", "@graph": graph}).replace("<", "\\u003c")


def page(slug, *, title, desc, body, og, crumb=None, scripts=("site.js",), noindex=False):
    nav = "".join(f'<a href="{BASE}{s}"{" aria-current=" + chr(34) + "page" + chr(34) if s == slug and not noindex else ""}>{n}</a>'
                  for s, n in NAV)
    crumbs = (f'<nav class="crumbs wrap" aria-label="Breadcrumb"><ol><li>{link("", "Overview")}</li>'
              f'<li aria-current="page">{crumb}</li></ol></nav>') if crumb else ""
    seo = ('<meta name="robots" content="noindex">' if noindex else
           f'<link rel="canonical" href="{url(slug)}">\n<meta property="og:type" content="website">\n'
           f'<meta property="og:site_name" content="Casefile Omega">\n<meta property="og:title" content="{e(title)}">\n'
           f'<meta property="og:description" content="{e(desc)}">\n<meta property="og:url" content="{url(slug)}">\n'
           f'<meta property="og:image" content="{url("assets/og/" + og + ".png")}">\n'
           f'<meta property="og:image:width" content="1200">\n<meta property="og:image:height" content="630">\n'
           f'<meta property="og:image:alt" content="{e(title)}">\n<meta name="twitter:card" content="summary_large_image">\n'
           f'<script type="application/ld+json">{jsonld(slug, title, desc, crumb)}</script>')
    js = "".join(f'<script type="module" src="{BASE}assets/{s}"></script>' for s in scripts)
    doc = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self'; connect-src 'self' https: http://localhost:* http://127.0.0.1:*; base-uri 'self'; object-src 'none'">
<title>{e(title)}</title>
<meta name="description" content="{e(desc)}">
<meta name="author" content="{e(ME['name'])}">
<meta name="keywords" content="{e(KEYWORDS)}">
<meta name="theme-color" content="#07080c">
{seo}
<link rel="icon" href="{BASE}favicon.ico" sizes="32x32">
<link rel="icon" href="{BASE}favicon.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="{BASE}apple-touch-icon.png">
<link rel="manifest" href="{BASE}site.webmanifest">
<link rel="preload" href="{BASE}fonts/instrument-serif-latin-400-normal.woff2" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="{BASE}assets/style.css">
</head>
<body data-base="{BASE}">
<a class="skip" href="#main">Skip to content</a>
<header class="site"><div class="wrap"><a class="brand" href="{BASE}"><img src="{BASE}favicon.svg" alt="Casefile Omega logo" width="28" height="28">Casefile Omega</a><nav class="main" aria-label="Main">{nav}</nav></div></header>
{crumbs}
<main id="main" class="wrap">
{body}
</main>
<footer><div class="wrap"><p>Built by {link("about/", e(ME['name']))}. All claims, people and rate tables on this site are synthetic.</p>
<p><a href="{REPO}" rel="noopener">Source code</a> · <a href="{ME['github']}" rel="me noopener">GitHub</a> · <a href="{ME['linkedin']}" rel="me noopener">LinkedIn</a> · <a href="mailto:{ME['email']}">Email</a></p></div></footer>
{js}
</body>
</html>
"""
    target = OUT / slug / "index.html" if slug != "404" else OUT / "404.html"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(doc)


def home():
    stats = [(S["runs"], "recorded scenarios, including poison, ceiling and fraud cases"),
             (f'{S["replays_matched"]}/{S["replays_checked"]}', "replays that reproduced the same SHA-256 state hash"),
             (7, "ship gates enforced by automated tests"), (f'${S["max_cost_usd"]:.4f}', "highest metered cost for one claim in the suite")]
    body = f"""
<div class="hero"><div>
<p class="eyebrow">Multi-agent auto claims adjudication</p>
<h1>Every payout needs <em>evidence</em> and a signature.</h1>
<p class="lede">Casefile Omega reads a claim, inspects damage photos with a CNN and Grad-CAM, cites the policy, does the money in exact decimal arithmetic, then stops until an authorised person signs.</p>
<div class="actions">{link("command-center/", "Open the command center", "btn gold")}{link("ship-gates/", "See the ship gates", "btn")}</div>
</div><div class="stage"><canvas id="scan" role="img" aria-label="Rotating 3D wireframe car with a scan plane and a highlighted impact zone"></canvas><p>Drag to rotate</p></div></div>
<section><h2>Measured, not promised</h2><div class="grid">{"".join(f'<div class="card tilt"><span class="num">{v}</span><p>{t}</p></div>' for v, t in stats)}</div>
<p class="lede">Figures come from the offline simulation run on synthetic data. {link("ship-gates/", "Inspect every run")}.</p></section>
<section><h2>Five stages, one direction of authority</h2>{cards([
("01 · Supervisor", "A bounded state machine checks steps, tokens, time and budget before anything runs."),
("02 · Extractor", "Declared and pattern-matched PII is tokenised, and known injection patterns are stripped, before data is stored or sent to a model."),
("03 · Investigator", "Hybrid retrieval with citations, CNN severity with Grad-CAM, image forensics, telematics and a fraud graph."),
("04 · Adjudicator", "A symbolic rules engine computes deductibles, depreciation, caps and negligence. It can send work back, a bounded number of times."),
("05 · Human gate", "A signed decision bound to the exact snapshot hash is the only path to a payment instruction.")])}
<p class="lede">{link("architecture/", "Read the architecture")} for the full flow and data stores.</p></section>
<section><h2>Built by {e(ME['name'])}</h2><p class="lede">Final-year CSE student at Vaagdevi College of Engineering, with Thiranex internships in data analytics and graphic design and more than 100 certificates. {link("about/", "See credentials and projects")}.</p></section>
<section><h2>What this is, honestly</h2><p class="lede">A working engineering project, not a licensed insurance product. The vision model is trained on synthetic renderings, the policy text and labor rates are illustrative, and no real money or personal data is involved.</p></section>"""
    page("", title="Casefile Omega: Auditable Multi-Agent Claims Adjudication", og="home",
         desc="Auto insurance claims platform with bounded agents, Grad-CAM damage analysis, exact rules, deterministic replay and signed human approval.",
         body=body, scripts=("hero.js", "site.js"))


def console():
    body = """
<section style="padding-top:28px"><p class="eyebrow">Command center</p><h1>Walk through any claim.</h1>
<p class="lede">Pick a recorded run to replay its node path, spend, heatmaps and arithmetic. Connect your own API to submit and sign claims.</p>
<noscript><p>The command center needs JavaScript.</p></noscript>
<div class="console">
<aside class="rail" aria-label="Claims"><label for="filter">Search claims</label><input id="filter" type="search" placeholder="fraud, rework, CF-0022"><ul id="runs"></ul></aside>
<div class="stack">
<div class="card"><h2 id="title">Loading claims</h2><div id="badges"></div><p id="reason"></p>
<div class="dagbox"><div class="dag" id="dag" aria-label="Execution path"></div></div>
<label for="scrub">Time travel through snapshots</label><input id="scrub" type="range" min="0" max="0" value="0"><p class="mono" id="snapinfo"></p><button class="btn" id="play" type="button">Replay path</button></div>
<div class="two"><div class="card"><h3>Budget and ceilings</h3><div id="gauges"></div></div><div class="card"><h3>Damage inspector (CNN + Grad-CAM)</h3><p>Model trained on synthetic images only.</p><div class="grid" id="vision"></div></div></div>
<div class="card"><h3>Symbolic adjudication</h3><div id="money"></div></div>
<div class="two"><div class="card"><h3>Signals and rework</h3><div id="signals"></div></div><div class="card"><h3>Policy citations</h3><div id="cites"></div></div></div>
<div class="card"><h3>Documents after redaction</h3><div id="docs"></div></div>
<div class="two"><form class="card" id="whatif"><h3>What-if sandbox</h3><label for="deductible">Deductible (USD)</label><input id="deductible" name="deductible" inputmode="decimal"><label for="limit">Policy limit (USD)</label><input id="limit" name="limit" inputmode="decimal"><label for="fault">Insured fault share (%)</label><input id="fault" name="fault" inputmode="numeric"><p><button class="btn" type="submit">Simulate</button></p><p id="simout" aria-live="polite"></p></form>
<div class="card"><h3>Human approval console</h3><p id="hitlnote"></p><label for="rationale">Audit rationale</label><textarea id="rationale" rows="3" maxlength="2000"></textarea>
<p class="actions"><button class="btn gold" id="approve" type="button" disabled>Sign approval</button><button class="btn" id="reject" type="button" disabled>Sign rejection</button><button class="btn" id="pay" type="button" disabled>Issue payment instruction</button><button class="btn" id="packet" type="button" disabled>Download audit packet</button></p></div></div>
<form class="card" id="connect"><h3>Connect a live API</h3><label for="url">API address</label><input id="url" name="url" type="url" required value="http://localhost:8000"><label for="token">Access token (kept in memory only)</label><input id="token" name="token" type="password" required autocomplete="off"><p class="actions"><button class="btn" type="submit">Connect</button></p>
<label for="severity">Sample claim damage</label><select id="severity"><option>minor</option><option selected>moderate</option><option>severe</option></select><h3 style="margin-top:18px">Attach your own evidence (optional)</h3><p>Files go only to the API address above. They are added to the sample claim.</p>
<label for="panel">Damaged panel</label><select id="panel"><option>front_bumper</option><option>hood</option><option>rear_bumper</option><option>trunk</option><option>left_door</option><option>right_door</option></select>
<label for="photofiles">Damage photos (up to 4)</label><input id="photofiles" type="file" accept="image/*" multiple>
<label for="videofile">Or a short MP4/WebM video (under 5 MB)</label><input id="videofile" type="file" accept="video/mp4,video/webm">
<label for="docfile">Photo of a printed document (OCR)</label><input id="docfile" type="file" accept="image/*">
<label for="obdfile">Crash log (CSV: time_ms, speed_kph, accel_x_g, accel_y_g, airbag)</label><input id="obdfile" type="file" accept=".csv,text/csv">
<p class="actions"><button class="btn" type="button" id="newclaim" disabled>Submit claim</button></p><p id="livemsg" aria-live="polite"></p></form>
</div></div></section>"""
    page("command-center/", title="Claims Command Center | Casefile Omega", og="command-center", crumb="Command center",
         desc="Replay recorded claim runs: execution path, budget meter, Grad-CAM damage overlays, what-if simulator and the human approval console.",
         body=body, scripts=("console.js",))


def architecture():
    body = f"""
<section style="padding-top:28px"><p class="eyebrow">System design</p><h1>How a claim moves.</h1>
<p class="lede">Only versioned Pydantic contracts cross between nodes. Models write reviewer summaries; they never choose the route or the amount.</p></section>
<figure><img src="{BASE}assets/architecture.svg" alt="Flow diagram: claim intake passes the supervisor to extractor, investigator and adjudicator, with bounded rework, then a signed human gate before payout; invalid input goes to a dead letter queue; PostgreSQL, Redis and OpenTelemetry support every step"><figcaption>Execution flow and supporting services.</figcaption></figure>
<section><h2>Stack</h2>{cards([
("API", "Python, FastAPI, Pydantic v2, server-sent events and WebSocket streams, HMAC-signed role tokens."),
("State", "PostgreSQL ledger with append-only triggers and hash-chained audit; SQLite for local use."),
("Coordination", "Redis claim locks, atomic budget counters, rate limits, cache and event streams."),
("Vision", "PyTorch CNN with Grad-CAM, error level analysis, EXIF and screen-recapture checks, perceptual hashing."),
("Retrieval", "BM25 plus hashed n-gram vectors, rank fusion, reranking and citation entailment checks."),
("Operations", "Docker Compose, OpenTelemetry collector, Jaeger and Prometheus.")])}</section>
<section><h2>Deliberate simplifications</h2><div class="card"><ul>
<li>A hand-written state machine is the default; LangGraph can drive the same nodes and produces the same state hashes.</li>
<li>Dense retrieval uses hashed features, and the reranker is a scoring heuristic, not a neural cross-encoder.</li>
<li>Damage localisation comes from Grad-CAM; there is no separate segmentation head.</li>
<li>This interface is hand-written HTML and JavaScript instead of Next.js, to keep pages light.</li></ul></div>
<p class="lede">Next: {link("ship-gates/", "the evidence behind each guarantee")} or {link("command-center/", "walk through a claim")}.</p></section>"""
    page("architecture/", title="Architecture and Execution Flow | Casefile Omega", og="architecture", crumb="Architecture",
         desc="How the supervisor, extractor, investigator, symbolic adjudicator and signed approval gate fit together, with data stores and tracing.",
         body=body)


GATES = [("Thirty or more recorded runs", f"{S['runs']} scenarios with node paths and trace spans.", "test_gate1"),
         ("Deterministic replay", "Replaying a snapshot reproduces the terminal state and SHA-256 hash.", "test_gate2"),
         ("Bounded rework", "Reviewer loops stop at the configured cycle, step and budget limits.", "test_gate3"),
         ("Cost and step ceilings", "Spend is reserved before each call, so an unaffordable call never starts.", "test_gate4"),
         ("Signed human lock", "No payment without a valid decision bound to the current snapshot; forged records fail.", "test_gate5"),
         ("Idempotency and dead letters", "Duplicate payment calls execute once; poison input is quarantined.", "test_gate6"),
         ("PII and injection defence", "Declared and pattern-matched identifiers are masked before models and the ledger; the tested injection text changes no amount or route.", "test_gate7")]


def gates():
    rows = "".join(f'<tr><td>{e(r["claim_id"])}</td><td>{e(r["name"])}</td><td>{e(r["terminal"])}</td>'
                   f'<td>{e(" > ".join(r.get("path", [])) or "quarantined at intake")}</td></tr>' for r in DATA["runs"])
    body = f"""
<section style="padding-top:28px"><p class="eyebrow">Verification</p><h1>Seven gates before shipping.</h1>
<p class="lede">Each guarantee is a test in <code>tests/test_ship_gates.py</code>. Run <code>make test</code> to check them yourself.</p></section>
{cards([(f"{i}. {t}", f"{d} <br><code>{n}</code>") for i, (t, d, n) in enumerate(GATES, 1)])}
<section><h2>Cost per claim</h2><figure><img src="{BASE}assets/cost_per_claim.svg" alt="Bar chart of metered cost for each simulated claim, highest {S['max_cost_usd']:.4f} US dollars"><figcaption>Mean ${S['mean_cost_usd']:.4f}. Costs are nominal metering rates for the offline provider, not a cloud bill.</figcaption></figure></section>
<section><h2>All recorded runs</h2><div class="table" tabindex="0"><table><thead><tr><th>Claim</th><th>Scenario</th><th>Terminal state</th><th>Path</th></tr></thead><tbody>{rows}</tbody></table></div>
<p class="lede">Open any of these in the {link("command-center/", "command center")}.</p></section>"""
    page("ship-gates/", title="Seven Ship Gates and Test Evidence | Casefile Omega", og="ship-gates", crumb="Ship gates",
         desc=f"{S['runs']} simulated claim runs, replay parity, cost ceilings, signed approval, idempotency and privacy defences, each backed by tests.",
         body=body)


def chips(items) -> str:
    return "<p>" + "".join(f'<span class="badge">{x}</span>' for x in items) + "</p>"


def about():
    stats = [("100+", "certificates completed"), ("33", "credentials in the portfolio log"),
             ("2", "Thiranex internships"), ("2027", "B.Tech CSE graduation")]
    body = f"""
<section style="padding-top:28px"><p class="eyebrow">The builder</p><h1>{e(ME['name'])}</h1>
<p class="lede">Final-year B.Tech Computer Science and Engineering student at Vaagdevi College of Engineering (2023–2027), based in {e(ME['locality'])}, {e(ME['region'])}. Focused on data analytics and applied AI.</p>
<div class="actions"><a class="btn gold" href="mailto:{ME['email']}">Email Nikhil</a><a class="btn" href="{ME['github']}" rel="me noopener">GitHub</a><a class="btn" href="{ME['linkedin']}" rel="me noopener">LinkedIn</a></div></section>
<div class="grid">{"".join(f'<div class="card tilt"><span class="num">{v}</span><p>{t}</p></div>' for v, t in stats)}</div>
<section><h2>Internships</h2>{cards([("Data Analytics Internship · Thiranex", "19 July to 18 August 2026"), ("Graphic Designing Internship · Thiranex", "29 July to 28 August 2026")])}</section>
<section><h2>Selected projects</h2>{cards([
("Casefile Omega", "Multi-agent claims adjudication with Grad-CAM, exact rules, replay and signed approval. " + link("", "Overview")),
("NeuroScan AI", "Explainable deep learning and retrieval system for brain MRI classification; final-year mini project."),
("TrustGuard AI", "Document verification, fraud detection and risk case prioritisation with MLOps."),
("Aegis AI Gateway", "LLM operations gateway with agent evaluations and automatic model routing."),
("DistWorkspace", "Real-time collaborative workspace with CRDT editing and a Raft-based key-value store."),
("RetailPulse", 'Retail analytics with a SQL warehouse, forecasting and dashboard. <a href="https://github.com/Nikhil-creat/RetailPulse" rel="noopener">Source</a>')])}</section>
<section><h2>Skills</h2>{cards([("Data", "Python (pandas), SQL, Power BI, Excel"), ("Web", "Django, React"), ("AI", "Machine learning and deep learning fundamentals")])}</section>
<section><h2>Credentials</h2><p class="lede">More than 100 certificates completed, including IBM SkillsBuild Artificial Intelligence Fundamentals.</p>
<h3>Areas</h3>{chips(["Cloud and cybersecurity", "Data, AI and emerging technology", "Automation and robotics", "Software and systems engineering", "Consulting and business simulations"])}
<h3>Issuers include</h3>{chips(["IBM SkillsBuild", "Skill India / NASSCOM", "UiPath", "Reliance Foundation", "Forage"])}</section>
<section><h2>Forage job simulations</h2><p class="lede">Self-paced virtual simulations, not employment.</p>
{cards([("Latham &amp; Watkins", "Data and Technology Transactions · July 2026"), ("Datacom", "Software Development · July 2026"), ("Clifford Chance", "Cyber Security · July 2026")])}
<h3 style="margin-top:20px">Also completed programmes from</h3>{chips(["Deloitte", "TATA", "BCG Platinion", "Skyscanner", "Vista", "AIG", "EAB", "LifeArc", "British Airways", "Morrison Foerster", "Ashurst Perkins Coie"])}
<p class="lede"><a href="https://nikhil-creat.github.io/portfolio/" rel="noopener">See the full portfolio</a></p></section>"""
    page("about/", title="Nikhil Chary Sriramoju: CSE Student, Data and AI | Casefile Omega", og="about", crumb="About the builder",
         desc="Education, internships, projects, certificates and job simulations of Nikhil Chary Sriramoju, the builder of Casefile Omega.", body=body)


def not_found():
    page("404", title="Page Not Found (404) | Casefile Omega", og="home", noindex=True,
         desc="This address does not match any page on Casefile Omega.",
         body=f"""<section style="min-height:60vh"><p class="eyebrow">Error 404</p><h1>This case file does not exist.</h1>
<p class="lede">The address may be mistyped or the page may have moved.</p><div class="actions">{link("", "Go to the overview", "btn gold")}{link("command-center/", "Open the command center", "btn")}</div></section>""")


def main():
    shutil.rmtree(OUT, ignore_errors=True)
    OUT.mkdir()
    shutil.copytree(WEB / "assets", OUT / "assets")
    shutil.copytree(WEB / "fonts", OUT / "fonts")
    for icon in ("favicon.svg", "favicon.ico", "apple-touch-icon.png"):
        shutil.move(OUT / "assets" / icon, OUT / icon)
    cam = OUT / "data" / "cam"
    cam.mkdir(parents=True)
    for key, png in json.loads((WEB / "data" / "images.json").read_text()).items():
        (cam / f"{key}.png").write_bytes(base64.b64decode(png))
    shutil.copy(WEB / "data" / "runs.json", OUT / "data" / "runs.json")
    home(); console(); architecture(); gates(); about(); not_found()
    today = date.today().isoformat()
    (OUT / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "".join(f"  <url><loc>{url(s)}</loc><lastmod>{today}</lastmod></url>\n" for s, _ in NAV) + "</urlset>\n")
    (OUT / "robots.txt").write_text(f"User-agent: *\nAllow: /\n\nSitemap: {url('sitemap.xml')}\n")
    llms = (f"# Casefile Omega\n\n> A portfolio engineering project by {ME['name']}: auditable multi-agent auto insurance "
            "claims adjudication on synthetic data. Not a licensed insurance product.\n\n## Pages\n\n"
            + "".join(f"- [{n}]({url(s)})\n" for s, n in NAV) + f"\n## Source\n\n- [Repository]({REPO})\n")
    (OUT / "llms.txt").write_text(llms)
    (OUT / "site.webmanifest").write_text(json.dumps({
        "name": "Casefile Omega", "short_name": "Casefile", "start_url": BASE, "display": "standalone",
        "background_color": "#07080c", "theme_color": "#07080c",
        "icons": [{"src": BASE + "apple-touch-icon.png", "sizes": "180x180", "type": "image/png"}]}))
    host = urlparse(SITE).hostname or ""
    if not host.endswith((".github.io", ".workers.dev", ".pages.dev")) and host not in ("localhost", "127.0.0.1"):
        (OUT / "CNAME").write_text(host + "\n")
    (OUT / ".nojekyll").write_text("")
    (OUT / "_headers").write_text(  # read by Cloudflare, ignored elsewhere
        "/*\n  X-Content-Type-Options: nosniff\n  X-Frame-Options: DENY\n"
        "  Referrer-Policy: strict-origin-when-cross-origin\n"
        "  Permissions-Policy: camera=(), microphone=(), geolocation=()\n")
    print(f"built {SITE} -> {OUT}")


if __name__ == "__main__":
    main()
