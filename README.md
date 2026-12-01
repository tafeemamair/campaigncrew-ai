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

The public `/demo` route calls only the stateless deterministic fixture endpoint. It does not require sign-in and does not persist data. Its presence is not evidence of sponsor integration or live campaign generation.

## Data and deployment

The authenticated local runtime has been verified with owner-scoped campaign history and durable fixture approval. Production authentication must use `CAMPAIGN_AUTH_ALGORITHM=ES256` with the exact project Auth issuer, dynamic issuer-derived JWKS retrieval, and no HS256 secret or static-JWKS override. For the hosted demo, set `CAMPAIGN_VERCEL_SERVICES=1` on the frontend service. The sanitized `vercel.json` is demo-only: it routes `/api/demo/campaigns` and `/health` to FastAPI while leaving private API paths unavailable. It keeps the browser and API on one origin, so no CORS allowlist is needed for this public fixture.

The backend still uses local SQLite for authenticated campaign history; Vercel's serverless filesystem is not durable. Do not expose private history, approval, export, or live-generation API routes until a Supabase persistence adapter, the reviewed schema/RLS/storage migration, and post-migration acceptance are complete. Never put a service-role or secret key in `NEXT_PUBLIC_*`. Live generation remains disabled.

No deployment URL is provided. No public deployment, hosted migration, or new live generation is part of this release candidate.

## Release status

This is an unpushed, sanitized source snapshot with no prior Git history. Coordination notes, local paths, provider account identifiers, accepted campaign evidence, and private artifacts are excluded. Review the submission form requirements, select a repository license, and obtain separate owner authorization before creating or publishing a GitHub repository.
