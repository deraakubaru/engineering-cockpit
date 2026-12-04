# Rencana: Alur Kerja Task (dari terima task sampai evidence)

Written for: lu sendiri sebagai pemilik, dan agent (Claude) yang nanti ngerjain bagian-bagian ini.

Status: **draft untuk direview.** Belum ada kode yang ditulis untuk rencana ini.

---

## 1. Tujuan

Satu tempat untuk ngikutin satu task dari awal sampai siap disubmit, tanpa harus pindah-pindah antara sistem luar, terminal, VS Code, dan Cockpit. Cockpit menyimpan konteksnya; lu tetap yang memutuskan setiap langkah.

Yang **nggak** masuk rencana ini: integrasi otomatis ke sistem luar (lu tetap copy-paste ringkasan), dan screenshot (pakai bawaan OS).

---

## 2. Objek utama: Task

Satu task punya:

| Field | Isi |
|---|---|
| Referensi | Nomor atau judul dari sistem luar |
| Deskripsi | Teks asli dari sistem luar (apa adanya, boleh kurang informatif) |
| Tahap | Lihat bagian 3 |
| Repo terkait | Satu atau lebih repo, dengan branch masing-masing |
| Versi solusi | v1 (solusi sementara dari agent), v2, dst. Setiap edit tercatat |
| Rencana | Hasil planning dari agent, bisa diedit |
| Run agent | Riwayat prompt dan hasil yang dikirim ke agent untuk task ini |
| Evidence | File test case, log, dan ringkasan per task |

Task bisa dibuat dan diedit tanpa agent. Agent hanya dipakai kalau lu minta.

---

## 3. Tahap task

```
DITERIMA → SOLUSI AWAL → BRANCH SIAP → PLANNING → DIKERJAKAN → DITEST → SIAP SUBMIT → DISUBMIT
```

- Pindah tahap **hanya** lewat tombol lu. Cockpit nggak pernah pindah tahap sendiri.
- Tahap bisa mundur (misalnya dari DITEST balik ke DIKERJAKAN) kalau ada yang perlu diperbaiki.
- Workin' menampilkan task yang belum DISUBMIT, plus **langkah berikutnya** untuk masing-masing.

---

## 4. Langkah per tahap

### 4.1 Diterima
- Lu bikin task: isi referensi dan deskripsi (paste dari sistem luar).
- Tidak ada yang otomatis.

### 4.2 Solusi awal
- Tombol **Minta solusi awal**: deskripsi task dikirim ke Claude. Hasilnya disimpan sebagai **v1**.
- Lu bisa edit v1 kapan saja. Setiap penyimpanan jadi versi baru, dengan catatan kapan dan siapa.

### 4.3 Branch siap
Semua aksi di bagian ini adalah **aksi git yang dipicu lu lewat tombol**. Detailnya di bagian 5.
- Pilih repo terkait. Lihat branch sekarang, perubahan yang belum di-commit, dan apakah ada konflik.
- Pilih: **pakai branch yang ada**, **buat branch baru** dari branch dasar, atau **pindah ke branch lain**.
- **Pull branch dasar** repo (lihat 8b; hanya fast-forward; kalau tidak bisa, berhenti dan kasih tahu lu).
- Setelah itu, **audit perubahan**: apa yang berubah di main sejak terakhir. Hasilnya jadi bahan untuk update dokumen harness (lewat fitur Doc Check dan tugas doc yang sudah ada).

### 4.4 Planning
- Agent membuat rencana dari deskripsi task + v1 + hasil audit. Disimpan di task.
- Lu baca, edit, lalu tandai rencana **disetujui**.

### 4.5 Dikerjakan
- Lu atau agent mengerjakan perubahan kode. Cockpit menampilkan perubahan (diff) per repo.
- Commit dibuat lewat tombol, dengan pesan yang lu tulis atau lu setujui.

### 4.6 Ditest
- Start runtime dari halaman repo / service (sudah ada).
- Agent bikin test case dari rencana. Lu jalankan. Hasilnya disimpan sebagai evidence (lihat bagian 6).

