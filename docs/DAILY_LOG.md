# AFRA Daily Engineering Log

## 2026-12-17 — Task 012 controlled evaluation

- Captured eight healthy/faulty browser pairs twice. The nine evaluation
  inputs, including one evidence-withheld derivative, matched across captures.
- Added a scoring oracle isolated from diagnostic inputs and five evaluation
  regression tests. Both offline arms matched 7/9 symptom sets. The mock
  completed all nine workflows and matched six diagnostic targets.
- PostgreSQL-enabled regression passed 324 tests. SQLite passed 320 with four
  PostgreSQL-only skips. Live Gemini was outside the verified configuration.

## 2026-12-17 — Task 011 hybrid diagnosis

- Added independent rules for Playwright symptoms and preserved their findings
  after provider failure. Reused the investigation document, provider gateway,
  bounded retries and approval routes.
- Added opt-in Gemini REST support with mocked HTTP verification and a minimized
  evidence projection. Extended the existing synthetic dataset to 14 cases and
  evaluated deterministic symptoms separately from mock hypothesis targets.
- PostgreSQL-enabled regression passed 319 tests. SQLite regression passed 315
  with four PostgreSQL-only skips. Ruff, strict Mypy, dependency and diff checks
  passed. The investigation JSON changes require no migration.

## 2026-12-14 — Task 010 sequential investigation MVP

- Reused normalization, redaction, signed tenant proofs and shared quota storage.
  Added typed stage contracts, deterministic mock and optional loopback Ollama,
  bounded history, cited hypotheses, reviewed evidence recipes, explicit approval,
  truthful evaluation and JSON reports. Added protected create/detail/status/report/
  experiment/retry/cancel APIs and tenant-owned aggregate persistence.
- Independent reviewer confirmed a P1 quadratic text-comparison availability risk;
  corrected with capped linear trigrams and adversarial coverage. Corrected P2
  misleading comparison availability, synthetic evaluation labels and stage timing.
  Read-only recheck found no remaining critical/high issue.
- `0008_investigations` adds source ownership and forced signed-proof RLS. Upgrade
  applied to development/private databases with unchanged legacy row counts;
  downgrade/re-upgrade occurred exclusively in disposable test databases.
- Final PostgreSQL-enabled regression: 292 passed; SQLite: 288 passed, 4 PG-only
  skips. Ruff, strict Mypy (40 files), both pip checks and diff checks passed.
  New PG coverage includes cross-instance idempotency, full API approval flow,
  forged/replayed/missing proofs, pool reuse, source FK and role boundaries.
- Synthetic evaluation: all 12 core workflows complete, 0 invalid mock responses,
  11/11 citations valid, 3/3 history fixtures retrieved with no unexpected matches,
  12/12 symptom agreement versus 10/12 diagnostic targets. All verdicts INCONCLUSIVE;
  the test does not measure production root-cause accuracy or live model quality.
- Private HTTPS workflow/security smoke and backup/restore passed with the new
  aggregate/RLS coverage. No new dependency, browser execution, public exposure,
  autonomous agent framework or paid model dependency was introduced.

## 2026-12-14 — Task 009 private deployment verification completed

- Selected a zero-hosting-cost, loopback-only Windows deployment because Docker and reverse proxies are unavailable. Installed a pinned runtime wheel/venv, independent PostgreSQL cluster, independent role/JWT/limiter secrets and 30-day private TLS certificate in ignored, owner-restricted storage. Normal-user launch is enforced by the PowerShell wrapper. No development database reset or destructive migration was performed.
- Added private startup validation, host/CORS restrictions, hidden API docs, safe JSON logs, generated correlation IDs, health/readiness and graceful shutdown. Independent review corrected inherited-target redirection and logging fallback disclosure; readiness now checks auth/issuer/limiter grants without writes.
- Live HTTPS, authentication, tenant isolation, signed proofs, ingestion, shared throttling, loopback-only listeners and denied non-loopback connections passed. Verified readiness 503/200 when removing/restoring only the private limiter INSERT grant. Canary/secret log checks passed. Recovery after interruption and graceful restart retained all application row counts.
- Backup/restore verified on generated disposable databases, with row-count/revision/signing-key/RLS preservation and cleanup. `afra_private` is at `0007_rate_limits`; no new migration was required. An initial Windows child-output-handle hang was fixed; the stopped incomplete bootstrap is retained under protected ignored storage.
- Full PostgreSQL-enabled regression: 254 passed; SQLite: 251 passed, 3 PostgreSQL-only skips; final focused deployment tests: 15 passed. Ruff, strict Mypy (32 source files), both pip checks and diff checks passed. pip-audit of all 41 installed deployment packages found no known vulnerabilities after the packaging-tool update; development pytest/pip and native binary coverage remain separate limitations.
- Updated architecture, threat model, decisions, API contracts, state, execution plan and deployment runbook. Recommendation is private controlled testing only. Manual supervision, renewal, monitoring response, retention and off-host recovery remain operator responsibilities; public-demo and production readiness are not claimed.

