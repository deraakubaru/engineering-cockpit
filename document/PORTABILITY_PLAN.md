# Rencana: Cockpit untuk Orang Lain (Portability dan Onboarding)

Written for: lu sendiri, dan agent yang nanti mengerjakan bagian ini.

Status: **draft untuk direview.** Belum ada kode untuk dokumen ini.

---

## 1. Tujuan

Orang lain bisa pakai Cockpit di device mereka. Mereka mendaftarkan workspace sendiri, memilih repo sendiri, dan memakai fitur yang sama, tanpa bergantung pada setup mesin ini.

## 2. Yang masih terikat ke mesin ini (harus dihapus)

| Hal | Di mana | Yang dibutuhkan |
|---|---|---|
| Path `C:/laragon/www` sebagai fallback | `unified_classifier.py` (beberapa tempat) | Path diambil dari root workspace milik user |
| Path `claude.exe` dari extension VS Code | Dokumentasi dan `COCKPIT_AGENT_COMMAND` | Deteksi otomatis, lalu isian di pengaturan |
| Dialog pilih folder PowerShell (Windows) | `folder_picker.py` | Adapter per OS (Windows, macOS, Linux) |
| Layanan Laragon (MySQL 3306, Redis 6379, PHP) | Runtime dan discovery | Service dikenali dari konfigurasi user, bukan dari nama tetap |
| Sandbox gateway 8090 | Discovery dan runtime | Sama: dari konfigurasi |
| Data di `.cockpit_data` dalam folder project | `config.py` | Folder data per user (misalnya di folder user), supaya tidak ikut repo |

## 3. Onboarding user baru

1. **Cek prasyarat.** Cockpit memeriksa git, gh, agent CLI, dan toolchain (node, php, python), lalu menampilkan apa yang kurang beserta cara memasangnya.
2. **Daftarkan workspace pertama.** Pilih folder root lewat dialog. Cockpit menemukan repo di dalamnya.
3. **Tetapkan layer tiap repo.** Saran dari sinyal proyek, lalu user mengonfirmasi.
4. **Login GitHub** lewat `gh` yang sudah ada di mesin user. Cockpit tidak menyimpan token.
5. **Operator key** dibuat per device.

## 4. Aturan yang tidak berubah

- Data tetap lokal di device user. Tidak ada server bersama.
- Cockpit tidak mengubah git secara otomatis. Semua aksi git tetap lewat tombol.
- Setiap aksi yang mengubah state tercatat di audit log.

## 5. Urutan

1. Hilangkan path tetap dan pindahkan data ke folder user.
2. Pemeriksaan prasyarat dan deteksi agent CLI.
3. Adapter dialog folder per OS.
4. Wizard onboarding.
5. Uji dengan user kedua di device lain.

## 6. Pertanyaan terbuka

- Target OS pertama setelah Windows: macOS, Linux, atau keduanya?
- Apakah user kedua mendaftar ke GitHub yang sama, atau akun lain?
