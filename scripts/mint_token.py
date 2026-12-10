"""Mint an access token with the Python standard library only (works in Termux with no installs).

    CASEFILE_SIGNING_KEY=<same key the API uses> python3 scripts/mint_token.py you@example.com [ROLE] [TTL_SECONDS]
"""
import base64, hashlib, hmac, json, os, sys, time

key = os.environ.get("CASEFILE_SIGNING_KEY", "")
if len(key) < 32 or len(sys.argv) < 2:
    sys.exit("set CASEFILE_SIGNING_KEY (32+ chars) and pass a name: mint_token.py <name> [ROLE] [TTL]")
role = sys.argv[2] if len(sys.argv) > 2 else "SENIOR_APPROVER"
ttl = int(sys.argv[3]) if len(sys.argv) > 3 else 3600
body = base64.urlsafe_b64encode(json.dumps(
    {"sub": sys.argv[1], "tenant": "tenant-a", "role": role, "exp": int(time.time()) + ttl}).encode()).decode()
print(f"{body}.{hmac.new(key.encode(), ('auth|' + body).encode(), hashlib.sha256).hexdigest()}")
