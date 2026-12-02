# Frontend

The Next.js dashboard supports authenticated, owner-scoped campaign history, creative previews, copy feedback, message details, the content calendar, human approval and approved-only export. It uses Supabase Auth for sign-in and sends the short-lived user token to the local FastAPI backend. The service-role key is never sent to the browser.

## Local setup

Use Node.js 20.9 or newer. In `frontend/`, install dependencies from the committed lockfile and start the development server:

```powershell
npm ci
npm run dev
```

Configure these values in an ignored `.env.local`; use only the publishable key in frontend configuration:

```dotenv
CAMPAIGN_API_ORIGIN=http://127.0.0.1:8001
NEXT_PUBLIC_SUPABASE_URL=https://YOUR_PROJECT_REF.supabase.co
NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY=YOUR_PUBLISHABLE_KEY
```

Follow [`../docs/setup.md`](../docs/setup.md) for backend setup and secret handling.

The static site in [`../public-demo/`](../public-demo/) is a separate deterministic fixture and does not use this dashboard or make sponsor requests.

Live BAND/Lyzr generation remains disabled by default and requires both explicit server-side flags and configured persistence. The optional AdaL reviewer is advisory and disabled by default. Standalone AdaL SDK inference is verified; application-level reviewer execution remains incomplete because owner authentication was rejected before any reviewer request was sent. Finch and Agent37 runtime integrations are unverified.
