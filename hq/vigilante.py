"""Vigilante del Mac: avisa al iPhone si la Pi no responde, si el disco se llena o si una cuota se agota.

Lo lanza launchd cada 15 minutos (`jarvis vigilante`). Solo avisa de cambios, no cada vez:
- Pi: aviso tras 2 comprobaciones seguidas sin respuesta (~30 min) y otro cuando vuelve.
- Disco: una vez al día mientras queden menos de 8 GB libres.
- Cuota: una vez cada 6 horas por proveedor mientras esté por encima del 90 % o bloqueada.
Estado en ~/.saga-hq/vigilante.json. El Mac es quien pregunta: la Pi nunca abre conexión al Mac.
"""
from __future__ import annotations

import json
import shutil
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import notify, quota

DISK_MIN_GB = 8.0
QUOTA_PCT = 90.0
PI_FALLOS = 2
DISK_EVERY = timedelta(hours=24)
QUOTA_EVERY = timedelta(hours=6)


def pi_up(url: str, opener=None) -> bool:
    try:
        req = urllib.request.Request(url.rstrip("/") + "/health")
        with (opener or urllib.request.urlopen)(req, timeout=10) as r:
            return r.status == 200 and bool(json.loads(r.read()).get("ok"))
    except (OSError, ValueError):
        return False


def _due(state: dict, key: str, every: timedelta, now: datetime) -> bool:
    last = quota.parse_ts(state.get(key))
    return last is None or now - last >= every


def run(hq_home: Path, now: datetime | None = None, opener=None, free_gb: float | None = None,
        send=notify.send) -> list[str]:
    now = now or datetime.now(timezone.utc)
    sp = hq_home / "vigilante.json"
    state = json.loads(sp.read_text()) if sp.exists() else {}
    sent: list[str] = []

    def alert(title: str, msg: str, priority: str = "high") -> None:
        send(hq_home, title, msg, priority=priority)
        sent.append(title)

    conf = hq_home / "pi.json"
    if conf.exists():
        url = json.loads(conf.read_text()).get("url")
        if url:
            if pi_up(url, opener):
                if state.get("pi_fallos", 0) >= PI_FALLOS:
                    alert("Jarvis · la Pi ha vuelto", "La Pi responde otra vez.", "default")
                state["pi_fallos"] = 0
            else:
                state["pi_fallos"] = state.get("pi_fallos", 0) + 1
                if state["pi_fallos"] == PI_FALLOS:
                    alert("Jarvis · la Pi no responde",
                          "Lleva unos 30 minutos sin contestar. Mira que esté enchufada y con wifi.")

    gb = free_gb if free_gb is not None else shutil.disk_usage("/").free / 1e9
    if gb < DISK_MIN_GB and _due(state, "disco_aviso", DISK_EVERY, now):
        alert("Jarvis · disco casi lleno", f"Al Mac le quedan {gb:.1f} GB libres.")
        state["disco_aviso"] = now.isoformat()

    snaps = quota.load_dir(hq_home / "state/quota")
    for prov in quota.PROVIDERS:
        s = quota.status(snaps.get(prov), now, QUOTA_PCT)
        if s["state"] in ("over", "blocked") and _due(state, f"cuota_{prov}", QUOTA_EVERY, now):
            alert(f"Jarvis · cuota de {prov}", s["reason"], "default")
            state[f"cuota_{prov}"] = now.isoformat()

    sp.parent.mkdir(parents=True, exist_ok=True)
    sp.write_text(json.dumps(state, indent=2))
    return sent
