"""Instantáneas de cuota y su frescura (spec: "Cuotas" y cambios 2 y 4 de v1.1).

Contrato quota.json (una por proveedor):
{
  "provider": "codex" | "claude" | "gemini",
  "observed_at": "2026-11-26T10:15:00Z",
  "source": "official" | "derived" | "manual" | "unknown",
  "windows": [{"scope": "all" | "model:<id>" | "bucket:<id>",
               "window_min": 300, "used_pct": 31, "resets_at": "...Z"}],
  "blocked_until": null | "...Z",
  "evidence": "app-server rateLimits/read" | "statusline" | "rejection:<msg>"
}

Estados por ventana: fresh, stale, reset_pending, unknown. Más "blocked" por proveedor.
Una cuota reiniciada NO cuenta como disponible hasta una lectura oficial posterior al reinicio.
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path

FRESH_MAX = timedelta(minutes=10)
STALE_MARGIN = 15  # puntos que se suman al used_pct de un dato viejo
PROVIDERS = ("codex", "claude", "gemini")


def parse_ts(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def reset_countdown(resets_at: str | None, now: datetime) -> str:
    """Describe el tiempo restante sin dar por confirmada la disponibilidad."""
    resets = parse_ts(resets_at)
    if resets is None:
        return "reinicio desconocido"
    seconds = math.ceil((resets - now).total_seconds())
    if seconds <= 0:
        return "fecha de reinicio alcanzada"
    parts = []
    for unit, size in (("d", 86400), ("h", 3600), ("min", 60), ("s", 1)):
        amount, seconds = divmod(seconds, size)
        if amount:
            parts.append(f"{amount} {unit}")
    return "reinicio en " + " ".join(parts)


def load_dir(directory: Path | None) -> dict[str, dict]:
    """Lee state/quota/<proveedor>.json. Un archivo ausente o roto equivale a sin dato."""
    out: dict[str, dict] = {}
    if not directory:
        return out
    for p in PROVIDERS:
        path = Path(directory) / f"{p}.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            out[p] = data
    return out


def evaluate_window(win: dict, observed_at: datetime | None, source: str, now: datetime) -> dict:
    used = win.get("used_pct")
    resets = parse_ts(win.get("resets_at"))
    res = {
        "scope": win.get("scope", "all"),
        "window_min": win.get("window_min"),
        "used_pct": used,
        "resets_at": win.get("resets_at"),
        "effective_pct": None,
    }
    if used is None or observed_at is None or source in ("unknown", ""):
        res["state"] = "unknown"
        return res
    if resets is not None and resets <= now and observed_at < resets:
        res["state"] = "reset_pending"
        return res
    age = now - observed_at
    if age <= FRESH_MAX:
        res["state"] = "fresh"
        res["effective_pct"] = float(used)
    else:
        res["state"] = "stale"
        res["effective_pct"] = min(100.0, float(used) + STALE_MARGIN)
    res["age_s"] = int(age.total_seconds())
    return res


def status(snapshot: dict | None, now: datetime, threshold: float, model: str | None = None) -> dict:
    """Decide si un proveedor tiene capacidad para un modelo concreto.

    Devuelve {"state": ok|over|unknown|blocked, "detail": [...], "reason": str}.
    Solo cuenta como capacidad si TODAS las ventanas relevantes (scope all y la del modelo,
    si existe) son fresh o stale y están por debajo del umbral.
    """
    if not snapshot:
        return {"state": "unknown", "detail": [], "reason": "sin instantánea de cuota"}
    blocked = parse_ts(snapshot.get("blocked_until"))
    if blocked and blocked > now:
        return {"state": "blocked", "detail": [], "reason": f"bloqueado por límite hasta {snapshot['blocked_until']}"}
    if model and f"model:{model}" in (snapshot.get("blocked_scopes") or []):
        return {"state": "blocked", "detail": [], "reason": f"límite del modelo {model} alcanzado"}
    observed = parse_ts(snapshot.get("observed_at"))
    source = snapshot.get("source", "unknown")
    windows = snapshot.get("windows") or []
    relevant = [w for w in windows if w.get("scope", "all") == "all"]
    if model:
        relevant += [w for w in windows if w.get("scope") == f"model:{model}"]
    if not relevant:
        return {"state": "unknown", "detail": [], "reason": "sin ventanas de cuota relevantes"}
    detail = [evaluate_window(w, observed, source, now) for w in relevant]
    bad = [d for d in detail if d["state"] in ("unknown", "reset_pending")]
    if bad:
        why = ", ".join(f"{d['scope']}={d['state']}" for d in bad)
        return {"state": "unknown", "detail": detail, "reason": f"dato no confirmado ({why})"}
    over = [d for d in detail if d["effective_pct"] >= threshold]
    if over:
        why = ", ".join(f"{d['scope']} {d['effective_pct']:.0f}%" for d in over)
        return {"state": "over", "detail": detail, "reason": f"por encima del {threshold:.0f}% ({why})"}
    worst = max(d["effective_pct"] for d in detail)
    states = sorted({d["state"] for d in detail})
    return {"state": "ok", "detail": detail, "reason": f"{worst:.0f}% ({'/'.join(states)})"}
