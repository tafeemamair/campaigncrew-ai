# Submission readiness and evidence boundaries

## Submission description

CampaignCrew is a human-reviewed Visual + Copy agent workflow for marketing campaign creation. It turns a brief into creative direction, platform-specific copy and a seven-day calendar, then records the handoff and requires approval before export. A separate fixture-only static demo is publicly available.

## Evidence categories

- **Actual live provider evidence:** One owner-accepted CRC campaign used Lyzr and BAND, with two Lyzr calls, eight BAND operations, zero revisions, approval and export. Alignment feedback remained unresolved. This proves these two integrations only.
- **Synthetic hosted acceptance:** Isolated accounts and synthetic campaigns verified authenticated HTTP access, owner separation, private Storage, budget reservation, persistence, approval and approved-only export. These tests did not call sponsors.
- **Offline verification:** The Phase 1G.6 candidate passed 130 regression tests with zero skips, failures or errors and passed the Next.js production build. This does not claim a hosted application retest.
- **AdaL:** Standalone SDK inference is verified. The reviewer implementation is included, but application-level reviewer execution remains incomplete: owner authentication returned HTTP 401 before any reviewer request or inference.
- **Static demonstration evidence:** Owner browser evidence confirms public access and deterministic fixture rendering. The observed Chrome Network session recorded five same-origin requests, including the fixture fetch, and no external API or provider calls; the scope is documented in `public-demo-network-check.md`.
- **Unverified containers:** Dockerfiles and Compose are published, but no image or container runtime verification has been performed.
- **Unverified integrations:** Finch and Agent37 do not have accepted CampaignCrew runtime evidence. AdaL application-level reviewer execution remains unverified.

## Remaining readiness items

1. Select a repository license before claiming an open-source license.
2. The authenticated application has not been deployed. Any future hosting requires separate review of hosting and secret management; the existing Pages site serves only the static fixture demo.
3. Perform a bounded hosted verification of the collaboration persistence correction before describing it as hosted-verified. Do not repeat historical campaign checks or provider calls.
4. Keep live generation disabled in ordinary demonstrations. A further sponsor call requires separate owner authorization.

GitHub Actions run [#46876280850](https://github.com/tafeemamair/campaigncrew-ai/actions/runs/46876280850), for release commit [`c545c89`](https://github.com/tafeemamair/campaigncrew-ai/commit/c545c891a8e3234cb67dea312420761e95a87069), passed both the backend regression and frontend production-build jobs. Local verification of that exact sanitized candidate recorded 130 tests with zero skips, failures or errors and a successful frontend production build. This does not establish AdaL application-level inference or a new hosted application test.
