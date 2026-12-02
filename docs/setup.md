# Local setup

## Prerequisites

- Python 3.11 or newer.
- Node.js 20.9 or newer and npm.
- A Supabase project with the reviewed migration applied, Auth enabled and an existing owner account.

No Docker container or paid service is required for the offline test suite. Do not use this setup to enable live generation.

## Configure backend

From the repository root, create the ignored environment file:

```powershell
Copy-Item .env.example .env
```

Set `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_SERVICE_ROLE_KEY`, `CAMPAIGN_AUTH_ISSUER` and the current `CAMPAIGN_AUTH_ALGORITHM` using the Supabase Dashboard values for your own project. Keep the service-role key in this backend-only file. The issuer must exactly match the project's Auth issuer. For ES256 or RS256, leave the HS256 secret empty; public signing keys are resolved from the issuer. Do not copy any value into a source file, command-line argument or browser variable.

Create the web environment and install the pinned dependency set:

```powershell
py -3.11 -m venv .venv-web
& '.\.venv-web\Scripts\python.exe' -m pip install -r requirements-web.txt
```

Run the backend launcher. It checks configuration presence and port availability without printing values, and refuses to start if either live flag is enabled:

```powershell
& '.\.venv-web\Scripts\Activate.ps1'
& '.\scripts\start-backend.ps1' -Port 8001
```

## Configure frontend

In `frontend/`, create ignored `.env.local` with only publishable browser configuration:

```dotenv
NEXT_PUBLIC_SUPABASE_URL=https://YOUR_PROJECT_REF.supabase.co
NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY=YOUR_PUBLISHABLE_KEY
CAMPAIGN_API_ORIGIN=http://127.0.0.1:8001
```

Then install from the lockfile and start Next.js:

```powershell
npm ci
npm run dev
```

The dashboard is available at `http://127.0.0.1:3000`. Sign in with an existing Auth account. Use deterministic fixture generation for a no-sponsor demonstration. Approval is required before export.

## Optional AdaL quality reviewer

The optional AdaL reviewer is a local, advisory feature. Its bounded runner uses the pinned SDK requirements in `requirements-adal.lock` and a separately configured AdaL CLI runtime. The reviewer is gated by `CAMPAIGN_ADAL_REVIEW_ENABLED` and `CAMPAIGN_ADAL_REVIEW_OWNER_AUTHORIZED`; both remain `0` in `.env.example`. Keep them disabled unless an owner explicitly authorizes a review. Each accepted review requires authenticated owner context and explicit confirmation, permits one query with zero retries and zero tool calls, and does not approve or publish the campaign.

Standalone AdaL SDK inference has been verified, but application-level reviewer execution has not. The failed owner preflight received HTTP 401 before any reviewer request was sent. Do not treat the standalone SDK evidence as application-level integration evidence.

## Regression checks

```powershell
& '.\.venv-web\Scripts\python.exe' -m unittest discover -s tests
Push-Location frontend
npm run build
Pop-Location
```

The deployment guide applies to the authenticated local application. The separate Cloudflare Pages demonstration is static and fixture-only; do not point it at this backend or add secrets to its build settings.

## Optional containerized local run

The repository includes a root `compose.yaml` for owners who already have Docker Engine and Compose installed. It does not install Docker. Configure the ignored root `.env` as above, then run:

```powershell
docker compose config --quiet
docker compose up --build
```

Open `http://127.0.0.1:3000`. Compose passes the backend service-only configuration from `.env`; the frontend receives only the Supabase URL and publishable key. The frontend API rewrite targets the Compose service name `api`, while browser access to both published ports is loopback-only. Both live-generation flags are forced to `0` in the Compose configuration and container image defaults. No database migration is run by Compose, no provider call is made by setup, and no new hosted service is created.

Stop the local containers with `docker compose down`. There is no local database volume in this Compose configuration; campaign persistence remains on the already configured Supabase project. Docker files are provided for review and local use; CI and container runtime results are not claimed until those commands are actually run.

## CI and secret handling

The GitHub Actions workflow runs offline fixture tests and a frontend production build. It uses placeholder frontend public settings, has no provider credentials, and does not need Supabase service-role credentials. Do not add provider or database secrets as repository-wide CI variables. If a future authorized deployment needs them, scope them to a protected GitHub Environment and its approved deployment branch; keep `SUPABASE_SERVICE_ROLE_KEY` backend-only and never prefix it with `NEXT_PUBLIC_`.
