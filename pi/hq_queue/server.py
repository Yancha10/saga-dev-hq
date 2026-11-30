"""API mínima de la cola: enqueue, lease, heartbeat, start, result (+ health).

Escucha solo en 127.0.0.1; se publica dentro de la tailnet con `tailscale serve` (nunca Funnel).
Autenticación: token por dispositivo (cabecera Authorization: Bearer) guardado como sha256 en
/srv/hq/etc/tokens.json, y, si existe, la cabecera de identidad de Tailscale debe coincidir.
Las tareas se verifican con la clave pública del Mac (ssh-keygen -Y verify, namespace hq-task).
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import subprocess
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .queue import Queue, QueueError

NAMESPACE = "hq-task"
MAX_BODY = 64 * 1024


def ssh_verifier(allowed_signers: Path, identity: str):
    def verify(text: str, signature: str) -> bool:
        if not allowed_signers.exists() or "BEGIN SSH SIGNATURE" not in signature:
            return False
        with tempfile.TemporaryDirectory() as d:
            sig = Path(d) / "sig"
            sig.write_text(signature)
            r = subprocess.run(["ssh-keygen", "-Y", "verify", "-f", str(allowed_signers), "-I", identity,
                                "-n", NAMESPACE, "-s", str(sig)], input=text, capture_output=True, text=True)
            return r.returncode == 0
    return verify


def load_tokens(path: Path) -> dict[str, dict]:
    """{"<sha256 del token>": {"device": "mac", "login": "usuario@", "can": ["enqueue","lease",...]}}"""
    if not path.exists():
        return {}
    return json.loads(path.read_text())


def make_handler(queue: Queue, tokens: dict[str, dict]):
    class H(BaseHTTPRequestHandler):
        server_version = "jarvis-queue/1"

        def log_message(self, fmt, *args):  # sin logs con cabeceras ni cuerpos
            pass

        def _send(self, code: int, data: dict):
            body = json.dumps(data, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _auth(self, action: str) -> dict | None:
            auth = self.headers.get("Authorization", "")
            if not auth.startswith("Bearer "):
                return None
            digest = hashlib.sha256(auth[7:].strip().encode()).hexdigest()
            dev = next((v for k, v in tokens.items() if hmac.compare_digest(k, digest)), None)
            if not dev or action not in dev.get("can", []):
                return None
            login = self.headers.get("Tailscale-User-Login")
            if dev.get("login") and login and login != dev["login"]:
                return None
            return dev

        def do_GET(self):
            if self.path == "/health":
                return self._send(200, {"ok": True, "counts": queue.counts(), "pedidos": queue.pedidos_abiertos()})
            self._send(404, {"error": "no existe"})

        def do_POST(self):
            action = self.path.strip("/")
            if action not in ("enqueue", "lease", "heartbeat", "start", "result", "pedido", "pedidos"):
                return self._send(404, {"error": "no existe"})
            dev = self._auth(action)
            if not dev:
                return self._send(403, {"error": "no autorizado"})
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                return self._send(413, {"error": "demasiado grande"})
            try:
                data = json.loads(self.rfile.read(n) or b"{}")
                owner = dev["device"]
                if action == "pedido":
                    out = {"id": queue.pedido(data["text"], owner)}
                elif action == "pedidos":
                    out = {"pedidos": queue.pedidos_tomar(owner, int(data.get("limit", 5)))}
                elif action == "enqueue":
                    out = {"status": queue.enqueue(data["task"], data["signature"])}
                elif action == "lease":
                    out = {"lease": queue.lease(owner, tuple(data.get("kinds") or ()) or None)}
                elif action == "heartbeat":
                    out = {"ok": queue.heartbeat(data["task_id"], owner, int(data["attempt"]))}
                elif action == "start":
                    out = {"ok": queue.start(data["task_id"], owner, int(data["attempt"]))}
                else:
                    out = {"status": queue.result(data["task_id"], int(data["attempt"]), data["outcome"],
                                                  str(data.get("detail", "")))}
            except (QueueError, KeyError, ValueError, TypeError) as e:
                return self._send(400, {"error": str(e)})
            self._send(200, out)
    return H


def main(argv=None):
    ap = argparse.ArgumentParser(prog="jarvis-queue")
    ap.add_argument("--root", default="/srv/hq")
    ap.add_argument("--port", type=int, default=8740)
    ap.add_argument("--identity", default=os.environ.get("HQ_SIGNER", "dani"))
    a = ap.parse_args(argv)
    root = Path(a.root)
    q = Queue(root / "queue.db", verifier=ssh_verifier(root / "etc/allowed_signers", a.identity))
    swept = q.sweep()
    print(f"jarvis-queue: barrido al arrancar {swept}", flush=True)
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), make_handler(q, load_tokens(root / "etc/tokens.json")))
    srv.serve_forever()


if __name__ == "__main__":
    main()
