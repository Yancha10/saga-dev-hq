"""Resumen diario al iPhone: una notificación con el estado de todo (Pi, disco, cuotas, última copia).

Lo lanza launchd cada mañana (`jarvis resumen`). Solo lee datos locales y pregunta a la Pi su /health;
no gasta cuota de ninguna IA. Prioridad baja: es un vistazo, no una alarma.
"""
from __future__ import annotations

import shutil
from datetime import datetime, timezone
from pathlib import Path

from . import notify, quota, vigilante


def ultima_copia(hq_home: Path) -> str:
    """Busca la última línea COPIA-OK en los logs de la copia diaria."""
    logs = sorted((hq_home / "logs").glob("copia*.log"), key=lambda p: p.stat().st_mtime, reverse=True)
    for log in logs[:2]:
        try:
            for line in reversed(log.read_text(errors="replace").splitlines()):
                if line.startswith("COPIA-OK"):
                    return line.removeprefix("COPIA-OK").strip() or "ok"
        except OSError:
            continue
    return "sin copia reciente"


def lineas(hq_home: Path, now: datetime | None = None, opener=None, free_gb: float | None = None) -> list[str]:
    now = now or datetime.now(timezone.utc)
    out: list[str] = []
    conf = hq_home / "pi.json"
    url = None
    if conf.exists():
        import json
        url = json.loads(conf.read_text()).get("url")
    if url:
        out.append("Pi: responde" if vigilante.pi_up(url, opener) else "Pi: NO responde")
    gb = free_gb if free_gb is not None else shutil.disk_usage("/").free / 1e9
    out.append(f"Disco del Mac: {gb:.0f} GB libres" + (" (poco)" if gb < vigilante.DISK_MIN_GB else ""))
    snaps = quota.load_dir(hq_home / "state/quota")
    for prov in quota.PROVIDERS:
        s = quota.status(snaps.get(prov), now, vigilante.QUOTA_PCT)
        out.append(f"{prov}: {s['reason']}" if s["state"] != "ok" else f"{prov}: {s['reason']}")
    out.append("Última copia: " + ultima_copia(hq_home))
    return out


def run(hq_home: Path, now: datetime | None = None, opener=None, free_gb: float | None = None,
        send=notify.send) -> list[str]:
    ls = lineas(hq_home, now, opener, free_gb)
    send(hq_home, "Jarvis · resumen del día", "\n".join(ls), priority="low")
    return ls
