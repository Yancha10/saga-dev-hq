"""hq doctor: diagnóstico de solo lectura (Fase 0 reutilizable).

Solo ejecuta comandos de versión/ayuda/estado de sesión. Nunca llama a un modelo, nunca
escribe fuera de una carpeta temporal propia y nunca muestra valores de secretos.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from . import billing
from .skills import build_index

QUOTA_METHODS = ("account/rateLimits/read", "account/rateLimits/updated", "account/read")
SECRET_RE = re.compile(r"(sk-|gh[pousr]_|github_pat_|AIza|eyJ)[A-Za-z0-9._-]{6,}")


def _run(cmd: list[str], timeout: int = 15) -> tuple[int, str]:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as e:
        return 127, str(e)
    return r.returncode, SECRET_RE.sub(lambda m: m.group(1) + "…", (r.stdout + r.stderr).strip())


def _check(name: str, state: str, detail: str) -> dict:
    return {"check": name, "state": state, "detail": detail}


def run(home: Path | None = None) -> list[dict]:
    home = Path(home or Path.home())
    out: list[dict] = []

    ok_py = sys.version_info >= (3, 11)
    out.append(_check("python", "ok" if ok_py else "fail", sys.version.split()[0] + ("" if ok_py else " (HQ necesita 3.11+)")))

    for tool, args in (("codex", ["--version"]), ("claude", ["--version"]), ("git", ["--version"]),
                       ("gh", ["--version"]), ("sqlite3", ["--version"])):
        path = shutil.which(tool)
        if not path:
            out.append(_check(tool, "fail" if tool in ("codex", "claude", "git") else "warn", "no instalado"))
            continue
        _, text = _run([tool, *args])
        out.append(_check(tool, "ok", text.splitlines()[0] if text else path))

    if shutil.which("codex"):
        _, h = _run(["codex", "exec", "--help"])
        missing = [f for f in ("--json", "--output-schema", "--sandbox") if f not in h]
        out.append(_check("codex exec", "fail" if missing else "ok",
                          "faltan " + ", ".join(missing) if missing else "--json, --output-schema y --sandbox disponibles"))
        with tempfile.TemporaryDirectory(prefix="hq-doctor-") as tmp:
            code, _ = _run(["codex", "app-server", "generate-json-schema", "--out", tmp], timeout=30)
            blob = "".join(p.read_text(errors="ignore") for p in Path(tmp).rglob("*") if p.is_file()) if code == 0 else ""
        if blob:
            missing = [m for m in QUOTA_METHODS if f'"{m}"' not in blob]
            out.append(_check("codex cuotas (App Server)", "warn" if missing else "ok",
                              "faltan " + ", ".join(missing) if missing else "métodos de cuota presentes en el schema"))
        else:
            out.append(_check("codex cuotas (App Server)", "warn", "no se pudo generar el schema offline"))
        _, login = _run(["codex", "login", "status"])
        out.append(_check("codex login", "ok" if "ChatGPT" in login else "fail",
                          "ChatGPT" if "ChatGPT" in login else "no es sesión de ChatGPT"))

    if shutil.which("claude"):
        _, auth = _run(["claude", "auth", "status"])
        try:
            method = json.loads(auth).get("authMethod", "?")
        except ValueError:
            method = "?"
        out.append(_check("claude login", "ok" if method == "claude.ai" else "fail", f"authMethod={method}"))

    if shutil.which("gh"):
        code, _ = _run(["gh", "auth", "status"])
        out.append(_check("gh login", "ok" if code == 0 else "warn",
                          "sesión iniciada" if code == 0 else "sin sesión: ejecuta gh auth login"))

    findings = billing.check(home=home)
    fails = billing.blocking(findings)
    out.append(_check("facturación", "fail" if fails else ("warn" if findings else "ok"),
                      "; ".join(f"{f['what']} en {f['where']}" for f in findings) or "sin vías de pago por API"))

    for rel in (".codex/AGENTS.md", ".claude/CLAUDE.md"):
        p = home / rel
        if p.is_file():
            digest = hashlib.sha256(p.read_bytes()).hexdigest()[:16]
            out.append(_check(f"~/{rel}", "ok", f"sha256:{digest}"))
        else:
            out.append(_check(f"~/{rel}", "warn", "no existe"))

    idx = build_index([home / ".agents/skills", home / ".claude/skills", home / ".codex/skills"])
    n = len(idx["skills"])
    out.append(_check("skills", "ok" if n else "warn", f"{n} instaladas"))
    if idx["divergent"]:
        out.append(_check("skills divergentes", "warn", ", ".join(idx["divergent"])))

    from .claude_statusline import status as sl_status
    sl = sl_status(home, Path(__file__).resolve().parent.parent)
    out.append(_check("status line de HQ", "ok" if sl == "instalada" else "warn", sl))

    free_gb = shutil.disk_usage(home).free / 1024**3
    out.append(_check("disco", "ok" if free_gb >= 20 else ("warn" if free_gb >= 10 else "fail"), f"{free_gb:.0f} GB libres"))
    return out


def render(checks: list[dict]) -> str:
    icon = {"ok": "✓", "warn": "!", "fail": "✗"}
    return "\n".join(f"{icon[c['state']]} {c['check']}: {c['detail']}" for c in checks)
