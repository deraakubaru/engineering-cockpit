# Phase C0 — Workflow Contracts & Architecture Design

**Status:** DESIGN LOCKED FOR IMPLEMENTATION (C1–C3 Blueprint Ready)  
**Tanggal:** 2026-11-12  
**Baseline Git:** `main` (`phase-b-baseline` / `5a2c919`)  
**Kebijakan Skema & Konfigurasi:** 0 tabel SQLite baru (11 tabel eksisting dipertahankan), 0 migrasi Alembic, dan `ADR-057` / `ADR-058` berstatus `PROPOSED`.

Dokumen ini mengunci kontrak arsitektur lintas-domain untuk **Phase C — Operational Workflow Integration** sebelum implementasi **Increment C1** dimulai, berdasarkan hasil rekonsiliasi read-only terhadap kode aktual Engineering Cockpit.

---

## 1. Rekap Keputusan Arsitektur C0

| Kode | Area Keputusan | Status | Ketetapan Final |
|---|---|---|---|
| **C0.A** | Workspace Scoping & Membership | `DECIDED` | Resolusi tunggal di backend via `WorkspaceResource` (`PRIMARY` + `SHARED`); discovery tidak mengubah membership secara diam-diam. |
| **C0.B** | Runner Governance & Pre-Flight Policy | `DECIDED` | Allowlist target terdaftar (`CANONICAL_TEST_REGISTRY`), `shell=False`, input sanitized, sequential lock (`HTTP 409`), timeout, kill process tree, dan cancel lifecycle resmi. |
| **C0.D1** | Pre-Flight Default & Impacted Scope | `DECIDED` | Default hanya repository terpilih (+ SQL linter bila relevan). `Run Pre-Flight + Impacted Repositories` adalah aksi opt-in terpisah, maks **3 target**, eksekusi serial, default `stop-on-fail`. |
| **C0.C** | Single Source of Truth Hasil Test | `DECIDED` | `.cockpit_data/test_runs_history.json` (lock + atomic write) sebagai operational record detail; `audit_logs` untuk audit keamanan; `historical_events` untuk timeline lintas-domain; `engineering_sessions` untuk snapshot evidence. |
| **C0.D2** | Conservative Evidence Trust | `DECIDED` | Klasifikasi `FRESH`, `DIRTY_AT_TEST`, `STALE`, dan `UNKNOWN` berbasis `git_head_sha`, `git_is_dirty`, dan non-sensitive `working_tree_fingerprint`. |
| **C0.E** | Incident Workflow & Log Ownership | `DECIDED` | Pemisahan tegas *Navigation*, *Inspection*, dan *Execution*; log source wajib memiliki kepemilikan deterministik (`UNBOUND` tidak masuk ke workspace). |
| **C0.D3** | Dokumentasi & Status ADR | `DECIDED` | Dikunci pada dokumen ini; `ADR-057` dan `ADR-058` tetap berstatus **`PROPOSED`** sampai tervalidasi oleh implementasi C2/C3. |

---

## 2. Spesifikasi Kontrak C0.A — Workspace Resolution & Explicit Membership

### 2.1 Satu Otoritas Resolusi Workspace (`Backend Single Authority`)
- Frontend (`QualityTestingCenter`, `LiveLogViewer`, `AgentSessionHub`, `SystemObservabilityPanel`, `GitDiffViewer`) **dilarang** menghitung keanggotaan workspace sendiri. Semua filter workspace wajib bersumber dari resolver backend yang menggunakan tabel `workspace_resources`.
- Suatu `Resource` dinyatakan milik `workspace_id` apabila terdapat baris `WorkspaceResource` dengan `association_type IN ('PRIMARY', 'SHARED')` untuk `(workspace_id, resource_id)`.
- Mode Global (`workspace_id = None`) menampilkan seluruh resource yang tersedia di registry.

### 2.2 Hubungan `Workspace.root_paths`, Nested Repo, dan NTFS Junction
- `Workspace.root_paths` hanya menjadi batas **discovery/onboarding**, bukan pengganti keanggotaan eksplisit `WorkspaceResource`.
- **Nested Repository & Junction** (contoh nyata: `C:\laragon\www\local-sandbox` -> `web-daily/local-sandbox`):
  - Identitas path resource disimpan ter-normalisasi pada `Resource.physical_path`.
  - Apabila suatu operasi membutuhkan resolusi *path -> resource* di dalam workspace, backend menggunakan **longest normalized `physical_path` prefix match** terhadap anggota workspace agar nested resource (`local-sandbox-gateway`) tidak keliru dipetakan ke parent (`web-daily`).

