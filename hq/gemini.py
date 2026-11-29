"""Gemini para las subtareas de investigación (clase `research`).

Solo con la sesión de Google de Dani (gratis/incluida), nunca con clave de API: si en el entorno o en
~/.gemini/settings.json hay otra forma de autenticarse, no se usa. Gemini trabaja en modo `plan`
(solo lectura) y devuelve el informe; HQ lo escribe en el archivo previsto de la subtarea.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from . import guard

PROMPT = """Eres el investigador de Jarvis (Saga Dev HQ). Responde en español de España.
No modifiques ningún archivo: solo lee el repositorio y busca en la web si hace falta.

Objetivo general: {goal}
Investigación pedida ({id}): {title}

Entrega un informe en Markdown, claro y accionable: conclusión primero, después el detalle, y al final
una sección «Fuentes» con los enlaces que hayas usado. Si algo no está claro, dilo.
"""


def available(home: Path, env: dict) -> tuple[bool, str]:
    exe = shutil.which("gemini", path=env.get("PATH"))
    if not exe:
        return False, "Gemini CLI no está instalada"
    if not (home / ".gemini" / "oauth_creds.json").exists():
        return False, "Gemini sin sesión de Google (ejecuta `gemini` una vez e inicia sesión)"
    try:
        settings = json.loads((home / ".gemini" / "settings.json").read_text())
    except (OSError, json.JSONDecodeError):
        settings = {}
    auth = (settings.get("security", {}).get("auth", {}) or {}).get("selectedType") or settings.get("selectedAuthType")
    if auth and auth != "oauth-personal":
        return False, f"Gemini está configurada con {auth}; Jarvis solo la usa con tu sesión de Google"
    return True, exe


def target_file(st: dict) -> str:
    for f in st.get("files", []):
        if f.lower().endswith((".md", ".markdown", ".txt")):
            return f
    return f"docs/investigacion/{st['id']}.md"


def run(exe: str, goal: str, st: dict, wt: Path, env: dict, log: Path, timeout: int = 900) -> dict:
    prompt = PROMPT.format(goal=goal, id=st["id"], title=st.get("title") or "")
    cmd = [exe, "--approval-mode", "plan", "--skip-trust", "-o", "json", "-p", prompt]
    r = guard.run(cmd, wt, env, timeout, log)
    if r["timed_out"]:
        return {"ok": False, "detail": "Gemini tardó demasiado"}
    raw = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
    text = ""
    for line in [raw] + raw.splitlines()[::-1]:
        line = line.strip()
        if line.startswith("{"):
            try:
                data = json.loads(line)
            except json.JSONDecodeError:
                continue
            text = data.get("response") or data.get("result") or ""
            if text:
                break
    if r["exit"] != 0 or not text.strip():
        return {"ok": False, "detail": f"Gemini no devolvió informe (exit {r['exit']})"}
    dest = wt / target_file(st)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(text.strip() + "\n\n_Investigación hecha por Gemini para Jarvis._\n", encoding="utf-8")
    return {"ok": True, "file": str(dest.relative_to(wt))}
