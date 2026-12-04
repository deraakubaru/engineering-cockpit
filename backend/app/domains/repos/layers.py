"""Layer of a repo: frontend, backend, shared, infra, or other. Suggested from project signals, confirmed by the operator."""
from __future__ import annotations

from typing import Any

LAYERS: tuple[str, ...] = ("frontend", "backend", "shared", "infra", "other")

_FRONTEND = {"React", "Vite", "Vue", "Angular", "Next.js", "Svelte"}
_BACKEND = {"Laravel", "FastAPI", "Django", "Flask", "Go / Gin", "Express", "NestJS", "Spring"}
_BACKEND_LANGS = {"PHP", "Go", "Python", "Java", "C#"}


def suggest_layer(signatures: dict[str, Any]) -> dict[str, str | None]:
    """Return {'layer': suggestion or None, 'reason': why}. 'mixed' means both sides are present; the operator decides."""
    frameworks = set(signatures.get("frameworks") or [])
    languages = set(signatures.get("languages") or [])
    front = bool(frameworks & _FRONTEND)
    back = bool(frameworks & _BACKEND) or bool(languages & _BACKEND_LANGS)
    if front and back:
        return {"layer": "mixed", "reason": "frontend and backend signals both present; choose one"}
    if front:
        return {"layer": "frontend", "reason": f"frontend framework: {', '.join(sorted(frameworks & _FRONTEND))}"}
    if back:
        return {"layer": "backend", "reason": "backend framework or language detected"}
    if languages and languages <= {"PowerShell"}:
        return {"layer": "infra", "reason": "only scripts detected"}
    return {"layer": None, "reason": "no clear signal; choose one"}


def validate_layer(value: str) -> str:
    if value not in LAYERS:
        raise ValueError(f"Layer must be one of: {', '.join(LAYERS)}")
    return value
