# Deterministic Failure Normalization and Signatures

## Overview

The normalization module (`afra.evidence.normalize`) transforms raw evidence extracted from Playwright test reports into normalized, platform-independent representations and computes deterministic **failure signatures**.

It operates strictly on observed test evidence:
- **No LLM or probabilistic reasoning:** All categorization and signature rules are deterministic.
- **No root-cause claims:** A matching failure signature confirms observable failure equivalence across runs, not a proven root cause.
- **Immutability:** Source reports and results are never modified.

---

## Architecture and Boundaries

```text
ParsedReport (from intake.report_loader)
                 │
                 ▼
     ┌────────────────────────┐
     │  afra.evidence.normalize │
     │                        │
     │  - strip_ansi()        │
     │  - normalize_text()    │
     │  - normalize_path()    │
     │  - classify_error()    │
     │  - extract_details()   │
     │  - compute_signature() │
     └───────────┬────────────┘
                 │
                 ▼
         NormalizedReport
      ├── tests: tuple[NormalizedTestEvidence, ...]
      └── failures: tuple[NormalizedTestEvidence, ...]
                 │
                 └── FailureSignature (SHA-256)
```

### Module Responsibilities

1. **Text & Path Sanitization:** Strip ANSI terminal escape codes, normalize line endings (`\r\n` / `\r` → `\n`), trim whitespace, and convert Windows-specific paths into relative POSIX paths.
2. **Error Detail Extraction:** Parse Playwright error output to isolate failing locators, expected/actual values, and matcher assertion names.
3. **Conservative Classification:** Assign deterministic failure categories based on explicit patterns.
4. **Stable Signature Generation:** Hash canonical normalized evidence into a reproducible SHA-256 fingerprint for outcome comparison.

---

## Data Contracts