### 4.7 Siap submit
- Cockpit membandingkan v1 dan versi akhir (diff solusi), lalu menyiapkan **ringkasan siap salin** untuk sistem luar.
- Lu cek, lalu tandai siap submit.

### 4.8 Disubmit
- Lu copy ringkasan dan evidence ke sistem luar secara manual. Cockpit mencatat tanggal submit.

---

## 5. Aksi git (setara dengan panel Source Control di VS Code)

Prinsip: **lu yang memicu setiap aksi, dan Cockpit selalu menampilkan dulu apa yang akan terjadi.**

| Aksi | Fungsi | Pengaman |
|---|---|---|
| Lihat status | Branch aktif, file yang berubah, konflik | Read-only |
| Lihat diff | Perubahan per file | Read-only |
| Stage / unstage file | Pilih apa yang masuk commit | Tidak mengubah isi file |
| Commit | Simpan perubahan yang di-stage | Pesan wajib diisi |
| Buat branch | Dari main atau dari branch yang dipilih | Nama divalidasi |
| Pindah branch | Sudah ada | **Ditolak kalau ada perubahan belum di-commit** |
| Fetch | Ambil info remote | Tidak mengubah working tree |
| Pull (ff-only) | Tarik perubahan main | Ditolak kalau tidak bisa fast-forward atau repo kotor |
| Merge | Gabungkan branch | Hanya kalau tidak ada konflik, atau setelah konflik selesai |
| Lihat konflik | Daftar file konflik, dan isinya | Read-only |
| Selesaikan konflik | Pilih versi per file, atau edit manual, atau minta Claude mengusulkan | Lu harus menyetujui hasil akhirnya |
| Stash | Simpan perubahan sementara | Jangan dibuang otomatis |
| Push | Kirim ke remote, hanya branch kerja | Lewat pengecekan kesiapan push (bagian 8a), tombol, tanpa force push |

### Yang nggak akan pernah dilakukan Cockpit sendiri
- Commit, merge, pull, atau pindah branch tanpa tombol.
- Membuang perubahan (`reset --hard`, `checkout --` pada file kotor, `clean`).
- Menyelesaikan konflik tanpa persetujuan lu.

### Catatan ADR
Aturan di Blueprint v0.1 bagian 9.1 sudah diamandemen untuk dua aksi (ganti branch dan worktree agent). Rencana ini menambah aksi git lain (buat branch, commit, pull, merge, push). **Amandemen baru perlu ditulis sebelum kode ditulis.** Isinya: semua perubahan git tetap hanya lewat klik operator, dengan pengaman di tabel atas.

---

## 6. Evidence (format buatan kita)

Tidak ada template dari sistem luar, jadi format ditentukan di sini. Usulan:

Per task, satu folder di `.cockpit_data/evidence/<referensi-task>/` berisi:

1. **`ringkasan.md`**: referensi task, deskripsi, solusi v1 dan versi akhir (ringkas), daftar repo dan branch, tanggal mulai dan selesai.
2. **`test-case.xlsx`** (atau CSV dulu): kolom No, Skenario, Langkah, Data, Hasil yang diharapkan, Hasil aktual, Status (LULUS / GAGAL / BELUM), Catatan.
3. **`run-log/`**: output runtime dan test yang relevan, dengan tanggal.
4. **`diff-solusi.md`**: perbedaan v1 dan versi akhir.

Screenshot disimpan lu sendiri (bawaan OS). Lu cukup menaruh atau menautkannya di `ringkasan.md`.

**Pertanyaan terbuka:** format `test-case` mau xlsx langsung, atau CSV dulu (lebih mudah dibuat dan dibaca agent)?

---

## 7. Urutan pengerjaan (bertahap, tiap tahap bisa dipakai sendiri)

