# AGENTS.md — AFRA Engineering Constitution

> **Status:** Authoritative project rulebook. Read before every session.
> **Repository:** `Mohd-Ashad04/automation-failure-reproduction-agent`

See [PROJECT_STATE.md](docs/PROJECT_STATE.md) for verified capabilities and
[EXECUTION_PLAN.md](docs/EXECUTION_PLAN.md) for pending work. The full workflow
and future module boundaries below define the project direction.

---
## STRICT TOKEN AND CONTEXT BUDGET POLICY

Treat token efficiency as an engineering requirement.

- Maintain one primary implementation agent.
- Use specialist agents only for isolated, high-value reviews.
- Do not repeatedly inspect the entire repository.
- Read existing project state before starting every new milestone.
- Inspect only files relevant to the current task.
- Avoid repeating architectural explanations.
- Avoid generating large source dumps or verbose progress reports.
- Do not regenerate existing documentation unnecessarily.
- Do not create speculative code or duplicate abstractions.
- Use focused prompts and incremental implementation.
- Preserve decisions in PROJECT_STATE.md.
- Summarize completed work, blockers, and next action at every milestone.
- Never sacrifice correctness, security, or tests to reduce token usage.

If context becomes insufficient, inspect the relevant project documentation and source files rather than guessing.

## 1. Project Mission & Identity

**AFRA (Autonomous Failure Reproduction & Intelligence)** is an AI-powered, multi-tenant Quality Engineering SaaS platform that investigates automated software testing failures.

### Core Workflow:
1. **Ingest** Playwright test reports, traces, screenshots, and execution logs.
2. **Normalize** failures and compute deterministic, stable failure signatures (`signature_hash` and `failure_mode_hash`).
3. **Analyze** execution evidence with structured signal extraction.
4. **Retrieve** similar historical incidents using tenant-isolated RAG and pgvector.
5. **Investigate** failures using specialized, bounded AI agents.
6. **Generate** ranked, evidence-backed root-cause hypotheses with strict grounding citations.
7. **Plan** controlled reproduction experiments within hard resource and retry budgets.
8. **Execute** approved reproduction recipes through an isolated local runner.
9. **Evaluate** diagnostic quality and reproduction veracity (verdicts: `REPRODUCED`, `NOT_REPRODUCED`, `INCONCLUSIVE`).
10. **Produce** structured, auditable engineering reports in Markdown and JSON.

### Target Audience:
QA automation engineers, SDETs, backend developers, and software engineering teams.

### Non-Negotiable Operational Constraints:
- **Timeline:** Three-day delivery window.
- **Infrastructure Budget:** Zero cost for mandatory services.
- **Demonstration Independence:** Public demo must not depend on the developer's personal laptop or local Ollama instance being online.
- **Repository Preservation:** Preserve the existing codebase, models, normalized signatures, and verified regression coverage.

---

## 2. Architecture Rules (Modular Monolith)

1. **Modular Monolith Architecture:** Single deployable backend codebase with strictly enforced domain boundaries. No premature distributed microservices.
2. **Domain Boundaries:**
   - `afra.intake`: Report, trace, and artifact loading, parsing, and schema validation.
   - `afra.evidence`: Evidence normalization, text cleaning, and deterministic failure signatures.
   - `afra.models`: Shared immutable data contracts and domain entities.
   - `afra.db`: PostgreSQL persistence, SQLAlchemy 2 models, Alembic migrations, and repositories.
   - `afra.api`: FastAPI routers, request/response Pydantic schemas, dependencies, and middleware.
   - `afra.ai`: ModelProvider abstractions (Ollama/cloud/mock), agent workflows, prompts, and evaluations.
   - `afra.rag`: Embedding generation, tenant-isolated vector indexing, and historical retrieval.
   - `afra.runner`: Local test execution agent, bounded recipe runner, and polling client.
   - `afra.reporting`: Investigation report generation in JSON and GitHub-flavored Markdown.
