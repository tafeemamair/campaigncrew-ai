# Published public release sequence

The consolidated sanitized release is published on public `main` as commit [d781c1727d0e0707e3a88a522d27ef6ce36b006e](https://github.com/tafeemamair/campaigncrew-ai/commit/d781c1727d0e0707e3a88a522d27ef6ce36b006e), a normal descendant of the prior release `d91c1c43e66bc41dab060cfb44c6c9995835382c`.

1. [dc038d1](https://github.com/tafeemamair/campaigncrew-ai/commit/dc038d1) — `security: remove private historical evidence references`; includes the reviewed application and persistence source, regression updates, and historical evidence sanitization correction.
2. [d03cf53](https://github.com/tafeemamair/campaigncrew-ai/commit/d03cf53) — `ci: add fixture-only regression and frontend build checks`; adds a least-privilege workflow without provider or production database credentials.
3. [d781c17](https://github.com/tafeemamair/campaigncrew-ai/commit/d781c17) — `build: add optional local containers and release evidence`; adds Dockerfiles, Compose and ignore files, setup guidance, test and browser records, and submission documentation.

GitHub Actions run [#46716735427](https://github.com/tafeemamair/campaigncrew-ai/actions/runs/46716735427) passed the 111-test backend suite with zero skips or failures and passed the frontend production build. Docker image and container runtime verification has not been performed.