| Tahap | Isi | Kenapa dulu |
|---|---|---|
| **1. Task + tahap + Workin'** | Objek task, form buat task, tahap, daftar task aktif di Workin' | Ini kerangka. Tanpa ini, yang lain nggak punya tempat nempel |
| **2. Prompt ke Claude** | Kirim prompt bebas per task, hasil disimpan di task (riwayat run) | Dipakai di solusi awal, planning, dan test case |
| **3. Git read-only di task** | Status, branch, diff, konflik per repo | Aman, dan langsung kepakai buat cek sebelum ngerjain |
| **4. Git yang mengubah state** | Buat branch, pindah branch, pull ff-only, stage, commit | Setelah amandemen ditulis |
| **5. Merge dan konflik** | Lihat konflik, pilih versi, bantu Claude mengusulkan resolusi, merge | Paling berisiko, jadi paling belakang |
| **6. Evidence** | Folder evidence, format test case, ringkasan siap salin, diff solusi | Setelah alur sebelumnya jalan |

Setiap tahap punya **kriteria selesai**: bisa dipakai di satu task nyata tanpa membuka VS Code atau terminal untuk langkah itu.

---

## 8. Keputusan (sudah disetujui)

1. **Push boleh dari Cockpit**, tapi hanya lewat tombol, dan hanya setelah **pengecekan kesiapan push** lulus (lihat 8a).
2. **Claude boleh mengusulkan isi akhir file konflik.** Lu yang memeriksa dan menerapkannya. Cockpit tidak menyimpan hasil resolusi tanpa persetujuan lu.
3. **Task dari sistem luar dimasukkan manual** (paste atau tulis).
4. **Satu task bisa banyak repo.** Branch dan status dicatat per repo di dalam satu task.
5. **Urutan tahap 2 dan 3:** prompt ke Claude dulu, git read-only sesudahnya.

### 8a. Pengecekan kesiapan push (alur lu)

Ini alur yang lu pakai sekarang, dan Cockpit akan menuntunnya:

1. Pastikan **branch dasar** (lihat 8b) sudah di-pull sampai terbaru.
2. Pastikan branch kerja **sudah up to date** dengan branch dasar, dan tidak ada konflik.
3. Pastikan **tidak ada perubahan yang belum di-commit**.
4. Tampilkan ringkasan: branch apa yang akan di-push, berapa commit, ke remote mana, dan status test (dari evidence).
5. Tombol **Push** hanya aktif kalau langkah 1 sampai 3 lulus. Lu harus mencentang "saya sudah cek" sebelum tombol aktif.

Aturan keras:
- Push hanya untuk **branch kerja yang sedang dipakai di task itu**. Tidak pernah ke branch dasar.
- **Tidak ada force push.** Kalau remote menolak, Cockpit berhenti dan memberi tahu lu.
- Setiap push dicatat di audit log.

### 8b. Branch dasar per repo

- Setiap repo punya **branch dasar** yang dipakai untuk pull dan sebagai titik awal branch baru.
- Nilai awal bisa dideteksi (`main`, `master`, atau `dev`), lalu **lu pilih sekali dan diingat** untuk repo itu.
- Contoh: `web-daily` pakai `dev`, `approval-service` pakai `master`. Pilihan ini disimpan, jadi lu tidak perlu memilih lagi setiap kali.

---

## 9. Yang sudah diketahui tentang sistem luar

- Sistem luar **hanya meminta solusi** (teks) **dan minimal satu lampiran**.
- Tidak ada kolom lain yang wajib, jadi format evidence di bagian 6 cukup menghasilkan:
  1. **Teks solusi** siap salin (dari `ringkasan.md`).
  2. **Minimal satu lampiran**: `test-case` (xlsx atau CSV) yang sudah dibuat dari bagian 6. Ini lampiran wajib pertama.
- Lampiran tambahan (log, diff, screenshot) opsional.

### Yang masih perlu lu pastikan
- Format lampiran yang diterima sistem luar: xlsx, CSV, PDF, atau apa saja? Kalau tidak tahu, xlsx paling aman.
- Batas ukuran lampiran, kalau ada.

---

## 10. Test case di Cockpit dan laporan akhir task

Keputusan baru: test case dikerjakan **di dalam Cockpit**, bukan di file terpisah. Lampiran untuk sistem luar dihasilkan dari situ, jadi tidak ada data yang diketik dua kali.

