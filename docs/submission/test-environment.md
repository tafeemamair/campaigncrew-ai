# Regression environment record

## Final candidate result

The sanitized replacement candidate ran 111 tests in the existing `.venv-web` environment: **111 passed, 0 skipped, 0 failed, 0 errors**. This environment includes the web dependencies declared by `requirements-web.txt`. It confirms the API-route, authentication, private export, and image-rendering tests executed.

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

No required coverage was lost. All 14 skipped cases passed when the same suite was run under `.venv-web`. The CI workflow installs the declared web dependencies and runs the complete suite; CI has been configured but not yet executed.

## CI and containers

The GitHub Actions workflow uses fixture tests and placeholder public frontend settings. It receives no provider credentials or Supabase service-role secret. Both live-generation flags are set to `0`.

The Dockerfiles and Compose configuration were prepared for an optional local run. No Docker image was built and no container runtime test was performed. Docker was already present on the workstation; it was not installed or started for this work.