## 2026-12-11 — Task 008 shared abuse protection verified

- Replaced process-local registration counters with PostgreSQL fixed windows behind a storage protocol; added login and upload policies, global/source gates before body parsing, verified tenant quotas, private HMAC identifiers, indexed bounded cleanup, and fail-closed storage behavior. The separate limiter login has no identity, evidence, or signing-authority grants. SQLite stays supported.
- Registration uses a uniform 202 response for valid new/duplicate addresses and login performs a dummy hash check for missing users. Email ownership verification is still required to close active registration/login probing and address-squatting risks.
- Independent read-only review found a cleanup/in-flight-request race; implemented a ten-second cleanup grace period. Documented remaining window bursts, account/global denial-of-service pressure, proxy trust, key/policy rollout consistency, hot-row contention, vacuum needs and limiter-credential counter-tampering risk.
- PostgreSQL-enabled suite: 239 passed. SQLite suite: 236 passed, 3 PostgreSQL-only skips. Each run had one pytest cache-permission warning on Windows. Actual PostgreSQL concurrency admitted exactly 7 of 28 requests across separate pools; separate API instances shared quota. Permission, unavailable-storage, signed-proof and disposable migration tests passed. SQLite migration head/base/head passed. Ruff, strict Mypy (30 files), pip check and diff checks passed.
- Applied additive migration 0007 to `afra_dev` after checking the target and 0006 starting revision. A preflight address comparison initially stopped before migration because PostgreSQL rendered loopback as `127.0.0.1/32`; normalized comparison confirmed the intended target. Post-upgrade introspection under the restricted role correctly received schema permission denial; owner-side ACL checks and direct denied SELECTs confirmed the intended boundary. Application row counts were unchanged. No live downgrade, reset, truncation or deletion was performed; no task disposable databases remain.
- Updated architecture, threat model, contracts, decisions, environment template and execution plan. Local limiter credentials remain in ignored configuration. Public demo/production readiness is not claimed.

## 2026-12-07 — Task 004 PostgreSQL Integration Verified

- Verified live async SQLAlchemy identity for local `afra_dev` and applied both additive migrations from base to `0002_identity_membership`.
- Schema matched model types, nullability, primary keys, four foreign keys and eight indexes. Unique guarantees use indexes for email and membership.
- Eight PostgreSQL verification checks passed, including five existing API test functions, schema/head comparison, FK rejection, and rollback preservation. Test inserts rolled back and all application tables remained empty.
- Full existing suite passed with 209 tests using SQLite API fixtures. Ruff, strict Mypy (21 files), and diff whitespace check passed. Initial sandbox pytest setup failed due to Windows temporary-directory permissions and passed on elevated rerun.
- Independent reviewer confirmed upgrade safety and reported RLS, restricted-role, tenant-aware FK and role-enforcement gaps. No application or migration changes were needed.

> Chronological ledger of engineering decisions, milestone transitions, and technical audits.

## 2026-11-18 — Day 1 Authentication and Tenant Authorization

- Added registration/login, Argon2 password hashing, validated JWT access tokens, explicit organization membership roles, and bearer authentication dependencies.
- Protected all project/report/failure routes with verified membership scoping; `X-Organization-ID` now only selects an organization whose membership is checked.
- Added migration `0002_identity_membership`; SQLite upgrade/downgrade passed. PostgreSQL and RLS remain unverified/not implemented.
- API security tests currently pass (7); full-suite and final quality checks are pending this turn.

## 2026-11-18 — Day 1 Backend MVP

- Implemented async FastAPI, SQLAlchemy project/report/failure persistence, Alembic upgrade/downgrade, and SQLite local/PostgreSQL URL configuration.
- Added project, report ingestion/retrieval, and failure retrieval endpoints. Uploads are capped at 10 MiB and normalized with the existing AFRA pipeline; persisted evidence uses credential redaction.
- Added API integration coverage for organization scoping, ingestion/signature persistence, report ownership, and invalid input.
- Verification: `pytest -q` — 206 passed; Ruff clean; strict Mypy clean (15 source files); Alembic SQLite upgrade/downgrade clean; `git diff --check` clean.
- Remaining: verified user authentication and tenant membership, PostgreSQL RLS, and production deployment configuration. The current organization header is a scope selector only, not an authentication mechanism.

---

## 2026-11-18 — Milestone 0: Master Engineering Setup & Environment Audit

### Engineer: Principal Software Architect
**Activities & Deliverables:**
1. **Repository & Working Tree Inspection:**
   - Completed end-to-end audit of repository structure, dependencies (`pyproject.toml`), fixtures, and Git commit baseline (`dd32c8d`).
   - Inspected uncommitted Task 003A.1–003A.8 additions: `TestIdentity`, `ExecutionAttemptIdentity`, two-level hashing, hierarchical suite propagation, parameter scoping, and fallback scanning.
