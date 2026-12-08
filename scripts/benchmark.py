"""Sequential single-process throughput on synthetic claims. Not a load test of a deployed stack."""
import json
import os
import platform
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from casefile.config import Settings  # noqa: E402
from casefile.engine import Casefile  # noqa: E402
from casefile.router import Router  # noqa: E402
from casefile.synth import make_claim  # noqa: E402


def main(count: int = 300) -> None:
    settings = Settings(database_url=os.getenv("SIM_DATABASE_URL", "sqlite:///:memory:"),
                        redis_url=os.getenv("SIM_REDIS_URL", ""))
    app = Casefile(settings)
    app.router = Router(app.infra, providers=[])
    run = f"{int(time.time())}"
    times = []
    start = time.perf_counter()
    for i in range(count):
        claim = make_claim(i, severity=["minor", "moderate", "severe"][i % 3], claim_id=f"B{run}-{i}")
        t = time.perf_counter()
        app.submit(claim, tenant=claim["tenant_id"])
        times.append((time.perf_counter() - t) * 1000)
    elapsed = time.perf_counter() - start
    times.sort()
    report = {"claims": count, "database": "postgresql" if app.store.pg else "sqlite",
              "coordination": "redis" if settings.redis_url else "in-process", "claims_per_second": round(count / elapsed, 1),
              "p50_ms": round(times[count // 2], 1), "p95_ms": round(times[int(count * .95)], 1),
              "p99_ms": round(times[int(count * .99)], 1), "cpus": os.cpu_count(), "python": platform.python_version(),
              "note": "synthetic claims, 96px images, no external model calls"}
    (ROOT / "reports").mkdir(exist_ok=True)
    (ROOT / "reports" / "benchmark.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report))


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 300)
