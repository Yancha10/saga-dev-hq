"""Jarvis por voz con Siri (atajo «Ejecutar script por SSH»).

La llave SSH del atajo solo puede ejecutar `hq voz` (orden forzada en authorized_keys). Lo dictado
llega en SSH_ORIGINAL_COMMAND y la respuesta es texto para que Siri la lea en voz alta: frases cortas,
sin enlaces ni símbolos. Por voz se puede preguntar el estado y pedir tareas; aprobar NO
(eso sigue en Termius con Face ID o en el Mac con Touch ID).
Proyectos en ~/.saga-hq/voz.json: {"proyectos": {"saga studio": "/ruta", "jarvis": "/ruta"}}
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import unicodedata
from datetime import datetime
from pathlib import Path


def read_input(stream, timeout: float = 3.0, limit: int = 2000) -> str:
    """Atajos puede mandar el script por la entrada estándar en vez de como orden: se lee con tope."""
    import select
    data = b""
    fd = stream.fileno()
    end = __import__("time").monotonic() + timeout
    while len(data) < limit:
        left = end - __import__("time").monotonic()
        if left <= 0 or not select.select([fd], [], [], left)[0]:
            break
        chunk = os.read(fd, 1024)
        if not chunk:
            break
        data += chunk
    return data.decode("utf-8", "replace").strip()


def norm(text: str) -> str:
    t = unicodedata.normalize("NFKD", text.lower())
    return re.sub(r"\s+", " ", "".join(c for c in t if not unicodedata.combining(c))).strip(" .,!?¿¡")


ESTADO = ("estado", "como van", "como va", "que tal van", "que has hecho", "tareas", "resumen")
PENDIENTES = ("pendiente", "aprobar", "aprobacion", "esperando")


NUEVO = ("nuevo proyecto", "crea un proyecto", "crea una app", "crea una web", "proyecto nuevo", "hazme una app",
         "hazme una web")


def intent(text: str) -> str:
    t = norm(text)
    if not t:
        return "ayuda"
    if any(w in t for w in NUEVO):
        return "nuevo"
    if any(t.startswith(w) or t == w for w in ESTADO) or ("como" in t and "van" in t):
        return "estado"
    if any(w in t for w in PENDIENTES) and len(t.split()) <= 6:
        return "pendientes"
    return "pide"


def pick_project(text: str, projects: dict[str, str]) -> tuple[str, str] | None:
    t = norm(text)
    best = None
    for name, path in projects.items():
        n = norm(name)
        if n and n in t and (best is None or len(n) > len(norm(best[0]))):
            best = (name, path)
    if best is None and len(projects) == 1:
        best = next(iter(projects.items()))
    return best


def spoken_estado(hq_home: Path) -> str:
    from .estado import runs
    rs = runs(hq_home, 3)
    if not rs:
        return "Todavía no he hecho ninguna tarea."
    words = {"✓": "terminada", "✗": "con fallos", "!": "necesita que la mires", "⏳": "esperando tu aprobación",
             "⚙": "en marcha", "·": "sin empezar"}
    parts = []
    for r in rs:
        mark = r["state"].split(" ", 1)[0]
        goal = re.sub(r"[`*_#\[\]()]", "", r["goal"])[:80]
        parts.append(f"{goal}: {words.get(mark, r['state'])}")
    return "Últimas tareas. " + ". ".join(parts) + "."


def spoken_pendientes(hq_home: Path) -> str:
    from .approvals import Store
    reqs = Store(hq_home / "state/approvals").list_pending()
    if not reqs:
        return "No hay nada esperando tu aprobación."
    n = len(reqs)
    first = reqs[0]["task"].replace("-", " ")
    return (f"Hay {n} cosa{'s' if n > 1 else ''} esperando tu aprobación. La primera: {first}. "
            "Apruébala en Termius con Face ID.")


def launch(text: str, repo: str, hq_home: Path, python: str = sys.executable, nuevo: str | None = None) -> Path:
    log_dir = hq_home / "voz"
    log_dir.mkdir(parents=True, exist_ok=True)
    log = log_dir / f"{datetime.now():%Y%m%d-%H%M%S}.log"
    env = dict(os.environ)
    env["PATH"] = (f"{Path.home() / '.local/bin'}:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:"
                   + env.get("PATH", ""))
    pkg_root = str(Path(__file__).resolve().parent.parent)  # para que `-m hq` funcione fuera del repo
    env["PYTHONPATH"] = pkg_root + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env["HQ_PROG"] = "jarvis"
    with open(log, "w") as out:
        args = ["--nuevo", nuevo] if nuevo else ["--repo", repo]
        subprocess.Popen([python, "-m", "hq", "pide", *args, "--profile", "auto", text],
                         stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, env=env,
                         cwd=repo if not nuevo else str(hq_home), start_new_session=True, close_fds=True)
    return log


def handle(text: str | None, hq_home: Path, launcher=launch) -> str:
    kind = intent(text or "")
    if kind == "ayuda":
        return "Dime qué quieres que haga, o pregúntame cómo van las tareas."
    if kind == "estado":
        return spoken_estado(hq_home)
    if kind == "pendientes":
        return spoken_pendientes(hq_home)
    if kind == "nuevo":
        from .nuevo import from_speech, slugify, NuevoError
        got = from_speech(text)
        if not got:
            return "¿Cómo se llama? Dime, por ejemplo: nuevo proyecto llamado Recetas, una web para guardar recetas."
        name, desc = got
        try:
            slugify(name)
        except NuevoError:
            return "Ese nombre no me sirve para un proyecto. Prueba con uno más corto."
        launcher(desc, "", hq_home, nuevo=name)
        return (f"Vale, creo el proyecto {name} en GitHub, privado, y me pongo a construirlo. "
                "Te espero en Termius si hace falta aprobar algo.")
    conf = hq_home / "voz.json"
    projects = json.loads(conf.read_text()).get("proyectos", {}) if conf.exists() else {}
    if not projects:
        return "No tengo proyectos configurados para la voz todavía."
    found = pick_project(text, projects)
    if not found:
        return "¿En qué proyecto? Tengo " + ", ".join(projects) + "."
    name, path = found
    if not Path(path, ".git").exists():
        return f"No encuentro el proyecto {name} en el Mac."
    launcher(text, path, hq_home)
    return (f"Vale, me pongo con ello en {name}. Si hace falta tu aprobación te espero en Termius; "
            "pregúntame cómo van las tareas cuando quieras.")
