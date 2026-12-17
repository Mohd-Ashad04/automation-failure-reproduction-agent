# AFRA Project State & Health Ledger

## Task 012 — controlled Playwright evaluation (2026-12-17)

Eight paired Chromium faults and one withheld-error variant now replay through
the existing intake and diagnostic pipeline. Two offline captures produced
identical fixtures. Exact symptom sets matched 7/9 cases. The mock completed
9/9 workflows, matched 6/9 diagnostic targets and correctly abstained in 1/3
insufficient cases. Gemini was not exercised. See the
[benchmark methodology and results](CONTROLLED_PLAYWRIGHT_EVALUATION.md).

## Task 011 — hybrid diagnostic foundation (2026-12-17)

- The existing evidence stage now classifies recorded Playwright symptoms before
  the provider call. Findings include stable IDs, source-owned citations and an
  explicit evidence basis. Provider errors preserve findings in a provisional
  report and leave the investigation eligible for its existing retry flow.
- The offline mock remains default. Optional Gemini uses the existing gateway
  and HTTP dependency. Mocked HTTP covers transport, quota, malformed output and
  credential handling. Live Gemini, free-tier availability for a particular
  account and real-world causal accuracy remain unverified.
- The 14-case synthetic evaluation matched 14/14 authored symptom sets and
  finished 14/14 mock workflows. The mock matched 11/14 diagnostic targets.
  Scope, RLS, approval and migration history remain governed by existing controls.
- Verification passed with **319 PostgreSQL-enabled tests** and **315 SQLite
  regression tests**, with four PostgreSQL-only skips in the SQLite run. Ruff,
  strict Mypy (42 source files), dependency and secret checks passed. Alembic head
  remains `0008_investigations`.

