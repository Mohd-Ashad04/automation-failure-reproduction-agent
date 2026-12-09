---
name: afra-release
description: Git hygiene, Docker, CI/CD pipelines, environment configuration, deployment, release checklists, and production verification.
---

# AFRA Release & DevOps Engineering Skill

## Purpose
Guide the containerization, continuous integration, environment configuration, automated release gating, and zero-cost cloud deployment for AFRA.

## When to Use
- Creating or updating `Dockerfile` or `docker-compose.yml`.
- Configuring GitHub Actions CI/CD workflows in `.github/workflows/`.
- Managing environment variables, `.env.example`, and production configuration templates.
- Executing pre-release audits, release gating checklists, and smoke testing.
- Deploying the public demonstration stack to free-tier cloud platforms (e.g. Render, Railway, Fly.io, Vercel).

## Required Inputs
- Target deployment platform and environment specifications (staging, production).
- Component images: backend API, frontend Next.js app, PostgreSQL with pgvector.
- Environment variables and secret keys (non-sensitive templates).

## Execution Procedure

Apply the steps relevant to the requested scope. For a source-only Git publication, review the intended files, check for secrets and staged whitespace, and confirm the remote branch before and after pushing. Infrastructure and deployment steps apply when deploying the application.
1. **Containerization:** Define multi-stage Dockerfiles. Use lightweight base images (e.g. `python:3.12-slim`, `node:20-alpine`). Enforce non-root execution users.
2. **Local Orchestration:** Provide a unified `docker-compose.yml` defining `backend`, `frontend`, `db` (PostgreSQL 16 + pgvector), and optional `ollama`.
3. **CI Pipeline Configuration:** Configure GitHub Actions (`.github/workflows/ci.yml`) to run:
   - Linting: `ruff check .`
   - Type checking: `mypy src/afra`
   - Automated tests: `pytest -q`
   - Security audit: check for committed secrets and vulnerable dependencies.
4. **Environment Audit:** Maintain comprehensive documentation of all environment variables in `.env.example`.
5. **Pre-Release Gating:** Execute the release checklist:
   - Git working tree clean.
   - All tests passing.
   - Migrations apply and rollback cleanly.
   - Health check endpoints (`/api/v1/health`, `/api/v1/health/ready`) return HTTP 200.
6. **Deployment & Verification:** Deploy to target platform. Run automated smoke tests against live endpoints.

## Quality Requirements
- Minimal container image sizes utilizing multi-stage builds.
- Zero secrets, certificates, or development credentials baked into container images.
- Deterministic builds with pinned package versions.
- Public demonstration deployment must operate 100% independently of the local development machine.

## Security Considerations
- Containers must run with dropped privileges (`USER nonroot`).
- Database credentials and JWT signing keys injected exclusively via platform environment secrets.
- Enable HTTPS on all external routing endpoints.
- Ensure Docker daemon sockets are never mounted inside running application containers.

## Verification Checklist
- [ ] Docker build completes with zero errors or warnings.
- [ ] `docker compose up` starts all services and health checks report healthy.
- [ ] GitHub Actions CI workflow completes successfully on push.
- [ ] `.env.example` documents every variable required for runtime execution.
- [ ] Git status clean: `git diff --check` reports zero whitespace or formatting defects.
- [ ] Public demonstration endpoints respond with HTTP 200 without requiring local machine connectivity.

## Expected Output
Reproducible container configurations, verified CI/CD automation, production environment templates, and successful cloud deployment verification.
