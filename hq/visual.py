"""Comprobación visual de las subtareas de interfaz (check `playwright_screens`).

Sin instalar nada: usa el Chrome que ya tienes en modo headless, con un perfil temporal (nunca el tuyo).
- Si el proyecto tiene script `dev`, `preview` o `start`, lo arranca, espera a ver su URL y lo para al final.
- Si no, busca un index.html (raíz, public/ o dist/) y lo abre como archivo.
Hace capturas en móvil (390×844) y escritorio (1440×900) en `.hq-shots/` del worktree, que no se versiona,
y la revisión de Claude las mira.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path

CHROME_PATHS = ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                "/Applications/Chromium.app/Contents/MacOS/Chromium")
SIZES = {"movil": (390, 844), "escritorio": (1440, 900)}
URL_RE = re.compile(r"https?://(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\]):\d+[^\s\"'\x1b]*")


def find_chrome(env: dict | None = None) -> str | None:
    for p in CHROME_PATHS:
        if Path(p).exists():
            return p
    path = (env or os.environ).get("PATH")
    for name in ("google-chrome", "chromium", "chromium-browser", "chrome"):
        found = shutil.which(name, path=path)
        if found:
            return found
    return None


def static_entry(wt: Path) -> Path | None:
    for rel in ("index.html", "public/index.html", "dist/index.html", "docs/index.html"):
        if (wt / rel).exists():
            return wt / rel
    return None


def dev_script(wt: Path) -> str | None:
    pkg = wt / "package.json"
    if not pkg.exists():
        return None
    try:
        scripts = json.loads(pkg.read_text(encoding="utf-8")).get("scripts", {}) or {}
    except (json.JSONDecodeError, AttributeError):
        return None
    for name in ("dev", "preview", "start"):
        if name in scripts:
            return name
    return None


def start_server(wt: Path, script: str, env: dict, log: Path, wait: float = 60) -> tuple[subprocess.Popen, str]:
    pm = "pnpm" if (wt / "pnpm-lock.yaml").exists() else "yarn" if (wt / "yarn.lock").exists() else "npm"
    env = dict(env, PORT=env.get("PORT", "4317"), BROWSER="none", CI="1")
    out = open(log, "w")
    p = subprocess.Popen([pm, "run", script], cwd=wt, env=env, stdout=out, stderr=subprocess.STDOUT,
                         start_new_session=True)
    end = time.monotonic() + wait
    while time.monotonic() < end:
        if p.poll() is not None:
            break
        m = URL_RE.search(log.read_text(errors="replace"))
        if m:
            time.sleep(1.5)
            return p, m.group(0).replace("0.0.0.0", "localhost")
        time.sleep(0.5)
    stop(p)
    raise RuntimeError("el servidor de desarrollo no arrancó o no mostró su URL")


def serve_static(root: Path, env: dict, log: Path) -> tuple[subprocess.Popen, str]:
    import socket
    import sys
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    out = open(log, "w")
    p = subprocess.Popen([sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1", "--directory",
                          str(root)], stdout=out, stderr=subprocess.STDOUT, env=env, start_new_session=True)
    for _ in range(50):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                return p, f"http://127.0.0.1:{port}/"
        except OSError:
            time.sleep(0.1)
    stop(p)
    raise RuntimeError("no pude servir la web estática")


def stop(p: subprocess.Popen | None):
    if p is None or p.poll() is not None:
        return
    try:
        os.killpg(p.pid, signal.SIGTERM)
        p.wait(5)
    except (ProcessLookupError, subprocess.TimeoutExpired):
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def shoot(chrome: str, url: str, out: Path, size: tuple[int, int], timeout: int = 60) -> bool:
    with tempfile.TemporaryDirectory() as profile:
        cmd = [chrome, "--headless=new", "--use-angle=swiftshader", "--enable-unsafe-swiftshader",
               "--hide-scrollbars", "--no-first-run",
               "--no-default-browser-check", f"--user-data-dir={profile}", f"--window-size={size[0]},{size[1]}",
               "--virtual-time-budget=4000", f"--screenshot={out}", url]
        try:
            subprocess.run(cmd, capture_output=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return False
    return out.exists() and out.stat().st_size > 1000


def run(wt: Path, env: dict, logs: Path) -> dict:
    chrome = find_chrome(env)
    if not chrome:
        return {"name": "playwright_screens", "state": "missing", "detail": "no hay Chrome para hacer capturas"}
    wt = wt.resolve()
    shots_dir = wt / ".hq-shots"
    shots_dir.mkdir(exist_ok=True)
    logs.mkdir(parents=True, exist_ok=True)
    server, url = None, None
    try:
        script = dev_script(wt)
        if script and (wt / "node_modules").exists():
            server, url = start_server(wt, script, env, logs / "dev-server.log")
        else:
            entry = static_entry(wt)
            if entry:
                # Servida por HTTP local (no file://): así cargan módulos, service workers y WebGL como en la web.
                server, url = serve_static(entry.parent, env, logs / "static-server.log")
                url += entry.name
        if not url:
            return {"name": "playwright_screens", "state": "missing",
                    "detail": "no encuentro cómo abrir la interfaz (ni script dev ni index.html)"}
        shots, failed = [], []
        for label, size in SIZES.items():
            out = shots_dir / f"{label}.png"
            (shots if shoot(chrome, url, out, size) else failed).append(str(out.relative_to(wt)) if out.exists()
                                                                        else label)
        if failed:
            return {"name": "playwright_screens", "state": "fail", "detail": f"capturas fallidas: {failed}",
                    "shots": shots, "tail": ""}
        return {"name": "playwright_screens", "state": "ok", "detail": f"{len(shots)} capturas de {url[:60]}",
                "shots": shots}
    except RuntimeError as e:
        return {"name": "playwright_screens", "state": "fail", "detail": str(e),
                "tail": (logs / "dev-server.log").read_text(errors="replace")[-1200:]}
    finally:
        stop(server)
