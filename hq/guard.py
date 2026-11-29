"""hq-guard: lanza un proceso con límites (spec: "Contratos entre scripts").

- Timeout por proceso: al vencer se mata el grupo entero (hijos incluidos).
- Entorno en lista blanca (envsafe): ningún agente hereda claves de API.
- Detección de bucles: mismo diff o mismo fallo dos veces seguidas.
"""
from __future__ import annotations

import hashlib
import os
import signal
import subprocess
import time
from pathlib import Path

EXIT_TIMEOUT = 20
EXIT_LOOP = 21
EXIT_BILLING = 22


def run(cmd: list[str], cwd: Path, env: dict, timeout: int, log: Path | None = None,
        stdin: str | None = None) -> dict:
    t0 = time.monotonic()
    if log:
        log.parent.mkdir(parents=True, exist_ok=True)
    out_f = open(log, "w", encoding="utf-8") if log else subprocess.DEVNULL
    try:
        p = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                             stdout=out_f, stderr=subprocess.STDOUT, text=True, start_new_session=True)
        timed_out = False
        try:
            p.communicate(input=stdin, timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            try:
                os.killpg(p.pid, signal.SIGTERM)
                p.wait(5)
            except (ProcessLookupError, subprocess.TimeoutExpired):
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                p.wait()
    except FileNotFoundError:
        return {"cmd": cmd[0], "exit": 127, "timed_out": False, "seconds": 0.0, "tail": f"no encontrado: {cmd[0]}"}
    finally:
        if log:
            out_f.close()
    tail = tail_of(log) if log else ""
    return {"cmd": cmd[0], "exit": p.returncode, "timed_out": timed_out,
            "seconds": round(time.monotonic() - t0, 1), "tail": tail}


def tail_of(path: Path | None, chars: int = 3000) -> str:
    if not path or not path.exists():
        return ""
    data = path.read_text(encoding="utf-8", errors="replace")
    return data[-chars:]


def fingerprint(text: str) -> str:
    """Huella estable de un diff o de un fallo, ignorando números de línea y tiempos."""
    import re
    norm = re.sub(r"\d+(\.\d+)?(ms|s)\b", "T", text)
    norm = re.sub(r"@@ [^@]* @@", "@@", norm)
    return hashlib.sha256(norm.encode()).hexdigest()


class LoopDetector:
    def __init__(self):
        self.seen_diff: str | None = None
        self.seen_failure: str | None = None

    def same_diff(self, diff: str) -> bool:
        fp = fingerprint(diff)
        hit = fp == self.seen_diff
        self.seen_diff = fp
        return hit

    def same_failure(self, failure: str) -> bool:
        fp = fingerprint(failure)
        hit = fp == self.seen_failure
        self.seen_failure = fp
        return hit
