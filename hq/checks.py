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
    """`.hq/checks.toml` manda; si no existe, se detectan los checks habituales del proyecto."""
    p = repo / ".hq/checks.toml"
    if not p.exists():
        return detect(repo)
    data = tomllib.loads(p.read_text(encoding="utf-8"))
    return {k: str(v) for k, v in data.get("checks", {}).items()}


def detect(repo: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    pkg = repo / "package.json"
    if pkg.exists():
        import json
        try:
            scripts = json.loads(pkg.read_text(encoding="utf-8")).get("scripts", {}) or {}
        except (json.JSONDecodeError, AttributeError):
            scripts = {}
        pm = ("pnpm" if (repo / "pnpm-lock.yaml").exists() else "yarn" if (repo / "yarn.lock").exists()
              else "bun" if (repo / "bun.lockb").exists() or (repo / "bun.lock").exists() else "npm")
        run = {"npm": "npm run --silent", "pnpm": "pnpm run --silent", "yarn": "yarn run --silent",
               "bun": "bun run"}[pm]
        t = scripts.get("test", "")
        if t and "no test specified" not in t:
            out["tests"] = f"{run} test"
        for name in ("lint", "eslint"):
            if name in scripts:
                out["lint"] = f"{run} {name}"
                break
        for name in ("typecheck", "type-check", "types", "tsc", "check-types"):
            if name in scripts:
                out["types"] = f"{run} {name}"
                break
        else:
            if (repo / "tsconfig.json").exists():
                out["types"] = "npx --no-install tsc --noEmit"
    py = repo / "pyproject.toml"
    pytext = py.read_text(encoding="utf-8") if py.exists() else ""
    if "tests" not in out and (py.exists() or (repo / "tests").is_dir()):
        if "pytest" in pytext or (repo / "pytest.ini").exists() or (repo / "conftest.py").exists():
            out["tests"] = "python3 -m pytest -q"
        elif (repo / "tests").is_dir():
            out["tests"] = "python3 -B -m unittest discover -s tests -q"
    if "lint" not in out and "[tool.ruff" in pytext:
        out["lint"] = "ruff check ."
    if "types" not in out and "[tool.mypy" in pytext:
        out["types"] = "mypy ."
    return out


def run_all(names: list[str], wt: Path, definitions: dict[str, str], env: dict, logs: Path,
            timeout: int = 900) -> list[dict]:
    out = []
    js = any(w in (definitions.get(n) or "") for n in names for w in ("npm ", "pnpm ", "yarn ", "bun ", "npx "))
    no_deps = js and (wt / "package.json").exists() and not (wt / "node_modules").exists()
    for name in names:
        if name == "playwright_screens" and name not in definitions:
            from . import visual
            out.append(visual.run(wt, env, logs))
            continue
        cmd = definitions.get(name)
        if not cmd:
            out.append({"name": name, "state": "missing", "detail": "no definido en .hq/checks.toml"})
            continue
        if no_deps and any(w in cmd for w in ("npm ", "pnpm ", "yarn ", "bun ", "npx ")):
            out.append({"name": name, "state": "missing",
                        "detail": "faltan dependencias: instala una vez en el repo (npm/pnpm install)"})
            continue
        r = guard.run(["/bin/sh", "-c", cmd], wt, env, timeout, logs / f"check-{name}.log")
        state = "ok" if r["exit"] == 0 and not r["timed_out"] else "fail"
        detail = "timeout" if r["timed_out"] else f"exit {r['exit']} en {r['seconds']}s"
        out.append({"name": name, "state": state, "detail": detail, "cmd": shlex.split(cmd)[0] if cmd else "",
                    "tail": r["tail"][-1500:] if state == "fail" else ""})
    return out


def failed(results: list[dict]) -> list[dict]:
    return [c for c in results if c["state"] == "fail"]
