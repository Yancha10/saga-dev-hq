"""Entorno en lista blanca para lanzar agentes (spec v1.1, cambios 5 y 7).

Primero eliminar, después detectar: ningún agente hereda claves de API ni SSH_AUTH_SOCK.
Se usará en Fase 3; existe ya para poder probarlo.
"""
from __future__ import annotations

ALLOWED = ("PATH", "HOME", "LANG", "LC_ALL", "LC_CTYPE", "TERM", "USER", "SHELL", "TMPDIR", "COLORTERM")


def clean_env(env: dict, extra: dict | None = None) -> dict:
    out = {k: env[k] for k in ALLOWED if k in env}
    if extra:
        out.update(extra)
    return out
