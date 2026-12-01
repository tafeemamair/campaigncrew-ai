# Frontend

The Next.js App Router dashboard supports authenticated owner-scoped campaign history, creative previews, copy feedback, collaboration handoffs, human approval and approved-only export. Supabase publishable URL/key values are public browser configuration; access tokens remain in page memory. The service-role key is used only by the backend.

The public Cloudflare Pages demonstration is the independent static fixture under `../public-demo/`. It is not this dashboard and does not call the backend or sponsors.

## Local run

Install the lockfile with `npm ci`, configure `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` and `CAMPAIGN_API_ORIGIN=http://127.0.0.1:8001` in ignored `.env.local`, then run `npm run dev`. The loopback FastAPI backend is configured separately; keep both live-generation flags at `0`.

## Optional container run

The repository-root Compose file builds this frontend and the backend locally. It passes only the Supabase URL and publishable key to the frontend build. The backend service receives server configuration from the ignored root `.env`; the service-role key and provider credentials are never copied into the frontend build context. Compose publishes both services on loopback and overrides both live-generation flags to `0`.

## Evidence boundaries

The historical live CRC campaign was approved and exported, but its identifiers, content and artifact are not in this source release. Synthetic hosted acceptance is separate from live provider execution. The latest collaboration persistence correction remains offline-verified and has not received a hosted retest.
