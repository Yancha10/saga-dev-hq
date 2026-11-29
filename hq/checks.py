"""Checks deterministas antes de cualquier revisión.

Cada repo dice cómo se ejecuta cada check en `.hq/checks.toml`:

    [checks]
    tests = "npm test --silent"
    lint = "npm run lint"
    types = "npx tsc --noEmit"

Un check pedido por la ruta que el repo no define queda como `missing`: no bloquea,
pero se avisa en el pack y en el resumen, para que sepas que nadie lo comprobó.
"""
from __future__ import annotations

import shlex
import tomllib
from pathlib import Path

from . import guard


def load(repo: Path) -> dict[str, str]:
    p = repo / ".hq/checks.toml"
    if not p.exists():
        return {}
    data = tomllib.loads(p.read_text(encoding="utf-8"))
    return {k: str(v) for k, v in data.get("checks", {}).items()}


def run_all(names: list[str], wt: Path, definitions: dict[str, str], env: dict, logs: Path,
            timeout: int = 900) -> list[dict]:
    out = []
    for name in names:
        cmd = definitions.get(name)
        if not cmd:
            out.append({"name": name, "state": "missing", "detail": "no definido en .hq/checks.toml"})
            continue
        r = guard.run(["/bin/sh", "-c", cmd], wt, env, timeout, logs / f"check-{name}.log")
        state = "ok" if r["exit"] == 0 and not r["timed_out"] else "fail"
        detail = "timeout" if r["timed_out"] else f"exit {r['exit']} en {r['seconds']}s"
        out.append({"name": name, "state": state, "detail": detail, "cmd": shlex.split(cmd)[0] if cmd else "",
                    "tail": r["tail"][-1500:] if state == "fail" else ""})
    return out


def failed(results: list[dict]) -> list[dict]:
    return [c for c in results if c["state"] == "fail"]
