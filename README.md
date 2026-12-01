# CampaignCrew AI

CampaignCrew is a multi-agent campaign creation prototype for the Diwali Festiverse Agent-to-Agent Hackathon. It targets the Marketing — Create & Copy track: a Visual agent and a Copy agent exchange structured work, and a human reviews the resulting campaign before export.

## Verified status

- **BAND + Lyzr:** owner-accepted live workflow. The accepted run completed two Lyzr requests and eight BAND operations, correlated the forward concept and reverse feedback, and left the campaign pending human approval. Its private payloads and artifacts are not included in this repository.
- **AdaL:** the owner separately verified a text-only ChatGPT subscription response in AdaL Desktop. That test was not a CampaignCrew call; CLI, SDK, and application integration remain unverified.
- **Finch:** CampaignCrew runtime integration is unverified.
- **Agent37:** CampaignCrew runtime integration is unverified.
- The accepted private-development regression result is 82 passed, with no failures, errors, or skips. The sanitized candidate was separately tested after stripping private evidence and adding its public fixture demo: 82 passed, with no failures, errors, or skips. Its Next.js production build also passed. These candidate results do not replace or modify the accepted private-development record.

Do not describe AdaL, Finch, or Agent37 as integrated in CampaignCrew. The accepted BAND/Lyzr run must not be replayed or altered.

## Run the deterministic local demo

The demo uses fixtures and does not call sponsor services.

```powershell
py -3.10 -m venv .venv-web
& '.\.venv-web\Scripts\python.exe' -m pip install -r requirements-web.txt
$env:CAMPAIGN_LIVE_ENABLED = '0'
& '.\.venv-web\Scripts\python.exe' -B -m backend.demo
```

For the local dashboard, install the frontend dependencies with `npm ci` from `frontend/`, then configure only the Supabase project URL and publishable key in an ignored `frontend/.env.local`. Keep service-role keys, secret API keys, database passwords, and signing secrets out of browser variables and source control. Do not enable live generation.

The local Next.js dashboard's `/demo` route calls only the stateless deterministic fixture endpoint. It does not require sign-in and does not persist data. Its presence is not evidence of sponsor integration or live campaign generation. The separately deployable public site is in `public-demo/`.

## Data and deployment

The authenticated local runtime has been verified with owner-scoped campaign history and durable fixture approval. Production authentication must use `CAMPAIGN_AUTH_ALGORITHM=ES256` with the exact project Auth issuer, dynamic issuer-derived JWKS retrieval, and no HS256 secret or static-JWKS override.

The public Pages deployment uses only the dependency-free `public-demo/` folder. In Cloudflare Pages, connect this repository, leave the project root at the repository root, choose no framework preset, leave the build command blank, and set the build output directory to `public-demo`. The site root serves the demo directly; its only data request is a same-origin GET of `campaign.json`. No environment variables, backend, private API routes, or authentication modules are part of this deployment.

The backend still uses local SQLite for authenticated campaign history and is not deployed. Do not expose private history, approval, export, or live-generation API routes until a Supabase persistence adapter, the reviewed schema/RLS/storage migration, and post-migration acceptance are complete. Never put a service-role or secret key in `NEXT_PUBLIC_*`. Live generation remains disabled. Do not add a paid plan, add-on, or custom domain for the public demo.

## Release status

The public repository begins from an isolated sanitized root commit, with no private development history. Coordination notes, local paths, provider account identifiers, accepted campaign evidence, and private artifacts are excluded. No `LICENSE` file is included; the owner must choose a license before describing the project as open source.
