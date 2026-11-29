"""jarvis estado: las últimas tareas de Jarvis, su resultado y su PR. También desde Termius."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

LABEL = {"listo": "✓ lista", "checks_fallan": "✗ checks fallan", "revision_changes": "! revisión pide cambios",
         "revision_block": "✗ revisión bloquea", "revision_error": "! revisión sin veredicto"}


def _events(run: Path) -> list[dict]:
    f = run / "events.jsonl"
    if not f.exists():
        return []
    out = []
    for line in f.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def runs(hq_home: Path, limit: int = 8) -> list[dict]:
    root = hq_home / "runs"
    if not root.exists():
        return []
    out = []
    for run in sorted((p for p in root.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime, reverse=True)[:limit]:
        try:
            plan = json.loads((run / "plan.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        ev = _events(run)
        done = next((e for e in reversed(ev) if e["kind"] == "done"), None)
        if done:
            state = LABEL.get(done.get("outcome"), done.get("outcome", "?"))
        elif (run / "approval.json").exists():
            state = "⏳ esperando tu aprobación"
        elif any(e["kind"] in ("codex", "checks", "review") for e in ev):
            state = "⚙ en marcha o interrumpida"
        else:
            state = "· sin empezar"
        when = datetime.fromtimestamp(run.stat().st_mtime, timezone.utc).astimezone()
        out.append({"goal": plan.get("goal", "?"), "state": state, "pr": (done or {}).get("pr"),
                    "when": when.strftime("%d/%m %H:%M")})
    return out


def text(hq_home: Path, limit: int = 8) -> str:
    rs = runs(hq_home, limit)
    if not rs:
        return "Jarvis: todavía no hay tareas."
    lines = ["Jarvis · últimas tareas:"]
    for r in rs:
        lines.append(f"{r['when']}  {r['state']}\n    {r['goal'][:90]}" + (f"\n    {r['pr']}" if r["pr"] else ""))
    return "\n".join(lines)
