"""Vigía de la red y de las webs (Pi). Cada 5 minutos: ¿hay internet? ¿responden las webs?
Una vez al día (--velocidad): test de velocidad y aviso si baja mucho respecto a lo normal.

Solo avisa de cambios (se cae / vuelve / certificado a punto de caducar / velocidad muy baja),
nunca en cada pasada. Config opcional en /srv/hq/etc/vigia.toml:

    [[site]]
    url = "https://danioterophoto.com"
"""
from __future__ import annotations

import argparse
import json
import socket
import statistics
import subprocess
import time
import tomllib
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_SITES = [{"url": "https://danioterophoto.com"}]
FALLOS_AVISO = 2          # pasadas seguidas fallando antes de avisar (evita falsas alarmas)
TLS_AVISO_DIAS = 14
VELOCIDAD_MIN_RATIO = 0.5  # aviso si la bajada es menos de la mitad de lo normal
VELOCIDAD_HISTORIA = 14


def _mins(desde: str, now: datetime) -> int:
    return max(1, round((now - datetime.fromisoformat(desde)).total_seconds() / 60))


def evaluar(state: dict, obs: dict, now: datetime) -> tuple[dict, list[tuple[str, str, str]]]:
    """Función pura: estado anterior + observación -> (estado nuevo, avisos [(título, mensaje, prioridad)])."""
    st = json.loads(json.dumps(state or {}))
    avisos: list[tuple[str, str, str]] = []
    net = st.setdefault("internet", {"fallos": 0, "desde": None})
    if not obs["internet"]:
        net["fallos"] += 1
        net["desde"] = net["desde"] or now.isoformat()
        return st, avisos  # sin internet no tiene sentido mirar las webs ni avisar (no llegaría)
    if net["fallos"] >= FALLOS_AVISO and net["desde"]:
        avisos.append(("Jarvis · internet ha vuelto",
                       f"La conexión de casa estuvo caída unos {_mins(net['desde'], now)} min.", "default"))
    net["fallos"], net["desde"] = 0, None

    sites = st.setdefault("sites", {})
    hoy = now.date().isoformat()
    for url, o in obs.get("sites", {}).items():
        s = sites.setdefault(url, {"fallos": 0, "desde": None, "avisado": False, "tls_aviso": None})
        host = urllib.parse.urlparse(url).netloc
        if not o["ok"]:
            s["fallos"] += 1
            s["desde"] = s["desde"] or now.isoformat()
            if s["fallos"] == FALLOS_AVISO and not s["avisado"]:
                motivo = f"responde {o['status']}" if o.get("status") else "no responde"
                avisos.append((f"Jarvis · {host} caída", f"{url} {motivo}.", "high"))
                s["avisado"] = True
        else:
            if s["avisado"] and s["desde"]:
                avisos.append((f"Jarvis · {host} ha vuelto",
                               f"Estuvo caída unos {_mins(s['desde'], now)} min.", "default"))
            s.update(fallos=0, desde=None, avisado=False)
        dias = o.get("tls_days")
        if dias is not None and dias < TLS_AVISO_DIAS and s.get("tls_aviso") != hoy:
            avisos.append((f"Jarvis · certificado de {host}",
                           f"Caduca en {max(0, int(dias))} días. Renuévalo en el hosting.", "high"))
            s["tls_aviso"] = hoy
    return st, avisos


def evaluar_velocidad(state: dict, bajada_mbps: float, subida_mbps: float,
                      now: datetime) -> tuple[dict, list[tuple[str, str, str]]]:
    st = json.loads(json.dumps(state or {}))
    hist = st.setdefault("velocidad", [])
    previas = [h["bajada"] for h in hist]
    avisos = []
    if len(previas) >= 3:
        normal = statistics.median(previas)
        if bajada_mbps < normal * VELOCIDAD_MIN_RATIO:
            avisos.append(("Jarvis · internet lento",
                           f"Hoy {bajada_mbps:.0f} Mbps de bajada; lo normal en casa son unos {normal:.0f}.",
                           "default"))
    hist.append({"fecha": now.date().isoformat(), "bajada": round(bajada_mbps, 1),
                 "subida": round(subida_mbps, 1)})
    st["velocidad"] = hist[-VELOCIDAD_HISTORIA:]
    return st, avisos


# --- observación real (no se prueba en tests) ---

def hay_internet(timeout: float = 4) -> bool:
    for host, port in (("1.1.1.1", 443), ("9.9.9.9", 443), ("8.8.8.8", 53)):
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return True
        except OSError:
            continue
    return False


def observar_sitio(url: str) -> dict:
    from .audit import http_status, tls_days_left
    t0 = time.monotonic()
    status = http_status(url, timeout=20)
    ms = int((time.monotonic() - t0) * 1000)
    tls = None
    p = urllib.parse.urlparse(url)
    if p.scheme == "https":
        try:
            tls = tls_days_left(p.hostname, p.port or 443)
        except OSError:
            tls = None
    return {"ok": 200 <= status < 400, "status": status, "ms": ms, "tls_days": tls}


def _load(p: Path) -> dict:
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return {}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="/srv/hq/etc/vigia.toml")
    ap.add_argument("--state", default="/srv/hq/state/vigia.json")
    ap.add_argument("--velocidad", action="store_true", help="test de velocidad diario")
    ap.add_argument("--sin-avisos", action="store_true")
    a = ap.parse_args(argv)
    cfg, statef = Path(a.config), Path(a.state)
    state, now = _load(statef), datetime.now(timezone.utc)

    if a.velocidad:
        if not hay_internet():
            print("sin internet: test de velocidad aplazado")
            return 0
        out = subprocess.run(["speedtest-cli", "--json", "--secure"], capture_output=True, text=True, timeout=180)
        r = json.loads(out.stdout)
        bajada, subida = r["download"] / 1e6, r["upload"] / 1e6
        state, avisos = evaluar_velocidad(state, bajada, subida, now)
        print(f"velocidad: {bajada:.0f}↓ {subida:.0f}↑ Mbps")
    else:
        sites = tomllib.loads(cfg.read_text()).get("site", []) if cfg.exists() else DEFAULT_SITES
        net = hay_internet()
        obs = {"internet": net, "sites": {s["url"]: observar_sitio(s["url"]) for s in sites} if net else {}}
        state, avisos = evaluar(state, obs, now)
        print(json.dumps(obs))

    statef.parent.mkdir(parents=True, exist_ok=True)
    tmp = statef.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1))
    tmp.replace(statef)
    if not a.sin_avisos:
        from .notify import send
        for titulo, msg, prio in avisos:
            send(titulo, msg, priority=prio)
    for t, m, _ in avisos:
        print(f"AVISO {t}: {m}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
