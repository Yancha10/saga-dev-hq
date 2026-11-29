"""jarvis pide "…": de una petición en lenguaje natural a un PLAN.md validado.

Codex planifica en modo solo lectura (no toca el repo) y devuelve JSON con un esquema fijo
(--output-schema). HQ lo convierte en PLAN.md, lo valida con plan-check y, si hay errores,
se los devuelve a Codex una sola vez. El riesgo que proponga Codex solo puede subir: plan-check
lo eleva con señales objetivas, nunca lo baja.
"""
from __future__ import annotations

import json
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from . import envsafe, guard
from .plan import PlanError, check
from .policy import Policy

SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["goal", "summary", "subtasks", "questions"],
    "properties": {
        "goal": {"type": "string"},
        "summary": {"type": "string"},
        "questions": {"type": "array", "items": {"type": "string"}},
        "subtasks": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["id", "title", "class", "risk", "files", "skills", "skills_reason"],
                "properties": {
                    "id": {"type": "string"},
                    "title": {"type": "string"},
                    "class": {"type": "string",
                              "enum": ["ui", "logic", "refactor", "test", "docs", "research", "video", "infra"]},
                    "risk": {"type": "string", "enum": ["low", "medium", "high"]},
                    "files": {"type": "array", "items": {"type": "string"}},
                    "skills": {"type": "array", "items": {"type": "string"}},
                    "skills_reason": {"type": "string"},
                },
            },
        },
    },
}

PROMPT = """Eres el planificador de Jarvis (Saga Dev HQ). NO modifiques ningún archivo: solo lee el repositorio
y devuelve un plan en JSON con el esquema indicado.

Petición de Dani:
\"\"\"{request}\"\"\"

Reglas del plan:
- goal: una frase clara en español con el resultado esperado.
- summary: 2-4 frases en español con el enfoque y lo que NO se va a tocar.
- Divide en el mínimo de subtareas útiles (1 a 5). id: s1, s2… Cada una debe poder hacerse y comprobarse sola.
- title: máximo 8 palabras. Los detalles van en summary, no en el título.
- Pon los tests junto al código que prueban (misma subtarea), salvo que la petición sea solo de tests.
- class: ui, logic, refactor, test, docs, research, video o infra.
- risk: low (cambio pequeño y localizado), medium (lógica, varios archivos, comportamiento visible),
  high (datos, seguridad, despliegue, dependencias, CI, migraciones).
- files: rutas reales del repo (o nuevas, si hay que crearlas) que se van a tocar. Sé concreto.
- skills: solo nombres de esta lista y solo si aportan algo (máximo 3): {skills}
  Si no hace falta ninguna, lista vacía. skills_reason: por qué, o cadena vacía.
- questions: dudas que de verdad bloquean (vacío si no hay). No preguntes lo que puedas decidir tú.
- Si la petición toca CI, dependencias, secretos o despliegue, márcalo high y explícalo en summary.

Archivos del repo (recorte):
{files}
"""


class PlannerError(Exception):
    pass


def repo_files(repo: Path, limit: int = 400) -> str:
    r = subprocess.run(["git", "-C", str(repo), "ls-files"], capture_output=True, text=True)
    files = [f for f in r.stdout.splitlines() if not f.startswith((".hq/plans/", "node_modules/"))]
    extra = f"\n… y {len(files) - limit} más" if len(files) > limit else ""
    return "\n".join(files[:limit]) + extra


def _toml_str(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)


def render(plan: dict, request: str, profile: str | None) -> str:
    lines = [f"# Plan: {plan['goal']}", "", f"_Pedido a Jarvis el {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC:_ "
             f"«{request.strip()}»", "", plan["summary"].strip(), ""]
    if plan.get("questions"):
        lines += ["**Dudas abiertas:**"] + [f"- {q}" for q in plan["questions"]] + [""]
    lines += ["```hq-plan", "[task]", f"goal = {_toml_str(plan['goal'])}"]
    if profile:
        lines.append(f"profile = {_toml_str(profile)}")
    for st in plan["subtasks"]:
        lines += ["", "[[subtask]]",
                  f"id = {_toml_str(st['id'])}",
                  f"title = {_toml_str(st['title'])}",
                  f"class = {_toml_str(st['class'])}",
                  f"risk = {_toml_str(st['risk'])}",
                  "files = [" + ", ".join(_toml_str(f) for f in st["files"]) + "]",
                  "skills = [" + ", ".join(_toml_str(s) for s in st["skills"]) + "]",
                  f"skills_reason = {_toml_str(st.get('skills_reason', ''))}"]
    lines += ["```", ""]
    return "\n".join(lines)


def propose(request: str, repo: Path, pol: Policy, skills: list[str], codex: str = "codex",
            env: dict | None = None, timeout: int = 600, log_dir: Path | None = None, extra: str = "") -> dict:
    import os
    env = envsafe.clean_env(env if env is not None else dict(os.environ), {"GIT_TERMINAL_PROMPT": "0"})
    with tempfile.TemporaryDirectory() as d:
        schema = Path(d) / "schema.json"
        schema.write_text(json.dumps(SCHEMA))
        out = Path(d) / "plan.json"
        prompt = PROMPT.format(request=request, skills=", ".join(sorted(skills)) or "(ninguna)",
                               files=repo_files(repo)) + extra
        cmd = [codex, "exec", "-C", str(repo), "-s", "read-only", "--json", "--ephemeral",
               "--output-schema", str(schema), "-o", str(out),
               "-c", "approval_policy=\"never\"", "-c", "model_reasoning_effort=\"medium\"", "-"]
        log = (log_dir or Path(d)) / "planner.jsonl"
        r = guard.run(cmd, repo, env, timeout, log, stdin=prompt)
        if r["timed_out"]:
            raise PlannerError("Codex tardó demasiado en planificar")
        if not out.exists():
            raise PlannerError(f"Codex no devolvió plan (exit {r['exit']}): {r['tail'][-300:]}")
        try:
            return json.loads(out.read_text())
        except json.JSONDecodeError as e:
            raise PlannerError(f"plan ilegible: {e}") from e


def make_plan(request: str, repo: Path, pol: Policy, skills: list[str], profile: str | None = None,
              codex: str = "codex", env: dict | None = None, log_dir: Path | None = None) -> tuple[Path, dict]:
    """Devuelve (ruta del PLAN.md, plan validado). Un reintento si plan-check se queja."""
    extra = ""
    for attempt in (1, 2):
        proposal = propose(request, repo, pol, skills, codex, env, log_dir=log_dir, extra=extra)
        text = render(proposal, request, profile)
        try:
            plan = check(text, pol)
            break
        except PlanError as e:
            if attempt == 2:
                raise PlannerError("el plan no pasa la validación: " + "; ".join(e.errors)) from e
            extra = "\n\nTu plan anterior no pasó la validación por esto; corrígelo:\n- " + "\n- ".join(e.errors)
    from .run import slug
    path = repo / ".hq" / "plans" / f"{datetime.now():%Y%m%d-%H%M}-{slug(proposal['goal'])}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    plan["questions"] = proposal.get("questions", [])
    return path, plan
