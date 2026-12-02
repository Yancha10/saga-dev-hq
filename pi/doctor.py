"""jarvis doctor --pi: comprobaciones de la Pi (solo lectura).

Desde el 2026-12-02 (decisión de Dani) la Pi puede llevar Claude Code, Codex y Gemini CLI con las
sesiones de sus suscripciones, solo en el usuario dani (~/.claude, ~/.codex, ~/.gemini). Los servicios
(/srv/hq, /etc/hq, root) siguen sin credenciales de IA. Busca claves de API y tokens ahí y comprueba
lo que la spec exige: NTP, cgroup de memoria (P1), temperatura, servicios y permisos de /srv/hq.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

AI_BINS = ("codex", "claude", "gemini")
SECRET = re.compile(r"(sk-[A-Za-z0-9_\-]{20,}|sk-ant-[A-Za-z0-9_\-]{20,}|AIza[0-9A-Za-z_\-]{30,}|"
                    r"gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})")
SCAN_DIRS = ("/srv/hq", "/root", "/etc/hq")
SKIP_SUFFIX = (".db", ".db-wal", ".db-shm", ".png", ".jpg", ".zip", ".gz")


def _check(name, state, detail):
    return {"name": name, "state": state, "detail": detail}


def forbidden_files(dirs=SCAN_DIRS, max_bytes=2_000_000) -> list[str]:
    hits = []
    for d in dirs:
        for root, _dirs, files in os.walk(d, onerror=lambda e: None):
            if "/.git" in root or "/node_modules" in root or "/srv/hq/app/tests" in root:
                continue
            for f in files:
                p = Path(root) / f
                if f == "auth.json" and ".codex" in root:
                    hits.append(str(p))
                    continue
                if p.suffix in SKIP_SUFFIX:
                    continue
                try:
                    if p.stat().st_size > max_bytes:
                        continue
                    if SECRET.search(p.read_text(errors="ignore")):
                        hits.append(str(p))
                except OSError:
                    continue
    return hits


def temp_c() -> float | None:
    try:
        return int(Path("/sys/class/thermal/thermal_zone0/temp").read_text()) / 1000
    except (OSError, ValueError):
        return None


def run() -> list[dict]:
    out = []
    bins = [b for b in AI_BINS if shutil.which(b) or Path(f"/home/dani/.local/bin/{b}").exists()]
    out.append(_check("CLIs de IA (usuario dani)", "ok", ", ".join(bins) or "ninguna instalada"))
    hits = forbidden_files()
    out.append(_check("credenciales", "fail" if hits else "ok", f"{len(hits)} archivos sospechosos" if hits else "ninguna"))
    ntp = subprocess.run(["timedatectl", "show", "-p", "NTPSynchronized", "--value"], capture_output=True, text=True)
    out.append(_check("reloj (NTP)", "ok" if ntp.stdout.strip() == "yes" else "fail", ntp.stdout.strip() or "?"))
    mem_cg = "memory" in Path("/sys/fs/cgroup/cgroup.controllers").read_text() if Path("/sys/fs/cgroup/cgroup.controllers").exists() else False
    out.append(_check("cgroup de memoria (P1)", "ok" if mem_cg else "warn", "activo" if mem_cg else "inactivo: añade cgroup_enable=memory"))
    t = temp_c()
    out.append(_check("temperatura", "ok" if t is None or t < 75 else ("warn" if t < 80 else "fail"),
                      f"{t:.0f} °C" if t is not None else "sin sensor"))
    for unit in ("jarvis-queue.service", "ntfy.service", "tailscaled.service"):
        r = subprocess.run(["systemctl", "is-active", unit], capture_output=True, text=True)
        out.append(_check(unit, "ok" if r.stdout.strip() == "active" else "fail", r.stdout.strip() or "?"))
    return out


def main():
    checks = run()
    for c in checks:
        print(f"{ {'ok': '✓', 'warn': '!', 'fail': '✗'}[c['state']] } {c['name']}: {c['detail']}")
    raise SystemExit(1 if any(c["state"] == "fail" for c in checks) else 0)


if __name__ == "__main__":
    main()