See [the hybrid investigation design](AI_INVESTIGATION_ENGINE.md#task-011-hybrid-diagnosis).

## Task 010 — investigation engine verified 2026-12-14

- Implemented sequential extraction, scoped historical retrieval, one bounded
  provider call, cited hypotheses, deterministic experiment planning, separate
  owner/admin approval, bounded stored-evidence execution, evaluation and JSON
  reports. Mock provider supports the complete workflow without a model service;
  optional loopback Ollama transport is tested, live inference is not verified.
- Added tenant-owned investigation persistence and `0008_investigations`, composite
  source ownership, unique request IDs, forced signed-proof RLS and restricted
  runtime grants. Shared create/retry/execute quotas preserve Task 008 admission.
  Safe retries, three-attempt cap, version checks, cancellation and cross-instance
  duplicate creation are tested. Tasks 003A and 004–009 regressions remain intact.
- Applied the additive migration to `afra_dev` and `afra_private` from
  `0007_rate_limits`; existing application row counts were preserved. Bidirectional
  migration tests ran only in disposable PostgreSQL and SQLite databases. Actual
  PostgreSQL tests cover no-context/forged/replayed proof denial, pooled reuse,
  cross-tenant reads/writes, FK rejection and concurrent creation across two API
  instances. SQLite results are not substituted for PostgreSQL evidence.
- Final full PostgreSQL-enabled suite: **292 passed**. SQLite suite: **288 passed,
  4 PostgreSQL-only skips**. Ruff, strict Mypy (**40 source files**), development
  and private `pip check`, and diff checks passed. No new dependency was required.
- Twelve-case synthetic evaluation: **12/12** complete workflows, **0/12** invalid
  mock outputs, **11/11** valid cited references, **3/3** expected history matches
  with zero unexpected matches, **12/12** symptom agreement but **10/12** diagnostic
  target agreement. These authored cases do not establish real-world causal accuracy.
- Independent read-only review found one P1 quadratic-similarity CPU risk and P2
  recipe/timing/evaluation-label issues. Replaced comparison with bounded linear
  trigrams, marked unsupported comparisons unavailable, corrected timestamps and
  separated symptom agreement from diagnostic usefulness. Follow-up found no
  remaining critical/high issue in the reviewed changes.
- Updated installed private package and verified HTTPS ingestion-to-report flow,
  approval, tenant denial, shared quotas and restricted database roles. Protected
  backup/restore preserves investigation data and six forced-RLS tables. No active
  database reset, downgrade, truncation or existing-record deletion occurred.
- Status: **AI Investigation MVP ready for controlled testing with mock provider**.
  Recipes analyze stored timeout evidence; absent retry/browser outcomes and DOM
  are explicitly unavailable. No fresh browser execution occurs, so all implemented
  recipe verdicts are INCONCLUSIVE. Public deployment, calibrated diagnosis,
  semantic retrieval, live Ollama verification, durable asynchronous jobs and a
  safe isolated runner remain pending. See [engine design](AI_INVESTIGATION_ENGINE.md).
- Recommended next task: evaluate a configured local model against broader
  labeled evidence and design the isolated runner boundary before enabling reruns.

## Task 009 — private deployment verified 2026-12-14

- Deployed an installed Python wheel in a separate Windows venv, with direct TLS on loopback only and forwarded headers disabled. Docker/reverse proxies are absent on this host; the selected profile adds no hosting cost. A separate PostgreSQL 17 cluster holds synthetic data at migration head `0007_rate_limits`. `afra_dev` was not reset, downgraded or modified by deployment operations.
- Added explicit private configuration validation, independent credentials, separate migration/operator process, normal-user ownership and ACL protection, host/CORS policy, hidden documentation, liveness/readiness, correlation IDs, safe JSON logs and graceful shutdown. The exact private database target is enforced; development `.env` loading and SQLite remain supported in development mode.
- Live HTTPS smoke passed authentication, signed tenant access, cross-tenant denial, ingestion, shared throttling, runtime GUC-forgery denial and restricted-role checks. Non-loopback connection attempts failed, and both private listeners were verified bound to loopback. Readiness returned 503 after a temporary limiter INSERT revocation and returned 200 after restoration. Logs passed a secret and canary scan.
- Protected `pg_dump` backup and `pg_restore` into a generated disposable database passed twice, preserving application row counts, migration revision, signing material and forced RLS. Restore databases were removed. Both recovery after interruption and graceful API restart preserved synthetic data; the installed application source matches the tested source.
- Full suite with PostgreSQL checks enabled: **254 passed**. SQLite suite: **251 passed, 3 PostgreSQL-only skips**. The strengthened final configuration/logging suite also passed **15 tests**. Ruff, strict Mypy (32 source files), development/private `pip check` and diff checks passed.
- pip-audit found a development pytest advisory, so test dependencies were removed from the runtime group. The actual deployment scan also found old pip advisories; the private packaging tool was upgraded and pinned. The final **41-package installed environment scan reported no known vulnerabilities**. This does not cover native Python/PostgreSQL/OpenSSL/Windows binaries; the development toolchain still has advisory exposure.
- Independent read-only review found two P1 defects: inherited development database targets and unsafe formatter fallback. Both were corrected and tested; required readiness privilege checks were added. No critical remote-exposure or Task 007 bypass was found. Initial Windows pipe-inheritance bootstrap failure was corrected; its stopped incomplete cluster files remain preserved in ignored private storage.
- Recommendation: **Private deployment ready for controlled testing**. No public exposure, HA, unattended service supervision, automatic renewal/retention/alert delivery or off-host recovery is claimed. Same-host backup and plaintext loopback database traffic trust the operating system. Email ownership verification and public-demo hosting independence remain pending. See [private runbook](PRIVATE_DEPLOYMENT.md).
- Next task: define the off-host deployment/ingress and recovery controls before any public-demo security review. RAG/AI work was not started.

## Task 008 — completed 2026-12-11

- Added shared fixed-window registration, login, and upload admission through the `RateLimitStore` protocol and PostgreSQL atomic UPSERTs. Counter time comes from the database; identifiers are HMAC digests. SQLite retains compatible local counters. Defaults and overrides are documented in `.env.example` and DECISIONS.md.
- Added `0007_rate_limits` and the separate restricted `afra_limiter` login. Applied the additive upgrade from `0006_signed_tenant_proof` to `afra_dev`; application-table row counts were unchanged. Live schema/index and role checks passed. No Task 006/007/008 disposable databases remain.
- Source/global checks run before body parsing; verified organization/user quotas run before ingestion. Exhaustion returns 429 with `Retry-After`. Unavailable storage fails closed with 503 and configurable retry delay. Registration now returns the same 202 response for new and duplicate addresses; login retains JWT/password verification and uses a dummy password check for missing users.
- Final full suite with PostgreSQL enabled: **239 passed**; SQLite run: **236 passed, 3 PostgreSQL-only scenarios skipped**. Both runs reported one Windows pytest cache-permission warning; test execution succeeded. Real PostgreSQL checks include 28 concurrent requests across two independent pools (exactly 7 admitted), shared quotas across two API instances, database-time expiry, cleanup, unavailable-storage rejection, role denials, and Task 007 isolation regressions.
- Fresh PostgreSQL migration upgrade, 0006-to-head upgrade, downgrade/re-upgrade and seeded-row preservation passed only in disposable databases. Disposable SQLite head/base/head migrations passed. Ruff, strict Mypy (30 source files), pip check and diff whitespace checks passed.
- Independent read-only review confirmed atomicity and role separation. Its cleanup race finding was corrected with a ten-second expiry grace period beyond the five-second request budget. Residual limits: fixed-window boundary bursts, global hot-row contention and shared quota denial of service, required proxy trust configuration, deployment-wide key/policy consistency, physical storage vacuum, and active registration/login enumeration or email squatting without ownership verification. Public deployment readiness remains unverified.
- Next task: verify email ownership and define the public ingress/deployment controls before public exposure; RAG and AI work remain pending.

## Task 007 — completed 2026-12-09

- Implemented separate trusted authentication pool and HMAC-signed transaction proofs in additive revision `0006_signed_tenant_proof`. Applied to `afra_dev` without deleting user data. Runtime identity-table access is revoked; arbitrary runtime SQL cannot issue proofs or read the database signing key.
- PostgreSQL security tests moved from shared development-database fixtures into disposable databases with actual runtime and authentication logins. Prior role, redaction, FK, pool, and API assertions are retained in the stronger consolidated scenario; no legacy authorization bypass is used to make tests pass.
- Final verification: 225 passed with PostgreSQL enabled; 223 passed and two PostgreSQL-only scenarios skipped in SQLite mode. The 15-case focused security suite includes disposable migration rollback/re-upgrade, forged/malformed/expired proofs, genuine proof replay on another backend, membership mismatch, old GUC forgery, identity/key/issuer denial, cross-tenant reads/writes, and full transaction replay denial. SQLite migration upgrade/downgrade/re-upgrade also passed. Ruff, strict Mypy (27 source files), pip check, and git diff whitespace check passed.
- Live checks confirmed `afra_dev` at 0006 with restricted runtime/auth logins, no runtime identity/key/issuer access, and zero leftover Task 007 databases. Independent read-only review found no remaining critical forgery path under the agreed threat model. Its ACL, target validation, and legacy-setter recommendations were implemented; the configuration tests also prompted an early rejection of a misconfigured auth login.
- Trusted boundary: API/authentication authority/database administrator. Runtime credentials and arbitrary SQL alone are untrusted. Public deployment controls from Task 006 remain outstanding.


## Task 006 Adversarial Review — 2026-12-08

- Fixed confirmed secret leaks for nested `aws_secret_access_key`, `serviceAccountKey`, `database_url`, `credential`, and `secretValue` fields, plus embedded URL passwords and AWS-style access-key IDs. Adversarial regression tests also keep an SQL-looking project name literal and reject a malformed organization header.
- A disposable PostgreSQL database on the existing server exposed a migration failure: revision `0003` could not create an already-existing cluster-wide `afra_runtime` role. The revision now verifies and reuses a restricted role, and its downgrade leaves the shared login intact. A repeatable opt-in test covers base-to-head upgrade, rollback to `0004` and `0002`, re-upgrade, and record preservation.
- Verification: 229 passed with live PostgreSQL and disposable migration tests enabled; 223 passed and six PostgreSQL-only tests skipped in SQLite mode. Ruff, strict Mypy (26 source files), and `git diff --check` passed. `afra_dev` stayed at `0005_membership_savepoints`; no disposable databases remain.
- Release recommendation: **Not ready** for public demo or production deployment. Audited API paths use ORM/bound SQL and verify membership, but arbitrary SQL under `afra_runtime` can set tenant GUCs and read another organization by selecting its context. The runtime role can also SELECT the global users table. There is no distributed login/registration/upload rate control or verified HTTPS, host policy, deployment, backup, monitoring, or dependency security gate. A local private demonstration with synthetic data remains a separate, narrower option.


## Task 005 Security Remediation — 2026-12-08

- PostgreSQL `afra_dev` is at Alembic head `0005_membership_savepoints`. Revisions `0003`–`0005` add tenant-aware foreign keys, composite unique keys, role validation, a restricted `afra_runtime` login, forced RLS on five tenant tables, and a bootstrap-only membership insert policy. Live inspection confirmed seven tables, the tenant constraints, and six policies. Migration credentials are separate from runtime credentials.
- API sessions use transaction-local user and organization settings. Membership is verified before organization context is set; project creation requires OWNER or ADMIN. The runtime login has no superuser, BYPASSRLS, schema CREATE, or migration UPDATE privilege.
- An ASGI middleware bounds request bytes before multipart parsing for Content-Length and streamed bodies. Ingestion recursively redacts structured report secrets before normalization and persistence. Registration has a per-process rate limit and controlled duplicate-email response. JWT claim validation includes signature, expiry, issuer, audience, and required claims.
- Verification: 226 passed with PostgreSQL tests enabled, including five live PostgreSQL security tests; 221 passed and five PostgreSQL-only tests skipped in SQLite mode. Ruff, strict Mypy (26 source files), and `git diff --check` passed. SQLite migration upgrade, downgrade to `0002`, and re-upgrade passed on a disposable database. No committed or uncommitted user data was reset.
- PostgreSQL downgrade was not run against `afra_dev` because it would weaken active RLS and alter the existing schema; its downgrade path remains unverified on PostgreSQL.
- Remaining security limits: PostgreSQL custom settings are writable by the runtime role, so RLS depends on parameterized application SQL and the verified membership boundary; arbitrary SQL execution under that role could forge tenant context. Registration limiting is local to one process. Redaction is pattern-based and cannot guarantee detection of every secret format. No production deployment or penetration test has been verified. **Not yet safe to claim production readiness or a public demo.**
- Estimated follow-up before public exposure: about 1–2 engineering days for context-tamper hardening, shared rate limiting, deployment privilege review, and adversarial redaction tests; re-estimate after the deployment design is fixed.


## Task 004 PostgreSQL Verification — 2026-12-07

- Actual async SQLAlchemy connection verified PostgreSQL/asyncpg, database `afra_dev`, role `postgres`, and server address `127.0.0.1`.
- Public schema was empty and revision was base. Reviewed and applied additive upgrades `0001_backend_mvp` and `0002_identity_membership`. Final revision equals repository head `0002_identity_membership`.
- Verified all six application tables against model column types, nullability, primary keys, four foreign keys, and eight indexes (including unique email and user/organization indexes). No standalone unique constraints exist.
- Replayed five existing API test functions against PostgreSQL using connection-bound sessions and savepoints inside outer rollback transactions. Schema/head, direct FK rejection, and rollback checks also passed (eight PostgreSQL checks total). All application tables remained empty after verification.
- Full regression suite, including SQLite API fixtures, passed with 209 tests. Sandbox temporary-file permission errors required an elevated rerun. Ruff and strict Mypy passed (21 source files). Git diff whitespace check passed with existing line-ending warnings.
- Application code and migration files required no changes. Independent read-only review confirmed additive upgrade safety.
- Remaining security work includes RLS with a restricted application role, composite tenant-aware foreign keys, organization FKs, and role validation/enforcement. Current single-column FKs do not enforce matching organizations. PostgreSQL integration verification does not establish public-demo security readiness.


### Historical Day 1 snapshot (2026-11-18)

The sections below record the backend MVP at that date. The milestone entries
above describe subsequent implementation and verification.

---

## 1. Repository and operational health at the Day 1 baseline

### Baseline Quality Metrics
- **Automated Tests:** **202 passed** in 0.57s across 4 test suites (`tests/test_audit_signatures.py`, `tests/test_normalize.py`, `tests/test_real_report.py`, `tests/test_report_loader.py`).
- **Code Linter (Ruff):** **Clean** (`All checks passed!`).
- **Type Checker (Mypy):** **Clean** (`Success: no issues found in 6 source files` under strict mode).
- **Whitespace / Formatting:** **Clean** (`git diff --check` passes with zero warnings).

### Git working tree recorded on Day 1
- **Active Branch:** `dev`
- **Committed Baseline:** `dd32c8d feat: add Playwright report ingestion and failure normalization`
- **Working Tree State:** Clean and deterministic. All Task 003A.1–003A.8 additions preserved.

---

## 2. Completed Capabilities (Verified Working)

### A. Report Intake & Schema Validation
- [`src/afra/intake/report_loader.py`](../src/afra/intake/report_loader.py):
  - Safely loads Playwright JSON reporter outputs up to 10 MiB limit (`LoaderConfig`).
  - Guards against oversized files, non-UTF8 encodings, and malformed structures.
  - Extracts recursive suite hierarchies, spec definitions, test variants, and execution attempts.
  - Resolves explicit `run_id` parameter or extracts `runId` from report metadata.

### B. Failure Evidence Normalization & Stable Signatures
- [`src/afra/evidence/normalize.py`](../src/afra/evidence/normalize.py):
  - Normalizes ANSI styling codes, inconsistent line endings (`\r\n` -> `\n`), and path formats.
  - Strips Windows drive letters and makes paths relative to project root deterministically.
  - Classifies failures into conservative categories (`assertion_mismatch`, `timeout`, `locator_failure`, `navigation_failure`, `unknown`).
  - Implements **two-level deterministic hashing** via SHA-256:
    1. `signature_hash`: test-scoped signature for tracking the same test failure across executions.
    2. `failure_mode_hash`: pure failure pattern signature excluding all test identity and line numbers.
  - Implements **generic headline fallback scan** via `_GENERIC_HEADLINES`: scans `normalized_message` line-by-line for the first diagnostic line when headlines are generic or missing.
  - Rejects empty/generic evidence cleanly with `is_sufficient=False` without fabricating synthetic headlines.
  - Normalizes volatile retry counts (`<N> × locator resolved`) and timeouts (`Timeout <TIMEOUT>`).

### C. Identity Model Decoupling
- [`src/afra/models.py`](../src/afra/models.py):
  - `TestIdentity`: captures logical test case location (`[project]::file::suite::title[::param]`).
  - `ExecutionAttemptIdentity`: captures single execution run and retry attempt (`run:{run_id}::{test_key}@retry:{retry}`).
  - `FailureSignature`: immutable failure representation.
  - Complete architectural decoupling between logical test, execution attempt, and failure mode.

---

## 3. Newly Created Setup Deliverables (Master Setup)

1. [`AGENTS.md`](../AGENTS.md): Authoritative engineering constitution governing architecture, backend, frontend, database, AI engineering, code quality, security, and context management.
2. [`docs/THREAT_MODEL.md`](../docs/THREAT_MODEL.md): Comprehensive security constitution analyzing 15 primary threat vectors, trust boundaries, and design controls.
3. **Specialized Codex Skills:**
   - [`.agents/skills/afra-backend/SKILL.md`](../.agents/skills/afra-backend/SKILL.md): Backend, FastAPI, SQLAlchemy 2, Alembic, multi-tenancy.
   - [`.agents/skills/afra-ai-engineering/SKILL.md`](../.agents/skills/afra-ai-engineering/SKILL.md): Agent workflows, ModelProvider abstraction, Ollama, pgvector RAG.
   - [`.agents/skills/afra-security/SKILL.md`](../.agents/skills/afra-security/SKILL.md): Threat modeling, RBAC, tenant isolation, prompt injection defense.
   - [`.agents/skills/afra-testing/SKILL.md`](../.agents/skills/afra-testing/SKILL.md): Testing strategies, regression preservation, AI evaluation.
   - [`.agents/skills/afra-release/SKILL.md`](../.agents/skills/afra-release/SKILL.md): Docker multi-stage builds, CI/CD automation, zero-cost deployment.
4. **Specialized Codex Agents:**
   - [`.codex/config.toml`](../.codex/config.toml): Root agent configuration with max 3 concurrent threads and global rules.
   - [`.codex/agents/repo_auditor.toml`](../.codex/agents/repo_auditor.toml): Read-only architectural, dependency, and coverage auditor.
   - [`.codex/agents/security_reviewer.toml`](../.codex/agents/security_reviewer.toml): Read-only security, authentication, and tenant isolation reviewer.
5. **Project Documentation:**
   - [`docs/ARCHITECTURE.md`](../docs/ARCHITECTURE.md): Modular monolith, control/execution plane decoupling, and data flows.
   - [`docs/API_CONTRACTS.md`](../docs/API_CONTRACTS.md): Complete REST contracts for auth, projects, reports, investigations, and runner.
   - [`docs/EXECUTION_PLAN.md`](../docs/EXECUTION_PLAN.md): 72-hour delivery plan, daily time allocations, and P0/P1/P2 priorities.
   - [`docs/DECISIONS.md`](../docs/DECISIONS.md): Architectural decision records (D-001 through D-005).
   - [`docs/DAILY_LOG.md`](../docs/DAILY_LOG.md): Engineering activity log.
   - [`scripts/verify.ps1`](../scripts/verify.ps1): Automated non-destructive verification script.

---

## 4. Current Blockers & Active Risks

- **Active Blockers:** None.
- **Active Risks:**
  - *Risk 1 (Execution Timeline):* 72-hour window is tight; requires strict adherence to P0 priority list and avoiding non-essential features.
  - *Risk 2 (Cloud Demo Dependency):* Public deployment must be verified early on free-tier infrastructure (e.g. Supabase + Railway/Render) without relying on local machine availability.

---

## 5. Immediate Next Action

**Next:** verify PostgreSQL behavior and implement/test RLS before any production deployment.

## 6. Day 1 Backend MVP Progress

- Added an async FastAPI application, SQLAlchemy 2 models/session management, and an Alembic migration for projects, reports, and normalized failures.
- Added project create/list, bounded Playwright JSON report ingestion, report list/detail, and failure retrieval endpoints under `/api/v1`.
- Report ingestion calls the existing `load_report` and `normalize_report` pipeline. Persisted statistics and normalized evidence are scrubbed for common bearer tokens, API keys, passwords, secrets, and cookie values.
- SQLite is the local default (`sqlite+aiosqlite:///./afra.db`). PostgreSQL is configured with `AFRA_DATABASE_URL` using the included asyncpg driver.
- Verification: 206 tests pass; Ruff passes; strict Mypy passes for 15 source files; Alembic SQLite upgrade and downgrade pass; `git diff --check` passes.
- Security limitation: current organization scoping reads `X-Organization-ID`; it is not authenticated. Do not expose this API to untrusted users until server-verified identity, membership checks, and PostgreSQL RLS are implemented. The API MVP has no login/JWT flow.
- Existing uncommitted Task 003A.1–003A.8 files remain in place and were not reverted.

### Authentication and Membership Update

- Added registration/login with normalized unique email, Argon2id password hashes, and HS256 JWT access tokens validated for signature, expiration, issuer, and audience. `AFRA_JWT_SECRET` (32+ chars), `AFRA_JWT_ISSUER`, and `AFRA_JWT_AUDIENCE` are mandatory; missing values fail closed.
- Added User, Organization, and OrganizationMembership models with owner/admin/member roles. Protected endpoints derive organization scope only after bearer-token verification and membership lookup; a supplied organization header cannot grant membership.
- Added migration `0002_identity_membership` and API security tests. PostgreSQL was not available; RLS is not implemented or verified. Application authorization remains mandatory.
