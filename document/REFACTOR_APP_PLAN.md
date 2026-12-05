# Rencana: Refactor App

Written for: lu sendiri sebagai pemilik, dan agent yang nanti mengerjakan refactor ini.

Status: **draft untuk direview.** Belum ada perubahan kode.

---

## 1. Kondisi sekarang

`frontend/src/App.tsx`: 613 baris. Ada sekitar 27 state dan handler di satu komponen. Semua halaman (Overview, Registry, Runtime, Logs, Quality, Agents, Governance, Audit, Settings, Workin', Repos, Workspaces) dirender dari satu switch di App.

Masalahnya:
- Data satu halaman dimuat di App, jadi halaman lain ikut dirender ulang saat state berubah.
- Hint lintas halaman (`logSourceHint`, `qualityRepoHint`) disimpan di App supaya bisa dibawa ke halaman lain.
- Setiap halaman baru menambah state di App.

## 2. Kepemilikan state (hasil petaan)

| Kelompok | State | Dipakai oleh | Usulan |
|---|---|---|---|
| Navigasi | `activeDomain`, `selectedWorkspaceId` | semua halaman | Tetap di App (atau router) |
| Workspace | `workspaces`, `overview`, `registrySummary` | Overview, Workspaces, Registry, sidebar | Query per halaman (TanStack Query, nanti) |
| Registry | `resources`, `activeCategory`, `searchQuery`, `statusFilter`, `registryViewMode`, `graphData` | Registry, Repos (`resources`) | Pindah ke halaman Registry |
| Detail resource | `drawerResource`, `detailData`, `activeDetailTab` | Registry, Overview (quick inspect) | Pindah ke komponen detail, dibuka lewat callback |
| Logs | `logSourceHint`, `logLevelHint`, `logsSubTab` | Logs, Overview (buka log) | Pindah ke Logs, dibawa lewat parameter route |
| Quality | `qualityRepoHint` | Quality, Registry (buka quality) | Pindah ke Quality, dibawa lewat parameter route |
| Alerts | `alerts` | Observability | Pindah ke Observability |
| Sessions | `sessions` | AI Agents, Sessions | Pindah ke halaman sesi |
| Audit | `auditLogs` | Audit | Pindah ke Audit |
| Settings | `selfHealth` | Settings | Pindah ke Settings |
| Auth dan toast | `auth`, `showToast`, `confirmRequest` | banyak halaman | Tetap global (context) |
| Pencarian global | `search`, `searchInputRef` | header | Tetap global |
| Loading | `loading` | App | Hilang, diganti state per query |

## 3. Irisan (urutan)

Setiap irisan harus lulus semua tes frontend dan `tsc` sebelum lanjut.

1. **Logs dan Quality.** Hint lintas halaman dipindah ke `NavIntent` (context kecil di `shell/navIntent.tsx`), bukan ke state App. Router belum dipakai di irisan ini, jadi tidak bergantung pada parameter route. **Selesai.**
2. **Alerts, Sessions, Audit, Settings.** Pindah ke halaman masing-masing. Hapus dari `loadDomainData`.
3. **Registry dan detail resource.** Yang paling banyak dipakai lintas halaman. Dikerjakan setelah irisan 1 dan 2.
4. **Overview dan workspace.** Data workspace dipindah ke hook sendiri.
5. **Router.** Navigasi pindah ke React Router dan URL tetap kompatibel (`?domain=`, `?ws=`, `?cat=`). Tes App yang sekarang mengecek `window.location.search` harus tetap lolos.
6. **TanStack Query.** Setelah irisan 1 sampai 5 selesai, tidak sebelumnya.

## 3a. Status

- Irisan 2: selesai untuk Observability, Audit, dan Settings. Masing-masing jadi halaman yang memiliki datanya (`views/ObservabilityPage.tsx`, `AuditPage.tsx`, `SettingsPage.tsx`). App menyimpan satu `refreshToken` yang dinaikkan setelah aksi. **Sessions ditunda**: Overview juga memakai daftar sesi dari App, jadi dipindah bersama Overview di irisan 4.
- Irisan 1: selesai. Empat state hint dipindah ke `NavIntent`. Perilaku lama dipertahankan (source dan level tetap kalau tidak dikirim). 91 tes frontend lulus.

## 4. Aturan

- Setiap irisan tidak mengubah perilaku yang terlihat. Kalau ada perubahan, dicatat.
- Tes App yang sekarang tetap ada dan tidak dihapus untuk mengejar hijau.
- Irisan yang tidak lulus tes tidak di-commit.

## 5. Pertanyaan terbuka

- URL sekarang memakai query string. Apakah ingin pindah ke path (`/registry`) saat router masuk, dengan redirect dari URL lama?
