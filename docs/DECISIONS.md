# AFRA Architectural Decision Records (ADRs)

## Task 011 hybrid diagnosis (2026-12-17)

Classify recorded symptoms inside the existing evidence stage and store findings
in the existing investigation JSON. Provider diagnosis stays optional for
obtaining these findings. Failed provider attempts remain retryable and report
the findings without a hypothesis. The `ModelProvider` gateway keeps the same
budgets and validation boundary. Opt-in Gemini uses the existing HTTP dependency,
fixed HTTPS destination, reduced evidence projection and environment-only key.
This preserves the migration chain and existing approval workflow.

> **Document Status:** Authoritative Architectural Record
> **Repository:** automation-failure-reproduction-agent-starter

---

## Decision D-001: Modular Monolith over Distributed Microservices

- **Date:** 2026-11-18
- **Status:** Approved
- **Deciders:** Principal Software Architect

### Context
AFRA must be delivered as a production-grade, multi-tenant AI Quality Engineering SaaS within a strict three-day deadline with zero infrastructure budget. Distributed microservices introduce substantial operational overhead: network latency, distributed transactions, independent container deployments, service discovery, and complex local development setups.

### Decision
Implement AFRA as a **Modular Monolith** in Python 3.12 with FastAPI:
- One deployable backend service containing clean, decoupled domain packages (`intake`, `evidence`, `db`, `api`, `ai`, `rag`, `runner`, `reporting`).
- Dependency direction enforced inward toward domain core.
- Communication between modules via typed function calls and shared Pydantic data contracts.

### Consequences
- **Positive:** Single deployment target, trivial local development, zero inter-service network latency, atomic transactions where needed, fast iteration speed.
- **Negative:** Shared process memory requires strict discipline to prevent tight coupling; scaling individual components independently is deferred until post-MVP.

---

## Decision D-002: PostgreSQL 16 with pgvector for Multi-Tenancy & Hybrid Search

- **Date:** 2026-11-18
- **Status:** Approved
- **Deciders:** Principal Software Architect

### Context
The initial prototype charter (ADR-001) proposed SQLite for local metadata. However, moving to a SaaS platform requires multi-tenant isolation, concurrent read/write transactions, relational foreign key constraints, and vector similarity search for historical incident retrieval (RAG). Introducing a separate dedicated vector database (e.g. Pinecone, Qdrant, Chroma) increases infrastructure cost and creates split-brain state between metadata and embeddings.

### Decision
Adopt **PostgreSQL 16+ with the `pgvector` extension** as the unified persistence engine:
- All relational tables include `organization_id: UUID` with Row-Level Security (RLS) as defense-in-depth.
- Embedding vectors (384-dim or 768-dim) are stored directly inside the `historical_incidents` table using `VECTOR(n)`.
- Cosine distance similarity queries (`<=>`) execute within standard SQL queries with tenant filtering.

### Consequences
- **Positive:** Single database to manage, backup, and migrate; atomic transactions across metadata and vectors; zero extra cloud service costs (supported on free tiers of Supabase, Neon, Railway); robust RLS multi-tenancy.
- **Negative:** Requires PostgreSQL installed or Docker for local development.

---

## Decision D-003: Decoupled Control Plane and Execution Plane Architecture

- **Date:** 2026-11-18
- **Status:** Approved
- **Deciders:** Principal Software Architect

### Context
Automated browser reproduction requires executing Playwright tests against target web applications. Executing arbitrary browser automation inside the shared cloud web API process creates catastrophic security risks: arbitrary code execution, server resource exhaustion, denial of service, and severe cloud compute costs.

### Decision
Decouple the architecture into two distinct planes:
1. **Control Plane (Cloud Backend):** Manages API endpoints, database persistence, agent reasoning, hypothesis generation, and reporting. It NEVER executes Playwright browsers or shell commands.
2. **Execution Plane (Local Runner Agent):** A lightweight client running on the user's local machine or CI runner. It authenticates with a scoped runner token, polls for approved experiment recipes, runs Playwright inside an isolated container, and returns structured result artifacts to the control plane.

### Consequences
- **Positive:** Zero server-side browser execution costs; zero RCE risk on cloud backend; tests run against local intranet or dev environments securely; natural scalability across distributed runners.
- **Negative:** Requires users to run a local daemon to execute physical browser reruns.

---

## Decision D-004: Provider-Agnostic Model Abstraction (Local-First Ollama + Cloud Fallback)

- **Date:** 2026-11-18
- **Status:** Approved
- **Deciders:** Principal Software Architect

