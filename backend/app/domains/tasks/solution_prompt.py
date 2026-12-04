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
    (re.compile(r"(?im)^(\s*(authorization|cookie|set-cookie|x-api-key|proxy-authorization)\s*:\s*).*$"), r"\1[REDACTED]"),
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-]+"), r"\1[REDACTED]"),
    (re.compile(r"(?i)((?:password|passwd|secret|token|api[_-]?key)\s*[=:]\s*)[^\s'\"&,;]+"), r"\1[REDACTED]"),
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
        return "(no evidence attached yet)"
    parts = []
    for i, ev in enumerate(items, start=1):
        body = redact(ev.text.strip())
        if len(body) > MAX_EVIDENCE_CHARS:
            body = body[:MAX_EVIDENCE_CHARS] + f"\n[truncated: {len(ev.text)} characters in total]"
        parts.append(f"### Evidence {i}: {ev.label.strip() or 'untitled'}\n```text\n{body}\n```")
    return "\n\n".join(parts)


def _repo_block(repos: list[RepoContext]) -> str:
    if not repos:
        return "(no repo selected yet; ask the operator to choose a repo before searching)"
    lines = []
    for r in repos:
        lines.append(f"- **{r.name}**")
        lines.append(f"  - folder: {r.path or 'unknown'}")
        lines.append(f"  - branch: {r.branch or 'unknown'}")
        if r.dependencies:
            lines.append(f"  - depends on: {', '.join(r.dependencies)}")
    return "\n".join(lines)


def _rules_block(repos: list[RepoContext]) -> str:
    chunks = []
    for r in repos:
        if r.rules_excerpt:
            chunks.append(f"### Rules for repo {r.name}\n{redact(r.rules_excerpt[:MAX_RULES_CHARS])}")
    return "\n\n".join(chunks) if chunks else "(no repo rules document)"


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
        f"- **{name}** (not in Cockpit yet; no folder or branch can be checked): {purpose or 'purpose not described'}"
        for name, purpose in (planned or [])
    )
    planned_block = planned_lines or "(no planned repos)"
    return f"""# Task
Reference: {reference or '-'}
Title: {title}

Original description from the external system (as-is, may be incomplete):
```text
{description.strip() or '(empty)'}
```

# Locations (from Cockpit; open these first before searching anywhere else)
{_repo_block(repos)}

Planned repos (not created yet; do not assume their contents):
{planned_block}
- Module: {module.strip() or '-'}
- Feature: {feature.strip() or '-'}

# Constraints
{constraints.strip() or '(no extra constraints recorded)'}

# Evidence
{_evidence_block(evidence)}

# Repo rules
{_rules_block(repos)}

# Answer rules
1. Open the files and routes named under Locations before concluding anything.
2. Every fact must cite a file and line, or the evidence number that supports it.
3. If the evidence is not enough, write "not enough evidence for ..." and say what evidence is needed.
4. Do not mention endpoints, tables, columns, or files that are not in this context or in the repo.
5. Do not modify any file. This is analysis and a proposal only.

# Answer format
## Verified facts
(each item: the fact + file:line or evidence number)

## Assumptions and unknowns
(each item marked ASSUMPTION, with how to verify it)

## Initial solution
- Files to change:
- Proposed change (brief):
- How to verify:
"""
