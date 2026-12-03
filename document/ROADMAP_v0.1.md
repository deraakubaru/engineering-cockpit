# ENGINEERING COCKPIT
## Master Product & Implementation Roadmap

**Document Version:** 0.1  
**Date:** 10 November 2026  
**Target Ecosystem:** `C:\laragon\www\` (Daily / Anyar Group Multi-Repo Ecosystem & General Local Workspaces)  
**Aligned Baseline:** `Blueprint v0.1`, `ADR_Reconciliation v1.3` (`ADR-001` to `ADR-056`), `Technical_Spec_v0.1.md`, `firstofall.html`  
**Hardware Constraint Profile:** Windows 10 Pro N · Intel Core i3-1115G4 (2C/4T) · 12 GB RAM (~2.69 GB Free Baseline) · No Docker Required

---

## 0. Status Terkini (per 3 Desember 2026)

Bagian di bawah (Section 1–3) adalah rencana awal tanggal 10 November 2026. Kondisi sebenarnya sekarang:

| Track | Isi | Status |
|---|---|---|
| Phase 1–5 | Workspace & registry, Git & graph, runtime & live log, quality center, AI agent sessions | **Selesai** (lihat `PHASE_1..5_IMPLEMENTATION_REPORT.md`) |
| Phase B | Hardening TD-B01/TD-B02 + regression suite | **Selesai** (12 Nov) |
| Phase C (C0–C3) | Workflow terintegrasi: scoping per workspace, Pre-Flight runner, evidence sesi, E2E test | **Selesai** (12 Nov) |
| Phase H1–H2.4 (Domain G) | Harness mapping, extractor HTTP/DB/env, unified drift classifier | **Selesai** (18 Nov) |
| Phase H2.5 (Domain G) | Baseline lifecycle (candidate → validate → promote → deactivate), local auth adapter, RBAC, legacy decommission | **Selesai**. UI menyusul 3 Des (menu *Harness & Baselines*) |
| Audit 1–3 Des | Token wajib untuk semua mutasi, guard `Host`, validasi path & git ref, RBAC config ditegakkan, route decommission ditambahkan, log butuh token | **Selesai** (merged ke `main`, PR #1) |
| Phase 6 | Team readiness & multi-user | Belum dimulai |

**Pekerjaan terbuka:**
- ~~UI frontend untuk harness mapping & baseline lifecycle~~ (selesai 3 Des: tab Baseline Lifecycle, Harness Mapping, Drift Findings; retire legacy H1 via challenge).
- ~~UI *drift acceptance record* & *evidence acknowledgment*~~ (selesai 3 Des: review drift per scope; record dibangun server lewat `review-plan` + `candidate-with-review`, terkunci ke jumlah & digest temuan yang direview; terbukti lolos gating pada salinan data workspace nyata).
- Jalur transisi atomik legacy → modern di UI (`transition-challenge` / `transition/confirm`). Sementara legacy di-retire lewat decommission.
- Classifier kadang mengisi `confidence` dengan nilai severity (`HIGH`) — perlu dirapikan di sumber extractor.
- ~~Migrasi skema database~~ (selesai 3 Des: Alembic, baseline `0001`).
- Memecah file besar: ~~`router.py`~~ (selesai 3 Des: 13 modul di `api/v1/routes/`), `baseline_service.py` (±3,1 rb), ~~`App.tsx`~~ (selesai 3 Des: 575 baris + `shell/` & `views/`, ditambah 8 tes App).
- ~~Tes untuk modul yang belum punya tes langsung: `monitoring`, `logs`, `sessions`, `backup_manager`, `mcp_server`~~ (selesai 3 Des: 91 tes baru, sekaligus memperbaiki 4 bug yang ditemukan tes: token `Bearer` bocor di redaksi log, update sesi bisa menautkan resource dari workspace lain, restore backup bisa tertimpa snapshot pengamannya sendiri, dan ring buffer snapshot menyimpan satu baris lebih).

> Catatan: laporan `PHASE_*` adalah catatan historis. Bila laporan dan kode berbeda, kode dan tesnya yang berlaku (contoh: laporan D2.3.15 menyatakan RBAC config sudah ditegakkan padahal baru diimplementasikan pada audit 3 Des).

---

## 1. Executive Summary & Planning Readiness

Berdasarkan penggabungan **Master Project Walkthrough (`firstofall.html`)**, **Product Vision (`Blueprint v0.1`)**, **Canonical ADR Register (`ADR-001` s/d `ADR-056`)**, dan **Technical Specification (`Technical_Spec_v0.1.md`)**, berikut adalah posisi kesiapan proyek saat ini:

| Planning Stage (`firstofall.html`) | Artifact / Output | Status |
|---|---|---|
| **Stage 1 — Product Vision & Foundation** | `document/Blueprint v0.1` | **COMPLETED** |
| **Stage 2 — Functional & Architectural Decisions** | `document/ADR_Reconciliation` (`ADR-001` – `ADR-056`) | **COMPLETED** |
| **Stage 3 — UX & Application Walkthrough** | `ADR-001..004`, `ADR-011..014`, `ADR-026..027` | **COMPLETED** |
| **Stage 4 — Technical Architecture & DB Schema** | `document/Technical_Spec_v0.1.md` | **COMPLETED** |
| **Stage 5 — Implementation Roadmap** | `document/ROADMAP_v0.1.md` *(Dokumen Ini)* | **COMPLETED** |
| **Stage 6 — Environment Assessment (`C:\laragon\www\`)** | Audit 13 Git Repos, 2 NTFS Junctions, `local-sandbox`, Split PHP Binary | **COMPLETED** |
| **Stage 7 — Progressive Implementation & Validation** | Eksekusi Fase 1 s/d Fase 6 | **IN PROGRESS** (Fase 1–5 selesai; lihat Section 0) |

---

## 2. Roadmap Architecture & Dependency Flow

```mermaid
flowchart TD
    P0["Phase 0: Discovery, ADR Reconciliation & Tech Spec (DONE)"]
    P1["Phase 1: Core Workspace Engine, Global Registry & Overview"]
    P2["Phase 2: Git Intelligence, Relationship Graph & System Observability"]
    P3["Phase 3: Runtime Orchestration, Local-Sandbox Wrapper & Live Logs"]
    P4["Phase 4: Quality, Test Runner Registry & Portability Validation"]
    P5["Phase 5: AI Agent Integration, Engineering Sessions & Knowledge Base"]
    P6["Phase 6: Team Readiness, Multi-User Governance & Enterprise Continuity"]

    P0 --> P1
    P1 --> P2
    P2 --> P3
    P3 --> P4
    P4 --> P5
    P5 --> P6
