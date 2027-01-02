# TraKoRi

TraKoRi keeps office copiers printing and scanning from one office PC, and lets the copier
dealer watch every client's copiers from the cloud.

```
trakori/
├── web/          Next.js app on Vercel: website, dealer sign-up, dealer dashboard, host API
├── supabase/     Database: migrations, plus SQL tests for the access rules
├── host/         The TraKoRi host that runs on the office PC (Windows, Mac, Linux)
├── brand/        Logo files
└── .github/      Tests on every push: host on Windows, web build, database rules
```

Only `web/` runs on Vercel. The host has to run inside each office, next to the copiers, so it
is built into an installer (`host/installer/build.ps1`) and published as a download.

## How a dealer connects a client

1. The dealer applies at `/join`, confirms the email, and TraKoRi approves the account at `/admin`.
2. The dealer adds a client in the dashboard and gets a one-time **access code** (`TK-XXXX-XXXX-XXXX`).
   It is shown once, works once, and expires after 30 days. The dealer can make a new one at any time.
3. At the client, someone opens TraKoRi on the office PC, goes to **Settings › Dealer connection**,
   enters the code and chooses **Connect**.
4. The office PC trades the code for its own secret token and checks in every 15 minutes.
   The dealer sees the copiers, page counts, toner, paper, alerts, service codes, the security check
   and the forecasts.
5. Either side can end it: the dealer with **Disconnect this PC**, the office with **Disconnect**.

A check-in sends device facts only: copier model, serial, address, status, counters, supplies,
alerts and forecasts. It never sends documents, scans, people's names or saved passwords.
Printing never depends on the connection.

## Deploy

### 1. Supabase

1. Create a project (Pro plan for real customers; free projects pause after a week idle).
2. Run `supabase/migrations/20261211000000_dealer_cloud.sql`: paste it in the SQL editor, or use
   `supabase link` and `supabase db push`. Then run each later file in `supabase/migrations`,
   including `20261229000400_app_usage.sql` so the admin can see downloads and running apps,
   `20261229000500_field_feedback.sql` so technicians can leave Field Tool feedback,
   `20261231000100_coming_soon.sql` so the admin can show the Coming Soon homepage and see the emails people leave,
   and `20270102000100_field_licenses.sql` so technicians can sign in to the Field Tool with their email and the admin can revoke a license or generate a new key.
   That file also covers `20270101000100_field_keys.sql`.
3. **Authentication › URL configuration**: Site URL = your Vercel address
   (for example `https://trakori.vercel.app`); add `https://YOUR-DOMAIN/auth/confirm` to the
   redirect URLs.
4. **Authentication › Email templates** (recommended, so links work in any browser):
   in *Confirm signup* use
   `{{ .SiteURL }}/auth/confirm?token_hash={{ .TokenHash }}&type=email&next=/dashboard`
   and in *Reset password* use
   `{{ .SiteURL }}/auth/confirm?token_hash={{ .TokenHash }}&type=recovery&next=/auth/update-password`.
5. Make yourself a TraKoRi admin, after signing up once:
   ```sql
   insert into public.platform_admins (user_id)
   select id from auth.users where email = 'you@trakori.com';
   ```
6. Optional: keep 90 days of check-ins with a daily `select public.prune_check_ins();`
   (Database › Cron).

### 2. Vercel

1. Import this repository. Set **Root Directory** to `web`. The framework is detected as Next.js.
2. Add the environment variables from `web/.env.example`:

   | Variable | Where it comes from |
   |---|---|
   | `NEXT_PUBLIC_SUPABASE_URL` | Supabase › Project Settings › API |
   | `NEXT_PUBLIC_SUPABASE_ANON_KEY` | Same page, the anon / publishable key |
   | `SUPABASE_SERVICE_ROLE_KEY` | Same page, the service role / secret key. Server only |
   | `ACCESS_CODE_PEPPER` | `openssl rand -base64 48`. Never change it after launch |
   | `NEXT_PUBLIC_SITE_URL` | Your Vercel address |
   | `NEXT_PUBLIC_DOWNLOAD_WINDOWS_URL` | Optional upstream file for `TraKoRi-Host-Setup.exe`. The website download stays `/downloads/TraKoRi-Host-Setup.exe`. |
   | `NEXT_PUBLIC_DOWNLOAD_UNIX_URL` | Optional upstream file for `TraKoRi-Host.zip`. The zip contains the Mac and Linux installers. |
   | `NEXT_PUBLIC_DOWNLOAD_FIELD_WINDOWS_URL` | Optional upstream file for `TraKoRi-Field-Setup.exe`. This is the technician download, separate from the office installer. |
   | `NEXT_PUBLIC_DOWNLOAD_FIELD_UNIX_URL` | Optional upstream file for `TraKoRi-Field.zip`. |
   | `TRAKORI_BRAND_URL` | The public brand service address, for example `https://trakori-brand.onrender.com` |
   | `TRAKORI_BRAND_TOKEN` | The same private token as the brand service. Server only |

