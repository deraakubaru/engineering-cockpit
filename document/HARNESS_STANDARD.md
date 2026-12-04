# Standar Harness Engineering per Repo

Written for: lu sendiri, dan agent yang menyelaraskan dokumen harness di tiap repo.

Status: **draft untuk direview.**

---

## 1. Tujuan

Dokumen harness adalah bahan kerja agent. Agent perlu tahu, tanpa menebak: apa repo ini, bagaimana menjalankan dan mengetes, modul apa saja yang ada, di mana tiap bagian berada, dan aturan apa yang tidak boleh dilanggar.

Standarnya harus sama di semua repo, supaya agent bisa bekerja dengan pola yang sama di mana pun.

## 2. File wajib per repo

| File | Isi |
|---|---|
| `AGENTS.md` | Ringkasan repo, stack, cara menjalankan, cara menguji, aturan (boleh dan tidak boleh), constraint yang berlaku terus, link ke INDEX |
| `docs/codebase/INDEX.md` | Daftar modul: nama, path, entry point, status terakhir diverifikasi |
| `docs/codebase/modules/<modul>.md` | Per modul: tujuan, entry point, rute, tabel, file kunci, jebakan yang diketahui |

Repo yang belum punya file-file ini dibuatkan dari template standar (lihat bagian 5).

## 3. Frontmatter wajib di setiap dokumen harness

```yaml
---
harness_version: 1
last_synced_commit: <hash commit base branch saat dokumen terakhir diselaraskan>
last_synced_at: <tanggal>
scope_paths: [<path kode yang didokumentasikan>]
---
```

Dengan `last_synced_commit`, Cockpit bisa mengecek secara pasti: sejak commit itu, apakah ada perubahan di `scope_paths`. Ini lebih akurat daripada menebak dari tanggal.

## 3a. Peta lapisan (frontend dan backend)

Layer dipilih per repo di Cockpit (frontend, backend, shared, infra, other), dengan saran dari sinyal proyek. Peta di bawah melengkapi informasi itu di dalam repo.

Agent tidak boleh menebak mana frontend dan mana backend. Karena itu `AGENTS.md` wajib punya peta lapisan eksplisit, contohnya:

| Lapisan | Path | Stack | Perintah install | Perintah test |
|---|---|---|---|---|
| frontend | `frontend/` | React, Vite | `npm install` | `npx vitest run` |
| backend | `backend/` | FastAPI, SQLite | `pip install -e .` | `python -m pytest` |
| shared/infra | `scripts/` | PowerShell | - | - |


Repo yang punya lebih dari satu lapisan wajib punya peta ini. Repo yang satu lapisan cukup menulis satu baris.

## 3b. Asal dokumen (provenance)

Dokumen harness boleh dibuat atau diperbarui agent, tetapi harus jelas asalnya. Frontmatter menyimpan:
- `generated_by`: agent atau manusia
- `verified_by`: kosong sampai manusia menerima dokumen itu

Dokumen yang belum diverifikasi manusia ditandai di Cockpit sebagai "belum diverifikasi". Agent tetap boleh memakainya, tetapi tahu bahwa isinya belum tentu akurat.

Karena semua dokumen yang ada sekarang dibuat agent, sinkronisasi pertama di tiap repo dianggap baseline. Semua dokumen itu mulai dengan status belum diverifikasi, dan dokumen yang sudah dicek manusia baru berubah menjadi terverifikasi.

## 4. Isi minimum AGENTS.md

1. **Ringkasan**: repo ini untuk apa, dalam dua sampai tiga kalimat.
2. **Stack dan versi.**
3. **Menjalankan**: perintah persis untuk install, run, dan test.
4. **Struktur folder**: folder utama dan fungsinya.
5. **Aturan**: yang boleh dan tidak boleh, termasuk aturan branch (branch dasar, cara pull).
6. **Constraint tetap**: misalnya kontrak API yang tidak boleh berubah.
7. **Cara verifikasi**: bagaimana agent membuktikan perubahannya benar.
8. **Link**: ke `docs/codebase/INDEX.md`.

Aturan: setiap klaim harus bisa diperiksa. Jangan tulis nama file, rute, atau tabel yang tidak ada di repo (Doc Check sudah mengecek sebagian dari ini).

## 5. Template modul

Setiap `docs/codebase/modules/<modul>.md` berisi:
- Tujuan modul (satu sampai dua kalimat)
- Entry point (file dan fungsi utama)
- Rute atau antarmuka publik
- Tabel atau data yang disentuh
- File kunci
- Jebakan yang diketahui (gotcha)
- Frontmatter (bagian 3)

## 6. Sinkronisasi oleh agent

Alur yang disepakati:

1. User memastikan branch dasar sudah up to date (pull), sesuai alur kerja yang sudah ada.
2. Cockpit menghitung dokumen mana yang kemungkinan basi: `scope_paths` yang berubah sejak `last_synced_commit`, dan temuan Doc Check.
3. User menekan tombol **Sinkronkan harness** (per repo atau per workspace).
4. Agent diminta memperbarui dokumen-dokumen itu. Aturannya:
   - **hanya boleh mengubah file dokumen harness**, tidak boleh mengubah kode
   - setiap perubahan harus mengacu ke kode (file dan baris)
   - bagian yang tidak bisa dipastikan ditandai, bukan ditebak
5. Perubahan dikerjakan di branch `docs/harness-sync-<tanggal>`, di worktree terpisah.
6. User meninjau diff. Lalu commit dan push lewat alur kesiapan push yang sudah disepakati.
7. Setelah diterima, `last_synced_commit` di dokumen yang diperbarui diisi dengan commit base branch.

## 7. Ditunda

- Dokumen per modul (`docs/codebase/modules/`) ditunda. Mulai dari `AGENTS.md` dan layer per repo.
