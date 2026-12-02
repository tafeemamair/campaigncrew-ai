# CampaignCrew AI

[![CI](https://github.com/tafeemamair/campaigncrew-ai/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/tafeemamair/campaigncrew-ai/actions/workflows/ci.yml)

CampaignCrew is a Visual + Copy agent workflow for the Diwali Festiverse Agent-to-Agent Hackathon. It turns a campaign brief into a creative direction, platform-specific copy and a content calendar, then requires human review before export.

## Public fixture demonstration

The source repository is [github.com/tafeemamair/campaigncrew-ai](https://github.com/tafeemamair/campaigncrew-ai). The static, fixture-only demo is available at [campaigncrew-ai.pages.dev](https://campaigncrew-ai.pages.dev/). Its standalone source is in [`public-demo/`](public-demo/). It makes no backend, authentication or sponsor requests and does not represent the authenticated application deployment.

The static demo intentionally uses a deterministic sample campaign. It is safe to explore without credentials; copied content and visual/copy handoff are presented as fixture data.

## Authenticated application

The authenticated application is a Next.js dashboard with a loopback FastAPI backend, Supabase Auth verification, owner-scoped campaign history, private artifact storage, approval history and approved-only ZIP export. The service-role key is used only by the server. Public browser configuration uses a publishable key.

The Supabase migration under [`supabase/migrations/`](supabase/migrations/) defines the persistence schema, owner isolation, budget authorization and private Storage policies. Apply it only to a separately configured project after reviewing the migration and environment requirements. This repository does not contain project credentials or a hosted database dump.

Live BAND/Lyzr generation is disabled by default. The application requires both live flags to be explicitly enabled and accepted before it will expose that operation. The public static demonstration does not include the authenticated dashboard or live-generation route.

The authenticated application includes an optional AdaL quality reviewer for advisory feedback on a saved draft. It requires owner authentication, both reviewer gates, and an explicit review confirmation. The reviewer is bounded to one query, zero retries and zero tool calls; it does not approve or publish a campaign. Both reviewer gates default to `0`.

## Evidence and sponsor disclosure

- **BAND + Lyzr:** one owner-accepted live CRC campaign completed with two Lyzr calls, eight BAND requests and zero revisions. It was approved and exported. The historical execution and private artifact are not included in this public release.
- **Hosted Supabase runtime and private artifact export:** owner-verified. Synthetic hosted acceptance used clearly identified synthetic campaigns and is distinct from live provider inference.
- **Synthetic hosted acceptance:** authenticated HTTP, owner isolation, private Storage, budget reservation, approval and export were exercised with clearly identified synthetic campaigns. This is distinct from live provider inference.
- **Collaboration persistence correction:** two generated handoffs and alignment outcome are now stored for future live runs. The change to persist future handoffs and alignment passed 110 offline regression tests and a frontend production build. The published CI suite subsequently ran 111 tests with no skips or failures and passed the frontend production build. The correction has not been backfilled into the accepted historical campaign or independently retested against the hosted database.
- **AdaL:** standalone SDK inference was owner-verified in Phase 1G.4E with SDK 0.3.0, CLI 1.11.17 and model `chatgpt_web-gpt-6-sol`; it completed in 12.782 seconds. The AdaL reviewer is implemented and regression-tested, but application-level reviewer execution remains incomplete because owner authentication was rejected before a review request. No reviewer request or application-level AdaL inference was dispatched.
- **Finch and Agent37:** CampaignCrew runtime integrations are unverified.

See [`docs/sponsors.md`](docs/sponsors.md), [`docs/architecture/CC-ADR-001.md`](docs/architecture/CC-ADR-001.md), [`docs/submission/evidence.md`](docs/submission/evidence.md), and [`docs/submission/readiness.md`](docs/submission/readiness.md) for scope and evidence boundaries.

## Run locally

See [`docs/setup.md`](docs/setup.md) for the isolated setup. Live generation remains disabled in the supplied environment template. Never commit `.env`, browser credentials beyond publishable values, service-role keys, provider secrets or private evidence.

## Verification record

The Phase 1G.6 sanitized candidate passed **130/130 regression tests** locally with zero skips, failures or errors, and the Next.js production build passed. GitHub Actions run [#46876280850](https://github.com/tafeemamair/campaigncrew-ai/actions/runs/46876280850) for release commit [`c545c89`](https://github.com/tafeemamair/campaigncrew-ai/commit/c545c891a8e3234cb67dea312420761e95a87069) passed both the backend regression and frontend production-build jobs. This does not establish AdaL application-level inference or a new hosted application test. Docker images and containers have not been built or run.

The deployed fixture demo's observed browser session recorded five same-origin requests, including the fixture fetch, and no external API or sponsor request. See [`docs/submission/public-demo-network-check.md`](docs/submission/public-demo-network-check.md) for its scope.

## Release status

This Phase 1G.6 sanitized source release is published on public `main` at [`c545c89`](https://github.com/tafeemamair/campaigncrew-ai/commit/c545c891a8e3234cb67dea312420761e95a87069), a normal descendant of `bd1fbc7eaa8e112c79e62f38d753063b4d89f803`. The independent Cloudflare Pages site remains the static fixture demo; the authenticated application is not deployed there. Private development history, environment values, personal project and campaign identifiers, logs, database files, downloaded artifacts and generated dependencies are excluded. AdaL application-level reviewer execution, Finch runtime and Agent37 runtime remain unverified.

No `LICENSE` file is included. The owner must choose a license before describing the repository as open source.
