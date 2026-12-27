# Contributing to CampaignCrew AI

CampaignCrew is a human-reviewed Visual + Copy agent workflow with a deterministic public demo. We welcome bug reports, documentation corrections, and suggestions for improving safe, reproducible development.

## Before contributing

- Check existing issues and describe your proposed change before starting a substantial implementation.
- Use the fixture-only demo or an isolated local environment as documented in [docs/setup.md](docs/setup.md).
- Do not send real campaign briefs, personal data, private artifacts, service credentials, or third-party confidential material in issues or pull requests.
- Keep all live generation and optional reviewer flags disabled for ordinary development and CI. Never make live provider calls as part of tests.
- Submit only material you have the right to share. Respect third-party licenses and retain any required attribution. Repository licensing is under review; consult the maintainer before submitting substantial code contributions.

## Development workflow

1. Create a focused branch from `main`.
2. Make a small change with documentation and regression tests where appropriate.
3. Run offline checks and report their actual outcomes. Do not substitute fixture or standalone SDK evidence for hosted or integrated runtime verification.
4. Open a pull request describing the change, test results, scope, and any known limitations.

From the repository root in the configured Python environment:

```powershell
python -m unittest discover -s tests
Push-Location frontend
npm ci
npm run build
Pop-Location
```

See [docs/setup.md](docs/setup.md) for prerequisites and safe configuration. Do not use production credentials, modify a hosted database, or enable sponsor integrations without explicit authorization.

## Reporting security issues

Do not post exploit details or credentials publicly. Use GitHub's private vulnerability reporting feature if it is enabled, or request a private reporting channel from the maintainer without disclosing sensitive details in a public issue.

## Review priorities

Changes should preserve owner isolation, approval-before-export, budget enforcement, fixture determinism, and the distinction between verified and unverified provider integrations. The maintainer reviews contributions before merging; no response or release schedule is guaranteed.