### 2.3 Aturan Discovery vs Membership (Penyesuaian 2.A)
- **Discovery tidak boleh mengubah membership workspace secara diam-diam.**
  - Temuan dari rekonsiliasi pada `backend/app/domains/discovery/scanner.py` (`_upsert_resource`): saat ini scan otomatis langsung membuat `WorkspaceResource` (`PRIMARY` atau `SHARED`) untuk setiap entri yang ditemukan.
  - **Kontrak baru C1:**
    1. Resource yang baru pertama kali ditemukan pada scan rutin masuk ke registry sebagai `CANDIDATE` / unassigned kecuali user secara eksplisit mengaktifkan mode onboarding/linking untuk workspace tersebut.
    2. Re-scan terhadap `Workspace.root_paths` **dilarang** membuat duplikat `WorkspaceResource` maupun memindahkan ownership `PRIMARY` resource milik workspace lain ke workspace yang sedang di-scan.
    3. Resource tanpa asosiasi `WorkspaceResource` hanya muncul di **Global Context (`workspace_id = None`)** dan daftar *Available Resources* pada panel manajemen workspace, tidak pernah bocor ke domain operasional workspace aktif.

### 2.4 Perilaku Workspace Switching di UI
- Berpindah `selectedWorkspaceId` pada domain daftar (`REGISTRY`, `QUALITY`, `LOGS`, `OBSERVABILITY`, `SESSIONS`) otomatis memuat ulang data menggunakan `?workspace_id=...` dan mereset pilihan resource/filter sementara yang berasal dari workspace lama.
- Jika user sedang berada di `RESOURCE_DETAIL` dan berpindah ke workspace yang **tidak** memiliki asosiasi dengan resource tersebut, UI wajib mengarahkan kembali ke `OVERVIEW` disertai notifikasi (pola `App.tsx` dipertahankan).

---

## 3. Spesifikasi Kontrak C0.B — Pre-Flight Execution Policy & Runner Governance (`C0.D1`)

### 3.1 Allowlist Runner & Larangan Arbitrary Command
- Pre-Flight maupun `QualityTestingCenter` hanya boleh mengeksekusi target repository yang memenuhi **semua** syarat berikut:
  1. Terdaftar eksplisit di `CANONICAL_TEST_REGISTRY` (bukan `[NO_TEST_RUNNER]` seperti `vis-frontend` yang build-only).
  2. Resource `REPOSITORY` atau `TEST_CONFIG` terkait berstatus `REGISTERED` dan termasuk anggota `workspace_id` aktif (jika dipanggil dalam konteks workspace).
  3. Path kerja wajib diambil dari `Resource.physical_path` yang tervalidasi ada di disk (menghilangkan ketergantungan hardcoded `WORKSPACE_ROOT = Path("C:/laragon/www")` pada `quality/engine.py`).
  4. Adapter bertipe `LOCAL_CUSTOM` (`ADR-037`) **tidak diizinkan** masuk eksekusi Pre-Flight otomatis.
- Command dibangun sebagai array argumen dengan **`shell=False`** menggunakan binary toolchain terverifikasi (`ADR-049`: Laragon PHP 8.3.30 dengan `pdo_sqlite`, Go 1.25, Node 22).

### 3.2 Validasi Input Dinamis (`test_file` & `test_filter`)
- **`test_file`:** Wajib relatif terhadap `repo_dir.resolve()`; ditolak dengan `HTTP 400` jika mengandung `..`, path absolut di luar `repo_dir`, diawali `-` (mencegah *CLI option injection*), atau ekstensi tidak sesuai framework runner (`*Test.php`, `*.test.*`, `*_test.go`).
- **`test_filter`:** Dibatasi maksimal 120 karakter dan hanya menerima pola aman (`^[A-Za-z0-9_.:/\\ -]+$` dan tidak diawali `-`).

