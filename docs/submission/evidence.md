# Accepted evidence summary

This note separates owner-confirmed activity from local tests. Historical identifiers, provider payloads, Auth identities, database exports and private artifacts are intentionally omitted.

## Actual live BAND/Lyzr campaign

The owner verified one private CRC campaign with persisted execution status `succeeded`, two Lyzr calls, eight BAND requests, a zero-revision limit and zero unresolved execution attempts. The campaign was approved and exported; its private ZIP was verified against the stored digest. Copy feedback indicated unresolved alignment. The historical campaign contains zero persisted handoff rows, which is the known visibility defect addressed by the Phase 1F.6B correction. The record and artifact remain unchanged; no messages were fabricated or backfilled.

This is live evidence for BAND and Lyzr only. The source correction for persisting future handoffs and alignment is offline-tested; it has not been applied to this historical record or reverified against the hosted database.

## Synthetic hosted acceptance

Owner-reported acceptance used synthetic Auth accounts and synthetic campaigns. It verified authenticated HTTP, owner isolation, anonymous rejection, private Storage, concurrent execution-budget reservations, idempotency, approval-gated export and persistence across API restart. The recorded test suite at that milestone passed 107 tests. This is application/runtime acceptance, not another sponsor inference run.

Permanent persistence migration execution and remote history were owner-confirmed. Earlier rollback-only validation was also owner-confirmed and ended in `ROLLBACK`; its scope did not include Auth HTTP or Storage HTTP. The later synthetic runtime acceptance covered those HTTP paths.

## Offline implementation verification

The sanitized replacement passed 111/111 offline regression tests in the existing `.venv-web` environment, with zero skips, failures or errors. Coverage includes owner-scoped repository behavior, synthetic hosted adapter requests, collaboration persistence success/failure, alignment retrieval, replay protection, campaign history, approval and ZIP content. The Next.js 16.4.6 production build succeeded before this release-consolidation-only change; frontend source and the static demo are unchanged. These checks do not establish a hosted retest of the latest collaboration persistence code.

Earlier accepted regression records remain distinct: the private development run and sanitized public-release candidate each recorded 82 passing tests; later persistence readiness recorded 91, the offline Supabase runtime adapter recorded 96, and the repository-contract correction recorded 107. The current 110-test result supersedes none of those historical records; their original evidence is retained in the private development record.

## Public fixture demonstration

The independent Cloudflare Pages site is owner-accepted as publicly accessible and renders a deterministic seven-day fixture with copy/visual handoff disclosure. A browser Network inspection of a reload and fixture run recorded five same-origin requests and no external API, auth, sponsor or model request. See [`public-demo-network-check.md`](public-demo-network-check.md) for the exact observed scope. It does not use the authenticated application.

## Other sponsor evidence

- AdaL: owner-confirmed text-only interaction in AdaL Desktop; no programmatic CampaignCrew integration.
- Finch: CampaignCrew runtime integration unverified.
- Agent37: CampaignCrew runtime integration unverified.
