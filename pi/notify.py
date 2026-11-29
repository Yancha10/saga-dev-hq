"""Avisos al iPhone por ntfy (servidor local de la Pi). Sin dependencias."""
from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path

CONF = Path(os.environ.get("HQ_NTFY_CONF", "/srv/hq/etc/ntfy.json"))  # {"url": "...", "topic": "...", "token": "..."}


def send(title: str, message: str, priority: str = "default", actions: list[dict] | None = None,
         conf: Path = CONF) -> bool:
    if not conf.exists():
        return False
    c = json.loads(conf.read_text())
    body = {"topic": c["topic"], "title": title, "message": message[:3500],
            "priority": {"low": 2, "default": 3, "high": 4, "urgent": 5}.get(priority, 3)}
    if actions:
        body["actions"] = actions[:3]
    req = urllib.request.Request(c["url"].rstrip("/"), data=json.dumps(body).encode(), method="POST",
                                 headers={"Authorization": f"Bearer {c['token']}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status == 200
    except OSError:
        return False
