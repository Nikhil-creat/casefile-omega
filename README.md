# Casefile Omega

Auditable multi-agent auto insurance claims adjudication. Built by
[Nikhil Chary Sriramoju](https://github.com/Nikhil-creat).

> A portfolio engineering project on **synthetic data**. It is not a licensed or production-certified insurance system.

```mermaid
flowchart TB
  C[Claim: FNOL, reports, invoice, photos, telematics] --> V{Contract valid?}
  V -- no --> DLQ[(Dead letter queue)]
  V -- yes --> P[PII vault + injection sanitiser]
  P --> S[[Supervisor: steps, tokens, time, budget]]
  S --> X[Extractor]
  X --> I[Investigator]
  I --> A[Adjudicator]
  I --- RAG[Hybrid RAG + entailment]
  I --- CNN[CNN + Grad-CAM + forensics]
  I --- FG[Fraud graph, telematics, spatial fusion]
  A --- R[Symbolic rules engine]
  A --- LLM[Model router + semantic cache]
  A -- ReworkDirective, bounded --> X
  A -- ReworkDirective, bounded --> I
  A -- outside policy period --> D[Rejected]
  A --> H{{Signed human decision}}
  H -- approve --> PAY[Idempotent payout instruction]
  H -- reject --> D
  S -- ceiling hit --> HALT[Halted terminal state]
  S -.-> PG[(PostgreSQL: snapshots, audit chain, HITL)]
  S -.-> RD[(Redis: locks, budget, events)]
  S -.-> OT[(OpenTelemetry, Jaeger, Prometheus)]
  RD -.-> UI[Command center]
```

## Quick start
```bash
make install        # Python 3.12+, Node for one parity test
make test           # builds the site and runs all tests
make simulate       # 39 scenarios -> reports/
python3 scripts/benchmark.py   # throughput -> reports/benchmark.json
make env && make up # full Docker stack
make token          # access token for the command center
```
Command center: http://localhost:8080/command-center/ · Jaeger: http://localhost:16686 · Prometheus: http://localhost:9090

Without Docker: `export CASEFILE_SIGNING_KEY=$(openssl rand -hex 32) CASEFILE_VAULT_KEY=$(openssl rand -hex 32)`,
then `make serve`; mint a token in the same shell with `PYTHONPATH=backend python3 -m casefile.cli token --sub me`.

## Extra capabilities
* `POST /v1/claims/async` plus the `worker` service: encrypted Redis queue, retries, dead-letter. Add workers with
  `docker compose up -d --scale worker=3`.
* `POST /v1/telematics/parse`: OBD-II style CSV to telematics fields.
* `TWO_PERSON_PAYOUT=true`: approver and payment issuer must differ.
* On PostgreSQL, dense retrieval is ranked by pgvector.
* `POST /v1/documents/ocr` (Tesseract) and `POST /v1/video/frames` (ffmpeg, MP4/WebM). The command center can upload photos,
  video, a document photo and a crash log when connected to a live API. Real photos will be judged poorly, because the
  CNN has only seen synthetic images.
* `ORCHESTRATOR=langgraph` runs the same nodes through LangGraph.
* Workers requeue jobs from a worker whose heartbeat expired (about five minutes).

## Layout
| Path | Contents |
|---|---|
| `backend/casefile/schemas.py` | Versioned contracts and snapshot upcaster |
| `backend/casefile/guardrails.py` | Ceilings, PII vault, injection defence, signatures, RBAC |
| `backend/casefile/engine.py` | Supervisor, three specialists, HITL gate, replay, what-if, audit packet |
| `backend/casefile/{rules,rag,vision,signals,router}.py` | Money rules, retrieval, CNN + Grad-CAM, telematics/spatial/fraud, model routing |
| `backend/casefile/api.py` | REST, SSE, WebSocket, metrics |
| `services/`, `Dockerfile`, `docker-compose.yml`, `infra/` | Workers and operations |
| `web/` | Static site and command center (`site.json` holds your details) |
| `tests/` | Seven ship gates, API, JS parity and site checks |

## Roles
| Role | Can |
|---|---|
| ADJUSTER | Approve up to USD 2,500 when risk is under 50; reject |
| SENIOR_APPROVER | Approve or reject; issue payment instructions |
| FRAUD_INVESTIGATOR | Reject only |
| AUDITOR | Read only |

Approval and payment can be done by the same senior approver. Add a two-person rule before any real use.

## Behaviour worth knowing
* Rework: a missing fault share sends the claim back to the extractor, which searches the documents. Missing panel
  evidence triggers one re-verification; if still missing, that line is held and the claim is referred.
* "Signed" means HMAC-SHA256 with a server key, not a per-user private key.
* A clean out-of-policy-period denial ends automatically; every payment needs a human.
* Payment means a recorded instruction. No bank or claims system is connected.

## Limits before real-world use
* Vision weights are trained on synthetic renderings (see `models/metrics.json`); 100% holdout accuracy there says
  nothing about real photos. Train on licensed vehicle-damage data and validate per panel and lighting.
* Retrieval uses hashed features, not a neural embedding model; BM25 and reranking run in memory.
* No neural cross-encoder or segmentation head. The UI is static HTML/JS, not Next.js.
* PII and injection detection are pattern-based; unknown names inside free text or new attack wording can be missed.
  Routing and money never read free text, which is the stronger protection.
* OCR is plain Tesseract (English), without layout analysis; OBD import reads one documented CSV format.
* Rate tables and policy wording are invented. Replace them with approved documents.
* Nothing autoscales. The benchmark is single-process, not a load test of a deployed stack.
* Production needs SSO, a KMS for keys, TLS, backups, retention rules and regulatory review.

## Site
Edit `web/site.json`. `local_business` is off because this project is not a business with premises; enable it only
with true details. GitHub steps: [docs/TERMUX.md](docs/TERMUX.md). Cloudflare: [docs/CLOUDFLARE.md](docs/CLOUDFLARE.md).

Fonts: Instrument Serif and Manrope under the SIL Open Font License (`web/fonts/`). Code: MIT.


## Hosting the live API
See [docs/API-HOSTING.md](docs/API-HOSTING.md) and `render.yaml`. `scripts/mint_token.py` makes access tokens with the standard library only.
