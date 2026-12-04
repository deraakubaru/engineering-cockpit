"""Doc check (Tahap A): verify the checkable claims in a repo's agent-facing docs against the repo.

Only claims that can be verified mechanically are checked:
- file links and file paths in backticks  -> the file must exist (relative to the doc, then the repo root)
- "N Git repositories" counts              -> the number of Git repos directly under the repo's parent folder

Prose is never judged. A finding means "this doc says X, the folder says Y".
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

_DOC_KIND_LABEL = {"PATH_MISSING": "Broken path", "REPO_COUNT_MISMATCH": "Repo count"}


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60]


def build_doc_scopes(checks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One task scope per (folder, kind) so a doc problem can be claimed, prompted and dispatched like drift."""
    scopes: list[dict[str, Any]] = []
    for check in checks:
        label = check.get("label", "")
        by_kind: dict[str, list[dict[str, Any]]] = {}
        for f in check["findings"]:
            by_kind.setdefault(f["kind"], []).append(f)
        for kind, items in sorted(by_kind.items()):
            repo = None if label.startswith("workspace root") else label
            scopes.append({
                "scope_key": f"DOC:{kind}:{_slug(label)}",
                "domain": "DOC",
                "classification_code": kind,
                "findings_count": len(items),
                "resources": [repo] if repo else [],
                "samples": [
                    {"title": f"{_DOC_KIND_LABEL.get(kind, kind)}: {i['claim']} ({i['doc']}, line {i['line']})",
                     "resource": repo, "severity": "MEDIUM"}
                    for i in items[:5]
                ],
                "allowed_limitation_categories": [],
                "tables": [],
            })
    return scopes


DOC_FILES = ("AGENTS.md", "CLAUDE.md", "README.md", "INDEX.md", "docs/codebase/INDEX.md")
KNOWN_EXTENSIONS = (".md", ".py", ".ts", ".tsx", ".js", ".jsx", ".json", ".yml", ".yaml", ".toml", ".ps1", ".php", ".go", ".sql")
MAX_DOC_BYTES = 400_000

_LINK = re.compile(r"\[([^\]]*)\]\(([^)\s]+)\)")
_LINK_TEXT = re.compile(r"\[[^\]]*\]\([^)]*\)")
EXCLUDED_DIRS = {".git", "node_modules", "vendor", ".venv", "venv", "__pycache__", "dist", "build", "storage", ".pytest_cache"}
MAX_INDEXED_FILES = 300_000
_BACKTICK = re.compile(r"`([^`\s]+)`")
_PATHLIKE = re.compile(r"^[A-Za-z0-9_.\-/]+$")
_REPO_COUNT = re.compile(r"(\d+)\s+(?:independent\s+)?(?:Git\s+)?repositor(?:y|ies)", re.IGNORECASE)


def _is_repo(path: Path) -> bool:
    return path.is_dir() and (path / ".git").exists()


def _candidate_paths(text: str) -> list[tuple[int, str, bool]]:
    """(line_no, candidate, is_link). Fenced code blocks are skipped: their paths are examples."""
    out: list[tuple[int, str, bool]] = []
    in_fence = False
    for line_no, line in enumerate(text.splitlines(), start=1):
        if line.strip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        for m in _LINK.finditer(line):
            target = m.group(2).split("#", 1)[0]
            if target and not _is_external(target):
                out.append((line_no, target, True))
        # Text inside [..](..) is a label, not a path: `INDEX.md` as a link label must not be checked.
        for m in _BACKTICK.finditer(_LINK_TEXT.sub(" ", line)):
            token = m.group(1)
            if not token.startswith("/") and _PATHLIKE.match(token) and ("/" in token or token.endswith(KNOWN_EXTENSIONS)):
                out.append((line_no, token, False))
    return out


def _is_external(target: str) -> bool:
    return bool(re.match(r"^(https?:|file:|mailto:|#|[A-Za-z]:|/)", target))


def _file_index(folder: Path) -> dict[str, list[str]]:
    """basename -> relative posix paths of files with that name, for bare-name and partial-path matches."""
    index: dict[str, list[str]] = {}
    count = 0
    for dirpath, dirnames, filenames in os.walk(folder):
        dirnames[:] = [d for d in dirnames if d not in EXCLUDED_DIRS]
        for name in filenames:
            count += 1
            if count > MAX_INDEXED_FILES:
                return index
            rel = (Path(dirpath) / name).relative_to(folder).as_posix()
            index.setdefault(name, []).append(rel)
    return index


def _resolves(target: str, doc: Path, folder: Path, index: dict[str, list[str]]) -> bool:
    if (doc.parent / target).exists() or (folder / target).exists() or (folder.parent / target).exists():
        return True
    # Bare names and partial paths (e.g. "MODULE_MAP.md" or "pages/x.jsx" written relative to src/) match by suffix.
    basename = target.rsplit("/", 1)[-1]
    return any(p == target or p.endswith("/" + target) for p in index.get(basename, []))


def _check_paths(doc: Path, repo: Path, text: str, rel_doc: str, index: dict[str, list[str]]) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    seen: set[tuple[int, str]] = set()
    for line_no, candidate, is_link in _candidate_paths(text):
        # Backtick tokens without a known extension are often routes or commands; only flag them if they look like files.
        if not is_link and not candidate.endswith(KNOWN_EXTENSIONS):
            continue
        if (line_no, candidate) in seen:
            continue
        seen.add((line_no, candidate))
        target = candidate.rstrip("/")
        if _resolves(target, doc, repo, index):
            continue
        findings.append({
            "doc": rel_doc,
            "line": line_no,
            "kind": "PATH_MISSING",
            "claim": candidate,
            "expected": "file or folder exists",
            "actual": "not found relative to the doc or the repo root",
        })
    return findings


def _check_repo_count(folder: Path, text: str, rel_doc: str) -> list[dict[str, Any]]:
    """A doc in a folder that holds repos may claim how many repos there are. Count them."""
    findings: list[dict[str, Any]] = []
    actual = sum(1 for child in folder.iterdir() if _is_repo(child))
    for line_no, line in enumerate(text.splitlines(), start=1):
        for m in _REPO_COUNT.finditer(line):
            claimed = int(m.group(1))
            if claimed != actual:
                findings.append({
                    "doc": rel_doc,
                    "line": line_no,
                    "kind": "REPO_COUNT_MISMATCH",
                    "claim": m.group(0),
                    "expected": str(claimed),
                    "actual": f"{actual} Git repositories directly under {folder.name}",
                })
    return findings


def check_folder_docs(folder: Path) -> dict[str, Any]:
    """Check the agent-facing docs found in one folder (a repo root, or a folder that holds repos)."""
    folder = folder.resolve()
    findings: list[dict[str, Any]] = []
    checked: list[str] = []
    index = _file_index(folder)
    for name in DOC_FILES:
        doc = folder / name
        if not doc.is_file() or doc.stat().st_size > MAX_DOC_BYTES:
            continue
        checked.append(name)
        text = doc.read_text(encoding="utf-8", errors="replace").lstrip("﻿")
        findings += _check_paths(doc, folder, text, name, index)
        if name in ("AGENTS.md", "CLAUDE.md"):
            findings += _check_repo_count(folder, text, name)
    return {"folder": str(folder), "docs_checked": checked, "findings": findings}
