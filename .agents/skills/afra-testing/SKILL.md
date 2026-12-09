---
name: afra-testing
description: Pytest, Playwright, unit testing, integration testing, regression testing, security testing, AI evaluation, and E2E acceptance testing.
---

# AFRA Testing & Quality Assurance Skill

## Purpose
Guide the test architecture, test implementation, regression protection, and quality verification across all AFRA layers: unit tests, database integration tests, FastAPI route tests, tenant isolation suites, AI evaluation benchmarks, and Playwright end-to-end acceptance tests.

## When to Use
- Adding unit tests for new normalization, signature, or domain logic.
- Implementing integration tests with PostgreSQL and test fixtures.
- Adding API tests using `httpx.AsyncClient` or FastAPI `TestClient`.
- Authoring security tests for tenant isolation and authentication boundaries.
- Creating benchmark datasets and running AI evaluation suites.
- Verifying that zero regressions are introduced into existing test suites.

## Required Inputs
- Target component, service, or API route.
- Acceptance criteria and edge cases to verify.
- Test category: `unit`, `integration`, `api`, `security`, `e2e`, or `ai_eval`.
- Ground-truth test fixtures or synthetic report files.

## Execution Procedure
1. **Locate Target Suite:**
   - Unit tests: `tests/unit/`
   - Integration tests: `tests/integration/`
   - API tests: `tests/api/`
   - Security tests: `tests/security/`
   - E2E acceptance tests: `tests/e2e/`
   - Core pipeline regression tests: `tests/test_normalize.py`, `tests/test_audit_signatures.py`, `tests/test_real_report.py`, `tests/test_report_loader.py`.
2. **Fixture Setup:** Use factory functions or synthetic fixtures. Never rely on production databases or external cloud endpoints in unit/integration tests.
3. **Assertion Design:** Write explicit, focused assertions. Avoid tautological assertions. Test both positive execution and boundary/error conditions.
4. **Tenant Isolation Verification:** Always include negative tests confirming Organization A cannot access Organization B's entities.
5. **Regression Verification:** Run the full test suite and confirm 100% pass rate:
   ```powershell
   $env:PYTHONPATH="src"
   .\.venv\Scripts\python.exe -m pytest -q
   ```
6. **Code Quality Verification:** Run linter and type checker:
   ```powershell
   .\.venv\Scripts\python.exe -m ruff check .
   .\.venv\Scripts\python.exe -m mypy src/afra
   ```

## Quality Requirements
- **Determinism:** Tests must never depend on wall-clock time, randomized UUIDs, or nondeterministic dict ordering.
- **Fast Feedback:** Unit and API tests must execute within seconds.
- **Zero Regressions:** Preserve existing regression coverage. Use the latest verified counts in `docs/PROJECT_STATE.md`.
- **Isolation:** Tests must not leave residual state in databases or the filesystem between test runs.

## Security Considerations
- Test data must be 100% synthetic. Never include real customer credentials, tokens, or live URLs.
- Verify security boundaries explicitly with dedicated negative test cases.
- Mock all outbound network requests in automated test suites.

## Verification Checklist
- [ ] All existing and new tests for the task pass (`pytest -q`).
- [ ] Zero lint violations reported by `ruff check .`.
- [ ] Zero type errors reported by `mypy src/afra`.
- [ ] Negative test cases confirm error codes (400, 401, 403, 404, 422).
- [ ] No temporary files or test artifacts leaked outside `tmp/` or `.pytest_cache/`.

## Expected Output
Comprehensive, reproducible test suites providing high-confidence verification and regression prevention across the entire application stack.
