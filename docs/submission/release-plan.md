# Proposed public commit sequence

Create these as separate normal descendants of the accepted public `main` after the consolidated candidate is accepted:

1. `security: remove private historical evidence references` — remove the hard-coded historical campaign fallback, use generic smoke output paths, and retain the regression that unknown campaigns cannot load absent history.
2. `ci: add fixture-only regression and frontend build checks` — add the least-privilege, secret-free GitHub Actions workflow.
3. `build: add optional local containers and release evidence` — add the backend/frontend Dockerfiles, Compose and ignore files, setup guidance, regression skip record, browser network record, and updated submission readiness.

The sequence is a preparation plan only. No commit has been created or pushed from this candidate, and no CI run or container runtime verification is claimed.
