# Contributor guidance

## Established patterns and user-facing changes

- Preserve the project's established architecture, stable API boundaries, authentication patterns, shared GOV.UK components and interaction flows.
- Get explicit user approval before implementing a material change to an established pattern, visual treatment or user-facing flow. Before asking, describe the proposed change, why it is needed, and which boundaries, components or screens it affects.
- An explicit request to make a specific change is approval for that named change only. Do not treat it as approval for adjacent redesigns or unrelated pattern changes.
- Routine fixes that restore or consistently apply an approved pattern do not need separate approval.

## General implementation guidance

- Keep changes focused and modular; use the existing shared components and application APIs.
- Keep application logic separate from visual logic and cover boundary behavior with tests.
- Update relevant documentation when architecture, security, identity or retention behavior changes.

## Checks before an LLM-requested commit

- Whenever the user asks for a commit, run these checks manually before committing; do not add or rely on an automatic Git hook:
  - `python -m unittest discover -s tests -v`
  - `git diff --check`
  - `zizmor --persona auditor .github/workflows`
  - `detect-secrets scan`
- Use zizmor's auditor persona so lower-confidence findings are visible; do not treat a clean default-persona scan as a complete workflow audit. If `zizmor` or `detect-secrets` is unavailable, use `uvx --from zizmor zizmor --persona auditor .github/workflows` and `uvx --from detect-secrets detect-secrets scan` when available. Do not add scanner dependencies or generated scanner environments to the repository.
- Run the secrets scan against the working tree. Review newly reported candidates before committing. Do not suppress a candidate merely because it resembles a known false positive; confirm its source and purpose first.
- GitHub Actions runs the same workflow audit and a `detect-secrets-hook` scan of all tracked files in `.github/workflows/security-checks.yml`. The committed `.secrets.baseline` records only the seven reviewed candidates below; CI must check against this baseline and must not regenerate it automatically.
- Known `detect-secrets` false positives from the scan on 13 December 2026:
  - `assets/javascripts/govuk-frontend-6.5.1.min.mjs:1` and `examples/plotlydash-basic/assets/javascripts/govuk-frontend-5.14.0.min.js:1`: vendor GOV.UK Frontend bundles; the keyword detector matches the word `password` in minified library code.
  - `docker-compose.yml:8`: `DASH_SECRET_KEY` uses the documented `local-docker-only-change-me` development placeholder. Confirm deployments override it with a private value; never reuse the placeholder outside local development.
  - `tests/test_admin_management.py:296`, `tests/test_audit_log.py:230`, `tests/test_basic_validation_web.py:15`, and `tests/test_identity_web.py:57`: non-production test-only Flask secret keys.
- These known findings explain current scanner output; they do not make new or changed findings safe. Do not mark `zizmor` findings as false positives without review. Report unresolved security findings alongside the test results before committing.