Defined in [`src/afra/models.py`](file:///c:/Users/Mohd%20Ashad/Downloads/automation-failure-reproduction-agent-starter/automation-failure-reproduction-agent/src/afra/models.py):

### `FailureCategory`

```python
FailureCategory = Literal[
    "assertion_mismatch",
    "timeout",
    "locator_failure",
    "navigation_failure",
    "unknown",
]
```

### `NormalizedLocation`

```python
@dataclass(frozen=True)
class NormalizedLocation:
    file: str | None = None      # Platform-independent relative path (e.g. "tests/verify.spec.js")
    line: int | None = None      # 1-based line number
    column: int | None = None    # 1-based column number
```

### `NormalizedError`

```python
@dataclass(frozen=True)
class NormalizedError:
    message: str | None = None              # Clean message without ANSI styling
    category: FailureCategory = "unknown"   # Categorized failure type
    normalized_message: str | None = None   # Sanitized message with volatile counters replaced
    stack: str | None = None                # Stack trace without ANSI codes
    snippet: str | None = None              # Code snippet without ANSI codes
    location: NormalizedLocation | None = None
    expected: str | None = None             # Extracted expectation value
    actual: str | None = None               # Extracted received value
    locator: str | None = None              # Extracted selector/locator string
    assertion: str | None = None            # Extracted matcher name (e.g. "toHaveText")
```

### `FailureSignature`

```python
@dataclass(frozen=True)
class FailureSignature:
    signature_hash: str                  # SHA-256 hex digest (test-scoped), or "" if insufficient
    canonical_text: str                  # Canonical sorted JSON string before hashing
    category: FailureCategory
    contributing_fields: tuple[str, ...] # Fields in test-scoped signature
    is_sufficient: bool = True           # False when evidence lacks diagnostic detail
    reason: str | None = None            # Diagnostic reason if is_sufficient is False
    failure_mode_hash: str = ""          # SHA-256 hex digest (failure mode only)
    failure_mode_text: str = ""          # Canonical JSON of failure-mode-only fields
    failure_mode_fields: tuple[str, ...] = ()  # Fields in failure-mode hash
```

### `TestIdentity`

```python
@dataclass(frozen=True)
class TestIdentity:
    test_title: str                      # Spec-level test title
    suite_title: str | None = None       # Enclosing suite title or describe hierarchy
    file: str | None = None              # Normalized relative file path
    line: int | None = None              # Source line (provenance only)
    project_name: str | None = None      # Project variant (e.g. "chromium", "firefox")
    parameter: str | None = None         # Parameter identifier or annotation string
    # test_key property: "[project]::file::suite::test_title[::parameter]"
```

### `ExecutionAttemptIdentity`

```python
@dataclass(frozen=True)
class ExecutionAttemptIdentity:
    test_identity: TestIdentity          # Logical test identity
    retry: int = 0                       # Zero-based retry index (0 = first attempt)
    worker_index: int | None = None      # Worker execution index
    run_id: str | None = None            # Explicit execution run identifier, or None if unavailable
    # has_run_id property: bool
    # attempt_key property: "run:{run_id}::{test_key}@retry:{retry}" (or "{test_key}@retry:{retry}")
    # failure_attempt_key: "{attempt_key}#[{signature_hash}]"
```

### `NormalizedTestEvidence`

```python
@dataclass(frozen=True)
class NormalizedTestEvidence:
    test_title: str
    status: ResultStatus
    suite_title: str | None = None
    file: str | None = None
    category: FailureCategory = "unknown"
    errors: tuple[NormalizedError, ...] = ()
    primary_error: NormalizedError | None = None
    signature: FailureSignature | None = None  # None for passing/skipped tests
    test_identity: TestIdentity | None = None
    attempt_identity: ExecutionAttemptIdentity | None = None
    failure_identity: str | None = None        # "test_key#[signature_hash]"
    source_path: str = ""
    attachments: tuple[AttachmentRef, ...] = ()
    stdout: tuple[str, ...] = ()
    stderr: tuple[str, ...] = ()
```

---

## Categorization Rules

Categories are evaluated in strict precedence order:

| Precedence | Category | Trigger Rule | Example Triggers |
|---|---|---|---|
| 1 | `assertion_mismatch` | Message contains `expect(`, `expect.soft(`, `expect.poll(`, both `Expected:` and `Received:`, or `AssertionError` | `Error: expect(locator).toHaveText(expected) failed`<br>`Expected: "READY" Received: "PENDING"` |
| 2 | `navigation_failure` | Message/stack contains `net::ERR_`, `page.goto:`, `Navigation failed`, or `Navigation timeout` | `net::ERR_CONNECTION_REFUSED`<br>`page.goto: Navigation timeout` |
| 3 | `locator_failure` | Outside an assertion, contains `strict mode violation`, `resolved to 0 elements`, `resolved to 2 elements`, or `Target closed` | `strict mode violation: locator('.row') resolved to 2 elements` |
| 4 | `timeout` | Outside an assertion, contains `TimeoutError`, `Timeout <N>ms exceeded`, or `timed out` | `TimeoutError: page.waitForSelector: Timeout 30000ms exceeded` |
| 5 | `unknown` | Error does not match any of the above explicit rules, or message is empty | `ZeroDivisionError`, generic runtime exceptions |

---

## Signature Construction and Canonical Serialization

The failure signature compares failures across distinct test executions.

### Architecture: Test Identity vs. Attempt Identity vs. Failure Signature vs. Root Cause

Four distinct concepts are explicitly separated in the AFRA architecture:

| Concept | What it answers | Located in |
|---|---|---|
| **Logical test identity** | *Which logical test case in the suite is this?* | `TestIdentity` — `test_title`, `suite_title`, `file`, `line`, `project_name`, `parameter`, `test_key` |
| **Execution attempt identity** | *Which specific execution attempt was this?* | `ExecutionAttemptIdentity` — `test_identity`, `retry`, `worker_index`, `attempt_key` |
| **Failure signature** | *What observable failure characteristics occurred?* | `FailureSignature` — `signature_hash` (test-scoped), `failure_mode_hash` (identity-free) |
| **Root cause** | *Why did it fail?* | **Not determined** by signatures alone; requires controlled experiments |

### Identifier Semantics and Boundaries

The agent defines five distinct identifiers, each with precise scope and boundaries:

| Identifier | Definition & Format | What it CAN establish | What it CANNOT establish |
|---|---|---|---|
| `test_key` | `[project]::file::suite::test_title[::parameter]` | Uniquely identifies a logical test case definition across runs, retries, and workers. Invariant across code edits that preserve the title/hierarchy. | Cannot establish whether the test ran, passed, or failed. Cannot differentiate retries or separate runs. Collides if a suite contains duplicate test titles without parameters. |
| `attempt_key` | `run:{run_id}::{test_key}@retry:{retry}` (or `{test_key}@retry:{retry}` when `run_id` is unavailable) | Uniquely identifies a single execution attempt of a logical test across separate runs and retries. Invariant across durations and timestamps. | Cannot establish whether the attempt passed or failed, or what error occurred. |
| `signature_hash` | SHA-256 of test-scoped fields: `category`, `test_file`, `test_title`, optional `test_suite`, optional `project`, optional `parameter`, `assertion`, `locator`, `expected`, `actual`, `error_headline`. | Confirms that a specific logical test produced identical observable failure symptoms across different runs or retries. Invariant across line shifts and runner noise. | Cannot establish root cause. Cannot distinguish which retry or run produced the error. |
| `failure_mode_hash` | SHA-256 of pure failure fields: `category`, `assertion`, `locator`, `expected`, `actual`, `error_headline`. Excludes all provenance (`test_title`, `test_file`, `suite`, `project`, `parameter`, `line`). | Confirms that two different tests or renamed specs exhibited the exact same failure pattern (e.g. same locator timeout or expectation mismatch). | Cannot identify which test failed or which file/suite/project it belongs to. Cannot establish root cause. |
| `failure_identity` | `{test_key}#[{signature_hash}]` (or `attempt.failure_attempt_key` for attempt-scoped binding) | Binds the logical test to its observed test-scoped failure signature for run-to-run comparison and reproduction tracking. | Cannot establish root cause. |

**Design rationale:**

- **`line` is excluded from both signature hashes.** Line number is source provenance — a blank line added above the assertion shifts line 17 to line 25 without changing the failure. Line is preserved in `TestIdentity` for traceability.
- **`project` is included by default in `signature_hash` when available, with explicit opt-out.** By default (`include_project_in_signature=True`), `signature_hash` distinguishes a failure in `chromium` from the same failure in `firefox`. When project-independent test matching is desired, callers can pass `include_project_in_signature=False`. If project identity is missing or blank, it is omitted rather than fabricated. Meanwhile, `failure_mode_hash` **never** includes project identity under any configuration.
- **`test_suite` is included in `signature_hash` when available.** In multi-suite or nested describe structures (e.g. `Org A > Preferences` vs `Org B > Preferences`), `test_suite` ensures that specs with identical titles across suites produce distinct test-scoped signatures. It is excluded from `failure_mode_hash`.
- **`parameter` is included in `signature_hash` when available.** For parameterized tests (extracted from Playwright annotations or supplied by caller), `parameter` ensures each parameter variant produces a distinct test-scoped signature. It is excluded from `failure_mode_hash`.
- **`test_title`, `test_file`, `test_suite`, `project`, and `parameter` are included in `signature_hash` but excluded from `failure_mode_hash`.** This allows answering two distinct questions:
  - *"Did this specific test reproduce its failure?"* → compare `signature_hash`
  - *"Did this same kind of failure occur in another test or across a refactored suite?"* → compare `failure_mode_hash`
- **A matching signature is never proof of identical root cause.** Two identical assertion mismatches may have completely different underlying root causes (e.g., stale local state vs. race condition).

### Run Identity (`run_id`) and Attempt Isolation

To prevent attempt identity collisions when the same test executes across multiple separate test runs with the same retry index (e.g. attempt 0 in Run 1 vs. attempt 0 in Run 2):

1. **Explicit Source:** `run_id` is supplied by the caller (e.g. via `load_report(path, run_id=...)` or `normalize_report(report, run_id=...)`) or extracted from Playwright report metadata (`metadata.runId` or `metadata.run_id`).
2. **No Fabricated Identifiers:** If no `run_id` was declared, AFRA explicitly records `run_id=None` and `has_run_id=False`. It never substitutes machine timestamps or random UUIDs as pseudo-run IDs.
3. **Identity Limitation When `run_id` is Unavailable:**
   > [!WARNING]
   > When `run_id` is `None`, attempt identity falls back to `{test_key}@retry:{retry}`. In this degraded state, attempt keys from two separate test runs with identical retry indices will be indistinguishable. When conducting multi-run failure reproduction comparisons, callers must supply explicit `run_id` values (e.g. `"baseline"` vs. `"rerun_01"`).

### Project-Scoped Signature Defaults & Opt-Out

In multi-project Playwright configurations (e.g. running specs across `chromium`, `firefox`, and `webkit`), test failures often diverge by browser:

- **Default Behavior (`include_project_in_signature=True`):** When report data or caller context provides a `project_name`, `project` is automatically added to the test-scoped canonical dictionary (`fields["project"] = project`). This produces distinct `signature_hash` values for each browser variant.
- **Missing Project Handling:** If `project_name` is `None` or whitespace-only, `"project"` is omitted from the contributing fields. No placeholder or default project name is fabricated.
- **Explicit Opt-Out (`include_project_in_signature=False`):** When investigating whether a failure reproduces irrespective of browser project, callers can disable project inclusion, restoring cross-project matching for the test-scoped signature.
- **Failure Mode Invariance:** `failure_mode_hash` strictly excludes project identity under all settings, guaranteeing that the observable failure mode itself remains comparable across all projects and browsers.

### Two Hash Levels

| Hash | Includes | Purpose |
|---|---|---|
| `signature_hash` | `category`, `test_title`, `test_file`, optional `test_suite`, optional `project`, optional `parameter`, `assertion`, `locator`, `expected`, `actual`, `error_headline` | Compare a specific test's failure across reruns |
| `failure_mode_hash` | `category`, `assertion`, `locator`, `expected`, `actual`, `error_headline` | Compare failure modes across different tests |

### Contributing Fields

Only fields with non-null, non-volatile evidence are included:
- `category`: Assigned `FailureCategory` (both hashes)
- `test_file`: Normalized relative file path (test-scoped hash only)
- `test_title`: Spec/test title (test-scoped hash only)
- `test_suite`: Hierarchical suite path, e.g. `"Org A > Preferences"` (test-scoped hash only, when present)
- `project`: Project name, included by default when available (test-scoped hash only)
- `parameter`: Parameter variant string, e.g. `"user=alice"` (test-scoped hash only, when present)
- `assertion`: Extracted matcher name (e.g. `toHaveText`) (both hashes)
- `locator`: Extracted locator string (e.g. `locator('#app-status')`) (both hashes)
- `expected`: Extracted expected value (both hashes)
- `actual`: Extracted received value (both hashes)
- `error_headline`: Sanitized primary error headline (both hashes)

### Deterministic Serialization

The contributing fields dictionary is serialized using compact, sorted JSON:
```python
canonical_text = json.dumps(fields, sort_keys=True, separators=(",", ":"))
signature_hash = hashlib.sha256(canonical_text.encode("utf-8")).hexdigest()
```

### Excluded Volatile Fields

The following fields are strictly excluded from the canonical signature:
- **Source line number:** (`line`) — provenance metadata; harmless edits shift line numbers.
- **Timestamps:** (`startTime`, ISO dates) — differ on every run.
- **Elapsed Durations:** (`duration`, `duration_ms`) — runtime performance varies per run.
- **Worker & Retry Indices:** (`workerIndex`, `parallelIndex`, `retry`) — depend on test runner scheduling.
- **Machine-Specific Paths:** Absolute drive paths (e.g. `C:\Users\dev\...`) are stripped to relative test paths.
- **Dynamic Iteration Counts:** Playwright call logs frequently record polling iterations (e.g. `19 × locator resolved`). These are normalized to `<N> × locator resolved`.
- **Configured Timeout Durations:** Timeout parameters (e.g. `with timeout 2000ms`) are normalized to `Timeout <TIMEOUT>`.

---

## Diagnostic Evidence Sufficiency

A valid failure signature requires sufficient diagnostic evidence to prevent generating misleading hashes:

### Sufficiency Rules
1. **Structured Diagnostic Evidence:** If an error contains an `assertion` matcher, a `locator`, or explicit `expected` and `actual` values, evidence is sufficient regardless of whether a headline is present.
2. **Diagnostic Headline Fallback Scan:** If an error lacks structured fields, a meaningful diagnostic message or headline is required. When `headline` is omitted, empty, or generic (e.g. `"Error"`, `"Error:"`, `"failed"`, `"Exception"`, `"Exception:"`), `compute_signature()` scans lines in `normalized_message` and selects the first line that is neither empty nor generic. If all lines are empty or generic and no structured evidence exists, the error is marked insufficient (`is_sufficient=False`) without inventing synthetic headlines.
3. **Headline Sanitization:** Selected diagnostic headlines are normalized with `_TIMEOUT_DURATION_RE` and `_CALL_LOG_RETRY_COUNT_RE` (e.g., sanitizing timeout durations to `<TIMEOUT>` and retry counts to `<N> × locator resolved`) before contributing to `error_headline` in both `signature_hash` and `failure_mode_hash`.
4. **Generic Message Rejection:** Generic error strings (e.g. `"Error"`, `"Error:"`, `"failed"`, `"Exception"`, `"Exception:"`, whitespace-only, or `None`) without structured diagnostic evidence are rejected as **insufficient**.

### Insufficient State
When evidence is insufficient:
1. `is_sufficient` is set to `False`.
2. `signature_hash` is set to `""`.
3. `failure_mode_hash` is set to `""`.
4. `canonical_text` is set to `""`.
5. `failure_mode_text` is set to `""`.
6. `contributing_fields` is set to `()`.
7. `failure_mode_fields` is set to `()`.
8. `reason` explicitly explains the condition:
   `"insufficient error evidence (no specific error message, assertion, or locator)"`.

---

## Known Limitations

1. **Duplicate Test Definitions Without Parameters:**
   Playwright allows duplicate test titles within the same `test.describe()` block (e.g. two `test('renders button', ...)` in the same file).
   - Playwright internally computes `spec.id` using:
     `fileId + "-" + sha1("[project=" + project.id + "]" + relativeFile + " " + titlePath.join(" ")).slice(0, 20)`
   - Because `titlePath` is identical for duplicate titles in the same suite, **Playwright's own `spec.id` is identical for duplicate test definitions.**
   - AFRA's `TestIdentity.test_key` (`[project]::file::suite::test_title[::parameter]`) collides when duplicate titles lack parameter annotations. Test authors should ensure distinct titles or provide parameter annotations.
2. **Comparison, Not Diagnosis:** A matching failure signature establishes that two runs exhibited the same observable failure characteristics. It does **not** prove that the underlying root cause is identical. Root-cause determination requires controlled experiments (future AFRA task).
3. **Custom Assertion Frameworks:** Expectation extraction targets Playwright's built-in assertion reporter format (`Expected: ...`, `Received: ...`, `Locator: ...`). Custom user-defined assertion libraries that format errors differently will fall back to using the error headline and categorized error text.
4. **Trace Evidence:** Binary trace files (`.zip`) are not parsed in this module; rich trace timeline evidence will be handled in subsequent trace-reader tasks.
5. **Case-Sensitive Paths:** While Windows drive letters are handled case-insensitively, the remainder of the path is compared case-sensitively. This is intentional — POSIX filesystems are case-sensitive, and forcing case-insensitivity globally would create false matches.

