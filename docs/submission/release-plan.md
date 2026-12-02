# Earlier published public release sequence

The consolidated sanitized release is published on public `main` as commit [d781c1727d0e0707e3a88a522d27ef6ce36b006e](https://github.com/tafeemamair/campaigncrew-ai/commit/d781c1727d0e0707e3a88a522d27ef6ce36b006e), a normal descendant of the prior release `d91c1c43e66bc41dab060cfb44c6c9995835382c`.

1. [dc038d1](https://github.com/tafeemamair/campaigncrew-ai/commit/dc038d1) — `security: remove private historical evidence references`; includes the reviewed application and persistence source, regression updates, and historical evidence sanitization correction.
2. [d03cf53](https://github.com/tafeemamair/campaigncrew-ai/commit/d03cf53) — `ci: add fixture-only regression and frontend build checks`; adds a least-privilege workflow without provider or production database credentials.
3. [d781c17](https://github.com/tafeemamair/campaigncrew-ai/commit/d781c17) — `build: add optional local containers and release evidence`; adds Dockerfiles, Compose and ignore files, setup guidance, test and browser records, and submission documentation.

GitHub Actions run [#46716735427](https://github.com/tafeemamair/campaigncrew-ai/actions/runs/46716735427) passed the 111-test backend suite with zero skips or failures and passed the frontend production build. Docker image and container runtime verification has not been performed.

The final Phase 1G.6 release is [`c545c891a8e3234cb67dea312420761e95a87069`](https://github.com/tafeemamair/campaigncrew-ai/commit/c545c891a8e3234cb67dea312420761e95a87069), a normal descendant of `bd1fbc7eaa8e112c79e62f38d753063b4d89f803`. It includes the sanitized AdaL Quality Reviewer implementation, regression coverage and submission documentation. Its 130-test local regression run and frontend production build passed; GitHub Actions run [#46876280850](https://github.com/tafeemamair/campaigncrew-ai/actions/runs/46876280850) passed both jobs. The reviewer's application-level AdaL execution remains unverified.
