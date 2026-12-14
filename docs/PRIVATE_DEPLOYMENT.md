# Private deployment runbook

This profile is a single Windows machine for controlled synthetic-data testing.
No public listener, VPS, paid service, Docker, or cloud account is required.
It does not satisfy the later laptop-independent public-demo milestone.

```mermaid
flowchart LR
  Client[Local client with pinned certificate] -->|HTTPS loopback 8443| API[Non-elevated Uvicorn]
  API -->|runtime| DB[Separate PostgreSQL cluster on loopback 55432]
  API -->|trusted auth| DB
  API -->|limiter| DB
  Operator[Separate operator process] -->|migration / backup| DB
  Operator --> Backup[User-only backup directory]
```

## Prerequisites and setup

Use Python 3.12, PostgreSQL 17 binaries (`initdb`, `pg_ctl`, `pg_dump`,
`pg_restore`), OpenSSL, PowerShell and a normal non-elevated Windows account.
The existing development environment must contain the project's dev/API extras.
Reserve loopback ports 8443 and 55432. This profile never uses `afra_dev`.

```powershell
powershell -NoProfile -ExecutionPolicy RemoteSigned -File scripts/private-deploy.ps1 -Action init -OpenSSL <openssl-executable> -PgBin <postgres-bin-directory>
```

`RemoteSigned` applies only to that process; managed organization policy still
takes precedence. Initialization refuses existing deployment state. If it fails,
inspect the stage and preserve existing files; do not reset or rerun blindly.
The script installs a pinned Windows dependency snapshot into a separate venv,
installs an application wheel, creates a separate SCRAM-authenticated cluster,
runs migrations once, and provisions independent runtime/auth/limiter/JWT/HMAC
credentials. The migration role and signing functions retain their existing
trust boundary. The API never receives the migration credential.

All generated files live in ignored `.afra_private/`, with inherited access
removed and an ACL granting the operating user access. OS administrators and
the trusted host remain outside this protection boundary. Never upload this
directory: it contains keys, passwords, database files and confidential backups.
Use host disk encryption for at-rest protection; ACLs do not provide encryption.

## Run, monitor and restart

```powershell
powershell -NoProfile -ExecutionPolicy RemoteSigned -File scripts/private-deploy.ps1 -Action start
```

Run in a non-elevated terminal; Ctrl+C gracefully closes the API and its pools.
For a hidden process, run the same PowerShell script with `-Action stop`; it
requests graceful shutdown through a control file in the protected directory.
The profile uses `AFRA_ENV=private` and explicit generated configuration, never
the development `.env`. Existing process variables take precedence but must
pass validation. Private mode rejects SQLite, wrong roles/targets, repeated
secrets, disabled limiting, migration credentials and wildcard hosts/origins.
For changes to deployed application source, reinstall the wheel in the private
venv before restart; source edits are not automatically deployed.

TLS terminates directly in Uvicorn, which binds only `127.0.0.1:8443`; forwarded
headers are disabled. No HTTP listener exists, so no redirect is needed. The
certificate lasts 30 days and covers localhost/127.0.0.1. Clients must explicitly
trust `.afra_private/tls.crt`; never disable certificate or hostname verification.
The script does not install a global CA. Track expiry and replace the key and
certificate before expiry, then distribute the new public certificate securely.

The database binds only to loopback. Its local TCP traffic is not encrypted;
this profile trusts the host and does not support remote database traffic.
A remote deployment requires verified database TLS and a new ingress decision.
Do not add port forwarding, tunnels, wildcard binds, or proxy-header trust.

```powershell
powershell -NoProfile -ExecutionPolicy RemoteSigned -File scripts/private-deploy.ps1 -Action status
.\.afra_private\venv\Scripts\python.exe scripts/private_smoke.py
```

