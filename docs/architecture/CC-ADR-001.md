# CampaignCrew architecture

## Components

- `public-demo/` is a separate, dependency-free static fixture site. It serves the deterministic sample directly and does not bundle private application code.
- `frontend/` is the authenticated Next.js dashboard. It uses Supabase Auth for sign-in and sends short-lived user access tokens to the local API.
- `backend/` contains FastAPI routes, campaign workflow orchestration, provider adapters and the Supabase persistence adapter.
- `supabase/migrations/` contains the reviewed SQL for owner-scoped campaign persistence, execution budgets, approvals and private artifact storage.

## Data path

The backend verifies the Auth token, derives the owner from the verified subject, and scopes repository operations to that owner. Reads through the Data API use the user's access token so RLS applies. Trusted writes use the server-only service key and explicit owner filters. The browser never receives that key.

The campaign workflow passes a validated Visual concept to Copy and returns Copy feedback to Visual. Completed live runs persist the two correlated handoffs in order and store the final alignment outcome alongside the feedback record. The execution is marked successful only after the campaign outputs and required message rows are persisted. Persistence failure leaves the execution non-successful/uncertain; the idempotency guard prevents an automatic provider replay.

Campaign approval is an explicit human action. Export is available only for an approved campaign and is stored in a private bucket with owner-scoped metadata and digest verification.

The optional AdaL quality reviewer accepts only an explicitly confirmed, owner-authenticated review request. It runs locally through the AdaL SDK in an isolated subprocess, with at most one query, no retries and no tools. Feedback is advisory and leaves campaign content and approval unchanged. Its two independent gates default to disabled. Standalone SDK inference is verified; the CampaignCrew application-level reviewer execution remains unverified because the owner-authentication preflight rejected the token before any reviewer request.

## Isolation and execution bounds

Campaigns, messages, execution authorizations, requests, approvals and artifacts are owner-associated. RLS limits authenticated reads to the owner. The service role is restricted to the backend. Live execution has persistent limits of two Lyzr calls, eight BAND requests and zero revision calls per authorized campaign. It remains disabled unless both the live and accepted-gates flags are set.

## Evidence limits

Fixture mode and offline tests are not live provider evidence. Synthetic hosted acceptance is not sponsor inference. One controlled owner-accepted BAND/Lyzr campaign provides live evidence for those two integrations only. AdaL standalone SDK inference does not establish application-level reviewer execution. Finch and Agent37 are not claimed as programmatic CampaignCrew integrations. The independent static Pages demo is not a deployment of the authenticated application.
