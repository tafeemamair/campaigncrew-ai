# Accepted evidence summary

This note separates owner-confirmed activity from local tests. Historical identifiers, provider payloads, Auth identities, database exports and private artifacts are intentionally omitted.

## Actual live BAND/Lyzr campaign

The owner verified one private CRC campaign with persisted execution status `succeeded`, two Lyzr calls, eight BAND requests, a zero-revision limit and zero unresolved execution attempts. The campaign was approved and exported; its private ZIP was verified against the stored digest. Copy feedback indicated unresolved alignment. The historical campaign contains zero persisted handoff rows, which is the known visibility defect addressed by the Phase 1F.6B correction. The record and artifact remain unchanged; no messages were fabricated or backfilled.

This is live evidence for BAND and Lyzr only. The source correction for persisting future handoffs and alignment is offline-tested; it has not been applied to this historical record or reverified against the hosted database.

## Synthetic hosted acceptance

Owner-reported acceptance used synthetic Auth accounts and synthetic campaigns. It verified authenticated HTTP, owner isolation, anonymous rejection, private Storage, concurrent execution-budget reservations, idempotency, approval-gated export and persistence across API restart. The recorded test suite at that milestone passed 107 tests. This is application/runtime acceptance, not another sponsor inference run.

Permanent persistence migration execution and remote history were owner-confirmed. Earlier rollback-only validation was also owner-confirmed and ended in `ROLLBACK`; its scope did not include Auth HTTP or Storage HTTP. The later synthetic runtime acceptance covered those HTTP paths.

## Offline implementation verification

The sanitized release passed 111/111 regression tests in the existing `.venv-web` environment, with zero skips, failures or errors. GitHub Actions run [#46716735427](https://github.com/tafeemamair/campaigncrew-ai/actions/runs/46716735427) independently ran all 111 backend tests with zero skips or failures and passed the frontend production build. CI used fixture-only settings, both live flags at `0`, and no sponsor credentials or production service keys. Coverage includes owner-scoped repository behavior, synthetic hosted adapter requests, collaboration persistence success/failure, alignment retrieval, replay protection, campaign history, approval and ZIP content. These offline/CI results do not establish a hosted retest of the collaboration persistence correction.

Earlier accepted regression records remain distinct: the private development run and sanitized public-release candidate each recorded 82 passing tests; later persistence readiness recorded 91, the offline Supabase runtime adapter recorded 96, and the repository-contract correction recorded 107. The 111-test public CI result supersedes none of those historical records; their original evidence is retained in the private development record.

## Earlier published public release and CI

The earlier consolidated sanitized release was published at [d781c1727d0e0707e3a88a522d27ef6ce36b006e](https://github.com/tafeemamair/campaigncrew-ai/commit/d781c1727d0e0707e3a88a522d27ef6ce36b006e). GitHub Actions run [#46716735427](https://github.com/tafeemamair/campaigncrew-ai/actions/runs/46716735427) passed the backend suite and frontend production build. No live provider credentials or production service keys were provided to CI. Docker runtime verification remains unperformed.

## Final Phase 1G.6 publication

The Phase 1G.6 sanitized AdaL reviewer release is published on public `main` at [`c545c89`](https://github.com/tafeemamair/campaigncrew-ai/commit/c545c891a8e3234cb67dea312420761e95a87069), as a fast-forward descendant of the accepted base `bd1fbc7eaa8e112c79e62f38d753063b4d89f803`. GitHub Actions run [#46876280850](https://github.com/tafeemamair/campaigncrew-ai/actions/runs/46876280850) passed its backend regression and frontend production-build jobs. The exact sanitized candidate also passed 130 local regression tests with zero skips, failures or errors and a production build. These checks do not establish AdaL application-level inference or a new hosted runtime test.

## Public fixture demonstration

The independent Cloudflare Pages site is owner-accepted as publicly accessible and renders a deterministic seven-day fixture with copy/visual handoff disclosure. A browser Network inspection of a reload and fixture run recorded five same-origin requests and no external API, auth, sponsor or model request. See [`public-demo-network-check.md`](public-demo-network-check.md) for the exact observed scope. It does not use the authenticated application.

## AdaL evidence boundary

Phase 1G.4E verified standalone AdaL SDK inference using SDK 0.3.0, CLI 1.11.17 and model `chatgpt_web-gpt-6-sol`. The successful inference took 12.782 seconds and a 173-character response was captured. This establishes standalone SDK inference only.

The AdaL Quality Reviewer implementation and its regression tests are included in this release. The Phase 1G.5C owner harness received HTTP 401 at the authenticated reviewer-status preflight. It stopped before creating a fixture campaign; `review_request_attempted` remained false. No AdaL reviewer request or application-level inference was dispatched. Therefore application-level AdaL reviewer execution remains incomplete and is not claimed here.

## Other sponsor evidence

- BAND and Lyzr: owner-accepted application-level live campaign evidence, limited to those two integrations.
- Finch: CampaignCrew runtime integration unverified.
- Agent37: CampaignCrew runtime integration unverified.

The final Phase 1G.6 candidate passed 130 regression tests with zero skips, failures or errors and passed the frontend production build. GitHub Actions run [#46876280850](https://github.com/tafeemamair/campaigncrew-ai/actions/runs/46876280850), associated with release commit [`c545c89`](https://github.com/tafeemamair/campaigncrew-ai/commit/c545c891a8e3234cb67dea312420761e95a87069), passed both backend regression and frontend build jobs. This is local/CI verification; it is not a new hosted runtime test.