Liveness returns `{"status":"ok"}`. Readiness checks connectivity and role
identity for all three pools, identity/counter-table availability and required
authentication/limiter grants, returning
200 or a generic 503. It does not return infrastructure details or consume
quotas. Private startup refuses failed readiness. Probe every 30 seconds during
testing and investigate three consecutive failures; automated alert delivery is
not configured. JSON request logs include generated correlation ID, status and
duration, never URLs, query strings, request bodies, headers or exception text.
Uvicorn access logs and API documentation endpoints are disabled. Retain local
operational logs for seven days and restrict them like the rest of private state.

After host restart, start the separate cluster using `pg_ctl -D
.afra_private/pgdata -l .afra_private/postgres.log start`, then launch the API.
No Windows service or scheduled unattended restart is installed by this task.

## Migrations and privileges

Initialization upgrades only the newly created private database. For subsequent
releases, back up first and run Alembic as a separate operator process using
`.afra_private/admin.env`; set runtime and migration target to the same private
database for that process only. Never export admin credentials into the API
terminal. Review pending upgrades and stop if they risk existing data.

`afra_runtime` uses signed transaction proofs and has no global identity/key/
issuer access. `afra_auth` is the trusted identity/issuer authority.
`afra_limiter` can manipulate global counters but cannot read identities, tenant
evidence or signing material. Cluster admin credentials are held separately.
Keep these role names when restoring: stored function/policy grants refer to them.

## Backup, retention and recovery

```powershell
powershell -NoProfile -ExecutionPolicy RemoteSigned -File scripts/private-deploy.ps1 -Action backup
powershell -NoProfile -ExecutionPolicy RemoteSigned -File scripts/private-deploy.ps1 -Action restore-check
```

Use `pg_dump` custom archives daily and before every upgrade. Retain seven daily
and four weekly archives; the operator schedules and rotates them manually for
this private profile. No destructive automatic retention job is installed.
Backups contain all data, signing material, schema and grants, and are protected
by the user-only directory ACL. Credentials go through the child process
environment, never command-line URLs. Do not place archives in a web root.

Restore verification creates a uniquely named `afra_restore_*` database, uses
`pg_restore --single-transaction --exit-on-error` preserving owner/grants,
compares row counts, schema revision and signing material, checks forced RLS,
and removes only that generated database. Run it while the synthetic workload
is quiescent so live row-count comparison is meaningful. It never restores over
the active private database or `afra_dev`.

For actual recovery, provision an isolated cluster and matching restricted
roles first, restore into a new database as the operator, then validate RLS,
roles, signing and API smoke tests before changing runtime targets. Database
archives do not include cluster login passwords or JWT/limiter application
secrets: retain a separately encrypted operator recovery copy. Do not publish
or print it. Same-disk backups do not protect against host loss. Off-host
encrypted backup, automated retention and point-in-time recovery remain pending.
The manual daily policy targets up to 24 hours of data loss if followed;
recovery time has no service-level guarantee.

## Release, rollback and security checks

Run both regression modes, the private smoke script, restore verification,
Ruff, strict Mypy, pip check and a dependency vulnerability scanner. The pinned
snapshot is Windows-specific, version-pinned rather than hash-locked; review and
audit upgrades. No container was built, so container scan results do not apply.
The initial scanner found a pytest advisory in the development dependency set;
test dependencies are excluded from the deployment snapshot. Scanning the actual
installed environment also identified old pip advisories; the private snapshot
now pins its fixed packaging-tool version. Development tools are not upgraded
by this deployment task. Native Python/PostgreSQL/OpenSSL and Windows binaries
are outside the Python-package scanner's coverage.

Record the deployed commit and retain its wheel/lock file before upgrade. Stop
the API, install the reviewed replacement wheel and restart; do not run a
migration from every API process. For rollback, reinstall the prior compatible
wheel and repeat probes/smoke tests. Never automatically downgrade the live
database. If schema compatibility prevents rollback, restore the pre-upgrade
archive into a separate database and verify it before switching targets.

This profile has no HA, unattended supervision, remote access control gateway,
automatic certificate renewal or off-host disaster recovery. Email verification
and the existing quota-abuse limitations remain. Public exposure needs a
separate security review.
