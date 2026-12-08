"""python -m casefile.cli {serve|token|migrate|index|run}"""
from __future__ import annotations

import argparse
import json

from .config import Settings


def main() -> None:
    ap = argparse.ArgumentParser(prog="casefile")
    sub = ap.add_subparsers(dest="cmd", required=True)
    serve = sub.add_parser("serve")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    token = sub.add_parser("token", help="mint an access token (needs CASEFILE_SIGNING_KEY)")
    token.add_argument("--sub", required=True)
    token.add_argument("--tenant", default="tenant-a")
    token.add_argument("--role", default="SENIOR_APPROVER",
                       choices=["ADJUSTER", "SENIOR_APPROVER", "FRAUD_INVESTIGATOR", "AUDITOR"])
    token.add_argument("--ttl", type=int, default=3600)
    sub.add_parser("migrate")
    sub.add_parser("worker", help="process queued claims (needs REDIS_URL)")
    sub.add_parser("index", help="load policy chunks into pgvector")
    run = sub.add_parser("run", help="adjudicate a claim JSON file")
    run.add_argument("file")
    args = ap.parse_args()
    settings = Settings()

    if args.cmd == "serve":
        import uvicorn

        uvicorn.run("casefile.api:create_app", factory=True, host=args.host, port=args.port)
    elif args.cmd == "token":
        import os

        from .guardrails import mint_token

        if not os.getenv("CASEFILE_SIGNING_KEY"):
            raise SystemExit("set CASEFILE_SIGNING_KEY to the same value the API uses")
        print(mint_token(settings.signing_key, args.sub, args.tenant, args.role, args.ttl))
    elif args.cmd == "worker":
        if not settings.redis_url:
            raise SystemExit("worker needs REDIS_URL")
        from .engine import Casefile
        from .queue import ClaimQueue

        queue = ClaimQueue(Casefile(settings))
        print("worker ready", flush=True)
        while True:
            if queue.recover():
                print("recovered stranded jobs", flush=True)
            outcome = queue.work_one(timeout=5)
            if outcome:
                print(json.dumps(outcome), flush=True)
    elif args.cmd in ("migrate", "index"):
        from .store import MIGRATIONS, Store

        store = Store(settings.database_url)
        if args.cmd == "index":
            if not store.pg:
                raise SystemExit("index needs a PostgreSQL DATABASE_URL")
            from .rag import Retriever

            store.q((MIGRATIONS / "003_pgvector.postgres.sql").read_text().split(";")[0])
            store.q((MIGRATIONS / "003_pgvector.postgres.sql").read_text().split(";")[1])
            print("indexed", Retriever(settings.policy_dir).index_pgvector(store))
        else:
            print("migrated")
    else:
        from .engine import Casefile

        with open(args.file) as fh:
            payload = json.load(fh)
        result = Casefile(settings).submit(payload, tenant=payload.get("tenant_id", "unknown"))
        result.pop("state", None)
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
