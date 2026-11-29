"""Avisos de Jarvis al iPhone por ntfy.

Configuración en ~/.saga-hq/notify.json (si no existe, no se avisa):
    {"url": "https://ntfy.sh", "topic": "<tema largo y aleatorio>", "token": "<opcional>"}
Con la Pi, `url` pasará a ser su ntfy dentro de la tailnet. Los avisos llevan lo mínimo:
qué tarea, qué hace falta y el enlace a la PR; nunca código, diffs ni rutas privadas.
"""
from __future__ import annotations

import json
import secrets
import urllib.request
from pathlib import Path

PRIORITY = {"low": 2, "default": 3, "high": 4, "urgent": 5}


def conf_path(hq_home: Path) -> Path:
    return hq_home / "notify.json"


def setup(hq_home: Path, url: str = "https://ntfy.sh") -> dict:
    p = conf_path(hq_home)
    if p.exists():
        return json.loads(p.read_text())
    c = {"url": url.rstrip("/"), "topic": "jarvis-" + secrets.token_urlsafe(18).replace("_", "").replace("-", "")[:24]}
    hq_home.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(c, indent=2))
    p.chmod(0o600)
    return c


def send(hq_home: Path, title: str, message: str, priority: str = "default", click: str | None = None,
         tags: list[str] | None = None, opener=None) -> bool:
    p = conf_path(hq_home)
    if not p.exists():
        return False
    try:
        c = json.loads(p.read_text())
        body = {"topic": c["topic"], "title": title[:120], "message": message[:1000],
                "priority": PRIORITY.get(priority, 3)}
        if click:
            body["click"] = click
            body["actions"] = [{"action": "view", "label": "Abrir", "url": click}]
        if tags:
            body["tags"] = tags
        headers = {"Content-Type": "application/json"}
        if c.get("token"):
            headers["Authorization"] = f"Bearer {c['token']}"
        req = urllib.request.Request(c["url"].rstrip("/"), data=json.dumps(body).encode(), headers=headers,
                                     method="POST")
        with (opener or urllib.request.urlopen)(req, timeout=10) as r:
            return 200 <= r.status < 300
    except (OSError, ValueError, KeyError):
        return False
