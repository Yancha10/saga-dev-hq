"""Índice compacto de skills instaladas: nombre -> descripción corta y huella."""
from __future__ import annotations

import hashlib
import re
import os
from pathlib import Path

DEFAULT_DIRS = ("~/.agents/skills", "~/.claude/skills", "~/.codex/skills")


def skill_dirs() -> list[Path]:
    env = os.environ.get("HQ_SKILL_DIRS")
    raw = env.split(os.pathsep) if env else list(DEFAULT_DIRS)
    return [Path(d).expanduser() for d in raw if d]


def _frontmatter(text: str) -> dict:
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end < 0:
        return {}
    out: dict[str, str] = {}
    key = None
    for line in text[3:end].splitlines():
        if not line.strip():
            continue
        if line[:1] in (" ", "\t") and key:
            out[key] = (out[key] + " " + line.strip()).strip()
            continue
        if ":" in line:
            key, _, val = line.partition(":")
            key = key.strip()
            val = val.strip()
            out[key] = "" if val in (">", ">-", "|", "|-") else val.strip("\"'")
    return out


def build_index(dirs: list[Path] | None = None) -> dict:
    """Devuelve {"skills": {name: {"description", "locations": {dir: sha}}}, "divergent": [...]}."""
    skills: dict[str, dict] = {}
    for d in dirs if dirs is not None else skill_dirs():
        if not d.is_dir():
            continue
        for sub in sorted(d.iterdir()):
            md = sub / "SKILL.md"
            if not md.is_file():
                continue
            text = md.read_text(encoding="utf-8", errors="ignore")
            fm = _frontmatter(text)
            name = fm.get("name") or sub.name
            entry = skills.setdefault(name, {"description": fm.get("description", "")[:160], "locations": {}})
            entry["locations"][str(d)] = hashlib.sha256(text.encode()).hexdigest()[:12]
            m = re.search(r"^\s*version:\s*['\"]?([\w.\-]+)", text[:text.find("\n---", 3)] if text.startswith("---") else "",
                          re.M)
            entry.setdefault("versions", {})[str(d)] = m.group(1) if m else None
    # Misma versión declarada en todas las copias = variantes por herramienta (p. ej. Codex y Claude), no divergencia.
    divergent = sorted(n for n, e in skills.items() if len(set(e["locations"].values())) > 1
                       and not (None not in e["versions"].values() and len(set(e["versions"].values())) == 1))
    return {"skills": skills, "divergent": divergent}
