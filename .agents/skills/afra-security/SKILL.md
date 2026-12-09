---
name: afra-security
description: Threat modeling, authentication, RBAC, tenant isolation, SSRF prevention, prompt injection defense, and execution isolation.
---

# AFRA Security Engineering Skill

## Purpose
Guide threat modeling, security architecture enforcement, automated security testing, and defensive controls implementation across authentication, multi-tenant authorization, file ingestion, AI reasoning, and runner execution.

## When to Use
- Implementing or auditing user authentication, token lifecycles, and password hashing.
- Enforcing role-based access control (RBAC) and tenant isolation across APIs and database queries.
- Reviewing file upload endpoints, report parsers, and artifact storage for injection vulnerabilities.
- Implementing prompt injection mitigations and input sanitization for AI workflows.
- Auditing runner sandboxing, command allowlists, and execution boundaries.

## Required Inputs
- Specific feature, endpoint, or execution boundary under security evaluation.
- Relevant threat vector from `docs/THREAT_MODEL.md`.
- Target authorization policies and current organization roles (`owner`, `admin`, `member`). Runner credentials belong to the planned runner milestone.

## Execution Procedure
1. **Threat Mapping:** Map the target component against the 15 attack vectors in `docs/THREAT_MODEL.md`.
2. **Control Design:** Apply defense-in-depth:
   - Application gateway checks (authentication & role validation).
   - Domain-level authorization (resource ownership verification).
   - Database-level isolation (tenant filtering + PostgreSQL RLS).
3. **Input Sanitization:** Validate all inputs against strict Pydantic schemas. Enforce file size caps and MIME-type restrictions.
4. **Secret Redaction:** Ensure credential-scrubbing regex patterns are applied to all incoming logs, error messages, and trace files.
5. **Security Test Writing:** Author dedicated security regression tests in `tests/security/` testing:
   - Unauthenticated requests (HTTP 401).
   - Cross-tenant access attempts (HTTP 403/404).
   - SQL injection attempts (special characters and tautologies).
   - Prompt injection payloads in test evidence.
6. **Execution Audit:** Verify that runner test execution commands conform to the static command allowlist.

## Quality Requirements
- Zero hardcoded secrets, test keys, or private tokens in any repository file.
- All endpoints returning tenant data must verify ownership on the server side.
- PostgreSQL Row-Level Security (RLS) policies defined for all multi-tenant tables.
- Security-relevant events (failed logins, authorization failures, upload rejections) logged with structured audit events.

## Security Considerations
- AI outputs are untrusted data and must never dictate authorization policies or bypass server validation.
- The cloud backend must never execute untrusted shell commands or arbitrary Playwright scripts directly.
- Outbound requests must be strictly validated to prevent SSRF against internal cloud metadata endpoints (`169.254.169.254`).
- Passwords must be hashed using Argon2id or bcrypt with appropriate work factors.

## Verification Checklist
- [ ] Unauthorized requests fail with HTTP 401.
- [ ] Cross-tenant access attempts fail with HTTP 403 or 404.
- [ ] SQL injection payloads produce parameterized query errors, never execution.
- [ ] Prompt injection strings inside test error messages do not alter agent state machine flow.
- [ ] File upload exceeding 10 MiB is rejected with HTTP 413.
- [ ] Runner accepts only allowlisted commands and parameters.

## Expected Output
Hardened code, verified security controls, automated security tests, and documented residual risk assessments.
