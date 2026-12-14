# Task 010: Sequential investigation engine

This API-first modular-monolith slice uses existing normalized failures. It does
not reconstruct or retain the original uploaded report: existing ingestion keeps
normalized failures and report metadata. No uploaded attachment is opened.

```mermaid
flowchart TD
  A[JWT and verified organization membership] --> B[Signed transaction proof and shared quota]
  B --> C[Authorized report and failure]
  C --> D[Evidence inventory with provenance]
  D --> E[Project and tenant scoped history]
  E --> F[One bounded provider call]
  F --> G[Validate schema and citations]
  G --> H[Deterministic allowlisted plan]
  H --> I[Persist awaiting approval and provisional report]
  I --> J[Explicit owner or admin approval]
  J --> K[Stored evidence recipe or unavailable result]
  K --> L[Deterministic reproduction evaluation]
  L --> M[Persist structured final report]
```

## Contracts and modules

`afra.ai.contracts` defines immutable, extra-field-rejecting Pydantic contracts.
`evidence.py`, `providers.py`, and `workflow.py` implement extraction, provider
adapters, hypothesis validation/ranking, recipes, evaluation and reporting.
`afra.db.investigations` owns the historical query. The API uses existing auth,
transactions, signed proofs, request limits and database-backed quota admission.

| Stage | Input / output | Boundary |
|---|---|---|
| Evidence | FailureInput / EvidenceCollection | Stable source-derived IDs; missing fields, provenance and truncation explicit |
| History | Authorized source/project / RetrievalResult | Up to 100 candidates, at most 5 matches, no cross-project/tenant rows |
| Hypotheses | ProviderInput / HypothesisBatch | One call, 1–5 hypotheses, controlled taxonomy, valid evidence IDs |
| Planning | Evidence and hypotheses / ExperimentPlan tuple | Four reviewed recipe IDs; no model commands or executable parameters |
| Execution | Persisted plan and authenticated approval / ExperimentResult | At most four results; duplicate approvals reuse recorded results |
| Evaluation | Actual result records / Evaluation | Fresh execution and matching identity/signature required for reproduction |
| Report | Validated stage outputs / structured JSON | Observations, history, model hypotheses and experiment outputs separated |

Stage summaries commit with each synchronous request. They are not a live progress
stream. Extraction/provider/planning/report stages capture actual starts; history
is supplied by the database adapter and has no claimed duration. Failed provider
outputs persist a safe error code. Transaction interruption or database timeout
rolls back; retry the same request ID. Maximum three analysis attempts, no hidden
provider retry loop. Cancellation applies between requests, not to an in-flight
atomic request. A retry replaces the prior attempt document; this is not a full
append-only audit history.

## Resource bounds and providers

The default `AFRA_AI_PROVIDER=mock` selects `mock/rules-v1`, a transparent pattern
heuristic retaining competing explanations. It is deterministic, not an LLM.
`ModelProvider.generate(ProviderInput) -> ProviderResponse` returns identification,
structured JSON and optional usage counts. Unknown citations/duplicate hypothesis
IDs, nonfinite scores, unexpected fields and malformed output fail closed.
Citation validity is syntactic provenance, not proof that a hypothesis is true.

Optional Ollama configuration requires `AFRA_AI_PROVIDER=ollama`, an explicit
`AFRA_OLLAMA_MODEL` and `AFRA_OLLAMA_URL` with numeric loopback host (`127.0.0.1` or
`::1`). No credentials, URL path, redirect, inherited proxy, download or paid
fallback is supported. Evidence is a user data message, never a system prompt.
The adapter requests JSON-schema output, temperature zero, seed zero, no streaming
generation, 1,200 output tokens and context 8,192; unload requested with keep_alive
zero. These are server options, not guarantees of model fidelity or memory usage.

- Provider context: 24,000 UTF-8 bytes; output transport: 65,536 bytes; structured
  content: 32,000 characters. One in-flight provider call per application instance.
- `AFRA_AI_TIMEOUT_SECONDS`: default 8, maximum 15, includes semaphore wait.
- Analysis deadline: 20 seconds; source JSON at most 131,072 characters before
  materialization; at most 40 evidence fields, each truncated to 2,000 characters.