### 3.3 Concurrency Lock, Timeout, dan Batas Output
- **Global Runner Lock (`_PREFLIGHT_LOCK`):** Maksimal **1** job eksekusi Quality/Pre-Flight berjalan pada satu waktu (menjaga host CPU 2-Core / 4-Thread sesuai `ADR-038`). Permintaan tumpang tindih wajib ditolak dengan **`HTTP 409 Conflict` (`RunnerBusyError`)**.
- **Anti-Collision & Atomic History Write:** Tidak boleh ada dua runner menyentuh repository yang sama atau menulis `.cockpit_data/test_runs_history.json` bersamaan. Penulisan JSON riwayat wajib berada di bawah lock menggunakan pola *temp file + `os.replace`*.
- **Timeout & Output Cap:**
  - SQL Portability Linter: hard timeout **20 detik**.
  - Satu repository unit test suite: hard timeout **45 detik**.
  - Satu batch *Pre-Flight + Impacted Repositories*: hard timeout total **120 detik**.
  - Output stderr/stdout dibatasi capture **64 KB** di memori dan disimpan maks **3.500 karakter** setelah disanitasi oleh `sanitize_payload()` (`ADR-034`).

### 3.4 Cancel Lifecycle Resmi & Process Tree Cleanup (Penyesuaian 2.C)
- Eksekusi runner dikelola dengan `subprocess.Popen` (Windows `CREATE_NEW_PROCESS_GROUP` / `CREATE_NO_WINDOW`) dengan state lifecycle resmi:
  - `IDLE` → `RUNNING (run_id, pid, started_at, cancel_requested)` → terminal state: `PASSED` | `FAILED` | `TIMED_OUT` | `CANCELLING` → `CANCELLED`.
- Endpoint/aksi cancel (`quality.preflight_cancel`) menandai `cancel_requested = True`, mengeksekusi penghentian **seluruh process tree** (`taskkill /T /F /PID <pid>` + `proc.wait()`), serta menghentikan langkah batch berikutnya.
- **`_PREFLIGHT_LOCK` dilarang keras dilepas** sebelum process tree terkonfirmasi berhenti dan handle `Popen` selesai dibersihkan. HTTP request yang terputus tidak boleh menyisakan anak proses yatim.

