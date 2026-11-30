"""Ayudas del Mac para preparar la Pi: llave SSH de administración y token de la cola."""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import subprocess
from pathlib import Path


def ssh_key(home: Path) -> str:
    key = home / ".ssh" / "jarvis_pi_ed25519"
    if not key.exists():
        key.parent.mkdir(mode=0o700, exist_ok=True)
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "jarvis-mac->pi", "-f", str(key)],
                       check=True)
    cfg = home / ".ssh" / "config"
    block = ("\n# Jarvis: administración de la Pi\nHost jarvis-pi jarvis-pi.local\n"
             f"  HostName jarvis-pi.local\n  User dani\n  IdentityFile {key}\n  IdentitiesOnly yes\n")
    text = cfg.read_text() if cfg.exists() else ""
    if "Host jarvis-pi" not in text:
        cfg.write_text(text + block)
        os.chmod(cfg, 0o600)
    return (key.with_suffix(".pub") if key.with_suffix(".pub").exists() else Path(str(key) + ".pub")).read_text().strip()


def token(hq_home: Path, device: str = "mac") -> dict:
    """Crea el token del dispositivo (se queda en el Mac) y devuelve la línea para tokens.json de la Pi."""
    path = hq_home / f"pi-token-{device}"
    if not path.exists():
        hq_home.mkdir(parents=True, exist_ok=True)
        path.write_text(secrets.token_urlsafe(32))
        os.chmod(path, 0o600)
    digest = hashlib.sha256(path.read_text().strip().encode()).hexdigest()
    can = (["enqueue", "lease", "start", "heartbeat", "result", "pedidos"] if device == "mac"
           else ["pedido"] if device == "iphone" else [])
    return {digest: {"device": device, "can": can}}


def tokens_json(entries: dict) -> str:
    return json.dumps(entries, indent=2)
