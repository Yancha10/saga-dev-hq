"""Gemini (vía Antigravity CLI, `agy`) para las subtareas de investigación y las consultas sueltas.

Solo con la sesión de Google de Dani (incluida en su suscripción), nunca con clave de API: se quitan
del entorno las variables de clave y no se usa si Antigravity está configurada con `modelProvider`
de API. Trabaja en modo `plan` (solo lectura) y devuelve el informe; HQ lo escribe donde toca.

Google pide uso moderado y personal del modo headless, así que hay un tope diario de llamadas
(HQ_GEMINI_MAX_DIA, 15 por defecto) contado en ~/.saga-hq/gemini-uso.json.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import shutil
from pathlib import Path

from . import guard

MAX_DIA = 15
KEY_VARS = ("GEMINI_API_KEY", "GOOGLE_API_KEY", "GOOGLE_GENAI_API_KEY", "GOOGLE_APPLICATION_CREDENTIALS")

PROMPT = """Eres el investigador de Jarvis (Saga Dev HQ). Responde en español de España.
No modifiques ningún archivo: solo lee el repositorio y busca en la web si hace falta.

Objetivo general: {goal}
Investigación pedida ({id}): {title}

Entrega un informe en Markdown, claro y accionable: conclusión primero, después el detalle, y al final
una sección «Fuentes» con los enlaces que hayas usado. Si algo no está claro, dilo.
"""

ASK_PROMPT = """Eres el investigador de Jarvis (Saga Dev HQ). Responde en español de España, breve y
directo: conclusión primero, luego lo justo de detalle y, si buscas en la web, una sección «Fuentes».
No modifiques ningún archivo.

Pregunta de Dani: {q}
"""


def _hq_home(home: Path, env: dict) -> Path:
    return Path(env.get("HQ_HOME") or home / ".saga-hq")


def _limit(env: dict) -> int:
    try:
        return int(env.get("HQ_GEMINI_MAX_DIA", MAX_DIA))
    except ValueError:
        return MAX_DIA


def _usage(home: Path, env: dict) -> tuple[Path, dict]:
    path = _hq_home(home, env) / "gemini-uso.json"
    try:
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        data = {}
    return path, data


def used_today(home: Path, env: dict) -> int:
    _, data = _usage(home, env)
    return int(data.get(dt.date.today().isoformat(), 0))


def _count(home: Path, env: dict) -> None:
    path, data = _usage(home, env)
    today = dt.date.today().isoformat()
    data = {k: v for k, v in data.items() if k >= (dt.date.today() - dt.timedelta(days=14)).isoformat()}
    data[today] = int(data.get(today, 0)) + 1
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))


def clean_env(env: dict) -> dict:
    return {k: v for k, v in env.items() if k not in KEY_VARS}


def available(home: Path, env: dict) -> tuple[bool, str]:
    exe = shutil.which("agy", path=env.get("PATH")) or (
        str(home / ".local/bin/agy") if (home / ".local/bin/agy").exists() else None)
    if not exe:
        return False, "Antigravity (agy) no está instalada"
    try:
        settings = json.loads((home / ".gemini" / "antigravity-cli" / "settings.json").read_text())
    except (OSError, json.JSONDecodeError):
        settings = {}
    if settings.get("modelProvider"):
        return False, f"Antigravity está configurada con {settings['modelProvider']} (API); Jarvis solo la usa con tu sesión de Google"
    if used_today(home, env) >= _limit(env):
        return False, f"Gemini ya ha hecho {_limit(env)} consultas hoy (tope diario)"
    return True, exe


def target_file(st: dict) -> str:
    for f in st.get("files", []):
        if f.lower().endswith((".md", ".markdown", ".txt")):
            return f
    return f"docs/investigacion/{st['id']}.md"


def _call(exe: str, prompt: str, cwd: Path, env: dict, log: Path, timeout: int) -> tuple[dict, str]:
    home = Path(env.get("HOME", Path.home()))
    _count(home, env)
    cmd = [exe, "--mode", "plan", "--output-format", "json", "--print-timeout", f"{timeout}s", "-p", prompt]
    log.parent.mkdir(parents=True, exist_ok=True)
    r = guard.run(cmd, cwd, clean_env(env), timeout + 30, log)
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
    return r, text


def run(exe: str, goal: str, st: dict, wt: Path, env: dict, log: Path, timeout: int = 900) -> dict:
    prompt = PROMPT.format(goal=goal, id=st["id"], title=st.get("title") or "")
    r, text = _call(exe, prompt, wt, env, log, timeout)
    if r["timed_out"]:
        return {"ok": False, "detail": "Gemini tardó demasiado"}
    if r["exit"] != 0 or not text.strip():
        return {"ok": False, "detail": f"Gemini no devolvió informe (exit {r['exit']})"}
    dest = wt / target_file(st)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(text.strip() + "\n\n_Investigación hecha por Gemini para Jarvis._\n", encoding="utf-8")
    return {"ok": True, "file": str(dest.relative_to(wt))}


def ask(question: str, cwd: Path, env: dict, hq_home: Path, timeout: int = 600) -> tuple[bool, str]:
    """Consulta suelta (`jarvis gemini "…"`): devuelve (ok, texto o motivo)."""
    home = Path(env.get("HOME", Path.home()))
    ok, exe = available(home, env)
    if not ok:
        return False, exe
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    log = hq_home / "gemini" / f"{stamp}.json"
    r, text = _call(exe, ASK_PROMPT.format(q=question), cwd, env, log, timeout)
    if r["timed_out"]:
        return False, "Gemini tardó demasiado"
    if r["exit"] != 0 or not text.strip():
        return False, f"Gemini no respondió (exit {r['exit']}); mira {log}"
    return True, text.strip()
