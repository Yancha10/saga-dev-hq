"""Registro de cuotas de Claude desde la status line, encadenado a la que ya tengas (Orca).

Claude Code pasa un JSON por stdin a la status line en cada actualización de una sesión
interactiva. Si trae `rate_limits` (five_hour / seven_day), HQ guarda una instantánea y luego
pasa el MISMO JSON al comando anterior (el de Orca) y devuelve su salida tal cual.
Si algo falla en HQ, la status line de Orca sigue funcionando: HQ nunca rompe la cadena.
"""
from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

WINDOWS = {"five_hour": 300, "seven_day": 10080}
MODEL_WINDOWS = {"seven_day_opus": ("opus", 10080), "seven_day_sonnet": ("sonnet", 10080)}


def _ts(value) -> str | None:
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        v = value / 1000 if value > 1e12 else value
        return datetime.fromtimestamp(v, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if not dt.tzinfo:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _pct(win: dict):
    for key in ("used_percentage", "used_percent", "utilization", "usedPercent"):
        if win.get(key) is not None:
            try:
                return float(win[key])
            except (TypeError, ValueError):
                return None
    return None


def to_snapshot(payload: dict, now: datetime) -> dict | None:
    """Devuelve el contrato quota.json o None si el JSON no trae límites."""
    rl = payload.get("rate_limits")
    if not isinstance(rl, dict):
        return None
    windows = []
    for key, minutes in WINDOWS.items():
        w = rl.get(key)
        if isinstance(w, dict) and _pct(w) is not None:
            windows.append({"scope": "all", "window_min": minutes, "used_pct": _pct(w), "resets_at": _ts(w.get("resets_at"))})
    for key, (model, minutes) in MODEL_WINDOWS.items():
        w = rl.get(key)
        if isinstance(w, dict) and _pct(w) is not None:
            windows.append({"scope": f"model:{model}", "window_min": minutes, "used_pct": _pct(w), "resets_at": _ts(w.get("resets_at"))})
    if not windows:
        return None
    model = (payload.get("model") or {}).get("id") if isinstance(payload.get("model"), dict) else None
    return {
        "provider": "claude",
        "observed_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": "official",
        "windows": windows,
        "blocked_until": None,
        "evidence": "statusline" + (f" ({model})" if model else ""),
    }


def write_atomic(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def run(stdin_text: str, quota_dir: Path, chain_file: Path, now: datetime | None = None) -> str:
    """Punto de entrada de la status line. Devuelve lo que hay que imprimir."""
    now = now or datetime.now(timezone.utc)
    try:
        snap = to_snapshot(json.loads(stdin_text), now)
        if snap:
            write_atomic(Path(quota_dir) / "claude.json", snap)
    except Exception:  # noqa: BLE001 - la status line nunca debe romperse por HQ
        pass
    try:
        prev = json.loads(Path(chain_file).read_text(encoding="utf-8")).get("command")
    except (OSError, ValueError):
        prev = None
    if not prev:
        return ""
    try:
        r = subprocess.run(prev, shell=True, input=stdin_text, capture_output=True, text=True, timeout=10)
        return r.stdout
    except (OSError, subprocess.SubprocessError):
        return ""


# ---------- instalación en ~/.claude/settings.json (reversible, con copia) ----------

def entry_command(repo: Path, python: str | None = None) -> str:
    py = python or sys.executable
    return f"PYTHONPATH={shlex.quote(str(repo))} {shlex.quote(py)} -m hq statusline"


def install(home: Path, hq_home: Path, repo: Path, python: str | None = None) -> str:
    settings = home / ".claude/settings.json"
    data = json.loads(settings.read_text(encoding="utf-8")) if settings.exists() else {}
    current = (data.get("statusLine") or {}).get("command", "")
    ours = entry_command(repo, python)
    if current == ours:
        return "ya estaba instalada"
    hq_home.mkdir(parents=True, exist_ok=True)
    backup = hq_home / "backups" / f"claude-settings-{datetime.now().strftime('%Y%m%d-%H%M%S')}.json"
    backup.parent.mkdir(parents=True, exist_ok=True)
    if settings.exists():
        backup.write_bytes(settings.read_bytes())
    write_atomic(hq_home / "statusline-chain.json",
                 {"command": current, "previous_statusLine": data.get("statusLine"), "backup": str(backup)})
    data["statusLine"] = {**(data.get("statusLine") or {}), "type": "command", "command": ours}
    write_atomic(settings, data)
    return f"instalada; copia en {backup}"


def uninstall(home: Path, hq_home: Path) -> str:
    settings = home / ".claude/settings.json"
    chain = hq_home / "statusline-chain.json"
    try:
        prev = json.loads(chain.read_text(encoding="utf-8")).get("previous_statusLine")
    except (OSError, ValueError):
        return "no había instalación de HQ"
    data = json.loads(settings.read_text(encoding="utf-8"))
    if prev:
        data["statusLine"] = prev
    else:
        data.pop("statusLine", None)
    write_atomic(settings, data)
    chain.unlink()
    return "restaurada la status line anterior"


def status(home: Path, repo: Path) -> str:
    try:
        cmd = (json.loads((home / ".claude/settings.json").read_text()).get("statusLine") or {}).get("command", "")
    except (OSError, ValueError):
        return "sin ajustes de Claude"
    return "instalada" if "-m hq statusline" in cmd else "no instalada (otra herramienta la ha cambiado o no se ha instalado)"