3. **Dependency Direction:** Domain models and business logic depend on zero external frameworks or infrastructure adapters. Infrastructure adapters (FastAPI, SQLAlchemy, Ollama, pgvector) depend inward on domain interfaces.
4. **Strict Separation of Concerns:**
   - API Controllers (routing, serialization, status codes)
   - Application Services (orchestration, transaction lifecycles)
   - Domain Logic (signatures, evidence classification, hypothesis rules)
   - Infrastructure Adapters (database queries, network calls, file I/O)
5. **Explicit Interfaces:** Abstract interfaces via Python `typing.Protocol` or abstract base classes. No implicit service locators or global mutable singletons.
6. **No Unnecessary Abstractions:** Keep modules small and practical. Justify every interface with multiple implementations or clear unit testability.

---

## 3. Backend Rules

1. **Framework:** FastAPI with Python 3.12.
2. **Validation:** Pydantic v2 for all request payloads, response serialization, and internal configuration. Reject unexpected fields where appropriate.
3. **ORM & Database:** SQLAlchemy 2 with async sessions (`AsyncSession`). Explicit transaction boundaries (`async with session.begin():`). No auto-commit.
4. **Migrations:** Alembic for all relational schema changes. All migrations must be checked into version control and tested bidirectionally (upgrade and downgrade).
5. **Type Safety:** Full type annotations required on all public functions and methods. `mypy --strict src/afra` must pass with zero errors.
6. **Structured Logging:** Structured JSON logging. Never use bare `print()` in production code. Redact secrets, authorization headers, and cookies automatically.
7. **Consistent API Error Responses:**
   ```json
   {
     "detail": "Human-readable description of the error",
     "code": "SPECIFIC_MACHINE_CODE",
     "status": 400
   }
   ```
8. **Idempotency:** All asynchronous jobs, report ingestions, and runner polling actions must be safely idempotent.

---

## 4. Frontend Rules

1. **Framework:** Next.js with TypeScript in strict mode.
2. **Feature-Based Architecture:**
   - `features/{feature_name}/components/`
   - `features/{feature_name}/hooks/`
   - `features/{feature_name}/api/`
   - `components/ui/` (shared, reusable presentation primitives)
3. **API Client Abstraction:** Typed API client layer handling authentication headers, token refreshes, and error parsing. Never invoke raw `fetch()` directly inside React UI components.
4. **State Management:** Every view and component must explicitly handle:
   - Loading / Pending state (skeletons / spinners)
   - Error state (clear messaging, retry triggers)
   - Empty state (actionable guidance for new users)
   - Populated state (dense, engineering-grade presentation)
5. **Accessibility:** Semantic HTML5 elements, keyboard navigability, and ARIA attributes for screen readers.
6. **Zero Client Secrets:** Never expose private keys, database URLs, or backend master tokens in client-side bundles or `NEXT_PUBLIC_` environment variables.

---

## 5. Database & Multi-Tenancy Rules

1. **Database Engine:** PostgreSQL 16+ with `pgcrypto` for signed tenant proofs. SQLite supports local development and tests. `pgvector` belongs to the planned retrieval milestone.
2. **Primary Keys:** UUIDv4 (`gen_random_uuid()`) for all entity primary keys to prevent enumeration attacks.
3. **Relational Integrity:** Foreign keys enforced on all relational joins. Indexes on all foreign keys, status fields, and lookup columns.
4. **Tenant Isolation:**
   - Every multi-tenant table must include an `organization_id: UUID` column.
   - All repository queries must explicitly filter on `organization_id`.
   - PostgreSQL RLS verifies signed transaction proofs issued through a separate trusted authentication connection. Preserve the separate privileges of `afra_runtime` and `afra_auth`.
5. **No SQL Injection:** Strictly parameterized queries via SQLAlchemy 2 Core/ORM. Never construct SQL via string concatenation or f-strings.

---

## 6. AI Engineering Rules

1. **Provider-Agnostic LLM Abstraction:**
   - `ModelProvider` protocol supporting local Ollama (`llama3.2`, `mistral`), OpenAI-compatible endpoints, and deterministic `MockModelProvider`.
   - Switching providers requires only configuration changes, zero business logic modifications.
