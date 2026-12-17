# AFRA Three-Day Execution Plan & Delivery Strategy

> **Original planning target:** 72 Hours (3 Working Days)
>
> **Status:** Backend foundation and Task 009 private controlled deployment are verified. The time blocks below are planning estimates; public hosting remains pending.
>
> **Infrastructure Cost:** $0.00 (Zero Mandatory Paid Services)

| Milestone | Current status |
|---|---|
| Day 1 backend foundation | Verified through Task 008, including SQLite and PostgreSQL, authentication, tenant isolation, shared abuse limits, and Playwright report ingestion. See [project state](PROJECT_STATE.md) for evidence and limitations. |
| Day 1 frontend and remaining deployment controls | Frontend pending. Task 009 adds private HTTPS, health/readiness, host/CORS controls, protected configuration, logs and backup/restore. Public hosting and unattended operations remain pending. |
| Day 2 AI and retrieval | Tasks 010–011 established sequential investigation, symptom classification and opt-in Gemini. Task 012 verified offline evaluation on eight controlled browser faults and one withheld-error variant. Next, address the assertion and locator misclassifications and evaluate on fresh held-out cases. Live model evaluation, broader labeled evidence and semantic retrieval remain pending. |
| Day 3 runner, reporting, packaging, and deployment | Structured investigation reporting is implemented. Browser reproduction runner and public deployment remain pending and gated on security verification. |

---

## 1. Milestone Breakdown & Daily Allocations

### DAY 1 — SaaS Foundation & Core Pipeline Integration (P0)
**Focus:** Database schema, JWT authentication, tenant isolation, report ingestion integration, FastAPI scaffold, and frontend foundation.

| Time Block | Module / Task | Deliverables & Acceptance Criteria | Priority |
|---|---|---|---|
| **00:00 – 02:00** | **Database & Migrations** | Set up async SQLAlchemy and Alembic for organizations, users, memberships, projects, reports, and failures. Verify bidirectional migrations. | P0 |
| **02:00 – 04:00** | **Authentication & RBAC** | Implement Argon2 password hashing, JWT verification, membership checks, and role requirements. Verify 401 and 403 handling. | P0 |
| **04:00 – 06:00** | **Core AFRA Integration** | Integrate `afra.intake.report_loader` and `afra.evidence.normalize` into persistence and test report uploads. | P0 |
| **06:00 – 08:00** | **FastAPI Application Scaffold** | Authentication, projects, reports, error formatting and upload limits implemented. Task 008 adds shared abuse limits; Task 009 adds health probes and private host/CORS policy. | P0 |
| **08:00 – 10:00** | **Frontend Foundation** | Next.js 14 App Router scaffold with Tailwind CSS, typed API client, authentication views (login/register), and project dashboard. | P0 |
| **10:00 – 12:00** | **Day 1 Verification & Hardening** | Automated tenant isolation test suite, full regression suite execution, clean linting/typing (`ruff`, `mypy`), and day-end audit log update. | P0 |

**Day 1 Exit Gate:**
- [x] Regression suite passed with PostgreSQL enabled and in SQLite mode in Task 007.
- [x] Database upgrades, downgrade, and re-upgrade verified in disposable databases.
- [x] Cross-tenant reads denied in PostgreSQL security tests.
- [x] PostgreSQL API integration ingests a Playwright report fixture and retrieves persisted failure evidence.
- [ ] Frontend and remaining deployment controls verified.

---

### DAY 2 — AI Engineering, RAG & Diagnostic Agent (P0)
**Focus:** LLM provider abstraction, pgvector embeddings, historical RAG retrieval, bounded diagnostic agent workflows, and structured hypothesis generation.

| Time Block | Module / Task | Deliverables & Acceptance Criteria | Priority |
|---|---|---|---|
| **00:00 – 02:30** | **ModelProvider Abstraction** | Implement `ModelProvider` protocol supporting local Ollama (`llama3.2`, `mistral`), OpenAI-compatible endpoints, and deterministic `MockModelProvider`. Zero cloud SDK lock-in. | P0 |
| **02:30 – 05:00** | **pgvector RAG Pipeline** | Embedding generation service, PostgreSQL vector extension migration, cosine similarity search filtered strictly by `organization_id`. | P0 |
| **05:00 – 07:30** | **Diagnostic Agent State Machine** | Formulate diagnostic workflow FSM (`afra.ai.workflows`): failure classification, historical RAG context injection, evidence ranking, and hypothesis generation. | P0 |
| **07:30 – 09:30** | **Structured Output & Evidence Citations** | Constrained JSON generation parsing into strict Pydantic schemas. Enforce mandatory citations to specific `evidence_id` items. Automatic retry on malformed JSON. | P0 |
| **09:30 – 11:00** | **Experiment Planning Engine** | Transform top-ranked hypothesis into an allowlisted, bounded reproduction recipe (`experiment_type`, timeout, retry budget). | P0 |
| **11:00 – 12:00** | **Day 2 Verification & Benchmark** | Benchmark agent diagnostics against curated synthetic ground-truth failure scenarios. Verify zero cross-tenant retrieval. | P0 |

