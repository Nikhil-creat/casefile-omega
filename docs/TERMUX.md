# Push to GitHub from your phone (Termux)

Install Termux from F-Droid. Download `casefile-omega.zip` to your phone's Downloads folder.

## 1. Setup (once)
```bash
pkg update -y && pkg upgrade -y
pkg install -y git gh unzip python
termux-setup-storage          # tap Allow
```

## 2. Unpack
```bash
cd ~
unzip ~/storage/downloads/casefile-omega.zip
cd casefile-omega
ls -a
```
If the file is not found, run `ls ~/storage/downloads` and use the exact name shown.

## 3. Sign in
```bash
gh auth login -h github.com -p https -w -s workflow
gh auth setup-git
git config --global user.name "Nikhil Chary Sriramoju"
git config --global user.email "sriramojunikhil66@gmail.com"
```
Copy the one-time code, open the link, paste it. The `workflow` scope is required to push the CI files.

## 4. Create the repository and push
If you already have a repository called `casefile-omega`, stop and check it first.
```bash
git init -b main
git add .
git status                    # .env must NOT be listed
git commit -m "Casefile Omega v2"
gh repo create Nikhil-creat/casefile-omega --public --source=. --remote=origin --push
```

## 5. Turn on the website
```bash
gh api -X POST repos/Nikhil-creat/casefile-omega/pages -f build_type=workflow
gh workflow run pages.yml
gh run list
```
Site: https://nikhil-creat.github.io/casefile-omega/

## 6. Custom domain (after you own one)
Example uses `casefile.example.com`; replace it with yours.
1. At your DNS provider add a CNAME record: `casefile` -> `nikhil-creat.github.io`
2. Then:
```bash
gh api -X PUT repos/Nikhil-creat/casefile-omega/pages -f cname=casefile.example.com
gh variable set SITE_URL --body https://casefile.example.com
gh workflow run pages.yml
```
3. In repository Settings -> Pages, tick "Enforce HTTPS" once the certificate is ready.
4. Add the domain in Google Search Console and submit `/sitemap.xml`.

`robots.txt` and `llms.txt` are only read from a domain root, so they take effect once the custom domain is on.

## Later updates
```bash
git add -A && git commit -m "Describe the change" && git push
```

## Check the results
```bash
gh run list
gh run view --log-failed      # if something is red
```