### 3.5 Kebijakan Pre-Flight Scope (`C0.D1`)
- **Default Action (`Run Pre-Flight`):** Hanya menjalankan validasi untuk **1 repository terpilih** (SQL Portability Linter jika backend Laravel + Test Suite resmi jika memiliki test runner).
- **Opt-In Action (`Run Pre-Flight + Impacted Repositories`):**
  - Impact Graph (`analyze_resource_impact`) hanya memberikan **rekomendasi** daftar target; user melihat dan mengonfirmasi daftar target terlebih dahulu sebelum eksekusi.
  - Maksimal **3 repository** per batch (termasuk repository utama).
  - Seluruh target harus `REGISTERED`, punya test runner aktif (ineligible target seperti `[NO_TEST_RUNNER]` ditandai dilewati/ineligible sebelum jalan), dan berada di workspace aktif.
  - Eksekusi berjalan **serial** (satu per satu) dengan perilaku default **`stop-on-fail`** (bila target #1 gagal/timeout/cancelled, target #2 dan #3 dibatalkan otomatis).

---

## 4. Spesifikasi Kontrak C0.C — Single Source of Truth Hasil Test (Zero New Tables)

| Lapisan | Lokasi Penyimpanan | Peran Kontrak |
|---|---|---|
| **Operational Detail Record** | `.cockpit_data/test_runs_history.json` (maks 100 entry, atomic write) | **Single source of truth** untuk metrik teknis tiap test run. Diperluas *backward-compatible* dengan: `workspace_id`, `preflight_run_id`, `source_trigger`, `git_branch`, `git_head_sha`, `git_is_dirty`, `working_tree_fingerprint`, dan status terminal (`PASSED`/`FAILED`/`TIMED_OUT`/`CANCELLED`). |
| **Security & Action Audit** | SQLite `audit_logs` (`AuditLog`) | Mencatat otorisasi dan hasil akhir eksekusi melalui `execute_controlled_action()` (`action_name` terdaftar di `ACTION_RISK_REGISTRY` seperti `test.run`, `quality.preflight`, `quality.preflight_cancel`), memakai `record_historical_event=False` untuk aksi runner agar tidak duplikat event. |
| **Timeline & Search Summary** | SQLite `historical_events` (`HistoricalEvent`) | Mencatat ringkasan event permanen (`TEST_SUITE_EXECUTED`, `PREFLIGHT_COMPLETED`, `PREFLIGHT_CANCELLED`) lengkap dengan `workspace_id`, `resource_id`, dan payload `run_id`/`status`/`audit_id`. |
| **Session Evidence Snapshot** | SQLite `engineering_sessions` (`git_branch_snapshot` JSON) | Menyimpan snapshot terikat waktu pada sesi tanpa menambah tabel atau kolom DB baru. |

*Catatan Audit Status Runner:* Rekonsiliasi menemukan `quality/engine.py:475` sebelumnya mencatat `AuditLog` `"SUCCEEDED"` sebelum `subprocess.run()` dijalankan. Pada kontrak C2, `AuditLog` atau outcome runner harus merefleksikan hasil akhir sebenarnya (`SUCCEEDED`, `FAILED`, atau `BLOCKED`) tanpa meninggalkan audit palsu saat timeout/cancel.

---

## 5. Spesifikasi Kontrak C0.D — Session Evidence & Freshness (`C0.D2`)

### 5.1 Pemisahan *Live Context* dan *Session Evidence Snapshot*
- **Live Context:** Pembacaan on-demand kondisi repo/service terkini di disk/OS; tidak otomatis menimpa bukti sesi yang sudah dibekukan.
- **Session Evidence Snapshot:** Disimpan eksplisit saat `create_contextual_session`, `sync_session_live_context`, atau aksi baru `session.attach_evidence`. Snapshot wajib terikat pada:
  1. `session_id` dan `workspace_id` milik sesi.
  2. `captured_resource_ids`: hanya `active_resource_ids` yang sah berasosiasi dengan `session.workspace_id` (resource di luar workspace ditolak atau ditandai `OUT_OF_WORKSPACE_SCOPE`).
  3. `captured_at` (ISO-8601 UTC).
  4. Snapshot Git (branch, `head_sha`, `is_dirty`, `working_tree_fingerprint`, maks 15 file berubah).
  5. Snapshot Quality (latest test run yang **sesuai `resource_id` dan `workspace_id`** sesi + freshness status) & Runtime (`health_status`, `ownership_mode`, `open_alerts`).

### 5.2 Model Conservative Evidence Trust (`C0.D2`)
Setiap evidence test pada Task Brief, Session Handoff, dan MCP output wajib dievaluasi ulang kesegarannya menggunakan aturan berikut:

| Status Freshness | Kondisi Evaluasi |
|---|---|
| **`FRESH`** | `git_is_dirty_at_test == False`, working tree saat ini bersih (`is_dirty == False`), `git_head_sha` saat test == `HEAD` saat ini, dan `working_tree_fingerprint` cocok. |
| **`DIRTY_AT_TEST`** | Test dijalankan ketika working tree sudah dirty (`git_is_dirty_at_test == True`), dan belum ada perubahan lanjutan (`working_tree_fingerprint` & `git_head_sha` tetap identik). |
| **`STALE`** | `git_head_sha` berubah setelah test, **atau** `working_tree_fingerprint` berubah setelah test, **atau** status test sebelumnya adalah `TIMED_OUT` / `CANCELLED`. |
| **`UNKNOWN`** | Record test berasal dari format lama (tanpa `git_head_sha`/`working_tree_fingerprint`), atau Git repo tidak dapat dibaca saat ini. **Konservatif: tidak pernah diklaim `FRESH`.** |

**Kontrak Working Tree Fingerprint (`git_adapter.py`):**
- Dihitung secara deterministik & read-only menggunakan `git --no-optional-locks rev-parse HEAD` + `git --no-optional-locks status --porcelain=v2 --branch` + metadata filesystem (`relative_path`, `size`, `mtime_ns`) untuk file modified/untracked **non-sensitif**.
- **Aturan Redaksi `ADR-034`:** File `.env*` dan file sensitif lainnya **tidak pernah dibaca isinya** untuk hashing fingerprint (hanya dicatat nama file/flag keberadaannya di warning keamanan).

### 5.3 Konsistensi MCP & Task Brief (`sessions/manager.py` & `mcp_server.py`)
- Menghapus fallback hardcoded `["backend-wms-daily", "web-daily"]` ketika `workspace_id` atau `session_id` aktif (jika tidak ada resource terpilih di session/workspace, kembalikan error validasi yang jelas, bukan data repo lain).
- Memperluas MCP read-only tools agar mendukung parameter opsional `workspace_id` / `session_id`, dan memperbaiki `cockpit_get_test_and_sql_status` agar benar-benar membaca `list_test_run_history()` beserta evaluasi freshness-nya.

---

## 6. Spesifikasi Kontrak C0.E — Incident Workflow & Log Ownership (Penyesuaian 2.B)

### 6.1 Pemisahan Navigasi, Inspeksi, dan Eksekusi
1. **Navigasi (`UI State Transfer`):** Deep-link (mis. *Alert Investigation → LiveLogViewer*, *Crash Triage → Resource Detail*, *Git Diff → Quality Center*) hanya mengisi state seleksi tab/filter target. Navigasi **tidak pernah** otomatis memicu mutasi API (`start`, `restart`, `run`, `PATCH /alerts`).
2. **Inspeksi (`Read-Only GET`):** Membuka detail alert, crash triage checklist, dan tail log hanya memanggil endpoint `GET` dengan sanitasi `ADR-034`.
3. **Eksekusi (`Explicit Controlled/Confirmed Action`):** Perubahan runtime service (`service.restart`, `service.start`) dan transisi alert (`alert.acknowledge`, `alert.resolve`) wajib berasal dari klik tombol eksplisit user, melewati `execute_controlled_action()` + `RiskConfirmationModal` + proteksi `OBSERVED_EXTERNAL` (`ADR-029`).

### 6.2 Kontrak Kepemilikan Log Source Deterministik (Penyesuaian 2.B)
Hasil rekonsiliasi pada `collector.py:64-77` & `managed_processes.json` menunjukkan log managed saat ini hanya memindai `*.log` tanpa `resource_id` (mis. `laragon-mysql-3306.log` vs nama resource `mysql-sandbox`).
Setiap log source yang dikembalikan `/api/v1/logs/sources` wajib memiliki kontrak atribut:
- `source_id`: identifikasi unik (`repo:<resource_id>:<filename>` atau `managed:<resource_id>:<log_slug>` / `unbound:<stem>`).
- `resource_id`: UUID `Resource` pemilik (`None` jika belum terikat).
- `source_type`: `APPLICATION_LOG` | `MANAGED_PROCESS` | `UNBOUND`.
- `ownership_status`: `BOUND` (dipetakan deterministik lewat `Resource` / spawn manifest `managed_processes.json` / mapping slug eksplisit di metadata resource) atau `AMBIGUOUS_UNBOUND`.
- `workspace_ids`: daftar `workspace_id` dari `WorkspaceResource` milik `resource_id` terkait (`[]` bila `AMBIGUOUS_UNBOUND`).
- `log_path`: path log aktual ter-sanitasi.
- **Aturan Isolasi:** Jika `ownership_status != "BOUND"` (mapping ambigu atau file `.log` yatim), log source tersebut **dilarang masuk** ke daftar source workspace tertentu; hanya boleh muncul di Global Context dengan label `UNBOUND`.

---

## 7. Status Kandidat ADR (`C0.D3` — Diperbarui di C3)

Kedua ADR berikut awalnya berstatus `PROPOSED` pada saat C0, dan setelah tervalidasi oleh implementasi C1–C2 serta lulusnya seluruh automated suite (`pytest` 17 passed, `vitest` 12 passed, `tsc -b && vite build`) di C3, status keduanya diratifikasi menjadi **`ACCEPTED`** (dicatat juga di `document/ADR_Reconciliation`):

| ADR | Judul | Status Awal (C0) | Status Terkini (C3) | Cakupan Kontrak |
|---|---|---|---|---|
| **ADR-057** | Bounded Sequential Execution & Runner Governance | `PROPOSED` | **`ACCEPTED`** | Allowlist runner terdaftar, validasi path/filter, sequential lock (`HTTP 409`), process-tree cleanup & cancel lifecycle resmi, timeout & output cap (menggantikan eksekusi runner bebas). |
| **ADR-058** | Cross-Domain Context & Session Evidence Contract | `PROPOSED` | **`ACCEPTED`** | Single workspace authority (`WorkspaceResource`), log source ownership deterministik, pemisahan *Live Context vs Session Snapshot*, evaluasi freshness konservatif (`FRESH`/`DIRTY_AT_TEST`/`STALE`/`UNKNOWN`), serta pemisahan navigasi-inspeksi-eksekusi. |

---

## 8. Peta Implementasi C1 → C2 → C3 & Acceptance Criteria

### Increment C1 — Workspace-Aware Scoping, Log Ownership & Safe Navigation
- **Menutup celah rekonsiliasi:** Area 1 (`scanner.py` membership guard), Area 2 (hapus hardcoded `WORKSPACE_ROOT` pada `quality/engine.py`), Area 5 (ownership deterministik di `collector.py` & `runtime/manager.py`), serta kontrak C0.A & C0.E.
- **Acceptance Criteria C1:**
  1. Satu helper resolusi workspace di backend dipakai seragam oleh Registry, Quality, Logs, dan Sessions; resource unassigned tidak bocor ke workspace aktif.
  2. Re-scan tidak menambah `WorkspaceResource` baru secara diam-diam atau memindahkan `PRIMARY` ownership antar workspace.
  3. `/api/v1/logs/sources?workspace_id=...` hanya mengembalikan log `BOUND` milik resource workspace terkait; file log ambigu diberi status `UNBOUND` dan hanya tampil di mode Global.
  4. Deep-link dari Alert Investigation / Crash Triage ke `LiveLogViewer` dan dari Git Diff / Impact Graph ke `QualityTestingCenter` berfungsi 100% tanpa memicu mutasi API otomatis.
  5. Test `pytest` + `vitest` baru dan eksisting lulus seluruhnya.

### Increment C2 — Bounded Pre-Flight, Cancel Lifecycle & Trusted Session Evidence
- **Menutup celah rekonsiliasi:** Area 2 (input validation, Popen process-tree kill, cancel lifecycle), Area 3 (`test_runs_history.json` lock/atomic write + Git fingerprint fields), Area 4 (`ACTION_RISK_REGISTRY` entries & status audit akurat), dan Area 6 (MCP `workspace_id`/`session_id` + freshness evaluation).
- **Acceptance Criteria C2:**
  1. `test_file` traversal (`..`) dan flag injection (`--...`) ditolak dengan `HTTP 400`.
  2. Permintaan Pre-Flight/Test tumpang tindih ditolak dengan `HTTP 409`, dan pembatalan (`cancel`) membunuh process tree sebelum lock dilepas.
  3. Default Pre-Flight menjalankan 1 repo terpilih; opsi opt-in `Run Pre-Flight + Impacted Repositories` membatasi maks 3 repo serial dengan `stop-on-fail`.
  4. `test_runs_history.json` menyimpan `workspace_id`, `git_head_sha`, `git_is_dirty`, dan `working_tree_fingerprint` non-sensitif; evaluator mengklasifikasikan `FRESH` / `DIRTY_AT_TEST` / `STALE` / `UNKNOWN` secara konservatif di Task Brief, Session Handoff, dan MCP tools.
  5. MCP read-only tools dan `generate_agent_task_brief` menolak/menandai resource di luar `session.workspace_id` tanpa fallback hardcoded lintas workspace.

### Increment C3 — Workflow Reliability, Live Browser Verification & ADR Ratification
- **Pekerjaan:** Uji integrasi end-to-end lintas domain (`pytest` + `vitest`), verifikasi browser live penuh (`chrome_devtools` di `http://localhost:5175/` mencakup checklist Phase B + alur Phase C), serta evaluasi ratifikasi `ADR-057` & `ADR-058` dari `PROPOSED` ke `ACCEPTED`.
- **Acceptance Criteria C3:**
  1. Seluruh suite `pytest`, `vitest`, dan `tsc -b && vite build` lulus 100% dengan 0 kegagalan.
  2. Live browser smoke verification lulus seluruh skenario tanpa console error atau unhandled rejection.
  3. Tetap **11 tabel SQLite**, `PRAGMA integrity_check = ok`, working tree Git bersih per increment.