```

---

## 3. Detailed Phase-by-Phase Implementation Roadmap

### Phase 0 — Discovery, Blueprint, ADR Reconciliation & Environment Audit (`COMPLETED`)
- **Tujuan:** Memastikan visi produk, keputusan arsitektur, skema database, dan kondisi aktual workspace (`C:\laragon\www\`) sinkron 100% tanpa duplikasi sebelum menulis kode aplikasi.
- **Deliverables yang Sudah Selesai:**
  - [x] `Blueprint v0.1` (Visi, filosofi *Read-only by default*, entity hierarchy, dan 5-tier action risk model).
  - [x] `ADR_Reconciliation v1.3` (Rekonsiliasi penuh `ADR-001` s/d `ADR-056` + matriks resolusi konflik).
  - [x] `Technical_Spec_v0.1.md` (11 tabel SQLite WAL, arsitektur monorepo `backend/` + `frontend/`, dan kontrak REST/SSE API).
  - [x] Audit empiris ekosistem `C:\laragon\www\` (13 Git repo, 2 NTFS junctions `local-sandbox` & `system-handbook`, deteksi split binary PHP Laragon vs Windows `PATH`, dan proteksi `.env.sandbox`/`.env.prod`).

---

### Phase 1 — Core Workspace Engine, Global Registry & Engineering Overview (`COMPLETED`)
- **Tujuan Utama:** Membangun mesin inti Engineering Cockpit dan antarmuka dasbor sehingga seluruh 13+ repository dan infrastruktur di `C:\laragon\www\` dapat dipindai secara aman, diregistrasikan ke dalam *Global Resource Registry*, dan dipantau dari satu tempat.
- **ADR yang Diaktifkan:** `ADR-001` s/d `ADR-014`, `ADR-016`, `ADR-019`, `ADR-026`, `ADR-027`, `ADR-034`, `ADR-038`, `ADR-044`, `ADR-047`, `ADR-048`, `ADR-054` s/d `ADR-056`.
- **Fitur & Cakupan Pekerjaan:**
  1. **Backend Core & SQLite WAL Persistence:**
     - Inisialisasi FastAPI + SQLite (`PRAGMA journal_mode=WAL`) + tabel kanonikal (`workspaces`, `resources`, `workspace_resources`, `resource_current_states`, `historical_events`, `audit_logs`).
     - *Self-Observability Guard (`ADR-038`):* Memantau pemakaian RAM/CPU proses Cockpit sendiri (target RAM backend < 80 MB agar aman untuk sisa RAM 2.69 GB di i3-1115G4).
  2. **Engineering-Aware Workspace Scanner (`ADR-006`, `ADR-010`, `ADR-016`):**
     - Pendaftaran Workspace (`Daily Ecosystem` dengan root `C:\laragon\www\`).
     - Deteksi otomatis 13 Git repository (`web-daily`, `backend-wms-daily`, `backend-pos-daily`, `backend-logistic-daily`, `vis-backend`, dll.), bahasa/framework (`Laravel/PHP`, `React/Vite`, `Go/Gin`), dan file governance (`AGENTS.md`, `CLAUDE.md`, `.cursorrules`, `docs/codebase/INDEX.md`).
     - **NTFS Junction Guard:** Mengenali bahwa `C:\laragon\www\local-sandbox` dan `system-handbook` adalah NTFS Junction ke dalam `web-daily` sehingga tidak terjadi duplikasi resource.
     - Alur *Candidate Review & Approval*: Hasil scan masuk sebagai `CANDIDATE` dan baru menjadi `REGISTERED` setelah dikonfirmasi user.
  3. **Hybrid Navigation & Global Resource Registry UI (`ADR-001..004`, `ADR-011..014`, `ADR-026..027`):**
     - *Top Global Context Bar & Workspace Switcher* (`Global Context` vs `Workspace Context` dengan *Hybrid Context-Preserving Switching*).
     - *Hybrid Home Experience (`Overview`)*: Ringkasan total repo, status kesehatan workspace, pemakaian CPU/RAM/Disk host, dan aktivitas terbaru.
     - *2-Layer Resource Registry*: Layer 1 (Unified Overview Cards) + Layer 2 (Category Tabs: `All`, `Repositories`, `Services`, `Testing`, `Build`, `Environments`, `AI Agents`).
     - *Hybrid Resource Detail*: *Side Drawer* untuk Quick Inspection + *Dedicated Detail Page* dengan *Shared Shell*.
- **Acceptance Criteria (Validation Gate Phase 1):**
  - [x] Menjalankan scan pada `C:\laragon\www\` menemukan ke-13 Git repository dan mendeteksi 2 NTFS junction dengan akurat tanpa mengubah satu pun file di disk.
  - [x] Tidak ada isi file `.env`, `.env.sandbox`, `.env.prod`, atau `.env.remote_backup` yang terekspos di database maupun API response.
  - [x] Pemakaian RAM proses Cockpit saat idle berada di bawah batas aman (< 100 MB).

---

### Phase 2 — Git Intelligence, Relationship Graph & System Observability (`COMPLETED`)
- **Tujuan Utama:** Memberikan visibilitas mendalam terhadap kondisi Git lintas-repository (branch, file berubah, diff antar-branch, riwayat commit), memetakan hubungan ketergantungan antar-resource (*Relationship Graph*), serta menyalakan *Hybrid Monitoring & Alert Inbox*.
- **ADR yang Diaktifkan:** `ADR-015`, `ADR-017`, `ADR-018`, `ADR-020`, `ADR-028`, `ADR-039`, `ADR-046`.
- **Fitur & Cakupan Pekerjaan:**
  1. **Read-Only Git Intelligence Adapter (`ADR-028`):**
     - Inspeksi menggunakan `git --no-optional-locks status --porcelain=v2 --branch` agar tidak pernah mengunci `.git/index` saat developer sedang pakai IDE/terminal.
     - Menampilkan branch aktif, jumlah file `staged`, `modified`, `untracked`, ahead/behind remote, dan 20 commit terakhir.
     - *Visual Diff & Branch Comparison Viewer* (read-only) untuk mendokumentasikan perubahan antar-branch.
     - *Sensitive File Warning:* Memberi peringatan jika ada file `.env*` atau credential yang belum tercantum di `.gitignore` atau tidak sengaja masuk daftar untracked/staged.
  2. **Resource Relationship Graph & Cross-Repo Impact Mapping (`ADR-015`):**
     - Membangun dan menampilkan *Relationship Graph* (`produces`, `runs_as`, `depends_on`, `belongs_to`, `deployed_to`).
     - Menghubungkan `web-daily` (Frontend) → `:8090 local-sandbox Mock Gateway` / masing-masing `backend-*-daily` → skema database `sandbox_*` untuk *Cross-Repository Impact Analysis*.
  3. **Hybrid Monitoring Engine & Alert Inbox (`ADR-017`, `ADR-018`, `ADR-020`):**
     - Scheduler adaptif + Reconciliation loop yang membedakan *Current State*, *Historical Events*, dan *Monitoring Snapshots* (`ADR-019`).
     - *Dashboard Alert Inbox* dengan deduplikasi (contoh: alert ketika repository memiliki perubahan belum di-commit lebih dari X jam, lokasi repo tidak ditemukan, atau disk penuh).
  4. **Local Backup & Restore (`ADR-039`):**
     - Fitur backup otomatis & manual database SQLite Cockpit beserta validasi integritas checksum.
- **Acceptance Criteria (Validation Gate Phase 2):**
  - [x] Status ke-11 repository di `C:\laragon\www\` yang memiliki perubahan uncommitted tampil akurat hingga ke daftar file-nya tanpa mengubah timestamp atau index Git.
  - [x] Relationship Graph dapat menampilkan dampak ketergantungan antara `web-daily` dan backend terkait.

---

### Phase 3 — Runtime & Environment Management + Live Log Observability (`COMPLETED`)
- **Tujuan Utama:** Mengendalikan service development (start, stop, restart dengan satu klik), membungkus infrastruktur [`local-sandbox`](file:///c:/laragon/www/local-sandbox/README.md) yang sudah ada, memonitor port & PID, serta mengumpulkan live log di satu layar.
- **ADR yang Diaktifkan:** `ADR-021`, `ADR-022`, `ADR-029`, `ADR-031`, `ADR-035`, `ADR-049`, `ADR-050`, `ADR-052 (Foundation)`.
- **Fitur & Cakupan Pekerjaan:**
  1. **Wrapper untuk `local-sandbox` & Selective Runtime Profiles (`ADR-029`):**
     - Mengintegrasikan script start/stop/healthcheck di `C:\laragon\www\local-sandbox` (termasuk Node.js Mock Gateway `:8090` dan pilihan menyalakan hanya backend yang sedang dikerjakan, mis. hanya `backend-wms-daily` + `web-daily`, agar hemat RAM!).
     - **Explicit Toolchain Binary Resolver (`ADR-049`):** Memastikan service PHP/Laravel menggunakan binary PHP Laragon (`C:\laragon\bin\php\php-8.3.30-Win32-vs16-x64\php.exe`), bukan `C:\php\php.exe`.
  2. **Managed vs. Observed Process & Port Tracking (`ADR-021`, `ADR-022`, `ADR-029`):**
     - Memantau port penting (`:8090`, `:5173`, `:8000..8008`, `:3306`, `:1433`, `:6379`) dan mendeteksi port conflict.
     - Membedakan *Managed Process* (dijalankan oleh Cockpit) vs *Observed External Process* (dijalankan manual di luar Cockpit). Stop/Restart hanya diizinkan pada *Managed Process* secara default.
  3. **Centralized Live Log Viewer (`ADR-031`):**
     - Streaming stdout/stderr dari service yang berjalan + pembacaan file log Laravel (`storage/logs/laravel.log`) secara real-time via SSE dengan filter `INFO`, `WARNING`, `ERROR`, dan sensor secret otomatis (`ADR-034`).
  4. **Configuration Versioning & Local Crash Triage (`ADR-035`, `ADR-052`):**
     - Riwayat revisi konfigurasi runtime dengan fitur diff & rollback, serta *Quick Recovery Checklist* saat service lokal crash.
- **Acceptance Criteria (Validation Gate Phase 3):**
  - [x] Developer dapat menyalakan dan mematikan profil runtime (mis. WMS Dev Profile) dari Cockpit, melihat log live-nya di satu layar, dan setiap aksi tercatat di `audit_logs`.
  - [x] Mencoba mematikan proses eksternal yang bukan milik Cockpit otomatis ditolak oleh *Action Orchestrator* kecuali di-override secara eksplisit.

---

### Phase 4 — Quality, Testing & Validation Center (`COMPLETED`)
- **Tujuan Utama:** Mengorkestrasi eksekusi pengujian dan validasi kualitas kode lintas repository dengan memanfaatkan aset pengujian yang sudah ada di workspace.
- **ADR yang Diaktifkan:** `ADR-030`, `ADR-036`, `ADR-037`.
- **Fitur & Cakupan Pekerjaan:**
  1. **Integrasi `test-runner-registry.cjs` & `check-sql-portability.cjs` (`ADR-030`):**
     - Membaca daftar test runner dari [`local-sandbox/scripts/test-runner-registry.cjs`](file:///c:/laragon/www/local-sandbox/scripts/test-runner-registry.cjs) secara otomatis ke dalam tab *Testing* di Resource Registry.
     - Menjalankan PHPUnit / Artisan test (menggunakan binary PHP Laragon yang memiliki `pdo_sqlite`), Go test (`vis-backend`), Vitest/Jest (`web-daily`, `vis-frontend`), dan linter portabilitas SQL (`check-sql-portability.cjs`) dari UI Cockpit.
  2. **Test Result History & Regression Tracking:**
     - Menyimpan riwayat hasil test (pass/fail count, durasi, potongan error output) sehingga developer bisa membandingkan apakah perubahan kode baru menimbulkan regresi.
  3. **Modular Adapter SDK & Trust Policy (`ADR-036`, `ADR-037`):**
     - Manifest kapabilitas untuk menambahkan adapter test/build baru dengan klasifikasi trust (`Official`, `Verified`, `Local Custom`).
- **Acceptance Criteria (Validation Gate Phase 4):**
  - [x] Eksekusi test suite pada repository backend berhasil berjalan menggunakan binary PHP Laragon yang tepat dan menampilkan laporan hasil terstruktur di Cockpit.

---

### Phase 5 — AI Agent Integration, Engineering Sessions & Knowledge Base (`COMPLETED`)
- **Tujuan Utama:** Menjadikan Engineering Cockpit sebagai pusat koordinasi konteks antara engineer dan AI coding agent (khususnya **Antigravity**, Claude Code, dan Cursor), serta mengikat seluruh aktivitas ke dalam **Engineering Sessions**.
- **ADR yang Diaktifkan:** `ADR-032`, `ADR-033`.
- **Fitur & Cakupan Pekerjaan:**
  1. **Engineering Session Manager (`SESSION #WMS-2026-001` — Killer Feature `firstofall.html`):**
     - Mengelompokkan satu sesi pekerjaan (mis. *"Fitur Bin Transfer WMS"*) yang secara otomatis menautkan:
       - Runtime yang aktif (`backend-wms-daily`, `web-daily`).
       - Branch Git & file yang berubah selama sesi berlangsung.
       - Log error yang muncul selama sesi.
       - Prompt yang dikirim ke AI agent, respons analisis agent, dan *Implementation Report*-nya.
       - *Session Handoff Generator:* Menghasilkan ringkasan *Walkthrough & Continuity Context* sekali klik saat sesi obrolan AI penuh atau saat berganti hari kerja.
  2. **Task Brief & Context Bundler (`ADR-032`):**
     - Membaca `AGENTS.md`, `docs/codebase/INDEX.md`, status Git terkini, diff file, dan error log terkait untuk menghasilkan **Structured Agent Task Brief** siap pakai tanpa membocorkan secret.
  3. **Model Context Protocol (MCP) Server Bridge (`ADR-033`):**
     - Menyediakan local MCP endpoint bagi Antigravity / AI agent agar agent dapat membaca inventaris repo, status service, hasil test terakhir, dan daftar ADR secara *read-only* langsung dari Engineering Cockpit tanpa harus melakukan scan ulang dari nol.
