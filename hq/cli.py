"""Interfaz de línea de comandos de HQ (Fase 1)."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import __version__, billing, doctor, policy, quota
from .plan import PlanError, check_file
from .route import narrate, route
from .skills import build_index


def hq_home() -> Path:
    return Path(os.environ.get("HQ_HOME", "~/.saga-hq")).expanduser()


def _write(path: str | None, data: dict) -> None:
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    if path in (None, "-"):
        return
    Path(path).write_text(text, encoding="utf-8")


def cmd_doctor(a) -> int:
    checks = doctor.run()
    print(json.dumps(checks, ensure_ascii=False, indent=2) if a.json else doctor.render(checks))
    return 1 if any(c["state"] == "fail" for c in checks) else 0


def cmd_plan_check(a) -> int:
    pol = policy.load(a.policy_dir)
    try:
        plan = check_file(Path(a.plan), pol)
    except PlanError as e:
        print("PLAN inválido:", *(f"  - {x}" for x in e.errors), sep="\n", file=sys.stderr)
        return 2
    _write(a.output, plan)
    if a.output in (None, "-"):
        print(json.dumps(plan, ensure_ascii=False, indent=2))
    return 0


def cmd_route(a) -> int:
    if not a.dry_run:
        print("La ejecución real llega en la Fase 3. Usa --dry-run.", file=sys.stderr)
        return 3
    pol = policy.load(a.policy_dir)
    try:
        plan = check_file(Path(a.plan), pol)
    except PlanError as e:
        print("PLAN inválido:", *(f"  - {x}" for x in e.errors), sep="\n", file=sys.stderr)
        return 2
    quotas = quota.load_dir(Path(a.quota_dir) if a.quota_dir else hq_home() / "state/quota")
    findings = billing.check(repo=Path(a.plan).resolve().parent, run_commands=False)
    idx = build_index()
    index = idx if idx["skills"] else None
    now = quota.parse_ts(a.now) if a.now else quota.now_utc()
    r = route(plan, pol, quotas, findings, index, now, profile=a.profile, dry_run=True)
    _write(a.output, r)
    print(json.dumps(r, ensure_ascii=False, indent=2) if a.json else narrate(r))
    return {"proceed": 0, "ask": 10, "abort": 11}[r["decision"]]


def cmd_quota(a) -> int:
    directory = Path(a.quota_dir) if a.quota_dir else hq_home() / "state/quota"
    snaps = quota.load_dir(directory)
    now = quota.now_utc()
    for p in quota.PROVIDERS:
        s = quota.status(snaps.get(p), now, 100.0)
        print(f"{p:7} {s['state']:8} {s['reason']}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="hq", description="Saga Dev HQ — Fase 1 (sin ejecución de agentes)")
    ap.add_argument("--version", action="version", version=f"hq {__version__}")
    ap.add_argument("--policy-dir", default=None, help="carpeta de políticas (por defecto ./policy del paquete)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("doctor", help="diagnóstico de solo lectura")
    d.add_argument("--json", action="store_true")
    d.set_defaults(fn=cmd_doctor)

    p = sub.add_parser("plan-check", help="valida PLAN.md y escribe plan.json")
    p.add_argument("plan")
    p.add_argument("-o", "--output", default=None)
    p.set_defaults(fn=cmd_plan_check)

    r = sub.add_parser("route", help="decide agente, modelo y skills por subtarea")
    r.add_argument("plan")
    r.add_argument("--dry-run", action="store_true", help="explica sin lanzar nada (obligatorio en Fase 1)")
    r.add_argument("--profile", choices=["eco", "auto", "turbo", "premium"])
    r.add_argument("--quota-dir", default=None)
    r.add_argument("--now", default=None, help="instante ISO para pruebas reproducibles")
    r.add_argument("-o", "--output", default=None)
    r.add_argument("--json", action="store_true")
    r.set_defaults(fn=cmd_route)

    qp = sub.add_parser("quota", help="estado de las instantáneas de cuota")
    qp.add_argument("--quota-dir", default=None)
    qp.set_defaults(fn=cmd_quota)

    a = ap.parse_args(argv)
    try:
        return a.fn(a)
    except policy.PolicyError as e:
        print(f"Política inválida: {e}", file=sys.stderr)
        return 4
