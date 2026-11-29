"""Proyectos nuevos desde cero: repo privado en GitHub, base mínima y registro en Jarvis.

`jarvis pide --nuevo NOMBRE "qué quieres"` crea Yancha10/<nombre> (privado), lo descarga en
~/SagaDevHQ/proyectos/<nombre>, hace el primer commit (README, .gitignore) y después Jarvis
planifica y construye sobre él como en cualquier otro repo, siempre por PR.
"""
from __future__ import annotations

import json
import re
import subprocess
import unicodedata
from pathlib import Path

GITIGNORE = """# Jarvis
.DS_Store
node_modules/
.venv/
venv/
__pycache__/
dist/
build/
.env
.env.*
.hq/plans/
.hq-shots/
"""


class NuevoError(Exception):
    pass


def slugify(name: str) -> str:
    t = unicodedata.normalize("NFKD", name.lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = re.sub(r"[^a-z0-9]+", "-", t).strip("-")
    if not t or len(t) > 60:
        raise NuevoError("nombre de proyecto no válido")
    return t


def create(name: str, description: str, hq_home: Path, base_dir: Path, gh: str = "gh",
           owner: str = "Yancha10", env: dict | None = None) -> Path:
    slug = slugify(name)
    path = base_dir / slug
    if path.exists():
        raise NuevoError(f"ya existe la carpeta {path}")
    base_dir.mkdir(parents=True, exist_ok=True)

    def run(cmd, cwd):
        r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, env=env)
        if r.returncode != 0:
            raise NuevoError(f"{' '.join(cmd[:3])}: {(r.stderr or r.stdout).strip()[:300]}")
        return r.stdout

    run([gh, "repo", "create", f"{owner}/{slug}", "--private", "--description", description[:300]], base_dir)
    run([gh, "repo", "clone", f"{owner}/{slug}", str(path)], base_dir)
    (path / "README.md").write_text(f"# {name.strip()}\n\n{description.strip()}\n\n_Proyecto creado por Jarvis "
                                    "(Saga Dev HQ)._\n", encoding="utf-8")
    (path / ".gitignore").write_text(GITIGNORE, encoding="utf-8")
    run(["git", "add", "-A"], path)
    run(["git", "-c", "commit.gpgsign=false", "commit", "-q", "-m", "Base inicial (Jarvis)"], path)
    run(["git", "branch", "-M", "main"], path)
    run(["git", "push", "-q", "-u", "origin", "main"], path)
    register(hq_home, name, path)
    return path


def register(hq_home: Path, name: str, path: Path):
    conf = hq_home / "voz.json"
    c = json.loads(conf.read_text()) if conf.exists() else {"proyectos": {}}
    c.setdefault("proyectos", {})
    c["proyectos"][name.strip().lower()] = str(path)
    conf.parent.mkdir(parents=True, exist_ok=True)
    conf.write_text(json.dumps(c, indent=2, ensure_ascii=False))


def from_speech(text: str) -> tuple[str, str] | None:
    """«nuevo proyecto llamado Recetas, una web para…» → ("Recetas", "una web para…")."""
    m = re.search(r"llamad[oa]\s+[«\"']?([\wáéíóúñü][\wáéíóúñü\- ]{0,40}?)[»\"']?\s*(?:[,.:;]|\s+que\s|\s+para\s|$)(.*)",
                  text, re.I)
    if not m:
        return None
    return m.group(1).strip(), (m.group(2).strip(" ,.:;") or text.strip())