### Context
Mandatory paid LLM APIs (e.g. OpenAI GPT-4o, Anthropic Claude) violate the non-negotiable zero-budget constraint and create external dependencies. However, relying solely on local Ollama breaks the public demonstration if the developer's laptop is offline.

### Decision
Implement an abstract `ModelProvider` protocol in `afra.ai.providers`:
- **Default Development:** Local Ollama (`llama3.2`, `mistral`, `qwen2.5-coder`).
- **Public Cloud Demo:** OpenAI-compatible API adapter connecting to free-tier cloud endpoints (e.g. Groq free tier, Together AI, OpenRouter) or deterministic Mock provider.
- **Automated Testing:** `MockModelProvider` returning deterministic, pre-recorded diagnostic outputs with zero network dependency.

### Consequences
- **Positive:** Complete vendor neutrality; free local development; reliable public demo deployment; 100% deterministic CI tests.
- **Negative:** Prompts must be carefully designed to operate reliably across smaller open-source models (3B–8B parameters) without relying on proprietary model features.

---

## Decision D-005: Preservation and Integration of Existing Core Pipeline

- **Date:** 2026-11-18
- **Status:** Approved
- **Deciders:** Principal Software Architect

### Context
The repository already contains high-quality, verified code in `src/afra/models.py`, `src/afra/intake/`, and `src/afra/evidence/`, backed by 202 passing unit and regression tests. Rewriting these core modules would waste precious time and introduce regressions.

### Decision
Preserve all existing models, parsers, and normalization algorithms as the foundational domain core of AFRA. The new SaaS platform modules (`afra.api`, `afra.db`, `afra.ai`, `afra.runner`) will import, invoke, and wrap these existing components without modification or disruption.

### Consequences
- **Positive:** Immediate reuse of proven, tested failure normalization and deterministic two-level hashing; zero regression in existing capabilities; maximum development velocity.
- **Negative:** New database schemas must map cleanly to existing dataclass models.

---

## Decision D-006: SQLite Development and Async SQLAlchemy Persistence for Day 1

- **Date:** 2026-11-18
- **Status:** Approved for MVP

### Context
The Day 1 API must run locally without requiring Docker or a PostgreSQL installation while retaining a direct PostgreSQL production path.

### Decision
Use SQLAlchemy 2 async models and sessions with SQLite (`aiosqlite`) as the default local database and PostgreSQL (`asyncpg`) via `AFRA_DATABASE_URL` for deployment. Track relational changes in Alembic; the initial schema contains projects, reports, and normalized failures. All application queries include the selected organization ID.

### Consequences
- Local development and API integration tests run against SQLite without external services.
- PostgreSQL migration compatibility is designed through portable types but has only been executed against SQLite so far.
- Organization selection is not authentication. Before public use, add signed identity and membership validation, then PostgreSQL RLS.

---

## Decision D-007: Verified User Identity and Membership-Based Tenant Scope

- **Date:** 2026-11-18
- **Status:** Approved for the Day 1 security foundation

Registration creates an organization and owner membership. HS256 bearer tokens use environment-configured secret, issuer, and audience; every organization-scoped request verifies the user and membership before deriving its organization scope. `X-Organization-ID` is a selector only. PostgreSQL RLS is deferred until PostgreSQL-backed validation can be performed.

## Decision D-008: Restricted PostgreSQL Runtime and Transaction-Local Tenant Scope

- **Date:** 2026-12-08
- **Status:** Implemented and verified on local PostgreSQL 17

AFRA uses a restricted `afra_runtime` login for API traffic and separate migration credentials. The API verifies membership before setting transaction-local user and organization settings. Forced RLS protects tenant tables; composite foreign keys reject cross-organization report and failure links. Runtime membership insertion is limited to the first membership of an organization created in the current transaction. SQLite remains a local test path without RLS.

The database role can set its own custom settings, so RLS does not defend against arbitrary SQL execution under that role. Parameterized SQL and application authorization remain mandatory. Registration rate limiting is per process, and redaction is best-effort. These limits block a production-readiness claim.

## Decision D-009: Treat PostgreSQL Runtime Role as Cluster-Wide

- **Date:** 2026-12-08
- **Status:** Implemented and verified in disposable PostgreSQL databases

Alembic revision `0003` creates `afra_runtime` only if absent and rejects an existing role with elevated privileges or role memberships. Its database downgrade revokes grants and policies but retains the login because another database in the cluster may depend on it. Role credentials and eventual role deletion are operational responsibilities outside a single database migration. This keeps fresh database migrations and rollback repeatable on a shared PostgreSQL server.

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