2. **Syntax Defect Repair:**
   - Identified and repaired an indentation/duplicate-line conflict in `src/afra/evidence/normalize.py` around lines 426–455 left by a previous editing session.
   - Restored deterministic baseline: verified that all **202 automated tests pass** in 0.57s.
   - Ran `ruff check .` (100% clean) and `mypy src/afra` (100% clean across all 6 source files).
3. **Permanent Project Rulebook:**
   - Authored root-level `AGENTS.md` establishing the engineering constitution across architecture, backend, frontend, database, AI engineering, code quality, security, and context management.
4. **Security Constitution & Threat Modeling:**
   - Authored `docs/THREAT_MODEL.md` specifying asset classifications, trust boundaries, 4 threat actor profiles, and defensive controls for 15 primary threat vectors.
5. **Codex Skills & Agent Configurations:**
   - Implemented 5 specialized skills in `.agents/skills/`:
     - `afra-backend`
     - `afra-ai-engineering`
     - `afra-security`
     - `afra-testing`
     - `afra-release`
   - Configured root agent orchestration in `.codex/config.toml` (max 3 concurrent agents).
   - Configured specialized read-only agents in `.codex/agents/`:
     - `repo_auditor.toml`
     - `security_reviewer.toml`
6. **SaaS Architecture & Operational Documentation:**
   - Authored `docs/ARCHITECTURE.md` establishing the modular monolith and decoupled control/execution plane architecture.
   - Authored `docs/API_CONTRACTS.md` detailing all REST endpoints, JWT schemas, error payloads, and runner protocols.
   - Authored `docs/EXECUTION_PLAN.md` laying out the 72-hour delivery roadmap with daily allocations, acceptance criteria, and P0/P1/P2 priorities.
   - Authored `docs/PROJECT_STATE.md` recording current health, completed features, and active metrics.
   - Authored `docs/DECISIONS.md` documenting decisions D-001 through D-005.
   - Authored `scripts/verify.ps1` providing an automated non-destructive health check.

**Verification Results:**
- Pytest: 202 passed, 0 failed, 0 warnings.
- Ruff: All checks passed.
- Mypy: Success (0 type errors).
- Git diff: 0 whitespace errors.

**Status:** Milestone 0 complete. Awaiting user authorization to initiate Day 1 implementation.
## 2026-12-08 — Task 005 security remediation

- Added ASGI streaming request limit; recursively scrubbed uploaded Playwright data before normalization and storage; tightened owner/admin project creation, registration conflicts and rate limiting, and token regression tests.
- Added PostgreSQL tenant integrity and RLS migration `0003`, membership-bootstrap migrations `0004` and `0005`, transaction-local scope, restricted runtime role, and a separate migration credential path. Applied all three forward migrations to `afra_dev` without deleting data.
- Verified 226 tests with live PostgreSQL security tests, 221 tests in SQLite mode (five PostgreSQL-only skips), SQLite migration upgrade/downgrade/re-upgrade, Ruff, strict Mypy, and whitespace diff check. An independent read-only review found that the original membership insert policy allowed context-forged joins; `0004` and `0005` restrict this to newly created organizations without memberships.
- Next action: review the remaining mutable-GUC trust boundary and complete deployment-specific security controls before public exposure. No RAG or AI work began.

## 2026-12-08 — Task 006 adversarial review

- Confirmed and fixed sensitive JSON key and embedded credential redaction gaps with regression cases.
- Confirmed a cluster-wide role collision in `0003` using a disposable PostgreSQL database; changed the migration to reuse a verified restricted role and retain it on per-database rollback. Verified upgrade, two downgrade paths, re-upgrade, RLS, tenant FK rejection, runtime privileges, and synthetic row preservation in disposable databases. `afra_dev` was unchanged.
- Full verification: 229 passed with PostgreSQL and disposable migration tests, 223 passed with six PostgreSQL-only skips in SQLite mode; Ruff, strict Mypy, and diff whitespace check passed. Public release remains blocked by the mutable tenant-context trust boundary and missing deployment controls.

## 2026-12-08 — Task 007

- Added migration 0006, private database signing key and verifier/issuer functions, separate auth pool, and transaction-bound tenant proof authorization. Local ignored `.env` gained a separate generated auth login credential; no credential was printed.
- Migrated PostgreSQL security checks to disposable databases and preserved prior coverage while adding arbitrary-runtime-SQL attacks. Applied the additive migration to afra_dev; no destructive operations ran there.
- Independent read-only review requested explicit ACL revocations, auth/data target validation, and removal of legacy tenant setters; all three were implemented and tested.

- Completion on 2026-12-09: 225 full-suite tests passed with PostgreSQL; SQLite mode 223 passed/two skipped. Ruff, strict Mypy (27 files), pip check, PostgreSQL and SQLite migration cycles, and diff check passed. Genuine cross-backend proof replay and missing/mismatched auth configuration tests passed. No Task 007 disposable databases remain; afra_dev is at 0006 with no destructive data operations.
