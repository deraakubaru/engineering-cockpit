# Referensi

Written for: lu sendiri, dan agent yang nanti mengerjakan bagian ini.

---

## mission-control (builderz-labs)

- Repo: https://github.com/builderz-labs/mission-control
- Lisensi: MIT. Ide dan pola boleh dipakai dengan atribusi.
- Status: alpha. API, skema, dan konfigurasi bisa berubah antar rilis.
- Stack: TypeScript, Next.js, SQLite. Bahasa: TypeScript 4,8 juta baris, JavaScript, Shell, CSS, PowerShell, Python.

### Yang dipelajari
- Gerbang review dengan bukti (completion receipt, Aegis quality gate).
- Registry agent, antrean task, dan kontrak REST yang punya OpenAPI.
- Server MCP dan CLI. Agent bisa memanggil Cockpit langsung.
- Pola repo: `AGENTS.md`, `CLAUDE.md`, dan folder `skills`.

### Yang tidak diambil
- Orkestrasi runtime dan heartbeat. Itu di luar fokus Cockpit.
- Stack TypeScript untuk backend. Lihat STACK_PLAN bagian 4.
- Model multi-tenant. Cockpit untuk satu operator per mesin.

### Cara pakai
- Lihat fitur dan kontraknya saat merancang MCP dan API.
- Jangan menyalin kode. Cukup pola dan keputusan desain, dengan atribusi bila dipakai.
