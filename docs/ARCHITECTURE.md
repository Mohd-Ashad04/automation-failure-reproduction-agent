# AFRA System Architecture

## Implemented Task 011 slice (2026-12-17)

The existing evidence stage classifies recorded symptoms independently of the
hypothesis provider. The provider receives findings and scoped history, and the
application validates output and evidence ownership. Provider failures leave the
findings in a provisional report. Optional Gemini uses the same gateway as the
offline mock. See [hybrid diagnosis](AI_INVESTIGATION_ENGINE.md#task-011-hybrid-diagnosis).

## Implemented Task 010 slice (2026-12-14)

The sequential investigation engine is implemented in `afra.ai` with a bounded
mock/Ollama provider interface, deterministic tenant/project history retrieval,
validated cited hypotheses, reviewed plans, explicit approval, evidence-only
execution, reproduction evaluation and JSON reports. See
[AI_INVESTIGATION_ENGINE.md](AI_INVESTIGATION_ENGINE.md) for actual modules and
limits. `0008_investigations` adds signed-proof RLS persistence. Broader agent,
vector, cloud-provider and runner diagrams below remain target architecture;
they do not describe implemented autonomous agents or browser execution.

> **Document Status:** Authoritative Architecture Specification
> **Last Updated:** 2026-11-18
> **Architecture Pattern:** Modular Monolith with Decoupled Control & Execution Planes

---

## 1. Architectural Philosophy

1. **Deterministic Baseline First:** The core intake, normalization, failure signature computation, and evidence comparison pipelines must execute deterministically without an LLM. AI agents provide advanced reasoning (hypothesis ranking, experiment selection, RAG correlation), but application code enforces all invariants, validation, and outcome verification.
2. **Modular Monolith:** A single, cohesive backend deployment with cleanly segregated domain boundaries. Avoid premature microservices while maintaining strict internal layering.
3. **Decoupled Control & Execution Planes:** The cloud SaaS platform serves as the control plane (API, database, agent orchestration, reporting). Test reproduction execution occurs on an isolated execution plane (local runner / sandboxed worker).
4. **Multi-Tenant by Design:** Every entity and operational query is scoped to an authenticated organization with defense-in-depth isolation via PostgreSQL Row-Level Security (RLS).

---

## 2. High-Level System Architecture

```
┌────────────────────────────────────────────────────────────────────────┐
│                              CLIENT TIER                               │
│                                                                        │
│   Next.js 14+ App Router (TypeScript, Tailwind, Shadcn/UI)             │
│   - Engineering Dashboard, Live Investigation Stream, Reports          │
└──────────────────────────────────┬─────────────────────────────────────┘
                                   │ HTTPS / REST / WebSockets
                                   ▼
┌────────────────────────────────────────────────────────────────────────┐
│                   CONTROL PLANE (FastAPI Backend)                      │
│                                                                        │
│  ┌───────────────────────┐  ┌───────────────────────┐                 │
│  │     API Gateway       │  │   Auth & RBAC Layer   │                 │
│  │ (FastAPI, Pydantic)   │  │   (JWT, Org Scoping)  │                 │
│  └───────────┬───────────┘  └───────────┬───────────┘                 │
│              │                          │                             │
│  ┌───────────▼──────────────────────────▼───────────┐                 │
│  │               Application Services               │                 │
│  │ ├─ Report Intake Service   ├─ Investigation Svc  │                 │
│  │ ├─ Evidence Normalization  ├─ Experiment Planner │                 │
│  │ └─ RAG Retrieval Service   └─ Reporting Engine   │                 │
│  └───────────┬──────────────────────────┬───────────┘                 │
│              │                          │                             │
│  ┌───────────▼───────────┐  ┌───────────▼───────────┐                 │
│  │  AI Agent Framework   │  │ Domain Core (Pure)    │                 │
│  │ (FSM, ModelProvider,  │  │ (Models, Signatures,  │                 │
│  │  Ollama / Mock LLM)   │  │  Extractors, Hashes)  │                 │
│  └───────────────────────┘  └───────────────────────┘                 │
└──────────────────┬───────────────────────────────┬─────────────────────┘
                   │ SQL / pgvector                │ Poll / Push Results
                   ▼                               ▼
┌──────────────────────────────────┐  ┌──────────────────────────────────┐
│        DATA PERSISTENCE          │  │         EXECUTION PLANE          │
│                                  │  │                                  │
│  PostgreSQL 16 + pgvector        │  │  Local AFRA Runner (Isolated)    │
│  - Multi-tenant with RLS         │  │  - Polls approved experiments    │
│  - Failure signatures index      │  │  - Runs Playwright in container  │
│  - Historical RAG embeddings     │  │  - Submits reproduction results  │
└──────────────────────────────────┘  └──────────────────────────────────┘
```

---

## 3. Domain Module Responsibilities

The codebase in `src/afra/` is organized into clean domain modules:

```text
src/afra/
├── api/                  # FastAPI routers, schemas, dependencies, middleware
│   ├── routes/           # auth, projects, reports, investigations, runner
│   ├── schemas/          # Pydantic v2 request and response contracts
│   └── deps.py           # Database session, auth, and tenant dependencies
├── db/                   # Database access, models, migrations
│   ├── models/           # SQLAlchemy 2 declarative tables
│   ├── repositories/     # Organization-scoped data access repositories
│   └── session.py        # Async engine and session factory
├── intake/               # Report and artifact loading
│   └── report_loader.py  # Playwright JSON report validation and ingestion
├── evidence/             # Normalization and signature generation
│   ├── normalize.py      # Error cleaning, extraction, and hashing
│   └── trace_reader.py   # Trace archive parsing (future)
├── models.py             # Shared immutable domain contracts (dataclasses)
├── ai/                   # AI engineering and agent workflows
│   ├── providers/        # ModelProvider protocol, Ollama, OpenAI, Mock
│   ├── workflows/        # Finite state machines: triage, hypothesis, planning
│   └── prompts/          # Versioned prompt templates
├── rag/                  # Retrieval-augmented generation
│   ├── embeddings.py     # Local embedding generation
│   └── retriever.py      # pgvector similarity search with tenant scoping
├── runner/               # Reproduction runner
│   ├── client.py         # Polling client communicating with backend
│   └── executor.py       # Sandboxed Playwright test execution
└── reporting/            # Audit-grade reporting
    ├── markdown.py       # Engineering Markdown report builder
    └── json_report.py    # Structured JSON investigation export
```

---

## 4. Control Plane vs. Execution Plane

### Control Plane (Cloud / Server)
- **Role:** Centralized coordination, persistence, user interaction, and AI reasoning.
- **Responsibilities:**
  - Authenticates users and enforces tenant boundaries.
  - Ingests and normalizes uploaded Playwright JSON reports.
  - Generates deterministic test-scoped and failure-mode signatures.
  - Orchestrates AI agents to formulate grounded hypotheses.
  - Generates bounded, allowlisted reproduction experiment recipes.
  - Aggregates results and serves API endpoints to the web dashboard.
- **Security Boundary:** The control plane **never** executes Playwright browsers or arbitrary shell commands.

### Execution Plane (Local Runner)
- **Role:** Distributed, sandboxed test execution on the user's infrastructure.
- **Responsibilities:**
  - Authenticates with the control plane using an organization-scoped runner token.
  - Polls for approved experiment jobs assigned to the organization.
  - Validates that experiment configurations strictly conform to the static command allowlist.
  - Executes the target test using local Playwright inside an isolated Docker container or sandboxed environment.
  - Collects execution artifacts (new report, trace, logs) and securely submits results back to the control plane.
- **Security Boundary:** Outbound network access is restricted to the target System Under Test (SUT). No access to host system credentials.

---

## 5. Core Data Flows

### A. Failure Ingestion & Normalization Flow
1. User or CI uploads a Playwright JSON report via `POST /api/v1/projects/{id}/reports`.
2. `report_loader.py` validates file size (<10 MiB) and schema conformity, producing a `ParsedReport`.
3. `normalize.py` transforms the report into `NormalizedReport` and `NormalizedTestEvidence`.
4. Deterministic signatures are generated:
   - `signature_hash`: test-scoped SHA-256 hash.
   - `failure_mode_hash`: pure failure pattern SHA-256 hash.
5. Ingestion service stores reports, normalized errors, and failure signatures in PostgreSQL with `organization_id`.

### B. AI Investigation & Hypothesis Generation Flow
1. User triggers an investigation via `POST /api/v1/investigations`.
2. Investigation service retrieves failure evidence and queries `rag.retriever` for similar historical incidents in the same organization.
3. Diagnostic AI agent formulated via `afra.ai.workflows` executes with the configured `ModelProvider`.
4. The agent generates structured hypotheses, each citing explicit `evidence_id` anchors.
5. The agent proposes a bounded reproduction experiment plan selecting only from registered experiment schemas.
6. Hypotheses and experiment plans are persisted and rendered in the dashboard for human review.

### C. Reproduction Execution Flow
1. User approves the experiment in the UI (`POST /api/v1/investigations/{id}/approve`).
2. The local runner polls `POST /api/v1/runner/poll` and receives the approved experiment job.
3. The runner executes the allowlisted Playwright test in an isolated environment with a hard execution budget (max 3 retries, timeout).
4. The runner captures the result and submits it via `POST /api/v1/runner/results`.
5. The backend normalizes the new run, computes its signature, and compares it against the original:
   - Signatures match → `REPRODUCED`.
   - Test passes → `NOT_REPRODUCED`.
   - Unrelated error or insufficient signals → `INCONCLUSIVE`.
6. Investigation report is finalized and exported in JSON and Markdown.

---

## 6. Key Technology Decisions

| Area | Decision | Primary Rationale | Alternative Rejected |
|---|---|---|---|
| **Architecture** | Modular Monolith | Minimal deployment complexity for 3-day deadline; strict domain boundaries | Microservices (excessive operational overhead) |
| **Database** | PostgreSQL 16 + pgvector | Relational integrity, Row-Level Security for multi-tenancy, vector search in single engine | SQLite (no RLS), MongoDB (no RLS/vector), Chroma (separate service) |
| **API Layer** | FastAPI (Python 3.12) | Asynchronous performance, native Pydantic v2 validation, OpenAPI generation | Flask (sync, legacy), Django (heavyweight for API-first architecture) |
| **Frontend** | Next.js 14 (App Router) | Modern React server components, type-safe API consumption, production UI ready | Vite/CRA (no server rendering, less structure) |
| **LLM Provider** | Ollama (Local) + Cloud Fallback | Zero cost for development, local privacy, provider-agnostic abstraction | Cloud-only (requires paid API keys, violates constraints) |
| **Reproduction** | Local Runner Agent | Secure execution on user's own environment; zero cloud compute cost for browser automation | Cloud browser grid (expensive, complex security boundaries) |
## Task 007 — signed transaction authorization (2026-12-08)

The former shared credential trusted writable organization/user GUCs and could read
global identity rows. Revision `0006_signed_tenant_proof` separates `afra_auth`
from `afra_runtime`. The API verifies JWTs, then uses the trusted authentication
pool for user lookup, login, registration, membership lookup, and proof issuance.
The data pool receives a database-generated HMAC-SHA256 proof bound to user,
organization, PostgreSQL backend PID, full transaction ID, and a 60-second expiry.
RLS verifies the MAC and membership before exposing tenant records. Old GUC values
have no authorization effect.

The signing key is generated in a private database table. Neither application
login can SELECT it; only protected SECURITY DEFINER functions owned by the
trusted migration owner use it. Runtime cannot invoke the issuer, read users or
memberships, assume the auth role, or create schema objects. Auth has identity
SELECT/INSERT and bootstrap privileges but no tenant evidence table grants.
Forced RLS and composite tenant foreign keys remain active.

The defended attacker has arbitrary SQL and credentials for `afra_runtime`.
The API process, authentication code/credential, function owner, and PostgreSQL
administrator remain trusted. Compromise of those authorities is outside this
guarantee. Proofs can be reused within the same top-level transaction, including
savepoints, but not after commit/rollback or on another backend. Membership
revocation follows PostgreSQL snapshot visibility. Pool rollback remains mandatory.
Signature proof values must not be logged.

Alternatives: separate tenant login roles provide identity through PostgreSQL
authentication, but require per-tenant pools and credential provisioning. A shared
role allowed to SET ROLE into every tenant would defeat that design. A separate
identity service offers a wider process-compromise boundary but adds deployment
infrastructure. The selected two-pool design fits the modular monolith and the
explicit runtime-credential threat boundary.

Local setup requires `AFRA_AUTH_DATABASE_URL` targeting the same PostgreSQL
server/database as `AFRA_DATABASE_URL`, with login `afra_auth`; PostgreSQL fails
closed if it is missing or mismatched. SQLite retains its existing test sessions
and provides no cryptographic database isolation claim. Migration 0006 uses the
PostgreSQL pgcrypto extension. Downgrading restores the weaker legacy boundary;
only disposable databases were downgraded. Cluster login roles and pgcrypto are
retained on downgrade, while the private key/schema/functions are removed.

## Task 008 - shared abuse limits

API routes use a small `RateLimitStore.consume` protocol which accepts an
ordered batch of buckets and returns admission, remaining capacity, and retry
timing. A future Redis provider can implement the same batch semantics with a
server-side atomic operation and Redis time. No route changes are required.

PostgreSQL stores HMAC-SHA256 bucket identifiers, expiration time in epoch
seconds, and hit counts. Global and source admission happens before body
parsing. Auth routes then apply the normalized email quota, and uploads apply
the organization and user quotas after membership and project checks. Counter
transactions commit separately from application writes. SQLite supports local
use with database counters and serializes writers. Use PostgreSQL for
concurrent deployment.

Set `AFRA_RATE_LIMIT_DATABASE_URL` to a PostgreSQL asyncpg URL with the
dedicated `afra_limiter` login on the same target as the runtime pool, and
set `AFRA_RATE_LIMIT_SECRET` to a separate high-entropy value of at least
32 characters shared by every instance. A database operator must provision
the role password separately from Alembic. Migration `0007_rate_limits` must
be applied before serving traffic. The limiter pool accepts the asyncpg URL
`ssl` option. On SQLite, a separate key is preferred and the default fallback
derives a domain-separated key from the configured JWT secret.

## Task 009 — restricted private operations

The private profile runs an installed Python wheel under a normal Windows user,
with Uvicorn terminating TLS on loopback only and no trusted forwarded headers.
An independent PostgreSQL cluster holds synthetic deployment data and separate
runtime/auth/limiter credentials. The API has no migration credentials; migrations
and backups are explicit operator actions. Private startup validates the exact
private target and required configuration, and checks database connectivity and
role privileges. Development keeps its existing `.env` and SQLite behavior.

Liveness/readiness routes, explicit host/CORS policy, generated request IDs and
allowlisted JSON logs provide the operational foundation. OS ACLs protect local
keys, configuration, database data and backups. Docker is not available on the
selected host; this milestone uses a pinned Windows venv instead. See
[PRIVATE_DEPLOYMENT.md](PRIVATE_DEPLOYMENT.md) for the architecture diagram,
commands, backup/recovery procedure and limits. This is not the future public
demo hosting architecture.
