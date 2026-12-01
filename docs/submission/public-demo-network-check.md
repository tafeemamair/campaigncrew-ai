# Public demo browser network check

- Date: 2026-12-01 (Asia/Kolkata)
- URL: `https://campaigncrew-ai.pages.dev/`
- Method: Chrome DevTools Network panel during a page reload and one click on **Run deterministic demo**.
- Result: the fixture loaded, and the seven-day campaign rendered.

The five observed requests all returned HTTP 200 from the same origin:

1. `/` — document
2. `/styles.css` — stylesheet
3. `/app.js` — script
4. `/favicon.ico` — browser icon request
5. `/campaign.json` — fixture fetch triggered by the demo button

No cross-origin API, authentication, sponsor, or model request appeared in this observed session. This records the deployed demo interaction inspected; it is not a claim about other deployments or unobserved browser sessions.