- Quota `AFRA_RATE_LIMIT_INVESTIGATE=120,30,20,10` means global/source/org/user per
  configured shared window. Create/retry/execute share one budget. No separate
  distributed model scheduler is claimed.
- Up to 100 history rows with bounded message/stack slices; linear character
  trigram Jaccard avoids attacker-controlled quadratic text comparison.

Ollama transport/error/schema behavior is tested with mocked HTTP. Live Ollama
inference is not verified and no model was downloaded.

## Retrieval and hypotheses

Candidates precede the source report in the same organization and project.
Exact signature matches rank before failure-mode matches; remaining scores combine
message and stack trigram overlap with error-category agreement. Project labels
are reported as labels, not verified browser versions. Latest completed historical
verdict is included where available. Empty history is valid. Exact hashes establish
similar symptoms, not identical causes. No embeddings/pgvector were introduced:
the small synthetic dataset provides no measured reason for that additional cost.

Hypotheses contain IDs, category, explanation, support/contradiction citations,
missing evidence, heuristic confidence, ranking rationale and validation approach.
Unsupported alternatives are explicit. The mock cannot resolve conflicting logs
or distinguish all different causes of the same timeout. Scores are uncalibrated.

## Approval, recipes and verdicts

`review_timeout` parses explicitly recorded `Timeout <number>ms` observations.
It cannot establish the configured timeout, elapsed duration or underlying cause.
`compare_retries`, `compare_browsers` and `inspect_locator` are unavailable because
complete outcomes/DOM were not retained. A retry ordinal/project label alone is
insufficient for those comparisons. Unavailable results are explicitly recorded.

An owner/admin must POST `approved:true` with persisted experiment IDs. Unknown
or duplicate IDs fail validation. Execution only examines bounded in-memory
evidence, with a two-second limit per recipe, no subprocess, filesystem, network
or browser. All implemented recipes therefore yield **INCONCLUSIVE** reproduction.

The evaluator also has unit-tested rules for genuine future test results:
same test key plus exact signature => REPRODUCED; completed same test passing =>
NOT_REPRODUCED for that run; different failure, unavailable execution or missing
identity => INCONCLUSIVE. There is no API accepting client-fabricated rerun results.

## Persistence and access

Migration `0008_investigations` adds one aggregate table, an organization/request
UUID uniqueness constraint, organization/status and source indexes, status/attempt
checks and a composite FK to `(organization_id, report_id, failure_id)`. It adds
the corresponding unique source key to `failures`. PostgreSQL enables and forces
signed-proof RLS; runtime gets SELECT/INSERT/UPDATE only, not identity/signing-key
or deletion/migration privileges. No earlier migration is rewritten.

Creation uses a unique request UUID and savepoint; concurrent ordinary duplicate
requests converge on the same run. Row locks and version-checked updates protect
mutations. All lookups retain organization predicates. Data still relies on the
Task 007 trust boundary: API/auth authority and PostgreSQL superuser are trusted;
arbitrary `afra_runtime` SQL alone cannot forge tenant access.

## Reproducible evaluation

Run `python scripts/evaluate_investigations.py`. Twelve authored synthetic cases
cover ambiguity, visibility, timeout, navigation, network, assertion, browser,
insufficient/conflicting evidence, empty history, same symptom/different cause
and prompt injection. This runs core stages and actual SQLite retrieval, not a
live LLM or browser. API and PostgreSQL behavior have separate integration tests.

Measured: 12/12 completed core workflows; all seven stage types completed in all
12 cases; 0/12 invalid mock outputs; 11/11 cited references valid; 3/3 expected
historical matches retrieved, zero unexpected matches; symptom agreement 12/12;
diagnostic target agreement 10/12. The two misses are conflicting visibility and
a broken fixture producing a timeout. All verdicts are INCONCLUSIVE. These tiny,
authored results do not estimate production causal accuracy or model quality.

## Remaining work

Live model evaluation, semantic grounding quality, calibrated confidence, broader
historical datasets, complete trace/browser evidence, isolated runner execution,
durable asynchronous jobs, in-flight cancellation and append-only attempt history
remain future work. Public hosting and production readiness are not established.