**Day 2 Exit Gate:**
- [ ] Offline unit tests execute agent workflow with `MockModelProvider`.
- [ ] RAG retrieval returns relevant historical incidents only within the caller's organization.
- [ ] Agent produces structured hypotheses that accurately cite evidence anchors.
- [ ] Generated experiment plans strictly comply with execution parameter schemas.

---

### DAY 3 — Reproduction Runner, Verification & Public Release (P0 + P1)
**Focus:** Local runner client, Playwright execution sandboxing, signature comparison, E2E acceptance tests, Docker orchestration, and public cloud deployment.

| Time Block | Module / Task | Deliverables & Acceptance Criteria | Priority |
|---|---|---|---|
| **00:00 – 02:30** | **Local Runner Daemon** | Lightweight Python runner client (`afra.runner`) with token authentication, polling loop (`/api/v1/runner/poll`), and command allowlist verification. | P0 |
| **02:30 – 05:00** | **Sandboxed Playwright Execution** | Bounded test execution runner inside disposable container / sandboxed subprocess. Collect new report, trace, and logs. | P0 |
| **05:00 – 07:00** | **Evidence Comparison & Verdicts** | Ingest rerun artifacts, compute new `signature_hash`, compare against original baseline: output explicit verdicts (`REPRODUCED`, `NOT_REPRODUCED`, `INCONCLUSIVE`). | P0 |
| **07:00 – 08:30** | **Audit-Grade Reporting Engine** | Export comprehensive Markdown report and structured JSON summary with evidence trail, experiment history, and diagnostic uncertainty. | P0 |
| **08:30 – 10:00** | **Docker & CI/CD Packaging** | Production `Dockerfile` (multi-stage), unified `docker-compose.yml`, and GitHub Actions CI workflow for automated lint/test verification. | P0 |
| **10:00 – 12:00** | **Public Deployment & Documentation** | Deploy live demonstration to verified free-tier host (Render/Railway/Fly.io + Supabase PG). Verify public demo operates independently of local machine. | P0 |

**Day 3 Exit Gate:**
- [ ] End-to-end flow operational: Upload report -> Agent analyzes -> Runner reproduces -> Verdict verified.
- [ ] Full Docker Compose stack starts with a single command.
- [ ] GitHub Actions CI workflow passes on push.
- [ ] Public demonstration accessible online with zero paid API dependencies.

---

## 2. Priority Hierarchy (P0 vs P1 vs P2)

### P0 (Strict Minimum Viable Product — Mandatory for Delivery)
- Full integration of existing report loader, models, and failure normalizer.
- Multi-tenant PostgreSQL database with Alembic migrations and tenant isolation.
- JWT authentication and role-based access control.
- REST API covering projects, reports, investigations, and runner polling.
- Provider-agnostic LLM abstraction (Ollama + Mock + Cloud compatible).
- Tenant-isolated pgvector RAG for historical incident correlation.
- Bounded diagnostic AI agent with evidence citation guarantees.
- Local reproduction runner executing allowlisted Playwright tests.
- Failure signature comparison engine producing empirical verdicts.
- Production Docker Compose configuration and GitHub Actions CI.

### P1 (Enhancements — Add Only After P0 Gates Pass)
- Real-time WebSocket streaming of agent reasoning and runner execution progress.
- Rich interactive trace viewer component in Next.js dashboard.
- GitHub Pull Request automated comment integration.
- Advanced RAG re-ranking via local cross-encoder models.

### P2 (Deferred Beyond Three-Day Deadline)
- Multi-framework support (Cypress, Selenium, Playwright Java/C#).
- Kubernetes Helm charts and enterprise cluster operators.
- Automated code patch synthesis (PR generation).
- Commercial billing, Stripe subscription management, and credit metering.
