"""Firmas SSH (ssh-keygen -Y) para las aprobaciones hechas en el Mac con Touch ID.

La llave vive en el Secure Enclave (sc_auth + /usr/lib/ssh-keychain.dylib): firmar exige el dedo.
Aquí solo se firma y se verifica un texto canónico; la decisión la registra approvals.Store.
"""
from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path

NAMESPACE = "hq-approval"
SK_PROVIDER = "/usr/lib/ssh-keychain.dylib"
SSH_KEYGEN = "/usr/bin/ssh-keygen" if Path("/usr/bin/ssh-keygen").exists() else "ssh-keygen"


class SignError(Exception):
    pass


def default_key(hq_home: Path) -> Path | None:
    keys = sorted((hq_home / "keys").glob("id_*sk_rk*")) if (hq_home / "keys").exists() else []
    keys = [k for k in keys if k.suffix != ".pub"]
    return keys[0] if keys else None


def _env() -> dict:
    env = dict(os.environ)
    if Path(SK_PROVIDER).exists():
        env["SSH_SK_PROVIDER"] = SK_PROVIDER
    env.update({"SSH_ASKPASS": "/usr/bin/true", "SSH_ASKPASS_REQUIRE": "force"})
    return env


def sign(text: str, key: Path, namespace: str = NAMESPACE, timeout: int = 90) -> str:
    with tempfile.TemporaryDirectory() as d:
        msg = Path(d) / "msg"
        msg.write_text(text, encoding="utf-8")
        r = subprocess.run([SSH_KEYGEN, "-Y", "sign", "-f", str(key), "-n", namespace, str(msg)],
                           capture_output=True, text=True, env=_env(), timeout=timeout)
        sig = Path(str(msg) + ".sig")
        if r.returncode != 0 or not sig.exists():
            raise SignError((r.stderr or "firma cancelada").strip().splitlines()[-1][:200])
        return sig.read_text(encoding="utf-8")


def verify(text: str, signature: str, allowed_signers: Path, identity: str, namespace: str = NAMESPACE) -> bool:
    with tempfile.TemporaryDirectory() as d:
        sig = Path(d) / "sig"
        sig.write_text(signature, encoding="utf-8")
        r = subprocess.run([SSH_KEYGEN, "-Y", "verify", "-f", str(allowed_signers), "-I", identity,
                            "-n", namespace, "-s", str(sig)], input=text, capture_output=True, text=True)
        return r.returncode == 0
