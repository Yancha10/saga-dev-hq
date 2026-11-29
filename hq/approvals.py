"""Aprobaciones de HQ: peticiones pendientes, registro encadenado y canal SSH del iPhone.

Flujo:
  1. HQ crea una petición pendiente ligada al hash del plan (`request`).
  2. Dani la aprueba desde el iPhone: la app se conecta por SSH al Mac con una
     llave guardada en el chip del iPhone (Face ID). En authorized_keys esa llave
     tiene `restrict,command=...`, así que solo puede ejecutar `hq ssh-approve`.
  3. La aprobación queda en un registro JSONL encadenado por hashes; cada
     aprobación se consume una sola vez (`consume`), lo que impide reutilizarla.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shlex
from datetime import datetime, timedelta, timezone
from pathlib import Path

GENESIS = "0" * 64
_ID = re.compile(r"^[a-z0-9]{6}$")
_LABEL = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
_KEYTYPES = ("ecdsa-sha2-nistp256", "sk-ecdsa-sha2-nistp256@openssh.com", "ssh-ed25519", "sk-ssh-ed25519@openssh.com")


class ApprovalError(Exception):
    pass


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def _iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def _short(h: str) -> str:
    return h.removeprefix("sha256:")[:8]


def _canon(d: dict) -> bytes:
    return json.dumps(d, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def signed_text(record: dict) -> str:
    """Lo que se firma: la decisión sin campos del registro (seq, prev, hash, sig)."""
    keep = ("type", "id", "task", "plan_hash", "approved", "approver", "via", "at")
    return _canon({k: record[k] for k in keep}).decode()


class Store:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.pending = self.root / "pending"
        self.ledger = self.root / "ledger.jsonl"

    # --- registro encadenado -------------------------------------------------
    def entries(self) -> list[dict]:
        if not self.ledger.exists():
            return []
        return [json.loads(l) for l in self.ledger.read_text(encoding="utf-8").splitlines() if l.strip()]

    def verify(self) -> list[dict]:
        prev = GENESIS
        out = self.entries()
        for i, e in enumerate(out):
            body = {k: v for k, v in e.items() if k != "hash"}
            if e.get("seq") != i or e.get("prev") != prev:
                raise ApprovalError(f"registro roto en la entrada {i}")
            if hashlib.sha256(_canon(body)).hexdigest() != e.get("hash"):
                raise ApprovalError(f"hash incorrecto en la entrada {i}")
            prev = e["hash"]
        return out

    def _append(self, record: dict) -> dict:
        entries = self.verify()
        record = dict(record, seq=len(entries), prev=entries[-1]["hash"] if entries else GENESIS)
        record["hash"] = hashlib.sha256(_canon(record)).hexdigest()
        self.root.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.ledger, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            os.write(fd, (json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n").encode())
            os.fsync(fd)
        finally:
            os.close(fd)
        return record

    # --- peticiones pendientes ----------------------------------------------
    def request(self, task: str, plan_hash: str, summary: str, ttl_hours: int = 24, now: datetime | None = None) -> dict:
        if not re.fullmatch(r"(sha256:)?[0-9a-f]{64}", plan_hash):
            raise ApprovalError("plan_hash debe ser sha256 en hexadecimal")
        now = now or _now()
        self.pending.mkdir(parents=True, exist_ok=True)
        while True:
            pid = "".join(secrets.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(6))
            if not (self.pending / f"{pid}.json").exists():
                break
        req = {"id": pid, "task": task, "plan_hash": plan_hash, "summary": summary[:200],
               "created_at": _iso(now), "expires_at": _iso(now + timedelta(hours=ttl_hours))}
        (self.pending / f"{pid}.json").write_text(json.dumps(req, ensure_ascii=False, indent=2), encoding="utf-8")
        return req

    def list_pending(self, now: datetime | None = None) -> list[dict]:
        now = now or _now()
        if not self.pending.exists():
            return []
        out = []
        for p in sorted(self.pending.glob("*.json")):
            req = json.loads(p.read_text(encoding="utf-8"))
            if _parse(req["expires_at"]) > now:
                out.append(req)
        return out

    def _take(self, pid: str, now: datetime) -> dict:
        if not _ID.match(pid):
            raise ApprovalError("id no válido")
        path = self.pending / f"{pid}.json"
        if not path.exists():
            raise ApprovalError(f"no hay ninguna petición pendiente {pid}")
        req = json.loads(path.read_text(encoding="utf-8"))
        if _parse(req["expires_at"]) <= now:
            path.unlink()
            raise ApprovalError(f"la petición {pid} ha caducado")
        path.unlink()
        return req

    def peek(self, pid: str, now: datetime | None = None) -> dict:
        now = now or _now()
        if not _ID.match(pid):
            raise ApprovalError("id no válido")
        path = self.pending / f"{pid}.json"
        if not path.exists():
            raise ApprovalError(f"no hay ninguna petición pendiente {pid}")
        req = json.loads(path.read_text(encoding="utf-8"))
        if _parse(req["expires_at"]) <= now:
            path.unlink()
            raise ApprovalError(f"la petición {pid} ha caducado")
        return req

    def decide(self, pid: str, approved: bool, approver: str, via: str, now: datetime | None = None,
               signer=None) -> dict:
        """signer(texto) -> firma; si se da, la decisión queda firmada (Touch ID en el Mac)."""
        now = now or _now()
        if not _ID.match(pid):
            raise ApprovalError("id no válido")
        req = self.peek(pid, now)
        record = {"type": "decision", "id": pid, "task": req["task"], "plan_hash": req["plan_hash"],
                  "approved": approved, "approver": approver, "via": via, "at": _iso(now)}
        if signer is not None:
            record["sig"] = signer(signed_text(record))
        self._take(pid, now)
        return self._append(record)

    # --- uso de una aprobación (una sola vez) -------------------------------
    def status(self, pid: str, plan_hash: str) -> str:
        decision, consumed = None, False
        for e in self.verify():
            if e["id"] != pid:
                continue
            if e["type"] == "decision":
                decision = e
            elif e["type"] == "consumed":
                consumed = True
        if decision is None:
            return "pending"
        if decision["plan_hash"] != plan_hash:
            return "hash_mismatch"
        if not decision["approved"]:
            return "rejected"
        return "consumed" if consumed else "approved"

    def consume(self, pid: str, plan_hash: str, now: datetime | None = None) -> dict:
        st = self.status(pid, plan_hash)
        if st != "approved":
            raise ApprovalError(f"la aprobación {pid} no se puede usar ({st})")
        return self._append({"type": "consumed", "id": pid, "plan_hash": plan_hash, "at": _iso(now or _now())})


# --- canal SSH ---------------------------------------------------------------
HELP = ("Órdenes: aprobar | rechazar (si solo hay una) · aprobar <id> · rechazar <id> · pendientes · estado · salir")


def ssh_command(store: Store, key_label: str, original: str | None, now: datetime | None = None) -> tuple[int, str]:
    """Ejecuta lo que pide el iPhone. Devuelve (código de salida, texto)."""
    if not _LABEL.match(key_label or ""):
        return 2, "llave sin etiqueta válida"
    try:
        parts = shlex.split(original or "pendientes")
    except ValueError:
        return 2, HELP
    verb = parts[0].lower() if parts else "pendientes"
    if verb == "estado" and len(parts) == 1:
        from .estado import text
        return 0, text(store.root.parent.parent)
    try:
        if verb in ("pendientes", "list", "ls") and len(parts) == 1:
            reqs = store.list_pending(now)
            if not reqs:
                return 0, "Jarvis: no hay nada pendiente de aprobar."
            lines = [f"[{r['id']}] {r['summary']}\n    tarea: {r['task']} · huella del plan {_short(r['plan_hash'])}"
                     for r in reqs]
            hint = (f"\nEscribe «aprobar» o «rechazar»." if len(reqs) == 1
                    else "\nEscribe «aprobar <id>», por ejemplo: aprobar " + reqs[0]["id"])
            return 0, "Jarvis · pendiente de tu aprobación:\n" + "\n".join(lines) + "\n" + hint
        if verb in ("si", "sí", "ok"):
            verb = "aprobar"
        if verb in ("no",):
            verb = "rechazar"
        if verb in ("aprobar", "rechazar") and len(parts) == 1:
            reqs = store.list_pending(now)
            if len(reqs) != 1:
                return 2, ("No hay nada pendiente." if not reqs else
                           "Hay varias pendientes: escribe «aprobar <id>» con el id entre corchetes.")
            parts = [verb, reqs[0]["id"]]
        if verb in ("aprobar", "rechazar") and len(parts) == 2:
            pid = parts[1].lower().strip("[]")
            e = store.decide(pid, verb == "aprobar", key_label, "ssh", now)
            word = "Aprobada" if e["approved"] else "Rechazada"
            return 0, f"{word}: {e['task']} (plan {_short(e['plan_hash'])}), registro #{e['seq']}"
    except ApprovalError as err:
        return 1, f"No hecho: {err}"
    return 2, HELP


def interactive(store: Store, key_label: str, read=input, write=print, max_cmds: int = 10) -> int:
    """Sesión corta para Termius: enseña lo pendiente y acepta unas pocas órdenes."""
    code, text = ssh_command(store, key_label, "pendientes")
    write(text)
    if "no hay nada" in text:
        from .estado import text as estado
        write("\n" + estado(store.root.parent.parent, limit=5))
        return code
    for _ in range(max_cmds):
        try:
            line = read("\njarvis> ").strip()
        except EOFError:
            break
        if line.lower() in ("", "salir", "exit", "q"):
            break
        code, text = ssh_command(store, key_label, line)
        write(text)
    return 0


def parse_pubkey(text: str) -> tuple[str, str]:
    parts = text.strip().split()
    if len(parts) < 2 or parts[0] not in _KEYTYPES or not re.fullmatch(r"[A-Za-z0-9+/=]+", parts[1]):
        raise ApprovalError("eso no parece una llave pública SSH válida (se espera ecdsa-sha2-nistp256 AAAA...)")
    return parts[0], parts[1]


def authorized_line(pubkey: str, label: str, python: str, repo: Path, mode: str = "approve") -> str:
    if not _LABEL.match(label):
        raise ApprovalError("etiqueta no válida")
    ktype, kdata = parse_pubkey(pubkey)
    for v in (python, str(repo)):
        if '"' in v or "\\" in v or "\n" in v:
            raise ApprovalError("ruta con caracteres no admitidos")
    if mode == "voz":
        cmd = f"PYTHONPATH={shlex.quote(str(repo))} {shlex.quote(python)} -m hq voz"
        return f'restrict,command="{cmd}" {ktype} {kdata} saga-hq-{label}'
    cmd = f"PYTHONPATH={shlex.quote(str(repo))} {shlex.quote(python)} -m hq ssh-approve --key {label}"
    return f'restrict,pty,command="{cmd}" {ktype} {kdata} saga-hq-{label}'


def install_key(authorized_keys: Path, line: str) -> str:
    """Añade (o sustituye) la línea de una etiqueta en authorized_keys, sin tocar el resto."""
    label = line.rsplit(" ", 1)[-1]
    authorized_keys.parent.mkdir(mode=0o700, exist_ok=True)
    old = authorized_keys.read_text(encoding="utf-8").splitlines() if authorized_keys.exists() else []
    kept = [l for l in old if not l.endswith(" " + label)]
    authorized_keys.write_text("\n".join(kept + [line]) + "\n", encoding="utf-8")
    os.chmod(authorized_keys, 0o600)
    return "sustituida" if len(kept) != len(old) else "añadida"
