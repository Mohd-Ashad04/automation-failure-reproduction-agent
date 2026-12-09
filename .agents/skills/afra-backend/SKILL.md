---
name: afra-backend
description: FastAPI backend, SQLAlchemy 2, Alembic migrations, API contracts, multi-tenancy, and database architecture.
---

# AFRA Backend Engineering Skill

## Purpose
Guide the design, implementation, and verification of AFRA's backend services, API endpoints, relational database persistence, and multi-tenant data contracts using FastAPI, SQLAlchemy 2, and PostgreSQL.

## When to Use
- Implementing or modifying REST API endpoints in `src/afra/api/`.
- Creating or updating SQLAlchemy 2 relational models in `src/afra/db/models/`.
- Generating, testing, and applying Alembic database migrations.
- Implementing organization-scoped repository query methods and tenant isolation.
- Writing backend unit, integration, and API tests using pytest and `httpx.AsyncClient`.

## Required Inputs
- Target API route specifications or domain entity requirements.
- Input/output Pydantic v2 schemas and validation constraints.
- Organization and tenant authorization context (`organization_id`, user role).
- Existing migration state and schema version history.

## Execution Procedure
1. **Schema Definition:** Define immutable request and response models in `src/afra/api/schemas/` with strict Pydantic v2 validation.
2. **Database Modeling:** Define or update the SQLAlchemy 2 declarative model in `src/afra/db/models/`. Ensure `id: Mapped[UUID]`, `organization_id: Mapped[UUID]`, created/updated timestamps, and foreign key indexes are present.
3. **Migration Creation:** Generate an explicit Alembic migration:
   ```powershell
   alembic revision --autogenerate -m "add_table_or_column"
   ```
   Inspect the generated SQL migration script to ensure both `upgrade()` and `downgrade()` are deterministic and safe.
4. **Repository Implementation:** Implement data access in `src/afra/db/repositories/`. Every query MUST filter on `organization_id`.
5. **Service Layer:** Implement business operations in `src/afra/services/` with explicit transaction boundaries (`async with session.begin():`).
6. **API Route Wiring:** Expose the endpoint in `src/afra/api/routes/` with standard authentication and role dependencies.
7. **Verification:** Write unit and integration tests covering positive execution, invalid payloads (422), unauthorized access (401/403), and missing resources (404).

## Quality Requirements
- **Strict Parameterization:** No string interpolation or f-strings in SQL queries.
- **Tenant Scoping:** All queries touching tenant data must enforce `organization_id`. PostgreSQL uses distinct runtime and authentication roles with signed transaction proofs. Preserve this boundary when extending either role.
- **Consistent Errors:** Return standard `{"detail": "...", "code": "...", "status": 4xx}` structure.
- **Type Safety:** All functions must have complete type annotations that pass `mypy --strict src/afra`.

## Security Considerations
- Validate user organization membership on every request via FastAPI dependency injection.
- Never expose internal database IDs or stack traces in production API responses.
- Apply rate limiting to authentication, report upload, and runner polling endpoints.
- Ensure file upload sizes are verified before reading into memory or saving to disk.

## Verification Checklist
- [ ] `pytest tests/` passes with 100% success rate.
- [ ] `mypy src/afra` passes with zero type errors.
- [ ] `ruff check .` passes with zero lint violations.
- [ ] Migration applies (`alembic upgrade head`) and rolls back (`alembic downgrade -1`) cleanly.
- [ ] Cross-tenant isolation test proves Organization A cannot read or mutate Organization B's data.

## Expected Output
A fully typed, tested, and secure backend endpoint or persistence service integrated with the existing AFRA core and verified by automated tests.
