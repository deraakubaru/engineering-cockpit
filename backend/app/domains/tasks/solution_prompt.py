"""Prompt for an initial solution: built from the task, the repo context Cockpit already knows, and evidence.

The prompt is plain text the operator can edit before sending it anywhere. Its structure is fixed so that
facts, assumptions and unknowns stay separate, and the agent is told to open the given locations first.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

MAX_RULES_CHARS = 3000
MAX_EVIDENCE_CHARS = 8000

# Values that must never reach the agent or a saved prompt.
_SECRET_PATTERNS = [
    (re.compile(r"(?im)^(\s*(authorization|cookie|set-cookie|x-api-key|proxy-authorization)\s*:\s*).*$"), r"\1[DISENSOR]"),
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-]+"), r"\1[DISENSOR]"),
    (re.compile(r"(?i)((?:password|passwd|secret|token|api[_-]?key)\s*[=:]\s*)[^\s'\"&,;]+"), r"\1[DISENSOR]"),
]


def redact(text: str) -> str:
    for pattern, repl in _SECRET_PATTERNS:
        text = pattern.sub(repl, text)
    return text


@dataclass
class RepoContext:
    name: str
    path: str | None
    branch: str | None
    dependencies: list[str] = field(default_factory=list)
    rules_excerpt: str | None = None  # from AGENTS.md / CLAUDE.md, trimmed


@dataclass
class Evidence:
    label: str
    text: str


def _evidence_block(items: list[Evidence]) -> str:
    if not items:
        return "(belum ada bukti yang dilampirkan)"
    parts = []
    for i, ev in enumerate(items, start=1):
        body = redact(ev.text.strip())
        if len(body) > MAX_EVIDENCE_CHARS:
            body = body[:MAX_EVIDENCE_CHARS] + f"\n[dipotong: {len(ev.text)} karakter total]"
        parts.append(f"### Bukti {i}: {ev.label.strip() or 'tanpa judul'}\n```text\n{body}\n```")
    return "\n\n".join(parts)


def _repo_block(repos: list[RepoContext]) -> str:
    if not repos:
        return "(repo belum dipilih; minta operator menentukan repo sebelum mencari)"
    lines = []
    for r in repos:
        lines.append(f"- **{r.name}**")
        lines.append(f"  - folder: {r.path or 'tidak diketahui'}")
        lines.append(f"  - branch: {r.branch or 'tidak diketahui'}")
        if r.dependencies:
            lines.append(f"  - bergantung pada: {', '.join(r.dependencies)}")
    return "\n".join(lines)


def _rules_block(repos: list[RepoContext]) -> str:
    chunks = []
    for r in repos:
        if r.rules_excerpt:
            chunks.append(f"### Aturan repo {r.name}\n{redact(r.rules_excerpt[:MAX_RULES_CHARS])}")
    return "\n\n".join(chunks) if chunks else "(tidak ada dokumen aturan repo)"


def build_solution_prompt(
    *,
    reference: str | None,
    title: str,
    description: str,
    repos: list[RepoContext],
    module: str,
    feature: str,
    constraints: str,
    evidence: list[Evidence],
    planned: list[tuple[str, str]] | None = None,
) -> str:
    planned_lines = "\n".join(
        f"- **{name}** (belum ada di Cockpit; tidak ada folder atau branch yang bisa dicek): {purpose or 'tujuan belum dijelaskan'}"
        for name, purpose in (planned or [])
    )
    planned_block = planned_lines or "(tidak ada repo rencana)"
    return f"""# Tugas
Referensi: {reference or '-'}
Judul: {title}

Deskripsi asli dari sistem luar (apa adanya, bisa kurang lengkap):
```text
{description.strip() or '(kosong)'}
```

# Lokasi (dari Cockpit; buka ini dulu sebelum mencari di tempat lain)
{_repo_block(repos)}

Repo rencana (belum dibuat; jangan mengasumsikan isinya):
{planned_block}
- Modul: {module.strip() or '-'}
- Fitur: {feature.strip() or '-'}

# Kendala
{constraints.strip() or '(tidak ada kendala tambahan yang dicatat)'}

# Bukti
{_evidence_block(evidence)}

# Aturan repo
{_rules_block(repos)}

# Aturan menjawab
1. Buka file dan rute yang disebut di bagian Lokasi sebelum menyimpulkan apa pun.
2. Setiap fakta harus menyebut file dan baris, atau nomor bukti yang mendukungnya.
3. Jika bukti tidak cukup, tulis "tidak cukup bukti untuk ..." dan sebut bukti apa yang dibutuhkan.
4. Jangan menyebut endpoint, tabel, kolom, atau file yang tidak ada di konteks ini atau di repo.
5. Jangan mengubah file. Ini hanya analisis dan usulan.

# Format jawaban
## Fakta yang diverifikasi
(setiap butir: fakta + file:baris atau nomor bukti)

## Asumsi dan yang belum diketahui
(setiap butir ditandai ASUMSI, dan sebut cara memverifikasinya)

## Solusi awal
- File yang akan diubah:
- Perubahan yang diusulkan (ringkas):
- Cara memverifikasi:
"""
