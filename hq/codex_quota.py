"""Lector oficial de cuotas de Codex vía App Server (spec: Fase 2).

Protocolo verificado con el schema de codex-cli 0.171.0:
  stdio, un mensaje JSON por línea, sin campo "jsonrpc".
  -> {"id":1,"method":"initialize","params":{"clientInfo":{...}}}
  -> {"method":"initialized"}
  -> {"id":2,"method":"account/rateLimits/read","params":{"excludeResetCreditDetails":true}}
  <- {"id":2,"result":{"rateLimits":{...},"rateLimitsByLimitId":{...},"ordinaryUsageAllowed":...}}

Nunca se envía supportsLunaReserve: HQ no se apunta a ningún mecanismo de reserva o pago.
Leer la cuota no gasta cuota de modelo.
"""
from __future__ import annotations

import json
import os
import select
import shutil
import subprocess
import time
from datetime import datetime, timedelta, timezone

from . import __version__
from .envsafe import clean_env

DEFAULT_BUCKET = "codex"


class CodexQuotaError(RuntimeError):
    pass


def _iso(ts: int | float | None) -> str | None:
    if ts is None:
        return None
    if ts > 1e12:
        ts = ts / 1000
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _scope(limit_id: str | None, snap: dict) -> str:
    if not limit_id or limit_id == DEFAULT_BUCKET:
        return "all"
    slug = snap.get("normalModelSlug")
    return f"model:{slug}" if slug else f"bucket:{limit_id}"


def to_snapshot(result: dict, now: datetime) -> dict:
    """Convierte la respuesta de account/rateLimits/read en el contrato quota.json."""
    buckets = result.get("rateLimitsByLimitId") or {}
    if not buckets:
        single = result.get("rateLimits") or {}
        buckets = {single.get("limitId") or DEFAULT_BUCKET: single}
    windows = []
    reached = []
    paid = False
    for limit_id, snap in sorted(buckets.items()):
        if not isinstance(snap, dict):
            continue
        scope = _scope(limit_id, snap)
        for key in ("primary", "secondary"):
            w = snap.get(key)
            if isinstance(w, dict) and w.get("usedPercent") is not None:
                windows.append({
                    "scope": scope,
                    "window_min": w.get("windowDurationMins"),
                    "used_pct": w.get("usedPercent"),
                    "resets_at": _iso(w.get("resetsAt")),
                    "bucket": limit_id,
                })
        if snap.get("rateLimitReachedType") or snap.get("spendControlReached") is True:
            reached.append(scope)
        credits = snap.get("credits") or {}
        if credits.get("hasCredits") or credits.get("unlimited") or credits.get("balance"):
            paid = True

    blocked_until = None
    allowed = result.get("ordinaryUsageAllowed")
    if allowed is False or "all" in reached:
        resets = [w["resets_at"] for w in windows if w["scope"] == "all" and w["resets_at"]]
        blocked_until = max(resets) if resets else (now + timedelta(hours=5)).strftime("%Y-%m-%dT%H:%M:%SZ")

    return {
        "provider": "codex",
        "observed_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": "official",
        "windows": windows,
        "blocked_until": blocked_until,
        "blocked_scopes": sorted(set(reached) - {"all"}),
        "ordinary_usage_allowed": allowed,
        "paid_credits_present": paid,
        "evidence": "app-server account/rateLimits/read",
    }


def read(codex: str | None = None, timeout: float = 20.0, env: dict | None = None) -> dict:
    """Lanza `codex app-server` por stdio, pide las cuotas y lo cierra. Devuelve `result`."""
    exe = codex or shutil.which("codex")
    if not exe:
        raise CodexQuotaError("codex no está instalado")
    proc = subprocess.Popen(
        [exe, "app-server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        env=clean_env(dict(os.environ if env is None else env)),
    )
    try:
        def send(msg: dict) -> None:
            proc.stdin.write((json.dumps(msg) + "\n").encode())
            proc.stdin.flush()

        send({"id": 1, "method": "initialize",
              "params": {"clientInfo": {"name": "saga-hq", "title": "Saga Dev HQ", "version": __version__}}})
        deadline = time.monotonic() + timeout
        initialized = False
        fd = proc.stdout.fileno()
        buf = b""
        while time.monotonic() < deadline:
            if b"\n" not in buf:
                ready, _, _ = select.select([fd], [], [], max(0.0, deadline - time.monotonic()))
                if not ready:
                    break
                chunk = os.read(fd, 65536)
                if not chunk:
                    break
                buf += chunk
                continue
            line, buf = buf.split(b"\n", 1)
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if msg.get("id") == 1 and not initialized:
                if "error" in msg:
                    raise CodexQuotaError(f"initialize falló: {msg['error'].get('message', '?')}")
                initialized = True
                send({"method": "initialized"})
                send({"id": 2, "method": "account/rateLimits/read", "params": {"excludeResetCreditDetails": True}})
            elif msg.get("id") == 2:
                if "error" in msg:
                    raise CodexQuotaError(f"account/rateLimits/read falló: {msg['error'].get('message', '?')}")
                return msg.get("result") or {}
        raise CodexQuotaError("el App Server no respondió a tiempo")
    finally:
        try:
            proc.stdin.close()
        except OSError:
            pass
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