2. **Deterministic Baseline First:** Core normalization, evidence comparison, and report generation must function completely without an LLM. AI enhances hypothesis ranking and reproduction planning; it does not replace empirical evidence.
3. **Strictly Typed Inputs & Outputs:** All LLM prompts produce structured JSON parsed directly into Pydantic models. Unstructured model text is rejected or validated before use.
4. **Bounded Agent Execution:**
   - Explicit finite state machines. No unbounded recursive loops.
   - Hard execution limits: max 3 retries, maximum token budget per run, wall-clock timeouts.
5. **Evidence Grounding:**
   - Every hypothesis MUST cite specific evidence items (e.g. `evidence_id`, log excerpt, locator).
   - "Hallucinated" or ungrounded claims are classified as invalid.
6. **Tenant-Isolated RAG:** Vector search in pgvector must include `organization_id` in the filter predicate. Cross-tenant retrieval is a critical defect.
7. **Empirical Benchmarks:** Never publish or claim synthetic accuracy metrics without traceable evaluation datasets and repeatable benchmark commands.

---

## 7. Security Constitution

1. **AI Authorization Boundary:** AI agents MUST NEVER make or modify authorization, authentication, or billing decisions. Authorization policy is strictly enforced by deterministic server-side application code.
2. **Untrusted Data Principle:** Uploaded test reports, stack traces, DOM snapshots, and test execution logs are untrusted data, never executable instructions.
3. **Prompt Injection Defense:** Evidence data is injected strictly as data literals inside isolated prompt contexts, never interpolated into system instruction blocks.
4. **No Arbitrary Remote Code Execution:** The cloud API process never executes uploaded scripts, tests, or arbitrary shell commands.
5. **Runner Sandboxing:** Reproduction experiments are executed exclusively by isolated local runners inside throwaway containers or sandboxed processes with outbound network restrictions.
6. **Credential Redaction:** Access tokens, session cookies, passwords, and private API keys detected in test artifacts or reports are scrubbed prior to storage and analysis.
7. **Principle of Least Privilege:** Runner authentication uses scoped, revocable tokens. Service accounts use minimal permissions.

---

## 8. Code Quality & Testing Rules

1. **No Dead or Mocked Code in Production:** Never present mocked or placeholder stubs as completed features.
2. **Comprehensive Test Suite:**
   - Unit tests (`tests/unit/`): Pure functions, deterministic algorithms, zero network/DB.
   - Integration tests (`tests/integration/`): Database repositories, migrations, pipeline flow.
   - API tests (`tests/api/`): Route contracts, status codes, error payloads.
   - Security tests (`tests/security/`): Tenant isolation, BOLA, injection, auth bypass.
   - E2E tests (`tests/e2e/`): Complete ingestion-to-verdict workflow.
3. **Zero Regression Mandate:** Existing tests (`test_normalize.py`, `test_report_loader.py`, `test_real_report.py`, `test_audit_signatures.py`) must pass at all times.
4. **Code Quality Automation:** `ruff check .` and `mypy --strict src/afra` must pass cleanly before code is merged. On Windows, create `.venv` with `py -3.12 -m venv .venv`, install with `.\.venv\Scripts\python.exe -m pip install -e ".[dev,api]"`, and run `.\scripts\verify.ps1` from PowerShell.

---

## 9. Git & Delivery Rules

1. **Preserve User Changes:** Never run destructive Git commands (`git reset --hard`, `git clean -fd`, force-pushes) without explicit user authorization.
2. **Atomic Commits:** Meaningful, focused commits following Conventional Commits (`feat:`, `fix:`, `docs:`, `test:`, `refactor:`).
3. **No Secrets Committed:** Clean git diffs. Never commit `.env`, keys, or test artifacts.
4. **Three-Day Delivery Window:** Prioritize a vertical slice of P0 features. Defer P1/P2 items until the core pipeline is verified.
5. **Honest Reporting:** State project limitations, test failures, and blockers with exact data. Never claim completion without empirical evidence.

---

## 10. Context Management & Session Resumption

1. Always read `AGENTS.md` and `docs/PROJECT_STATE.md` at the beginning of every session.
2. Record all significant architectural decisions in `docs/DECISIONS.md`.
3. Update `docs/PROJECT_STATE.md` and `docs/DAILY_LOG.md` upon completing any milestone.
4. Ensure that any future engineer or LLM session can resume immediately from the codebase without external context.
