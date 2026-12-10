# Put the live API online (free, phone only)

The Cloudflare site shows recorded runs. This makes the command center run real claims, including uploads.

1. Make two secrets in Termux (keep them private, never commit them):
   ```bash
   python3 -c "import secrets;print(secrets.token_urlsafe(48))"   # run twice: signing key, vault key
   ```
2. render.com -> New -> Blueprint -> choose this repo. Render reads `render.yaml`.
3. When asked, enter:
   - `CORS_ORIGINS` = your Cloudflare address, no trailing slash
   - `CASEFILE_SIGNING_KEY` = first secret
   - `CASEFILE_VAULT_KEY` = second secret
4. Wait for the build (about 10 minutes the first time). Your API address is `https://casefile-omega-api.onrender.com` or what Render shows.
5. Mint a one-hour token in Termux with the same signing key (no installs needed):
   ```bash
   CASEFILE_SIGNING_KEY='<first secret>' python3 scripts/mint_token.py nikhil
   ```
6. Open the site -> Command center -> paste the API address and token -> Connect -> Submit claim.

Limits: the free plan sleeps after idle time (first request takes about a minute), data is lost on redeploy, and the damage model is trained on synthetic images only.