- **Acceptance Criteria (Validation Gate Phase 5):**
  - [x] Developer dapat membuat *Engineering Session*, men-generate *Task Brief* lengkap untuk Antigravity dalam 1 klik, menyimpan *Implementation Report* agent, dan mengekspor dokumen *Session Handoff*.

---

### Phase 6 — Team Readiness, Multi-User Governance & Enterprise Continuity (`FUTURE EXPANSION`)
- **Tujuan Utama:** Mengembangkan Engineering Cockpit dari *Personal Engineering Operating Environment* menjadi platform kolaborasi tim dan manajemen engineering tingkat organisasi.
- **ADR yang Diaktifkan:** `ADR-023/041` (Multi-Tenant Isolation), `ADR-024/043` (Team RBAC), `ADR-025/040` (Server/Self-Hosted/Cloud Deployment + Desktop Tauri Wrapper), `ADR-042` (SSO/OIDC Identity), `ADR-045` (External Notification Channels: Slack/Webhook/Email), `ADR-048/056` (PostgreSQL Backend), `ADR-049` (Full 6-Level Config Hierarchy), `ADR-051` (Cross-Service Distributed Tracing & SLOs), `ADR-052` (Team Incident Escalation & Postmortem), `ADR-053` (Multi-Node Replication & DR Orchestrator).

---

## 4. Governance Rules During Implementation (`firstofall.html` Section 6)

Setiap langkah implementasi dari Phase 1 hingga Phase 6 wajib mematuhi aturan berikut:
1. **Audit Before Mutation:** Selalu periksa state aktual sebelum mengubah kode atau konfigurasi.
2. **Strict Resource Budget:** Mengingat host memiliki CPU 2-Core / 4-Thread dan ~2.69 GB free RAM saat baseline, dilarang menjalankan background polling yang agresif atau menyalakan seluruh 13 service sekaligus secara otomatis.
3. **Reuse Over Reinvent:** Gunakan kembali `AGENTS.md`, `docs/codebase/INDEX.md`, dan `local-sandbox` scripts yang sudah ada di `C:\laragon\www\`.
4. **Mandatory Implementation Report per Phase:** Setiap kali satu sub-fase selesai dikerjakan, wajib menghasilkan laporan berisi: *Objective, Files Modified, Validation Performed, Test Results, dan Remaining Work*.

---

**End of Master Product & Implementation Roadmap v0.1**

