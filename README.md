# Engineering Cockpit

A local-first command center for the multi-repo workspace under `C:\laragon\www`.
It discovers repositories and services, shows Git and host status, starts and stops
local services, runs tests, tracks AI agent sessions, and governs "harness baselines"
(approved snapshots of a workspace's HTTP, DB and env contracts).

It runs only on your machine: the API binds to `127.0.0.1` and rejects non-loopback
clients and foreign `Host` headers.

| Part | Stack | Port |
|---|---|---|
| `backend/` | Python 3.11+, FastAPI, SQLAlchemy 2, SQLite (WAL) | 8765 |
| `frontend/` | React 18, TypeScript, Vite, Tailwind | 5175 |

## Setup (Windows)

Requirements: Python 3.11 or newer, Node.js 20 or newer, Git. Laragon is only needed for
the PHP/MySQL/Redis services the cockpit manages, not for the cockpit itself.

```powershell
# Backend
cd backend
python -m venv .venv
.\.venv\Scripts\pip install -r requirements-dev.txt

# Frontend
cd ..\frontend
npm install
```

## Run

```powershell
.\start-cockpit.ps1
```

This opens the backend and frontend in two minimized windows and then opens
http://localhost:5175. API docs are at http://localhost:8765/docs.

To run the backend alone: `cd backend; .\.venv\Scripts\python.exe -m app.cli serve`.

### Operator token

Without a token the UI is read-only. Anything that changes state (start/stop services,
backups, workspaces, config revisions, baseline actions) and reading log content need
the local operator token:

```powershell
cd backend
.\.venv\Scripts\python.exe -m app.cli auth show-token     # print it
.\.venv\Scripts\python.exe -m app.cli auth rotate-token   # replace it
```

Paste it into the **Operator Authentication** dialog in the UI. It is kept in
`sessionStorage`, so you paste it once per browser session. The token file lives in
`.cockpit_data/local_token`, which is git-ignored and ACL-restricted to your user.

### Other CLI commands

```powershell
.\.venv\Scripts\python.exe -m app.cli status     # self-health and scheduler state
.\.venv\Scripts\python.exe -m app.cli registry   # list registered resources
.\.venv\Scripts\python.exe -m app.cli rescan     # rescan workspace roots
```

## Tests

```powershell
cd backend;  .\.venv\Scripts\python.exe -m pytest -q   # about 2–4 minutes
cd backend;  .\.venv\Scripts\python.exe -m ruff check app tests   # lint (not clean yet)
cd frontend; npm test; npx tsc -b --noEmit
```

Backend tests use a temporary SQLite file per test and never touch `.cockpit_data/`.
The `client` fixture in `backend/tests/conftest.py` sends a fixed test operator token;
use `TestClient(app)` without headers to test anonymous access.

## Layout

```text
backend/app/
  main.py               app factory, middleware, lifespan (scheduler, worker lock)
  cli.py                `python -m app.cli ...`
  api/v1/
    router.py           mounts every route module under /api/v1 (in a fixed order)
    routes/<domain>.py  endpoints per domain: workspaces, runtime, logs, governance, ...
    permissions.py      principal resolution and the RBAC permission catalog
    schemas.py          request bodies
  core/                 config, auth middleware (auth_adapter.py), action risk policy
  adapters/             git, process and host wrappers (read-only git, no shell=True)
  db/                   SQLAlchemy models, session, and startup migrations (migrate.py)
  domains/
    discovery/          workspace scanner
    runtime/            service start/stop, runtime profiles, config revisions
    quality/            test registry and runner
    sessions/           AI agent sessions and knowledge base
    logs/ monitoring/ graph/ system/ actions/
    governance/         harness mapping, contract extractors, drift classifier,
                        baseline lifecycle (candidate → validate → promote)
frontend/src/
  App.tsx               global state, data loading and action handlers
  shell/                header, sidebar, toast and app-level hooks
                        (URL sync, auth, search, telemetry SSE, shortcuts)
  views/                Overview, Registry, Resource Detail, Governance, Audit pages
  lib/api.ts            REST helpers and fetch-based SSE (sends the token)
  components/           one panel per domain
document/               blueprint, ADRs, technical spec, roadmap, phase reports
```

## Security model, briefly

- Loopback peers only, and `Host` must be `localhost`, `127.0.0.1` or `::1`
  (blocks DNS rebinding from browser tabs).
- GET requests without a token act as a read-only viewer. Every POST/PUT/PATCH/DELETE
  without a token gets 401. The only exception is the read-only baseline `validate`.
- Baseline and config endpoints also check role permissions (`ROLE_PERMISSIONS_CATALOG`
  in `router.py`). The local token holder has the `operator` role.
- Workspace member paths must be absolute, inside the workspace roots, and never UNC.
- Git diff refs and paths are validated; `.env*` content is never shown.

## Documentation

Start with these, in order:

1. `document/Blueprint v0.1`: product vision and principles
2. `document/ROADMAP_v0.1.md`: phases and current status
3. `document/Technical_Spec_v0.1.md`: architecture and DB schema
4. `document/ADR_Reconciliation`: architecture decisions (ADR-001 onwards)

The `PHASE_*` reports record what each phase delivered. Treat them as history: where a
report and the code disagree, the code and its tests are authoritative.

## Database migrations

The schema is managed by Alembic (`backend/migrations/`). The backend applies pending
migrations on startup; databases created before Alembic are stamped at `0001` first.
After changing a model in `backend/app/db/models.py`:

```powershell
cd backend
.\.venv\Scripts\alembic.exe revision --autogenerate -m "describe the change"
# review the generated file in migrations/versions/, then restart the backend
```

`tests/test_db_migrations.py` fails if a model changes without a matching migration.
