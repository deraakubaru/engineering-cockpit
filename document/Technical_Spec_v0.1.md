# ENGINEERING COCKPIT
## Technical Specification & Database Schema Blueprint

**Document Version:** 0.1  
**Target Phase:** Phase 1 — Foundation, Workspace, Global Resource Registry & Engineering Overview  
**Aligned Documents:** `Blueprint v0.1`, `ADR_Reconciliation v1.3` (`ADR-001` to `ADR-056`)  
**Tech Stack:** Python (`FastAPI` + `Asyncio` + `SQLAlchemy 2.0 Async` + `SQLite WAL`) & React (`TypeScript` + `Vite` + `Tailwind CSS`)

---

## 1. Monorepo Directory Architecture (`ADR-001`, `ADR-036`, `ADR-054`, `ADR-055`)

Engineering Cockpit disusun dalam satu struktur repositori modular yang memisahkan **Frontend UI**, **Backend Core/Orchestrator**, **Pluggable Adapters**, dan **CLI Daemon**:

```text
engineering-cockpit/
├── document/
│   ├── Blueprint v0.1
│   ├── ADR_Reconciliation
│   ├── Technical_Spec_v0.1.md
│   └── transcripts/
├── backend/
│   ├── pyproject.toml
│   ├── alembic.ini
│   ├── migrations/                    # Controlled schema migrations (ADR-040, ADR-056)
│   └── app/
│       ├── main.py                    # FastAPI app + Lifespan (Scheduler & Worker startup)
│       ├── cli.py                     # Local Daemon & CLI entrypoint (ADR-055)
│       ├── core/
│       │   ├── config.py              # Hierarchical config resolver L1-L6 (ADR-049)
│       │   ├── security.py            # Action risk validator & secret redaction (ADR-021, 034)
│       │   └── self_health.py         # Self-observability & resource guard (ADR-038)
│       ├── db/
│       │   ├── session.py             # Async SQLite (WAL mode) engine & session factory (ADR-056)
│       │   ├── models.py              # Canonical SQLAlchemy 2.0 ORM models
│       │   └── repositories/          # Repository Pattern abstraction (ADR-048, ADR-056)
│       ├── domains/
│       │   ├── workspaces/            # Workspace context, lifecycle & isolation (ADR-002..007, 023)
│       │   ├── registry/              # Global Resource Registry & Refresh state (ADR-008..014)
│       │   ├── graph/                 # Relationship Graph engine (ADR-015)
│       │   ├── discovery/             # Engineering-aware scanner & candidate review (ADR-006, 016)
│       │   ├── monitoring/            # Polling, Event-driven & Reconciliation engine (ADR-017..019)
│       │   ├── actions/               # Action Orchestrator & Risk Execution (ADR-021, 022)
│       │   ├── alerts/                # Alert rules, deduplication & inbox (ADR-020)
│       │   └── audit/                 # Append-only Audit Trail (ADR-044)
│       ├── adapters/                  # Pluggable Provider SDK & Built-in Adapters (ADR-036, 037)
│       │   ├── base.py                # Read-only Monitoring & Action Adapter contracts (ADR-017)
│       │   ├── git_adapter.py         # Read-only Git status, branch, commits (ADR-028)
│       │   ├── host_adapter.py        # CPU, RAM, Disk & Port inspection via psutil
│       │   └── process_adapter.py     # Managed vs. Observed PID tracking (ADR-029)
│       └── api/
│           ├── v1/
│           │   ├── overview.py        # Hybrid Home Experience endpoints (ADR-026)
│           │   ├── workspaces.py      # Workspace CRUD, switch & archive
│           │   ├── resources.py       # 2-Layer Registry, Drawer & Detail Shell endpoints
│           │   ├── discovery.py       # Scan trigger & candidate approval endpoints
│           │   ├── graph.py           # Relationship graph query & mutation endpoints
│           │   ├── alerts.py          # Alert inbox & acknowledgment endpoints
│           │   └── system.py          # Self-health, backup & audit log endpoints
│           └── stream.py              # SSE real-time event & status stream (ADR-047)
└── frontend/
    ├── package.json
    ├── vite.config.ts
    └── src/
        ├── components/
        │   ├── layout/                # Top Context Bar, Workspace Switcher, Domain Sidebar (ADR-027)
        │   ├── registry/              # Layer 1 Overview Cards + Layer 2 Category Tabs (ADR-012)
        │   ├── detail/                # Quick Inspection Drawer + Shared Detail Shell (ADR-013, 014)
        │   └── graph/                 # Interactive Resource Relationship Graph (ADR-015)
        ├── pages/
        │   ├── HomeOverview.tsx       # Hybrid Home Experience (ADR-026)
        │   ├── ResourceRegistry.tsx   # Global Resource Registry (ADR-011, 012)
        │   ├── ResourceDetail.tsx     # Shared Shell + Specialized Tabs (ADR-014)
        │   ├── WorkspacesPage.tsx     # Workspace registration & discovery wizard
        │   └── SelfHealthPage.tsx     # Cockpit Self-Observability dashboard (ADR-038)
        └── lib/
            ├── api.ts                 # Typed REST client
            └── sse.ts                 # Real-time event stream hook
```

