"""Auditoría nocturna de webs y apps (P0): días hasta que caduca el TLS, estado HTTP y enlaces rotos.

Config en /srv/hq/etc/audit.toml:

    [[site]]
    url = "https://danioterophoto.com"
    links = true          # revisar enlaces internos de la portada

Escribe audits/<fecha>.json y avisa por ntfy solo de lo que ha cambiado a peor.
"""
from __future__ import annotations

import argparse
import json
import re
import socket
import ssl
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

WARN_DAYS = 14
UA = "jarvis-audit/1"


def tls_days_left(host: str, port: int = 443, timeout: float = 10, now: datetime | None = None) -> float:
    ctx = ssl.create_default_context()
    with socket.create_connection((host, port), timeout=timeout) as sock:
        with ctx.wrap_socket(sock, server_hostname=host) as s:
            cert = s.getpeercert()
    return days_from_cert(cert, now)


def days_from_cert(cert: dict, now: datetime | None = None) -> float:
    end = datetime.fromtimestamp(ssl.cert_time_to_seconds(cert["notAfter"]), timezone.utc)
    return (end - (now or datetime.now(timezone.utc))).total_seconds() / 86400


def http_status(url: str, timeout: float = 15) -> int:
    req = urllib.request.Request(url, method="GET", headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except (urllib.error.URLError, TimeoutError, ssl.SSLError):
        return 0


def internal_links(base: str, html: str, limit: int = 60) -> list[str]:
    host = urllib.parse.urlparse(base).netloc
    out = []
    for href in re.findall(r'href=["\\\']([^"\\\'#]+)', html):
        url = urllib.parse.urljoin(base, href)
        p = urllib.parse.urlparse(url)
        if p.scheme in ("http", "https") and p.netloc == host and url not in out:
            out.append(url)
    return out[:limit]


def audit_site(site: dict) -> dict:
    url = site["url"]
    p = urllib.parse.urlparse(url)
    res = {"url": url, "status": http_status(url), "problems": []}
    if res["status"] != 200:
        res["problems"].append(f"la portada responde {res['status'] or 'sin conexión'}")
    if p.scheme == "https":
        try:
            days = tls_days_left(p.hostname, p.port or 443)
            res["tls_days"] = round(days, 1)
            if days < WARN_DAYS:
                res["problems"].append(f"el certificado caduca en {days:.0f} días")
        except (OSError, ssl.SSLError) as e:
            res["problems"].append(f"TLS: {e.__class__.__name__}")
    if site.get("links") and res["status"] == 200:
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=15) as r:
                html = r.read(2_000_000).decode("utf-8", "replace")
            broken = [u for u in internal_links(url, html) if http_status(u) >= 400]
            if broken:
                res["problems"].append(f"{len(broken)} enlaces rotos: " + ", ".join(broken[:5]))
        except (urllib.error.URLError, TimeoutError):
            pass
    return res


def diff_worse(prev: list[dict], cur: list[dict]) -> list[str]:
    before = {r["url"]: set(r["problems"]) for r in prev}
    return [f"{r['url']}: {p}" for r in cur for p in r["problems"] if p not in before.get(r["url"], set())]


def main(argv=None):
    ap = argparse.ArgumentParser(prog="jarvis-audit")
    ap.add_argument("--config", default="/srv/hq/etc/audit.toml")
    ap.add_argument("--out", default="/srv/hq/audits")
    a = ap.parse_args(argv)
    cfg = Path(a.config)
    sites = tomllib.loads(cfg.read_text()).get("site", []) if cfg.exists() else []
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    results = [audit_site(s) for s in sites]
    reports = sorted(out.glob("*.json"))
    prev = json.loads(reports[-1].read_text()) if reports else []
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    (out / f"{stamp}.json").write_text(json.dumps(results, ensure_ascii=False, indent=2))
    news = diff_worse(prev, results)
    if news:
        from .notify import send
        send("Jarvis · auditoría", "\n".join(news[:10]), priority="high")
    print(json.dumps({"sitios": len(results), "nuevos_problemas": len(news)}))


if __name__ == "__main__":
    main()
