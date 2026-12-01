# Submission readiness and evidence boundaries

## Submission description

CampaignCrew is a human-reviewed Visual + Copy agent workflow for marketing campaign creation. It turns a brief into creative direction, platform-specific copy and a seven-day calendar, then records the handoff and requires approval before export. A separate fixture-only static demo is publicly available.

## Evidence categories

- **Actual live provider evidence:** One owner-accepted CRC campaign used Lyzr and BAND, with two Lyzr calls, eight BAND operations, zero revisions, approval and export. Alignment feedback remained unresolved. This proves these two integrations only.
- **Synthetic hosted acceptance:** Isolated accounts and synthetic campaigns verified authenticated HTTP access, owner separation, private Storage, budget reservation, persistence, approval and approved-only export. These tests did not call sponsors.
- **Offline correction evidence:** The collaboration-persistence correction passed 110/110 offline tests and a frontend production build. This local result does not claim a hosted retest or a new deployment.
- **Static demonstration evidence:** Owner browser evidence confirms public access and deterministic fixture rendering. The observed Chrome Network session recorded five same-origin requests, including the fixture fetch, and no external API or provider calls; the scope is documented in `public-demo-network-check.md`.
- **Unverified integrations:** AdaL, Finch and Agent37 do not have accepted programmatic CampaignCrew integration evidence.

## Remaining readiness items

1. Review and explicitly authorize publication of the consolidated candidate. No push or deployment is included here.
2. GitHub Actions and Docker configuration are prepared only. CI execution and Docker image/container verification remain pending; Docker was not installed or started.
3. Select a repository license before claiming an open-source license.
4. Deploy the authenticated application separately only after its owner has reviewed hosting and secret management. The existing Pages site is the static fixture demo, not this backend.
5. Perform a bounded hosted verification of the new collaboration persistence code before describing it as hosted-verified. Do not repeat historical campaign checks or provider calls.
6. Keep live generation disabled in ordinary demonstrations. A further sponsor call requires separate owner authorization.
