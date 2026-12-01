# Five-minute demonstration

## 0:00–0:30 — Problem and scope

Introduce CampaignCrew as a two-agent marketing workflow with human review. Clarify that the public Pages site is a deterministic fixture demo and that the authenticated local application is separate.

## 0:30–1:15 — Public fixture demo

Open the Cloudflare Pages demo. Point out the fixture-only disclosure, deterministic campaign brief, seven-day output and visual/copy handoff. Explain that the page makes no sponsor or backend request.

## 1:15–2:00 — Architecture and safety

Show the flow: Visual concept → Copy draft and feedback → campaign calendar → human approval → private export. Explain owner-scoped persistence, server-only service key, 2 Lyzr / 8 BAND operation caps, zero revision limit and default-off live gates. No live operation is started during this demo.

## 2:00–3:15 — Authenticated dashboard

If the local authenticated app is configured, sign in with a prepared account and create a deterministic fixture campaign. Show the creative, copy and calendar tabs, then the ordered collaboration handoffs and alignment result. Keep all provider secrets and personal campaign data off-screen.

## 3:15–4:15 — Human approval and export

Show that export is blocked before approval. Approve the synthetic fixture, download the ZIP, and briefly identify `campaign.json` and `calendar.csv`. Make clear that the export is private and approval-gated.

## 4:15–5:00 — Evidence and honest boundaries

Report the accepted BAND/Lyzr live evidence separately from synthetic hosted checks and offline tests. State that the latest collaboration persistence correction is offline-tested but awaits hosted retest. Do not claim programmatic AdaL, Finch or Agent37 integration. Close with no new sponsor calls, paid resources or public deployment changes.