### 10a. Test case
- Dibuat dari rencana (tahap Planning) lewat tombol **Buat test case**. Claude mengusulkan daftar, lu edit dan setujui.
- Setiap test case punya: No, skenario, langkah, data, hasil yang diharapkan, hasil aktual, status (LULUS / GAGAL / BELUM), catatan, dan **bukti** (teks atau tautan file).
- Lu menjalankan test di luar, lalu mengisi hasil aktual dan status di Cockpit. Claude bisa membantu membaca log, tapi status tetap lu yang tentukan.
- Test case yang GAGAL wajib punya catatan, dan task tidak bisa masuk tahap Siap submit selama masih ada yang GAGAL atau BELUM (kecuali lu tandai alasannya).

### 10b. Laporan akhir task
Laporan dibuat otomatis dari riwayat task, dan bisa dibuka kapan saja (bukan cuma saat selesai). Isinya:

1. **Identitas**: referensi, deskripsi asli, tanggal mulai, tanggal submit.
2. **Solusi**: v1 (dari agent), versi akhir, dan diff di antara keduanya.
3. **Repo dan branch**: per repo, branch dasar, branch kerja, commit yang dibuat, dan status push.
4. **Riwayat langkah**: urutan tahap dengan tanggal, termasuk audit yang dijalankan dan dokumen harness yang diperbarui.
5. **Test case**: ringkasan jumlah LULUS, GAGAL, BELUM, dan daftar test yang GAGAL beserta catatannya.
6. **Run agent**: prompt dan ringkasan hasilnya.
7. **Lampiran**: file test case (xlsx atau CSV) dan bukti lain yang ditautkan.

Dari laporan ini, dua output untuk sistem luar dibuat otomatis:
- **Teks solusi** siap salin.
- **Lampiran test case** (minimal satu, sesuai bagian 9).

### 10c. Keputusan
- **Laporan bisa diunduh.** Format unduhan (markdown, PDF, atau keduanya) belum dipilih; ditentukan saat tahap 6 (Evidence).
- **Tidak ada bagian catatan pribadi.** Semua isi laporan dianggap aman untuk dikirim ke sistem luar, jadi tidak perlu pemisahan.

---

## 11. Prompt solusi, bukti API, dan environment (catatan rencana)

### 11a. Prompt solusi (sudah dibuat, tahap awal)
- Disusun dari data Cockpit: repo terkait, branch, dependensi dari peta relasi, dan dokumen aturan repo (`AGENTS.md` / `CLAUDE.md`).
- Operator mengisi modul, fitur, kendala, dan bukti. Hasilnya bisa diedit lalu disalin.
- Struktur tetap: fakta yang diverifikasi, asumsi dan yang belum diketahui, lalu solusi awal. Agent diminta membuka lokasi yang diberikan dulu, dan dilarang menyebut hal yang tidak ada di konteks.
- Bukti yang berisi rahasia (Authorization, cookie, token, password) disensor sebelum masuk prompt.

### 11b. Bukti API dari Cockpit (belum dibuat)
- Operator memilih endpoint dari harness, mengisi body, lalu menekan **Jalankan**. Request dan response disimpan sebagai bukti dengan cap waktu.
- Request hanya boleh ke service lokal yang terdaftar.
- **Perbandingan lingkungan:** bukti yang sama bisa dijalankan terhadap lingkungan yang berbeda (misalnya prod dan lokal), lalu hasilnya dibandingkan. Ini untuk memastikan apakah masalah di prod juga terjadi di lokal.

### 11c. Environment (belum dibuat, perlu dibahas)
- Setiap service dan repo bisa punya beberapa lingkungan: **prod**, **staging** (belum ada), dan **lokal/sandbox**.
- Cockpit perlu tahu lingkungan mana yang sedang dipakai, dan bukti API harus mencatat lingkungan asalnya.
- Pertanyaan terbuka: bagaimana alamat tiap lingkungan disimpan (di harness atau di pengaturan), dan apakah pindah lingkungan cukup mengganti alamat dasar saja.

---

## 12. Buat repo (lokal dan GitHub)

### 12a. Keputusan
- **GitHub** sebagai remote utama.
- **`gh` CLI** untuk autentikasi dan pembuatan repo. Cockpit tidak menyimpan token sendiri. Prasyarat: `gh` terpasang dan sudah login (`gh auth login`).
- **Scaffold lengkap** untuk repo baru: `AGENTS.md`, `README.md`, dan `.gitignore`. Harness dokumen sudah ada sejak hari pertama.

