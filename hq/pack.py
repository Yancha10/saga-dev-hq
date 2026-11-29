"""hq-pack: el traspaso mínimo a Claude (spec: "Contexto mínimo en los traspasos").

Objetivo, diff, salida de checks, riesgos y 2-3 preguntas. Sin secretos y con tope de tamaño
(≈2.000 tokens ≈ 8.000 caracteres por defecto). Si no cabe, se recorta el diff y se avisa.
"""
from __future__ import annotations

import re

DEFAULT_CAP = 8000
EXIT_TOO_BIG = 5

SECRET_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"AIza[0-9A-Za-z_\-]{30,}"),
    re.compile(r"xox[baprs]-[A-Za-z0-9\-]{10,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"(?i)\b(api[_-]?key|secret|token|password|passwd)\b(\s*[:=]\s*)['\"]?[^\s'\"]{8,}"),
]
SKIP_FILES = re.compile(r"(^|/)(\.env(\..*)?|.*\.pem|.*\.key|.*\.p12|id_[a-z0-9_]+)$")


def redact(text: str) -> tuple[str, int]:
    n = 0
    for pat in SECRET_PATTERNS:
        def sub(m):
            nonlocal n
            n += 1
            if m.lastindex and m.lastindex >= 2:
                return f"{m.group(1)}{m.group(2)}[REDACTADO]"
            return "[REDACTADO]"
        text = pat.sub(sub, text)
    return text, n


def strip_secret_files(diff: str) -> tuple[str, list[str]]:
    """Quita del diff los bloques de archivos que nunca deben salir (.env, llaves...)."""
    out, dropped, skip = [], [], False
    for line in diff.splitlines(keepends=True):
        if line.startswith("diff --git "):
            path = line.split(" b/", 1)[-1].strip()
            skip = bool(SKIP_FILES.search(path))
            if skip:
                dropped.append(path)
        if not skip:
            out.append(line)
    return "".join(out), dropped


def build(goal: str, subtask: dict, diff: str, checks: list[dict], questions: list[str],
          cap: int = DEFAULT_CAP) -> dict:
    diff, dropped = strip_secret_files(diff)
    head = [
        f"# Revisión: {subtask['id']} — {subtask.get('title') or subtask['class']}",
        "",
        f"**Objetivo de la tarea:** {goal}",
        f"**Clase y riesgo:** {subtask['class']}, riesgo {subtask['risk']}",
    ]
    if subtask.get("sensitive"):
        head.append(f"**Zonas sensibles:** {', '.join(subtask['sensitive'])}")
    head += ["", "## Checks"]
    for c in checks:
        line = f"- {c['name']}: {c['state']} ({c['detail']})"
        head.append(line)
        if c.get("tail"):
            head += ["```", c["tail"][-600:], "```"]
    shots = [sh for c in checks for sh in c.get("shots", [])]
    if shots:
        head.append("- capturas de la interfaz (ábrelas con Read y revisa que se vea bien): " + ", ".join(shots))
    if dropped:
        head.append(f"- archivos omitidos por seguridad: {', '.join(dropped)}")
    tail = ["", "## Preguntas"] + [f"{i}. {q}" for i, q in enumerate(questions, 1)]
    fixed = "\n".join(head + tail)
    room = cap - len(fixed) - 40
    truncated = False
    if room < 500:
        return {"text": fixed, "chars": len(fixed), "truncated": True, "redactions": 0, "exit": EXIT_TOO_BIG}
    if len(diff) > room:
        diff = diff[:room] + "\n[... diff recortado: lee el resto en el repo si lo necesitas ...]\n"
        truncated = True
    text = "\n".join(head + ["", "## Diff", "```diff", diff.rstrip(), "```"] + tail) + "\n"
    text, n = redact(text)
    return {"text": text, "chars": len(text), "truncated": truncated, "redactions": n, "exit": 0}


def questions_for(subtask: dict) -> list[str]:
    qs = ["¿El cambio cumple el objetivo sin efectos colaterales fuera de los archivos previstos?"]
    if subtask["class"] in ("logic", "refactor", "infra"):
        qs.append("¿Hay casos límite o errores sin manejar que los tests no cubren?")
    if subtask["class"] == "ui":
        qs.append("¿Hay problemas de accesibilidad o estados de la interfaz sin cubrir?")
    if subtask.get("sensitive"):
        qs.append("¿El cambio en zonas sensibles introduce riesgos de seguridad o de despliegue?")
    else:
        qs.append("¿Algún riesgo de seguridad o de rendimiento evidente?")
    return qs[:3]
