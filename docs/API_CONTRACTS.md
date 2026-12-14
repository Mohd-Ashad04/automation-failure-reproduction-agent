# AFRA API Contracts

The current backend exposes the JSON and multipart REST routes below. The
[execution plan](EXECUTION_PLAN.md) tracks planned features.

## Authentication and tenant selection

Project, report, and failure requests require both headers.

    Authorization: Bearer <access_token>
    X-Organization-ID: <organization_uuid>

Access tokens use HS256, expire after 30 minutes, and contain the user UUID
(`sub`), issue and expiry times (`iat`, `exp`), issuer (`iss`), and audience
(`aud`). The API checks membership for the selected organization on each
protected request and obtains roles from that membership. The organization
header selects a tenant and cannot grant access.

### Error responses

Application validation, authorization, and upload errors use this shape.

```json
{
  "detail": "Report not found",
  "code": "REPORT_NOT_FOUND",
  "status": 404
}
```

Typical statuses are 401 for missing or invalid credentials, 403 for denied
membership or role, 422 for request validation, and 503 for unavailable
authentication configuration. Framework responses outside the application
handlers can have a different shape.

## Implemented endpoints

| Method and path | Request | Success |
|---|---|---|
| `GET /api/v1/health` | No credentials; private deployment network boundary still applies | 200 with `{"status":"ok"}`. |
| `GET /api/v1/health/ready` | No credentials; private deployment network boundary still applies | 200 with `{"status":"ready"}` or 503 with `{"status":"unavailable"}`; no infrastructure details. |
| `POST /api/v1/auth/register` | JSON with `email`, `password` (12 to 128 characters), and `organization_name` (1 to 200 characters, nonblank) | 202 with the same message for valid new and duplicate registrations. A newly created user owns its new organization and obtains its token through login. |
| `POST /api/v1/auth/login` | JSON with `email` and `password` (1 to 128 characters) | 200 with access token and an organization ID from the user's memberships. Invalid credentials return 401, and users without memberships receive 403. |
| `GET /api/v1/projects` | Tenant headers | 200 with an array of projects in the selected organization. |
| `POST /api/v1/projects` | Tenant headers and JSON with `name` (1 to 200 characters, nonblank) and optional HTTP(S) `repository_url` | 201 with the project. Requires owner or admin membership. |
| `POST /api/v1/projects/{project_id}/reports` | Tenant headers and multipart form with a Playwright JSON `file` and optional `run_id` (up to 255 characters) | 201 with the report and its failures. Invalid reports return 400, inaccessible projects return 404, and oversized requests return 413. |
| `GET /api/v1/projects/{project_id}/reports` | Tenant headers | 200 with reports ordered newest first, each with an empty `failures` array. Returns an empty array if no reports are visible for the project ID. |
| `GET /api/v1/reports/{report_id}` | Tenant headers | 200 with the report and its failures, or 404 if the report is unavailable in the selected organization. |
| `GET /api/v1/reports/{report_id}/failures` | Tenant headers | 200 with an array of failures. Returns an empty array if no failures are visible for the report ID. |

Registration returns `{"detail":"Registration request accepted. Sign in using your credentials."}`.
Login returns the access token and organization selection.

```json
{
  "access_token": "<access_token>",
  "token_type": "bearer",
  "organization_id": "a1b2c3d4-e5f6-47a8-89c0-d1e2f3a4b5c6"
}
```

Project objects contain `id`, `organization_id`, `name`, `repository_url`
(nullable), and `created_at`. Path IDs are UUIDs.

Report objects contain `id`, `project_id`, `run_id` (nullable), `source_file`,
`total_tests` (normalized attempts), `total_failures`, `stats` (an object),
`failures` (an array), and `created_at`. Date strings use ISO 8601. Failure
objects contain `id`, `test_title`, `file`, `test_key`, `signature_hash`,
`failure_mode_hash`, `category`, `is_sufficient`, and `evidence`. File,
test key, and hash fields can be null. Evidence contains normalized failure data
with recognized credentials redacted.

The report file limit is 10 MiB. The full HTTP request also has a configurable
limit (`AFRA_MAX_REQUEST_BYTES`, default 11 MiB).

## Shared abuse limits

Registration and login are limited by global traffic, source, and normalized
email. Uploads are limited globally and by source before multipart parsing, and
by the verified organization and user within that organization before
ingestion. The policies and window are configurable.

An exhausted bucket returns HTTP 429 with `RATE_LIMIT_EXCEEDED`, integer
`Retry-After` seconds, and `X-RateLimit-Remaining: 0`. An unavailable
limiter returns HTTP 503 with `RATE_LIMIT_UNAVAILABLE` and
`Retry-After: 5` by default (configurable outage retry delay). For a permitted request, the existing multipart and file
limits continue to apply.

