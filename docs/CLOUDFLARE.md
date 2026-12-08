# Free deploy on Cloudflare Workers (phone browser is enough)

This hosts the **website and recorded command center**. The Python API does not run here.

1. Open dash.cloudflare.com and sign in. Switch your browser to "Desktop site" if buttons are hidden.
2. Workers & Pages -> Create -> import a Git repository -> connect GitHub -> choose `Nikhil-creat/casefile-omega`.
3. Fill in:

| Field | Value |
|---|---|
| Project name | `casefile-omega` (must match `wrangler.jsonc`) |
| Build command | `python3 web/build.py` |
| Deploy command | `npx wrangler deploy` |
| Root directory | leave empty |
| Build variable | `SITE_URL` = `https://casefile-omega.23641a05k6.workers.dev` |

4. Save and deploy. Every later `git push` redeploys.
5. If Cloudflare shows a different address after deploying, change `SITE_URL` to exactly that address and retry the build.
   Canonical tags, sitemap and share images all come from `SITE_URL`.

## Check
Open `/`, `/about/`, `/sitemap.xml`, `/robots.txt` and a made-up path such as `/nothing` (should show the custom 404).

## Custom domain
The domain itself costs money; Cloudflare hosting of it fits the free plan once the domain is on your account.
1. Add the domain to Cloudflare.
2. Worker -> Settings -> Domains & Routes -> Add -> Custom domain.
3. Change the `SITE_URL` build variable to `https://yourdomain` and redeploy.

## Use one main address
If Cloudflare is your main site, turn off GitHub Pages to avoid two copies competing in search:
```bash
gh api -X DELETE repos/Nikhil-creat/casefile-omega/pages
gh workflow disable pages.yml
gh repo edit Nikhil-creat/casefile-omega --homepage https://casefile-omega.23641a05k6.workers.dev
```
