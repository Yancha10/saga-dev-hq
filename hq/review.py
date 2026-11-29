"""Revisión con `claude -p` en solo lectura. Devuelve un veredicto estructurado."""
from __future__ import annotations

import json
from pathlib import Path

from . import guard

SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"enum": ["approve", "changes", "block"]},
        "summary": {"type": "string"},
        "findings": {"type": "array", "items": {"type": "object", "properties": {
            "severity": {"enum": ["high", "medium", "low"]},
            "file": {"type": "string"}, "line": {"type": "integer"}, "summary": {"type": "string"}}}},
    },
    "required": ["verdict", "summary", "findings"],
}

PROMPT = """Eres el revisor de Saga Dev HQ. Revisa SOLO el cambio descrito abajo. Puedes leer archivos del
repositorio si lo necesitas, pero no puedes modificar nada.

Responde ÚNICAMENTE con un objeto JSON, sin texto alrededor, con esta forma:
{"verdict": "approve" | "changes" | "block", "summary": "<una frase en español>",
 "findings": [{"severity": "high"|"medium"|"low", "file": "<ruta>", "line": <n>, "summary": "<en español>"}]}

- approve: se puede fusionar tal cual (puede haber hallazgos low).
- changes: hay algo que corregir antes de fusionar.
- block: riesgo serio (seguridad, pérdida de datos, rompe producción).

"""

READ_ONLY = "Read,Grep,Glob"
DENY = "Bash,Edit,Write,MultiEdit,NotebookEdit,WebFetch,WebSearch,Task"


def command(claude: str, model: str, effort: str | None = None) -> list[str]:
    cmd = [claude, "-p", "--output-format", "json", "--model", model,
           "--allowedTools", READ_ONLY, "--disallowedTools", DENY, "--permission-mode", "default"]
    if effort:
        cmd += ["--effort", effort]
    return cmd


def parse(raw: str) -> dict:
    """Saca el veredicto de la salida JSON de claude -p (campo `result`)."""
    outer = None
    for line in [raw] + raw.splitlines()[::-1]:  # stderr puede colarse en el log: busca la línea JSON
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            outer = json.loads(line)
            break
        except json.JSONDecodeError:
            continue
    if outer is None:
        outer = {"result": raw}
    if isinstance(outer, dict) and outer.get("is_error"):
        return {"verdict": "error", "summary": str(outer.get("result", "error de claude"))[:300], "findings": []}
    text = outer.get("result", "") if isinstance(outer, dict) else str(outer)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        return {"verdict": "error", "summary": "la revisión no devolvió JSON", "findings": []}
    try:
        v = json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        return {"verdict": "error", "summary": "JSON de revisión ilegible", "findings": []}
    if v.get("verdict") not in ("approve", "changes", "block"):
        return {"verdict": "error", "summary": "veredicto desconocido", "findings": []}
    v.setdefault("findings", [])
    v.setdefault("summary", "")
    return v


def run(claude: str, model: str, pack_text: str, wt: Path, env: dict, log: Path, timeout: int = 600) -> dict:
    r = guard.run(command(claude, model), wt, env, timeout, log, stdin=PROMPT + pack_text)
    if r["timed_out"]:
        return {"verdict": "error", "summary": "la revisión superó el tiempo", "findings": [], "seconds": r["seconds"]}
    raw = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
    v = parse(raw)
    v["seconds"] = r["seconds"]
    v["model"] = model
    return v
