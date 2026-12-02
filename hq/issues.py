"""Puente del dot de ChatGPT (u otra app) con Jarvis a través de issues de GitHub.

El dot crea una issue con la etiqueta `jarvis` en uno de tus repos (lo hace con tu cuenta, vía
la app de GitHub de ChatGPT). La Pi mira esas issues cada 5 minutos y las apunta como pedidos en
su cola, igual que si los escribieras en Termius: el Mac (o la Pi, si el Mac está apagado) planifica,
y lo delicado sigue esperando tu aprobación con Face ID. Nada se abre a internet: la Pi solo lee GitHub.

Reglas de seguridad:
- Solo valen issues abiertas por tu propia cuenta (los repos públicos admiten issues de cualquiera).
- Cada issue se apunta una sola vez: se marca con `jarvis-recogido` y se guarda en un registro local.
- Lo que parece una orden de terminal no se apunta.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Callable

ETIQUETA = "jarvis"
RECOGIDO = "jarvis-recogido"
MAX = 950  # la cola admite 1000 caracteres por pedido


def _labels(issue: dict) -> set[str]:
    return {(l.get("name") if isinstance(l, dict) else str(l)) for l in issue.get("labels") or []}


def elegir(issues: list[dict], owner: str) -> list[dict]:
    """Issues que hay que apuntar: abiertas, con `jarvis`, sin recoger, de tu cuenta y que no son PR."""
    out = []
    for i in issues:
        labels = _labels(i)
        if i.get("state", "open") != "open" or "pull_request" in i:
            continue
        if ETIQUETA not in labels or RECOGIDO in labels:
            continue
        if (i.get("user") or {}).get("login", "").lower() != owner.lower():
            continue
        out.append(i)
    return sorted(out, key=lambda i: i["number"])


def texto(proyecto: str, issue: dict) -> str:
    """El pedido tal y como lo trataría Jarvis si se lo dijeras: «en KOVA: título. cuerpo (issue #n)»."""
    title = " ".join((issue.get("title") or "").split())
    body = " ".join((issue.get("body") or "").split())
    cola = f" (issue #{issue['number']})"
    t = f"en {proyecto}: {title}" + (f". {body}" if body else "")
    if len(t) + len(cola) > MAX:
        t = t[: MAX - len(cola) - 1].rstrip() + "…"
    return t + cola


def gh(*args: str) -> object:
    r = subprocess.run(["gh", "api", *args], capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout).strip()[:200])
    return json.loads(r.stdout) if r.stdout.strip() else None


def asegurar_etiquetas(repo: str, api=gh) -> None:
    for name, color, desc in ((ETIQUETA, "5319e7", "Pedido para Jarvis (lo recoge la Pi)"),
                              (RECOGIDO, "c5def5", "Jarvis ya lo ha apuntado")):
        try:
            api(f"repos/{repo}/labels", "-f", f"name={name}", "-f", f"color={color}", "-f", f"description={desc}")
        except RuntimeError:
            pass  # ya existe


def recoger(repos: dict[str, str], owner: str, apuntar: Callable[[str], int], registro: Path,
            api=gh, es_shell: Callable[[str], bool] = lambda t: False) -> list[str]:
    """Apunta las issues nuevas de cada repo. Devuelve una línea por issue tratada."""
    vistos = set(json.loads(registro.read_text())) if registro.exists() else set()
    hechas = []
    for repo in repos:
        try:
            issues = api(f"repos/{repo}/issues?labels={ETIQUETA}&state=open&per_page=50") or []
        except RuntimeError as e:
            hechas.append(f"{repo}: no he podido leer las issues ({e})")
            continue
        for i in elegir(issues, owner):
            clave = f"{repo}#{i['number']}"
            if clave in vistos:
                continue
            proyecto = repo.split("/", 1)[1]
            t = texto(proyecto, i)
            if es_shell(t):
                msg = "Jarvis no lo apunta: parece una orden de terminal, no un pedido."
            else:
                try:
                    n = apuntar(t)
                except Exception as e:  # la cola puede no responder: se reintenta en la próxima vuelta
                    hechas.append(f"{clave}: la cola no lo acepta ahora ({e})")
                    continue
                msg = (f"Jarvis lo ha apuntado (pedido nº {n}). Lo planifica el Mac, o la Pi si el Mac está "
                       "apagado; si hace falta tu aprobación te aviso en el móvil.")
            vistos.add(clave)
            registro.parent.mkdir(parents=True, exist_ok=True)
            registro.write_text(json.dumps(sorted(vistos)))
            for paso in (lambda: api(f"repos/{repo}/issues/{i['number']}/comments", "-f", f"body={msg}"),
                         lambda: api(f"repos/{repo}/issues/{i['number']}/labels", "-f", f"labels[]={RECOGIDO}")):
                try:
                    paso()
                except RuntimeError:
                    pass
            hechas.append(f"{clave}: {msg}")
    return hechas
