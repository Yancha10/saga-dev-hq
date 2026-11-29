"""Lectura y validación de PLAN.md.

El plan es Markdown libre para personas, con un único bloque de código ```hq-plan en TOML:

    [task]
    goal = "Añadir modo oscuro a Saga Studio"
    profile = "auto"            # opcional

    [[subtask]]
    id = "s1"
    title = "Variables de color y conmutador"
    class = "ui"                # ui, logic, refactor, test, docs, research, video, infra
    risk = "low"                # low, medium, high (propuesta de Codex)
    files = ["src/theme.css", "src/Toggle.tsx"]
    skills = ["design-taste-frontend"]
    skills_reason = ""          # obligatorio si se piden más de 3 skills

hq-plan-check solo puede SUBIR el riesgo, nunca bajarlo.
"""
from __future__ import annotations

import hashlib
import re
import tomllib
from pathlib import Path

from . import RISKS
from .globs import match_any
from .policy import Policy

BLOCK_RE = re.compile(r"^```hq-plan[ \t]*\n(.*?)^```[ \t]*$", re.M | re.S)
ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")


class PlanError(ValueError):
    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


def _max_risk(a: str, b: str) -> str:
    return a if RISKS.index(a) >= RISKS.index(b) else b


def extract(text: str) -> dict:
    blocks = BLOCK_RE.findall(text)
    if len(blocks) != 1:
        raise PlanError([f"PLAN.md debe tener exactamente un bloque ```hq-plan (tiene {len(blocks)})"])
    try:
        return tomllib.loads(blocks[0])
    except tomllib.TOMLDecodeError as e:
        raise PlanError([f"el bloque hq-plan no es TOML válido: {e}"]) from e


def check(text: str, pol: Policy) -> dict:
    """Valida el plan y devuelve plan.json (dict). Lanza PlanError con todos los errores."""
    raw = extract(text)
    errors: list[str] = []
    task = raw.get("task")
    subtasks = raw.get("subtask")
    if not isinstance(task, dict) or not str(task.get("goal", "")).strip():
        errors.append("falta [task] con goal")
        task = task if isinstance(task, dict) else {}
    if not isinstance(subtasks, list) or not subtasks:
        errors.append("falta al menos un [[subtask]]")
        subtasks = []
    profile = task.get("profile")
    if profile is not None and profile not in pol.profiles.get("profiles", {}):
        errors.append(f"perfil desconocido: {profile}")

    classes = pol.routing["classes"]
    limit_files = int(pol.routing.get("limits", {}).get("files_for_medium", 15))
    seen: set[str] = set()
    out_subtasks = []
    for i, st in enumerate(subtasks, 1):
        where = f"subtarea {i}"
        if not isinstance(st, dict):
            errors.append(f"{where}: formato inválido")
            continue
        sid = str(st.get("id", ""))
        if not ID_RE.match(sid):
            errors.append(f"{where}: id inválido ({sid!r})")
        elif sid in seen:
            errors.append(f"{where}: id repetido ({sid})")
        seen.add(sid)
        cls = st.get("class")
        if cls not in classes:
            errors.append(f"{where}: class debe ser una de {', '.join(classes)}")
            continue
        declared = st.get("risk", "low")
        if declared not in RISKS:
            errors.append(f"{where}: risk debe ser low, medium o high")
            continue
        files = st.get("files", [])
        skills = st.get("skills", [])
        if not isinstance(files, list) or not all(isinstance(f, str) for f in files):
            errors.append(f"{where}: files debe ser una lista de rutas")
            continue
        if not isinstance(skills, list) or not all(isinstance(s, str) for s in skills):
            errors.append(f"{where}: skills debe ser una lista de nombres")
            continue

        risk = declared
        reasons: list[str] = []
        min_risk = classes[cls].get("min_risk", "low")
        if RISKS.index(min_risk) > RISKS.index(risk):
            risk = min_risk
            reasons.append(f"la clase {cls} tiene riesgo mínimo {min_risk}")
        if not files and RISKS.index(risk) < 1:
            risk = "medium"
            reasons.append("no declara archivos: alcance desconocido")
        if len(files) > limit_files and RISKS.index(risk) < 1:
            risk = "medium"
            reasons.append(f"más de {limit_files} archivos previstos")
        sensitive = sorted({
            rule["name"]
            for rule in pol.sensitive.get("rule", [])
            for f in files
            if match_any(f, rule.get("globs", []))
        })
        if sensitive:
            risk = "high"
            reasons.append("toca rutas sensibles: " + ", ".join(sensitive))

        out_subtasks.append({
            "id": sid,
            "title": str(st.get("title", "")),
            "class": cls,
            "risk_declared": declared,
            "risk": _max_risk(risk, declared),
            "risk_reasons": reasons,
            "sensitive": sensitive,
            "files": files,
            "skills": skills,
            "skills_reason": str(st.get("skills_reason", "")),
        })

    if errors:
        raise PlanError(errors)
    return {
        "schema": "hq.plan/1",
        "goal": str(task["goal"]).strip(),
        "profile": profile,
        "plan_hash": "sha256:" + hashlib.sha256(text.encode()).hexdigest()[:16],
        "subtasks": out_subtasks,
    }


def check_file(path: Path, pol: Policy) -> dict:
    return check(Path(path).read_text(encoding="utf-8"), pol)