## Task 008 - fixed windows in PostgreSQL

Fixed windows give predictable retry timing, compact storage, and atomic
admission with PostgreSQL `INSERT ... ON CONFLICT DO UPDATE`. Exact sliding
windows require retaining per-request history. A token bucket smooths boundary
bursts but adds refill logic and fractional capacity state. Fixed windows fit
the current deployment and allow the storage protocol to remain small.

Each request batch either increments all its buckets or rolls back the batch
on a denial. A global gate precedes high-cardinality email and tenant buckets,
which bounds new logical rows per window even as client identifiers rotate.
Batches prune expired entries by index, with up to 32 rows removed by default
and a 10-second grace period for in-flight requests. PostgreSQL skips locked
cleanup rows. Idle periods retain expired rows until traffic resumes. Table
bloat and index maintenance still depend on PostgreSQL vacuum. Each operation
has a shared global row, which can become a write bottleneck at higher volume.

Defaults per 60 seconds are registration 200 global, 8 per source and 4 per
normalized email. Login defaults to 1200, 40 and 12 respectively. Uploads
default to 600 global, 40 per source, 30 per organization, and 10 per user
within an organization. The environment template documents overrides and
the explicit enable switch. Retry timing comes from the database window.
Storage-outage retries default to five seconds and can be overridden with
`AFRA_RATE_LIMIT_UNAVAILABLE_RETRY_SECONDS`; this does not change the request timeout.

## Task 009 — private single-machine deployment (2026-12-11)

Select a Windows user-owned Python virtual environment and direct Uvicorn TLS,
bound only to 127.0.0.1. No HTTP listener or forwarded-header trust is needed.
Docker and reverse proxies are unavailable on the inspected host. A VPS or
private cloud would require an account, ongoing resources and network policy;
neither is necessary for this private milestone. No resources are purchased.

Use a separate PostgreSQL 17 cluster on loopback with independently generated
role passwords and deployment secrets. Reusing cluster-wide role passwords
from afra_dev would not provide independent deployment credentials. Do not
alter afra_dev. Use explicit deployment configuration, a pinned dependency
snapshot, OS-restricted secret/backup storage, health probes and sanitized JSON
logs. Database traffic stays on loopback; remote databases are outside this
profile. A private certificate is explicitly trusted by clients, without adding
a CA to the machine trust store. This zero-hosting-cost target is for controlled
testing only; unattended service supervision, off-host recovery and public
demo independence require a later deployment decision. Live verification and
remaining limits are recorded in PROJECT_STATE.md (2026-12-14).

## Task 010 — bounded sequential investigations

Reuse normalized failure records, immutable signatures, redaction, signed tenant
proofs and shared quotas. Add one tenant-owned investigation aggregate with a
validated bounded document for stage records, evidence, history, hypotheses,
plans, outcomes and reports. A composite source foreign key and forced RLS bind
it to its failure/report. Idempotency keys prevent duplicate ordinary retries.

Execute analysis synchronously with a strict time/context budget and one model
call per attempt, under the existing transaction/proof lifetime. This avoids a
new worker queue; interrupted requests roll back atomically and can be retried.
Persist successful/failed stage summaries when the transaction completes.
Approval and cancellation are separate authorized requests; no experiment runs
while planning. Allowlisted experiments only inspect already stored evidence.
They cannot establish a new reproduction and therefore produce INCONCLUSIVE
verdicts. Browser/DOM/network recipes are explicitly unavailable. No runner,
shell, filesystem probing or uploaded-code execution is introduced.

Default to a transparent deterministic mock provider; optional explicitly
configured loopback Ollama uses structured JSON, bounded I/O and no automatic
fallback/download. Retrieval stays deterministic and tenant/project-scoped:
exact/mode hashes plus bounded metadata comparisons. Embeddings and pgvector
are deferred because no evaluated benefit justifies their resource cost here.

Review outcome (2026-12-14): bounded character-trigram Jaccard replaces quadratic
sequence alignment on untrusted text. Retry/browser comparison requires complete
outcomes, so those recipes remain unavailable rather than treating metadata echoes
as executed comparisons. Synthetic symptom agreement and diagnostic usefulness
are reported separately (12/12 versus 10/12). All present recipes are evidence-only
and cannot produce a verified fresh reproduction. Three total analysis attempts
are allowed; latest document replaces prior attempt detail. Stage summaries are
atomic request snapshots, not durable background-job progress. These limits avoid
introducing a queue, runner or semantic index without evidence of need.
