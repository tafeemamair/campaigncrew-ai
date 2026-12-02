# Regression environment record

## Final candidate result

The earlier public candidate ran 111 tests in `.venv-web`: **111 passed, 0 skipped, 0 failed, 0 errors**. The Phase 1G.6 sanitized candidate is verified separately below. The environment includes the web dependencies declared by `requirements-web.txt` and executes API, authentication, export and rendering tests.

## Phase 1G.6 sanitized candidate

The exact candidate based on public HEAD `bd1fbc7eaa8e112c79e62f38d753063b4d89f803` passed **130 tests, 0 skipped, 0 failed, 0 errors** in the isolated `.venv-web` environment. The Next.js production build also passed. These are local candidate checks; they do not establish a new hosted application test or AdaL reviewer inference. The candidate keeps AdaL review and live generation disabled by default and does not change any file in `public-demo/`.

GitHub Actions run [#46876280850](https://github.com/tafeemamair/campaigncrew-ai/actions/runs/46876280850) for release commit [`c545c89`](https://github.com/tafeemamair/campaigncrew-ai/commit/c545c891a8e3234cb67dea312420761e95a87069) passed the backend regression and frontend production-build jobs.

The earlier 14 skips came from an initial run using the global Python 3.14 interpreter, which did not have FastAPI, httpx, or Pillow installed. The test suite's optional-dependency guards skipped the following cases:

| Test | Skip condition |
|---|---|
| `test_api_runtime.ApiRuntimeTests.test_authenticated_workflow_with_supabase_repository_over_mock_http` | FastAPI/httpx not installed |
| `test_api_runtime.ApiRuntimeTests.test_campaign_persistence_500_logs_only_sanitized_upstream_category` | FastAPI/httpx not installed |
| `test_api_runtime.ApiRuntimeTests.test_fixture_demo_is_stateless_and_live_generation_stays_disabled` | FastAPI/httpx not installed |
| `test_api_runtime.ApiRuntimeTests.test_live_handoff_persistence_failure_cannot_succeed_or_replay` | FastAPI/httpx not installed |
| `test_api_runtime.ApiRuntimeTests.test_live_persistence_failure_stops_before_provider_factory` | FastAPI/httpx not installed |
| `test_api_runtime.ApiRuntimeTests.test_live_timeout_becomes_uncertain_and_blocks_new_attempts` | FastAPI/httpx not installed |
| `test_api_runtime.ApiRuntimeTests.test_mocked_live_workflow_persists_budgets_and_never_replays_idempotency` | FastAPI/httpx not installed |
| `test_api_runtime.ApiRuntimeTests.test_persistent_owner_scoped_history_approval_and_export` | FastAPI/httpx not installed |
| `test_api_runtime.ApiRuntimeTests.test_rejection_is_durable_and_cannot_export` | FastAPI/httpx not installed |
| `test_api_runtime.ApiRuntimeTests.test_supabase_export_route_stores_only_approved_owner_artifacts` | FastAPI/httpx not installed |
| `test_api_runtime.ApiRuntimeTests.test_supabase_repository_rejects_invalid_principal_before_http` | FastAPI/httpx not installed |
| `test_api_runtime.ApiRuntimeTests.test_verifier_503_logs_only_sanitized_failure_category` | FastAPI/httpx not installed |
| `test_web_optional.OptionalWebTests.test_api_review_export` | FastAPI/httpx not installed |
| `test_web_optional.OptionalWebTests.test_render_png` | Pillow not installed |

No required coverage was lost. All 14 skipped cases passed when the same suite was run under `.venv-web`. GitHub Actions run [#46716735427](https://github.com/tafeemamair/campaigncrew-ai/actions/runs/46716735427) executed the published workflow. The backend job reported `Ran 111 tests` and `OK`, with no skips or failures.

## CI and containers

The GitHub Actions run passed both jobs: backend regression tests and the frontend production build. It used fixture tests and placeholder public frontend settings, received no provider credentials or Supabase service-role secret, and set both live-generation flags to `0`.

The Dockerfiles and Compose configuration are included for an optional local run. No Docker image was built and no container runtime test was performed. Docker was not installed or started for this work.
