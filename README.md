# CampaignCrew AI

CampaignCrew is a Visual + Copy agent workflow for the Diwali Festiverse Agent-to-Agent Hackathon. It turns a campaign brief into a creative direction, platform-specific copy and a content calendar, then requires human review before export.

## Public fixture demonstration

The source repository is [github.com/tafeemamair/campaigncrew-ai](https://github.com/tafeemamair/campaigncrew-ai). The static, fixture-only demo is available at [campaigncrew-ai.pages.dev](https://campaigncrew-ai.pages.dev/). Its standalone source is in [`public-demo/`](public-demo/). It makes no backend, authentication or sponsor requests and does not represent the authenticated application deployment.

The static demo intentionally uses a deterministic sample campaign. It is safe to explore without credentials; copied content and visual/copy handoff are presented as fixture data.

## Authenticated application

The private application is a Next.js dashboard with a loopback FastAPI backend, Supabase Auth verification, owner-scoped campaign history, private artifact storage, approval history and approved-only ZIP export. The service-role key is used only by the server. Public browser configuration uses a publishable key.

The Supabase migration under [`supabase/migrations/`](supabase/migrations/) defines the persistence schema, owner isolation, budget authorization and private Storage policies. Apply it only to a separately configured project after reviewing the migration and environment requirements. This repository does not contain project credentials or a hosted database dump.

Live BAND/Lyzr generation is disabled by default. The application requires both live flags to be explicitly enabled and accepted before it will expose that operation. The public static demonstration does not include the authenticated dashboard or live-generation route.

## Evidence and sponsor disclosure

- **BAND + Lyzr:** one owner-accepted live CRC campaign completed with two Lyzr calls, eight BAND requests and zero revisions. It was approved and exported. The historical execution and private artifact are not included in this release candidate.
- **Synthetic hosted acceptance:** authenticated HTTP, owner isolation, private Storage, budget reservation, approval and export were exercised with clearly identified synthetic campaigns. This is distinct from live provider inference.
- **Latest collaboration persistence correction:** two generated handoffs and alignment outcome are now stored for future live runs. This correction passed 110 offline regression tests and the frontend production build; it has not been re-applied to or backfilled into the accepted historical campaign, nor independently exercised against the hosted database.
- **AdaL:** an owner-confirmed text-only interaction in AdaL Desktop is not a CampaignCrew integration.
- **Finch and Agent37:** CampaignCrew runtime integrations are unverified.

See [`docs/sponsors.md`](docs/sponsors.md), [`docs/architecture/CC-ADR-001.md`](docs/architecture/CC-ADR-001.md), [`docs/submission/evidence.md`](docs/submission/evidence.md), and [`docs/submission/readiness.md`](docs/submission/readiness.md) for scope and evidence boundaries.

## Run locally

See [`docs/setup.md`](docs/setup.md) for the isolated setup. Live generation remains disabled in the supplied environment template. Never commit `.env`, browser credentials beyond publishable values, service-role keys, provider secrets or private evidence.

## Verification record

The sanitized replacement passed **111/111 offline tests** with the documented web dependencies installed. The Next.js 16.4.6 production build succeeded. The added CI workflow is configuration only; it has not run. The optional Docker setup has not been built or run. These results do not constitute another hosted runtime test or a new public deployment.

The deployed fixture demo's observed browser session recorded five same-origin requests, including the fixture fetch, and no external API or sponsor request. See [`docs/submission/public-demo-network-check.md`](docs/submission/public-demo-network-check.md) for its scope.

## Release status

This is a sanitized release candidate prepared for owner review. It has not been pushed to the public repository or deployed. The prior published release and Cloudflare Pages demonstration remain unchanged. The candidate excludes private development history, environment values, user-specific project and campaign identifiers, logs, database files, downloaded artifacts and generated dependencies. See [`docs/submission/release-plan.md`](docs/submission/release-plan.md) for the proposed normal-descendant commit sequence.

No `LICENSE` file is included. The owner must choose a license before describing the repository as open source.
