# Rencana: Stack Cockpit

Written for: lu sendiri sebagai pemilik, dan agent yang nanti mengerjakan bagian ini.

Status: **draft untuk direview.** Keputusan di sini belum diterapkan ke kode.

---

## 1. Prinsip

- Sistemnya lokal, satu operator per mesin, dan harus menjalankan git, proses, dan agent CLI.
- Nanti dipakai orang lain di device mereka, jadi perlu lintas OS.
- Tidak melakukan rewrite besar tanpa alasan teknis yang kuat.

## 2. Yang tetap

| Lapisan | Pilihan | Alasan |
|---|---|---|
| Backend | Python, FastAPI, Pydantic | Sudah dipakai. Cocok untuk subprocess git dan agent |
| Database | SQLite (WAL) | Cukup untuk satu user per mesin |
| Migrasi | Alembic | Sudah dipakai |
| Frontend | React, Vite, TypeScript, Tailwind | Sudah dipakai |
| Git | CLI git, `gh` untuk GitHub | Tidak memakai binding libgit2 |

## 3. Yang ditambahkan

| Tambahan | Fungsi | Kapan |
|---|---|---|
| TanStack Query | Ambil dan cache data dari server, menggantikan `useState` + `useEffect` yang berulang | Sekarang |
| React Router | Navigasi per halaman, menggantikan state domain di App | Sekarang |
| Claude Agent SDK (Python) | Menjalankan agent dengan izin tool yang eksplisit dan hasil terstruktur, menggantikan `claude -p` dengan flag tebakan | Saat runner agent dibuat |
| MCP server (SDK MCP Python) | Claude bisa mengambil task dan scope dari Cockpit langsung | Setelah runner |
| Playwright | Tes end-to-end | Sebelum dipakai orang lain |
| Tauri | Bungkus desktop: dialog folder, akses file, proses, lintas OS. Backend jalan sebagai sidecar | Sebelum dipakai orang lain |

## 4. Yang tidak dilakukan sekarang

- **Rewrite backend ke TypeScript** (Fastify atau Hono, Drizzle). Cocok dengan mission-control dan SDK TypeScript, tapi biayanya besar dan tidak ada masalah teknis yang mendesak untuk itu. Bisa dibahas lagi kalau alasannya berubah.

## 5. Urutan

1. Refactor App: pindah state domain ke React Router dan halaman masing-masing.
2. TanStack Query.
3. Claude Agent SDK untuk runner agent.
4. MCP server dari Cockpit.
5. Tes end-to-end.
6. Tauri, sebelum dipakai orang lain.

## 6. Keputusan

- **Refactor App dulu.** State domain di App dipindah ke router dan halaman masing-masing sebelum TanStack Query masuk. Supaya query baru tidak ditulis di atas struktur yang sama.
- **Referensi:** [builderz-labs/mission-control](https://github.com/builderz-labs/mission-control) (MIT, alpha). Dipakai untuk membandingkan pola task, review, MCP, dan CLI. Lihat [document/REFERENCES.md](REFERENCES.md).

## 7. Pertanyaan terbuka

- Target OS pertama setelah Windows untuk Tauri: macOS, Linux, atau keduanya?
