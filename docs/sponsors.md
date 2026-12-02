# Sponsor integration disclosure

CampaignCrew distinguishes a provider call, a fixture test and an owner-confirmed interaction. A capability listed here as unverified must not be presented as a completed CampaignCrew integration.

| Sponsor | Evidence | Submission wording |
|---|---|---|
| BAND | Accepted live bidirectional message transport and one controlled campaign using the registered Visual and Copy agents. The campaign used eight BAND operations. | Integrated and live-verified in the accepted campaign. |
| Lyzr | Accepted standalone structured inference and one controlled campaign using two Lyzr calls. | Integrated and live-verified in the accepted campaign. |
| AdaL | Owner-verified standalone SDK inference in Phase 1G.4E: SDK 0.3.0, CLI 1.11.17, model `chatgpt_web-gpt-6-sol`, 12.782 seconds, with a 173-character response captured. The AdaL Quality Reviewer implementation and regression tests are included. The application-level owner acceptance stopped at HTTP 401 before sending a reviewer request. | Standalone SDK inference verified; CampaignCrew application-level reviewer execution remains incomplete. Do not claim an application-level inference. |
| Finch | Synthetic/offline adapter work and native discovery evidence do not establish a CampaignCrew runtime invocation. | CampaignCrew integration unverified. |
| Agent37 | No successful CampaignCrew Cloud API call. | CampaignCrew integration unverified. |

The accepted live campaign was approved and exported by its owner, with seven calendar entries, zero revisions and unresolved alignment feedback. Its private identifiers, provider payloads and artifact are excluded. Synthetic hosted acceptance uses isolated test accounts and does not count as live sponsor inference.

The Phase 1G.6 candidate passed 130 regression tests with no skips or failures and passed the frontend production build. No AdaL reviewer request was dispatched in the stopped owner harness. No sponsor inference is performed by the static public demo.