---

## 2. Canonical Database Schema (`ADR-008` to `ADR-022`, `ADR-044`, `ADR-048`, `ADR-056`)

Database menggunakan **SQLite (WAL Mode)** pada Phase 1–5 dan dirancang menggunakan tipe data standar yang 100% kompatibel dengan **PostgreSQL** untuk Phase 6.

### 2.1 Entity-Relationship Diagram (ERD)

```mermaid
erDiagram
    WORKSPACES ||--o{ WORKSPACE_RESOURCES : "associates (Primary/Shared)"
    RESOURCES ||--o{ WORKSPACE_RESOURCES : "belongs_to"
    RESOURCES ||--o{ RESOURCE_CONFIGS : "has scoped config"
    RESOURCES ||--o{ RESOURCE_RELATIONSHIPS : "source_resource"
    RESOURCES ||--o{ RESOURCE_RELATIONSHIPS : "target_resource"
    RESOURCES ||--|| RESOURCE_CURRENT_STATES : "has latest state"
    RESOURCES ||--o{ HISTORICAL_EVENTS : "emits events"
    RESOURCES ||--o{ MONITORING_SNAPSHOTS : "records metrics"
    RESOURCES ||--o{ ALERTS : "triggers"
    WORKSPACES ||--o{ AUDIT_LOGS : "audits actions"

    WORKSPACES {
        string id PK "UUIDv7"
        string slug UK "Unique URL-friendly slug"
        string name "Workspace display name"
        string description
        string lifecycle_status "DRAFT | ACTIVE | ARCHIVED"
        json root_paths "List of registered scan directories"
        json isolation_policy "ADR-023 boundary rules"
        datetime created_at
        datetime updated_at
    }

    RESOURCES {
        string id PK "UUIDv7 (Single Registry Identity - ADR-008)"
        string resource_type "REPOSITORY | APPLICATION | SERVICE | DATABASE | ENVIRONMENT | TEST_CONFIG | BUILD_CONFIG | AI_AGENT"
        string canonical_name "Display name (e.g. backend-logistic-daily)"
        string fingerprint UK "Identity hash (e.g. Git root commit + remote or canonical path)"
        string physical_path "Filesystem path or URI (nullable)"
        string registry_status "DISCOVERED | CANDIDATE | REGISTERED | CHANGED | UNAVAILABLE | ARCHIVED (ADR-010)"
        json metadata "Tech stack tags, language, detected signatures"
        datetime last_discovered_at
        datetime created_at
        datetime updated_at
    }

    WORKSPACE_RESOURCES {
        string id PK "UUIDv7"
        string workspace_id FK
        string resource_id FK
        string association_type "PRIMARY | SHARED (ADR-008)"
        datetime associated_at
    }

    RESOURCE_RELATIONSHIPS {
        string id PK "UUIDv7 (ADR-015 Relationship Graph)"
        string source_resource_id FK
        string target_resource_id FK
        string relationship_type "PRODUCES | RUNS_AS | DEPENDS_ON | DEPLOYED_TO"
        string discovery_source "AUTO_DETECTED | USER_DEFINED"
        boolean is_validated
        datetime created_at
    }

    RESOURCE_CONFIGS {
        string id PK "UUIDv7 (ADR-009, ADR-035, ADR-049)"
        string resource_id FK
        string workspace_id FK "Nullable for global resource config"
        int revision_number "Sequential version (ADR-035)"
        json config_payload "Sanitized runtime/test/repo configuration"
        string change_reason
        boolean is_active
        datetime created_at
    }

    RESOURCE_CURRENT_STATES {
        string resource_id PK, FK "1-to-1 fast lookup (ADR-019)"
        string health_status "HEALTHY | DEGRADED | CRITICAL | STOPPED | STALE | UNKNOWN"
        string ownership_mode "MANAGED | OBSERVED_EXTERNAL | UNMANAGED (ADR-029)"
        int active_pid "Nullable process ID"
        int active_port "Nullable bound port"
        json state_summary "e.g. Git branch/dirty count or Service uptime/CPU"
        datetime last_checked_at
        datetime last_reconciled_at
    }

    HISTORICAL_EVENTS {
        string id PK "UUIDv7 (ADR-019 Append-only State Transitions)"
        string resource_id FK
        string workspace_id FK
        string event_type "STATE_CHANGED | DISCOVERY_CHANGED | SERVICE_CRASHED | ACTION_EXECUTED"
        string severity "INFO | WARNING | CRITICAL"
        string summary
        json payload
        datetime occurred_at
    }

    MONITORING_SNAPSHOTS {
        string id PK "UUIDv7 (ADR-019 Rolling Time-Series)"
        string resource_id FK
        float cpu_percent
        float memory_mb
        int response_time_ms
        json custom_metrics
        datetime captured_at
    }

    ALERTS {
        string id PK "UUIDv7 (ADR-020 Hybrid Alert Management)"
        string resource_id FK
        string workspace_id FK
        string rule_code
        string fingerprint UK "Deduplication key"
        string severity "INFO | WARNING | CRITICAL"
        string lifecycle_status "OPEN | ACKNOWLEDGED | SUPPRESSED | RESOLVED"
        int occurrence_count
        string title
        string message
        datetime first_triggered_at
        datetime last_triggered_at
        datetime resolved_at
    }

    AUDIT_LOGS {
        string id PK "UUIDv7 (ADR-021, ADR-022, ADR-044)"
        string workspace_id FK
        string resource_id FK
        string actor "local_user | system_reconciler | ai_agent"
        string action_name "e.g. service.restart, registry.confirm_candidate"
        string risk_level "READ_ONLY | SAFE | CONTROLLED | CONFIRMED | RESTRICTED (ADR-021)"
        string execution_status "STARTED | SUCCEEDED | FAILED | BLOCKED"
        json sanitized_params "Redacted parameters (ADR-034)"
        string outcome_summary
        int duration_ms
        datetime executed_at
    }

    ENGINEERING_SESSIONS {
        string id PK "UUIDv7 (e.g. SESSION #WMS-2026-001)"
        string workspace_id FK
        string title "Feature/Bug session title (e.g. Bin Transfer WMS)"
        string status "ACTIVE | PAUSED | HANDOFF_READY | COMPLETED"
        json active_resource_ids "Linked repos, services, and DBs in this session"
        json git_branch_snapshot "Branch & uncommitted diff snapshot per repo"
        json agent_prompt_history "Prompts, agent responses, and implementation reports"
        string handoff_notes "Session continuity notes for next coding session"
        datetime started_at
        datetime ended_at
    }
```