## Planned API proposals

The following sketches are pending and may change. Token refresh and WebSocket
streaming are also pending.

## Planned Investigation and AI Diagnostic Endpoints

### `POST /api/v1/investigations`
Initiates an autonomous investigation for a specific failed test.
- **Request:**
  ```json
  {
    "report_id": "d1e2f3a4-b5c6-7d8e-9f0a-1b2c3d4e5f6a",
    "test_key": "[chromium]::tests/checkout.spec.ts::Checkout > Coupons::should complete checkout with coupon",
    "token_budget": 8000
  }
  ```
- **Response (202 Accepted):**
  ```json
  {
    "investigation_id": "e1f2a3b4-c5d6-7e8f-9a0b-1c2d3e4f5a6b",
    "status": "analyzing",
    "created_at": "2026-11-18T10:06:00Z"
  }
  ```

### `GET /api/v1/investigations/{id}`
Returns complete investigation state, evidence citations, ranked hypotheses, and reproduction plan.
- **Response (200 OK):**
  ```json
  {
    "id": "e1f2a3b4-c5d6-7e8f-9a0b-1c2d3e4f5a6b",
    "status": "hypothesis_ready",
    "original_failure": {
      "test_key": "[chromium]::tests/checkout.spec.ts::Checkout > Coupons::should complete checkout with coupon",
      "signature_hash": "e3b0c442...",
      "category": "assertion_mismatch",
      "headline": "Expected: \"$45.00\" Received: \"$50.00\""
    },
    "hypotheses": [
      {
        "id": "hyp_01",
        "rank": 1,
        "category": "timing_synchronization",
        "description": "Coupon discount API call had not resolved before total price assertion evaluated.",
        "supporting_evidence": [
          "Network log shows /api/apply-coupon completed at +1420ms",
          "Assertion expect(locator).toHaveText evaluated at +1200ms"
        ],
        "confidence": 0.88,
        "proposed_experiment": {
          "experiment_type": "bounded_retry_with_network_idle",
          "target_test": "tests/checkout.spec.ts:42",
          "timeout_ms": 15000,
          "parameters": { "waitForLoadState": "networkidle" }
        }
      }
    ],
    "verdict": null
  }
  ```

### `POST /api/v1/investigations/{id}/approve`
Approves the proposed experiment plan for execution by the local runner.
- **Request:**
  ```json
  { "hypothesis_id": "hyp_01" }
  ```
- **Response (200 OK):**
  ```json
  { "status": "experiment_approved", "experiment_id": "exp_9981" }
  ```

---

## Planned Runner Execution Protocol

### `POST /api/v1/runner/register` (Admin Only)
Registers a new local runner node for the organization.
- **Response (201 Created):**
  ```json
  {
    "runner_id": "r1a2b3c4-d5e6-7f8a-9b0c-1d2e3f4a5b6c",
    "runner_token": "<runner_token>",
    "name": "example-runner"
  }
  ```

### `POST /api/v1/runner/poll` (Runner Auth)
Polls for approved reproduction experiment jobs.
- **Headers:** `Authorization: Bearer <runner_token>`
- **Response (200 OK):**
  ```json
  {
    "job": {
      "experiment_id": "exp_9981",
      "investigation_id": "e1f2a3b4-c5d6-7e8f-9a0b-1c2d3e4f5a6b",
      "command": "npx playwright test tests/checkout.spec.ts:42 --project=chromium",
      "timeout_ms": 30000,
      "max_retries": 2,
      "allowlisted": true
    }
  }
  ```
  *(Or `{ "job": null }` if queue is empty).*

### `POST /api/v1/runner/results` (Runner Auth)
Submits captured execution evidence from the reproduction attempt.
- **Request:**
  ```json
  {
    "experiment_id": "exp_9981",
    "exit_code": 1,
    "status": "failed",
    "report_json": { "...": "Playwright JSON Report Structure" },
    "execution_duration_ms": 4820.0
  }
  ```
- **Response (200 OK):**
  ```json
  {
    "status": "completed",
    "verdict": "REPRODUCED",
    "matching_signature_hash": "e3b0c442..."
  }
  ```

---

## Operational endpoints and private exposure

Health routes are implemented as listed above. PostgreSQL readiness checks the
three pools and required authentication/limiter permissions without consuming
quotas. It does not claim pgvector or AI readiness. Requests receive generated
`X-Request-ID` values. Private mode hides `/docs`, `/redoc` and `/openapi.json`,
requires explicitly allowed hosts and restricts CORS to configured HTTPS origins,
GET/POST and the actual authentication/content/organization headers.