3. Deploy.

### 2a. Brand service

The Field Tool relays copier pages to TraKoRi. The brand parsers stay on this service.

1. Create a Python web service. Set **Root Directory** to `host`.
2. Build command: `pip install -r requirements.txt`
3. Start command: `python -m trakori.brandsvc`
4. Use one instance. Jobs stay in that process.
5. Add:
   - `TRAKORI_BRAND_TOKEN`: a long private token
   - `PYTHON_VERSION`: `3.14.2`
6. The service reads the host `PORT` and listens on `0.0.0.0`. A health check can use `/health`.
7. Put the service address in Vercel as `TRAKORI_BRAND_URL`, and put the same token in `TRAKORI_BRAND_TOKEN`.

### 3. Installers

Publish `TraKoRi-Host-Setup.exe` and `TraKoRi-Host.zip` as GitHub release files if the
deployed site does not already have those builds. Customers download from this website:
`/downloads/TraKoRi-Host-Setup.exe` and `/downloads/TraKoRi-Host.zip`. Those addresses keep
working when you publish v1.0.1, v1.1.0, or v2.0.0. The installers are not committed to the
repository.
Build the Mac installer with `python hostsetup/pack.py` from `host/`. The Mac download is
`TraKoRi-Host.pkg`, or `TraKoRi-Host.zip` which contains that installer and `TraKoRi-Host.sh`.
The Python source and the packages stay inside the installer.

The technician download is separate. Build it with `installer\build_field.ps1` and
`python hostsetup/pack_field.py` from `host/`. Customers download the Field Tool from
`/downloads/TraKoRi-Field-Setup.exe` and `/downloads/TraKoRi-Field.zip`. A technician does
not install `TraKoRi-Host-Setup.exe`.

Mac signing runs on GitHub Actions. An Intel Mac runner builds the Intel
packages and the Intel Field Tool app. An Apple Silicon runner then combines
those with the Apple Silicon build, signs, notarizes, and staples
`TraKoRi-Host.pkg`, `TraKoRi-Host.zip`, `TraKoRi-Field.pkg`, and `TraKoRi-Field.zip`, then attaches those
files to the release. The same Mac downloads run on Intel and Apple Silicon.
Mac customers download a `.pkg`. The `.zip` files are for Linux.
The office Mac download is a `.pkg`, so both Developer ID
certificates are required. Create the keys on Windows with OpenSSL. Keep the
`.key` and `.p12` files on your PC. Add these repository secrets before you
publish a release:

- `MAC_CERT_P12_BASE64`: the Developer ID Application `.p12`, base64
- `MAC_CERT_PASSWORD`: the password for that `.p12`
- `MAC_INSTALLER_CERT_P12_BASE64`: the Developer ID Installer `.p12`, base64
- `MAC_INSTALLER_CERT_PASSWORD`: the password for the installer `.p12`, if it is different
- `APPLE_API_KEY_P8_BASE64`: the App Store Connect API key `.p8`, base64
- `APPLE_API_KEY_ID`: the API Key ID
- `APPLE_API_ISSUER_ID`: the API Issuer ID

On Windows, write each base64 secret as plain text, not UTF-16:

```powershell
[IO.File]::WriteAllText("$folder\MAC_CERT_P12_BASE64.txt", [Convert]::ToBase64String([IO.File]::ReadAllBytes("$folder\trakori-application.p12")))
```

Do not commit the certificates, the private keys, the `.p8` file, or those passwords.

### 4. Point the host at your cloud

`host/trakori/cloud.py` has `DEFAULT_URL = "https://trakori.vercel.app"`. Set it to your real
address **before building the installer**. For testing, `TRAKORI_CLOUD_URL` overrides it
(`http://localhost:3000` is allowed; anything else must be `https://`).

## Develop

```bash
# Web
cd web
cp .env.example .env.local        # fill in a Supabase project
npm install
npm run dev                       # http://localhost:3000
npm test && npm run typecheck && npm run build

# Database access rules (needs a local Postgres 16)
createdb t
psql -d t -f supabase/tests/supabase_stub.sql
psql -d t -f supabase/migrations/20261211000000_dealer_cloud.sql
psql -d t -f supabase/tests/rls_test.sql      # prints ALL CHECKS PASSED

# Host
cd host
python -m venv .venv && .venv/bin/pip install -r requirements.txt
TRAKORI_SIMULATE=1 python -m unittest tests.test_trakori tests.test_units tests.test_cloud
```

## Security notes

- Dealers only ever read their own rows: Row Level Security on every table, checked by
  `supabase/tests/rls_test.sql`.
- Office PCs never talk to the database. They call `/api/host/*`, which uses the service role
  through three database functions (`pair_host`, `host_check_in`, `host_unpair`).
- Access codes and host tokens are stored only as keyed hashes (HMAC with `ACCESS_CODE_PEPPER`), in
  tables no signed-in user can read.
- A pending or suspended dealer cannot add clients; a suspended dealer's offices stop reporting
  but keep printing.
