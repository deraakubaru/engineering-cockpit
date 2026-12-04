# Rencana: Lingkup Kerja Agent dan Standar Harness Engineering

Written for: lu sendiri sebagai pemilik, dan agent yang nanti mengerjakan bagian-bagian ini.

Status: **draft untuk direview.** Belum ada kode untuk dokumen ini.

---

## 1. Visi

Cockpit jadi tempat kerja agent yang punya **lingkup**: workspace, repo, modul, dan fitur. User nggak perlu mengulang konteks setiap kali kerja. Scope, aturan, constraint, dan keputusan terakhir disimpan di lingkup itu dan dikirim otomatis ke agent.

Yang user lakukan: pilih lingkup dan task, tinjau hasil agent, lalu putuskan.

Yang **tidak** dilakukan Cockpit sendiri: commit, push, merge, atau mengubah branch tanpa tombol user (sesuai amandemen di Blueprint v0.1).

## 2. Empat bagian

1. **Lingkup** (workspace → repo). Modul dan fitur ditunda (lihat bagian 6). Tiap lingkup menyimpan:
   - aturan repo (`AGENTS.md`, dokumen harness)
   - constraint yang berlaku terus
   - catatan jebakan (gotcha) dan keputusan terakhir
2. **Menjalankan agent dalam lingkup.** Prompt disusun otomatis dari lingkup + task. Agent dijalankan di folder repo yang relevan. Perubahan kode dikerjakan di worktree terpisah.
3. **Tinjau hasil.** User melihat diff per repo, hasil test, dan ringkasan agent, lalu accept atau reject.
4. **Memori lingkup.** Hasil tinjau (accept, reject, alasannya) masuk ke memori lingkup, supaya kesalahan yang sama tidak terulang.

## 3. Risiko yang harus dijaga

- **Memori basi.** Constraint dan aturan yang sudah tidak berlaku akan mengarahkan agent salah. Karena itu memori diberi tanggal dan sumber, dan cek kesiapan repo (bagian 13 di `TASK_WORKFLOW_PLAN.md`) ikut dipakai.
- **Ruang lingkup yang terlalu besar.** Prompt yang memuat terlalu banyak konteks lebih mahal dan lebih mudah halu. Lingkup kecil (fitur atau modul) lebih diutamakan dari workspace.
- **Halu agent.** Aturan menjawab dan pemeriksaan keberadaan file (dari rencana prompt) tetap berlaku.

## 4. Urutan

1. Standar harness engineering per repo (lihat dokumen `HARNESS_STANDARD.md`).
2. Sinkronisasi harness oleh agent, lewat tombol per repo atau per workspace.
3. Lingkup sebagai objek dengan memorinya sendiri.
4. Menjalankan agent dalam lingkup, dengan prompt otomatis.
5. Tinjau hasil dan memori lingkup.

## 6. Di luar lingkup sekarang

- Modul dan fitur sebagai lingkup. Ditunda sampai lingkup workspace dan repo sudah jalan.
- Pemetaan dokumen ke fitur tertentu.

## 5. Pertanyaan terbuka

- Memori lingkup disimpan di Cockpit saja, atau juga di file dalam repo (misalnya `AGENTS.md`) supaya agent lain juga bisa membacanya?
- Seberapa sering memori diverifikasi ulang: setiap kali repo di-pull, atau manual?