---

## 3. Core Architectural Flows & `C:\laragon\www\` Environment Adaptations

### 3.1 Hybrid Discovery, Candidate Review & Registration Flow (`ADR-006`, `ADR-010`, `ADR-016`)

Sesuai prinsip `ADR-016`, *Discovery*, *Registration*, dan *Monitoring* adalah 3 siklus hidup terpisah, yang telah disesuaikan dengan hasil audit empiris `C:\laragon\www\`:

1. **Workspace Scanner (`ADR-006`):**
   - Membaca `root_paths` pada Workspace secara *read-only* dengan mengabaikan folder berat (`node_modules`, `.git/objects`, `.venv`, `vendor`, `dist`, `build`, `target`).
   - **NTFS Junction & Symlink Resolution:** Mendeteksi *NTFS Directory Junctions* (seperti `C:\laragon\www\local-sandbox` → `web-daily\local-sandbox` dan `system-handbook` → `web-daily\system-handbook`) menggunakan inspeksi reparse point / `Path.resolve()` agar tidak dihitung ganda sebagai repositori terpisah.
   - **Existing Governance & Documentation Indexing:** Secara otomatis mendeteksi dan mengindeks keberadaan file tata kelola [`AGENTS.md`](file:///c:/laragon/www/AGENTS.md), `CLAUDE.md`, `.cursorrules`, dan `docs/codebase/INDEX.md` di setiap repositori tanpa menduplikasi isinya.
   - **Existing Sandbox & Test Harness Reuse:** Mengenali konfigurasi [`local-sandbox`](file:///c:/laragon/www/local-sandbox/README.md) yang sudah ada (Mock Gateway `:8090`, `test-runner-registry.cjs`, `check-sql-portability.cjs`, serta 7 skema `sandbox_*` MySQL) sebagai kandidat `SERVICE`, `TEST_CONFIG`, dan `DATABASE` siap pakai.
   - Mengenali signature:
     - `.git` → kandidat `REPOSITORY` (menghitung `fingerprint` dari URL remote yang disanitasi atau hash root commit agar tahan terhadap perpindahan nama folder sesuai `ADR-010`).
     - `package.json`, `pyproject.toml`, `composer.json`, `go.mod`, `Cargo.toml` → kandidat `APPLICATION`, `SERVICE`, `TEST_CONFIG`, dan `BUILD_CONFIG` beserta usulan relasi `produces` / `runs_as` (`ADR-015`).
     - `.env.example` / `docker-compose.yml` → kandidat `ENVIRONMENT` dan `DATABASE` (dengan proteksi ketat terhadap `.env`, `.env.sandbox`, `.env.prod`, dan `.env.remote_backup` sesuai `ADR-034`).
2. **Explicit Toolchain & Binary Resolution (Mengatasi Split PHP di Windows `PATH`):**
   - Karena default `C:\php\php.exe` (PHP 8.3.32 NTS) tidak memiliki `pdo_sqlite`, `sqlite3`, dan `curl`, sedangkan Laragon PHP (`C:\laragon\bin\php\php-8.3.30-Win32-vs16-x64\php.exe`) lengkap, setiap `RESOURCE_CONFIG` mendukung field `toolchain_binary_path` eksplisit yang diresolusi oleh `Configuration Resolver` (`ADR-049`).
3. **Candidate Staging (`ADR-010`):**
   - Hasil baru disimpan dengan `registry_status = 'CANDIDATE'`.
   - Jika resource yang sudah `REGISTERED` hilang dari lokasi lamanya, statusnya diubah menjadi `UNAVAILABLE`. Bila ditemukan di folder baru dengan `fingerprint` Git yang cocok, sistem menampilkannya sebagai *Candidate Location Update*.
4. **User Review & Confirmation:**
   - User menyetujui kandidat di UI → status berubah menjadi `REGISTERED`, asosiasi `PRIMARY` atau `SHARED` (`ADR-008`) dibuat di `workspace_resources`, dan barulah resource masuk ke jadwal *Continuous Monitoring*.

### 3.2 Hybrid Monitoring & Reconciliation Loop (`ADR-017`, `ADR-018`, `ADR-019`)

1. **Centralized Scheduler (`ADR-018` & `ADR-050`):**
   - Menjadwalkan pemeriksaan berkala hanya untuk resource berstatus `REGISTERED`:
     - Host CPU/RAM/Disk & Port table: setiap `5–10 detik`.
     - Service process & health check: setiap `10 detik`.
     - Git working tree status (`git status --porcelain=v2 --branch` dengan `--no-optional-locks`): setiap `30 detik` (atau instan saat di-trigger).
2. **State Update vs. Event Emission (`ADR-019`):**
   - Setiap selesai polling, `resource_current_states` di-update (`last_checked_at`).
   - `historical_events` **hanya** ditulis jika terjadi perubahan state (mis. `HEALTHY` → `CRITICAL`, atau branch Git berpindah), sehingga database tidak penuh oleh ribuan hasil polling yang identik.

### 3.3 Action Orchestrator & Risk Gate (`ADR-021`, `ADR-022`, `ADR-029`)

Setiap request mutasi/aksi wajib melewati pipa validasi 5 langkah:
1. **Capability Check:** Apakah tipe resource memiliki capability tersebut?
2. **Ownership Check (`ADR-029`):** Jika aksi adalah `Stop` atau `Restart Service`, apakah `ownership_mode == 'MANAGED'` (proses milik Cockpit)? Jika `OBSERVED_EXTERNAL`, tolak secara default kecuali ada flag otorisasi override eksplisit.
3. **Risk & Confirmation Gate (`ADR-021`):** Aksi dengan tingkat risiko `CONFIRMED` atau `RESTRICTED` wajib menyertakan token konfirmasi eksplisit dari UI.
4. **Secret Sanitization (`ADR-034`):** Menyensor semua argumen yang mengandung pola token/password/key sebelum dieksekusi dan dicatat.
5. **Audit Trail Recording (`ADR-044`):** Menulis record ke tabel `audit_logs` sebelum dan sesudah adapter selesai bekerja.

---

## 4. Phase 1 REST & SSE API Contract (`ADR-047`)

| Endpoint | Method | Purpose | Related ADR |
|---|---|---|---|
| `/api/v1/context` | `GET` | Mendapatkan konteks aktif (`GLOBAL` atau `workspace_id`) beserta ringkasan jumlah resource & alert | ADR-002, 004 |
| `/api/v1/overview` | `GET` | Data untuk halaman *Hybrid Home Experience* (Workspace health, host CPU/RAM/Disk, dirty repos, running services, open alerts, recent events) | ADR-026 |
| `/api/v1/workspaces` | `GET, POST` | Daftar workspace & registrasi workspace baru | ADR-005, 007 |
| `/api/v1/workspaces/{id}/scan` | `POST` | Menjalankan *Engineering-Aware Discovery* pada workspace dan mengembalikan daftar *Candidate Resources* | ADR-006, 010, 016 |
| `/api/v1/registry/summary` | `GET` | **Layer 1 Resource Registry:** Total resources, hitungan per kategori, jumlah `Changed` & `Unavailable`, aktivitas terbaru | ADR-011, 012 |
| `/api/v1/registry/resources` | `GET` | **Layer 2 Resource Registry:** Daftar resource dengan filter `category`, `workspace_id`, `registry_status`, `health_status`, dan `search` | ADR-011, 012 |
| `/api/v1/registry/candidates/{id}/confirm` | `POST` | Menyetujui *Candidate Resource* atau perubahan lokasi menjadi `REGISTERED` | ADR-010, 016 |
| `/api/v1/resources/{id}/quick-inspect` | `GET` | Data ringkas untuk **Side Drawer Quick Inspection** | ADR-013 |
| `/api/v1/resources/{id}/detail` | `GET` | Data lengkap untuk **Dedicated Detail Page (Shared Shell + Specialized Content)** | ADR-013, 014 |
| `/api/v1/resources/{id}/graph` | `GET, POST` | Mengambil atau menambah node/edge pada **Relationship Graph** (`produces`, `runs_as`, `depends_on`, dll.) | ADR-015 |
| `/api/v1/actions/execute` | `POST` | Mengeksekusi aksi melalui **Action Orchestrator** dengan validasi risiko & pencatatan audit | ADR-021, 022 |
| `/api/v1/alerts` | `GET, PATCH` | Mengambil daftar alert di **Dashboard Inbox** & melakukan *Acknowledge / Suppress / Resolve* | ADR-020 |
| `/api/v1/self-health` | `GET` | Diagnostik internal Cockpit (ukuran DB SQLite, status scheduler, pemakaian RAM/CPU Cockpit) | ADR-038 |
| `/api/v1/stream/events` | `GET (SSE)` | Real-time stream untuk perubahan status resource, alert baru, dan metrik host | ADR-047 |

---

## 5. Phase 1 Implementation Deliverables & Acceptance Criteria

Untuk menyatakan **Phase 1 (Foundation & Engineering Overview)** selesai sesuai **Blueprint v0.1 Section 10 & 11**, deliverable berikut harus berjalan dan tervalidasi:

- [ ] **D1 — Backend Core & SQLite WAL Database:** Server `FastAPI` menyala, otomatis menginisialisasi database SQLite dalam mode `WAL`, dan seluruh tabel kanonikal Bagian 2 terbuat.
- [ ] **D2 — Workspace & Engineering-Aware Scanner:** User dapat mendaftarkan Workspace lokal (mis. mengarah ke folder kerja di PC), menjalankan scanner read-only, melihat *Candidate Resources*, dan mengonfirmasinya menjadi *Registered Resources*.
- [ ] **D3 — Global Resource Registry (2-Layer UI) & Detail Experience:** Halaman Resource Registry menampilkan *Layer 1 Unified Overview* dan *Layer 2 Category Tabs*, mendukung *Quick Inspection Side Drawer*, serta halaman *Detail Page (Shared Shell + Specialized Content)* beserta *Relationship Graph*.
- [ ] **D4 — Read-Only Git & Host Observability:** Monitoring engine membaca status Git working tree (`branch`, `staged`, `modified`, `untracked`, `last commit`) tanpa mengubah state repo, serta menampilkan metrik CPU, RAM, Disk, dan Port lokal.
- [ ] **D5 — Self-Observability & Audit Trail:** Setiap aksi manajemen tercatat di `audit_logs`, dan halaman *Self-Health Dashboard* menampilkan kondisi internal Cockpit.

---

**End of Technical Specification & Database Schema Blueprint v0.1**

