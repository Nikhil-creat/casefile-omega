"""Write .env with fresh random secrets; refuses to overwrite."""
import secrets
from pathlib import Path

root = Path(__file__).resolve().parents[1]
target = root / ".env"
if target.exists():
    raise SystemExit(".env already exists; delete it first if you really want new keys")
keys = ("CASEFILE_SIGNING_KEY", "CASEFILE_VAULT_KEY", "INTERNAL_TOKEN", "POSTGRES_PASSWORD")
lines = [f"{l}{secrets.token_hex(32)}" if l.rstrip("=") in keys else l
         for l in (root / ".env.example").read_text().splitlines()]
target.write_text("\n".join(lines) + "\n")
target.chmod(0o600)
print("wrote .env")
