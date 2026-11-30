"""Pedir trabajo a Jarvis aunque el Mac esté apagado (orden forzada de SSH en la Pi).

En ~/.ssh/authorized_keys de la Pi, las llaves del iPhone solo pueden ejecutar esto:
    restrict,pty,command="/usr/bin/python3 /srv/hq/app/pi/pedir.py --via iphone" <llave de Termius>
    restrict,command="/usr/bin/python3 /srv/hq/app/pi/pedir.py --via siri" <llave del atajo de Siri>

Lo que dices o escribes se guarda tal cual en la cola de la Pi. El Mac lo recoge (cada 5 minutos,
o al despertar) y lo trata como si se lo hubieras dicho a Siri: elige proyecto, planifica y te pide
aprobación para lo delicado. La Pi no piensa ni ejecuta nada: solo apunta.
El token de este dispositivo está en ~/.config/jarvis/pedidos-token (solo lo lee el usuario dani).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import select
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

URL = os.environ.get("HQ_QUEUE_URL", "http://127.0.0.1:8740")
TOKEN = Path(os.environ.get("HQ_PEDIDOS_TOKEN", Path.home() / ".config/jarvis/pedidos-token"))
AYUDA = ("Dime qué quieres y en qué proyecto, por ejemplo: en KOVA, que el historial se filtre por "
         "ejercicio. Lo apunto y el Mac se pone con ello en cuanto esté encendido.")


def read_stdin(stream, timeout: float = 3.0, limit: int = 2000) -> str:
    """Atajos a veces manda el texto por la entrada estándar en vez de como orden."""
    data = b""
    try:
        fd = stream.fileno()
    except (AttributeError, OSError, ValueError):
        return ""
    end = time.monotonic() + timeout
    while len(data) < limit:
        left = end - time.monotonic()
        if left <= 0 or not select.select([fd], [], [], left)[0]:
            break
        chunk = os.read(fd, 1024)
        if not chunk:
            break
        data += chunk
    return data.decode("utf-8", "replace").strip()


def _call(action: str, body: dict, opener=None) -> dict:
    token = TOKEN.read_text().strip()
    req = urllib.request.Request(URL.rstrip("/") + "/" + action, data=json.dumps(body).encode(), method="POST",
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    with (opener or urllib.request.build_opener(urllib.request.ProxyHandler({})).open)(req, timeout=10) as r:
        return json.loads(r.read())


def _health(opener=None) -> dict:
    req = urllib.request.Request(URL.rstrip("/") + "/health")
    with (opener or urllib.request.build_opener(urllib.request.ProxyHandler({})).open)(req, timeout=10) as r:
        return json.loads(r.read())


SHELLISH = re.compile(r"(\$\{?[A-Z_]+|`|\bexit\s*;|;\s*$|\|\s*\w|&&|>\s*/|\bsudo\b|\bcat\s+~|HISTFILE)")


def looks_like_shell(text: str) -> bool:
    """Órdenes de terminal que algunas apps mandan solas al conectar: no son pedidos de una persona."""
    return bool(SHELLISH.search(text or ""))


def handle(text: str, via: str, opener=None) -> str:
    t = " ".join((text or "").split())
    if looks_like_shell(t):
        return "Eso parece una orden de terminal, no un pedido. No lo apunto."
    low = t.lower().strip(" .,!?¿¡")
    if not low or low in ("ayuda", "hola", "help"):
        return AYUDA
    if low in ("estado", "cola", "pendientes", "como va", "cómo va"):
        try:
            n = _health(opener).get("pedidos", 0)
        except (OSError, ValueError):
            return "No consigo leer la cola ahora mismo."
        if not n:
            return "No hay pedidos esperando al Mac. Lo apuntado ya lo ha recogido."
        return f"Hay {n} pedido{'s' if n > 1 else ''} esperando a que el Mac se encienda."
    if not TOKEN.exists():
        return "Esta Pi todavía no tiene permiso para apuntar pedidos (falta el token)."
    try:
        out = _call("pedido", {"text": t}, opener)
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = json.loads(e.read()).get("error", "")
        except (OSError, ValueError):
            pass
        return f"No lo he podido apuntar: {detail or e.code}."
    except (OSError, ValueError):
        return "No lo he podido apuntar: la cola no responde."
    return (f"Apuntado, número {out.get('id')}. El Mac se pondrá con ello en cuanto esté encendido "
            "y te avisaré en el móvil.")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="pedir")
    ap.add_argument("--via", default="iphone")
    ap.add_argument("texto", nargs="*")
    a = ap.parse_args(argv)
    cmd = os.environ.get("SSH_ORIGINAL_COMMAND", "")
    if a.via == "iphone" and cmd:
        # Termius lanza órdenes propias al conectar (detectar sistema, historial…). En la llave de
        # Termius solo vale lo que escribes en la sesión interactiva: lo demás se ignora sin apuntarlo.
        print(AYUDA)
        return 0
    text = cmd or " ".join(a.texto)
    if not text.strip():
        if sys.stdin.isatty():
            print("Jarvis · Pi. El Mac recogerá lo que apuntes aquí.")
            print("Escribe «estado» para ver si hay pedidos esperando.\n")
            try:
                text = input("¿Qué quieres que haga? ")
            except (EOFError, KeyboardInterrupt):
                print()
                return 0
        else:
            text = read_stdin(sys.stdin)
    print(handle(text, a.via))
    return 0


if __name__ == "__main__":
    sys.exit(main())