### 12b. Tiga kasus
1. **Sudah ada di GitHub, belum di mesin:** clone ke folder di dalam root workspace, lalu daftarkan.
2. **Sudah ada di mesin, belum terdaftar:** daftarkan saja.
3. **Belum ada sama sekali:** (a) buat folder dan `git init` lokal dengan scaffold; (b) buat repo di GitHub, **hanya dengan konfirmasi eksplisit** (nama, owner, visibilitas, default private); (c) commit awal dan push, mengikuti pengecekan kesiapan push (bagian 8a).

### 12c. Pintu masuk
- **Global** (halaman Repositories): untuk proyek yang tidak terkait task.
- **Dari task**: repo rencana punya tombol **Buat repo**. Setelah berhasil, entri rencana otomatis tertaut ke repo asli.

### 12d. Aturan
- Folder repo baru harus berada di dalam root workspace.
- Nama divalidasi (huruf kecil, tanda hubung), lalu dicek bentrok di folder lokal dan di GitHub sebelum membuat apa pun.
- Tidak ada langkah yang keluar dari mesin tanpa klik lu sendiri.
- Jenis pembuatan lain (sandbox dan sebagainya) belum didesain. Disisakan sebagai wadah yang bisa ditambah nanti.

### 12e. Urutan
1. Daftarkan repo yang sudah ada di mesin, dan clone dari URL GitHub.
2. Buat repo lokal baru dengan scaffold, dari Repositories dan dari repo rencana di task.
3. Buat repo di GitHub dengan konfirmasi, dan push awal.

### 12f. Prasyarat
- Pasang `gh` (`winget install GitHub.cli`), lalu `gh auth login`. Saat ini `gh` belum terpasang di mesin.

---

## 13. Constraints dan kesiapan repo (rencana)

### 13a. Form prompt: constraints (UI modern)
- Constraints diisi dengan **chip dan checkbox**, bukan textarea kosong.
- Tiga sumber, semuanya cuma saran yang harus dikonfirmasi:
  1. **Checklist umum**: tidak boleh ubah skema DB, kontrak API harus tetap, harus backward compatible, tidak menyentuh data production, ada batas waktu, di luar scope.
  2. **Dari fakta harness**: kalau repo atau modul yang terlibat punya konsumen lain di peta relasi, Cockpit menampilkan constraint yang bisa diverifikasi (misalnya "tabel X dipakai oleh repo Y").
  3. **Dari task sebelumnya** di modul yang sama, yang pernah dipakai.
- Setiap saran menampilkan asalnya. Free text tetap tersedia untuk yang belum tercakup.
- Gaya UI: kartu ringkas, chip, dan panel yang bisa dilipat. Tidak memakai form lama.

### 13b. Kesiapan repo (cek state, bukan aksi)
- Untuk setiap repo yang dipilih di task, Cockpit mengecek:
  1. **Branch dasar lokal vs remote**: sudah sejauh mana tertinggal (`behind`) dan apakah ada perubahan lokal yang belum di-push (`ahead`). Remote dicek dengan `git fetch` (hanya mengambil info, tidak mengubah working tree).
  2. **Dokumen harness**: apakah `AGENTS.md`, `INDEX.md`, dan dokumen modulnya masih sesuai. Ada dua sinyal: temuan Doc Check, dan kode di modul yang berubah setelah dokumen terakhir diperbarui.
- Hasilnya ditampilkan sebagai status per repo (misalnya "main tertinggal 3 commit", "dokumen modul X mungkin sudah tidak sesuai"). Cockpit tidak pull otomatis. Pull tetap lewat tombol, sesuai bagian 8a.
- Pengecekan dijalankan saat repo dipilih, dan bisa di-refresh manual.

### 13c. Catatan
- `git fetch` butuh jaringan dan login GitHub yang sudah ada di mesin (`gh`).
- Pengecekan remote tidak boleh mengubah branch kerja atau working tree.

