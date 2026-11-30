"""Cola persistente de la Pi (spec: "Cola persistente y confianza").

SQLite en WAL con synchronous=FULL. Estados: queued → leased → running → done | failed | needs_review.
- Tareas como datos, nunca comandos: {task_id, repo, plan_hash, profile, kind, cloud_ok, created_at}.
- Cada tarea llega firmada por el Mac (ssh-keygen -Y sign); la Pi solo guarda la clave pública y
  rechaza lo que no verifique, así una Pi comprometida no puede inventar tareas.
- Idempotencia: task_id + attempt. Un resultado repetido se ignora.
- Al arrancar, `sweep()` devuelve a queued los leases caducados si quedan intentos; si no, failed.
  Una tarea que llegó a running y caducó pasa a needs_review: nunca se relanza sola.
Sin dependencias: solo biblioteca estándar.
"""
from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
from pathlib import Path

LEASE_SECONDS = 15 * 60
KINDS_DEFAULT = ("run", "test", "audit")
_TASK_ID = re.compile(r"^[a-z0-9][a-z0-9-]{2,63}$")
_PLAN = re.compile(r"^sha256:[0-9a-f]{64}$")

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
  task_id     TEXT PRIMARY KEY,
  repo        TEXT NOT NULL,
  plan_hash   TEXT NOT NULL,
  profile     TEXT NOT NULL,
  kind        TEXT NOT NULL,
  cloud_ok    INTEGER NOT NULL DEFAULT 0,
  created_at  TEXT NOT NULL,
  payload     TEXT NOT NULL,
  signature   TEXT NOT NULL,
  state       TEXT NOT NULL DEFAULT 'queued',
  attempt     INTEGER NOT NULL DEFAULT 0,
  max_attempts INTEGER NOT NULL DEFAULT 1,
  lease_owner TEXT,
  lease_until REAL,
  updated_at  REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS results (
  task_id TEXT NOT NULL,
  attempt INTEGER NOT NULL,
  outcome TEXT NOT NULL,
  detail  TEXT NOT NULL,
  at      REAL NOT NULL,
  PRIMARY KEY (task_id, attempt)
);
CREATE TABLE IF NOT EXISTS pedidos (
  id       INTEGER PRIMARY KEY AUTOINCREMENT,
  text     TEXT NOT NULL,
  via      TEXT NOT NULL,
  at       REAL NOT NULL,
  state    TEXT NOT NULL DEFAULT 'nuevo',
  taken_at REAL
);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  at REAL NOT NULL, task_id TEXT, kind TEXT NOT NULL, detail TEXT
);
"""

FINAL = ("done", "failed", "needs_review")


class QueueError(Exception):
    pass


def canonical(task: dict) -> str:
    keep = ("task_id", "repo", "plan_hash", "profile", "kind", "cloud_ok", "created_at")
    missing = [k for k in keep if k not in task]
    if missing:
        raise QueueError("faltan campos: " + ", ".join(missing))
    return json.dumps({k: task[k] for k in keep}, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


class Queue:
    def __init__(self, path: Path, verifier=None, kinds=KINDS_DEFAULT, clock=time.time):
        """verifier(texto, firma) -> bool. Sin verificador no se acepta nada."""
        self.path = Path(path)
        self.verifier = verifier
        self.kinds = tuple(kinds)
        self.clock = clock
        self.db = sqlite3.connect(self.path, isolation_level=None, timeout=10, check_same_thread=False)
        self.lock = threading.RLock()
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.executescript(SCHEMA)

    def close(self):
        self.db.close()

    def _event(self, task_id, kind, detail=""):
        self.db.execute("INSERT INTO events (at, task_id, kind, detail) VALUES (?,?,?,?)",
                        (self.clock(), task_id, kind, detail))

    def _tx(self):
        return _Tx(self.db, self.lock)

    # --- API: enqueue, lease, heartbeat, start, result --------------------------
    def enqueue(self, task: dict, signature: str, max_attempts: int = 1) -> str:
        text = canonical(task)
        if not _TASK_ID.match(str(task["task_id"])):
            raise QueueError("task_id no válido")
        if not _PLAN.match(str(task["plan_hash"])):
            raise QueueError("plan_hash no válido")
        if task["kind"] not in self.kinds:
            raise QueueError(f"kind no permitido: {task['kind']}")
        if self.verifier is None or not self.verifier(text, signature):
            raise QueueError("firma no válida: la tarea no viene del Mac")
        with self._tx():
            row = self.db.execute("SELECT payload FROM tasks WHERE task_id=?", (task["task_id"],)).fetchone()
            if row:
                if row["payload"] == text:
                    return "duplicada"
                raise QueueError("task_id ya existe con otro contenido")
            self.db.execute(
                "INSERT INTO tasks (task_id, repo, plan_hash, profile, kind, cloud_ok, created_at, payload, "
                "signature, max_attempts, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (task["task_id"], task["repo"], task["plan_hash"], task["profile"], task["kind"],
                 int(bool(task["cloud_ok"])), task["created_at"], text, signature, max_attempts, self.clock()))
            self._event(task["task_id"], "enqueue")
        return "encolada"

    def lease(self, owner: str, kinds: tuple[str, ...] | None = None) -> dict | None:
        """Entrega la tarea más antigua en cola. 1 a la vez por diseño (lo controla el llamante)."""
        kinds = tuple(kinds or self.kinds)
        now = self.clock()
        with self._tx():
            q = ",".join("?" * len(kinds))
            row = self.db.execute(
                f"SELECT * FROM tasks WHERE state='queued' AND kind IN ({q}) ORDER BY created_at, task_id LIMIT 1",
                kinds).fetchone()
            if not row:
                return None
            attempt = row["attempt"] + 1
            self.db.execute("UPDATE tasks SET state='leased', attempt=?, lease_owner=?, lease_until=?, updated_at=? "
                            "WHERE task_id=? AND state='queued'",
                            (attempt, owner, now + LEASE_SECONDS, now, row["task_id"]))
            self._event(row["task_id"], "lease", f"{owner} intento {attempt}")
        return {"task": json.loads(row["payload"]), "signature": row["signature"], "attempt": attempt,
                "lease_until": now + LEASE_SECONDS}

    def heartbeat(self, task_id: str, owner: str, attempt: int) -> bool:
        now = self.clock()
        with self._tx():
            cur = self.db.execute("UPDATE tasks SET lease_until=?, updated_at=? WHERE task_id=? AND lease_owner=? "
                                  "AND attempt=? AND state IN ('leased','running')",
                                  (now + LEASE_SECONDS, now, task_id, owner, attempt))
        return cur.rowcount == 1

    def start(self, task_id: str, owner: str, attempt: int) -> bool:
        with self._tx():
            cur = self.db.execute("UPDATE tasks SET state='running', updated_at=? WHERE task_id=? AND lease_owner=? "
                                  "AND attempt=? AND state='leased'", (self.clock(), task_id, owner, attempt))
            if cur.rowcount:
                self._event(task_id, "running", owner)
        return cur.rowcount == 1

    def result(self, task_id: str, attempt: int, outcome: str, detail: str = "") -> str:
        if outcome not in FINAL:
            raise QueueError(f"resultado no válido: {outcome}")
        with self._tx():
            if self.db.execute("SELECT 1 FROM results WHERE task_id=? AND attempt=?", (task_id, attempt)).fetchone():
                return "repetido"
            row = self.db.execute("SELECT attempt, state FROM tasks WHERE task_id=?", (task_id,)).fetchone()
            if not row or row["attempt"] != attempt or row["state"] in FINAL:
                return "ignorado"
            self.db.execute("INSERT INTO results VALUES (?,?,?,?,?)", (task_id, attempt, outcome, detail[:4000],
                                                                       self.clock()))
            self.db.execute("UPDATE tasks SET state=?, lease_owner=NULL, lease_until=NULL, updated_at=? "
                            "WHERE task_id=?", (outcome, self.clock(), task_id))
            self._event(task_id, "result", outcome)
        return "guardado"

    # --- recuperación ---------------------------------------------------------------
    def sweep(self) -> dict:
        now = self.clock()
        out = {"requeued": 0, "failed": 0, "needs_review": 0}
        with self._tx():
            rows = self.db.execute("SELECT task_id, state, attempt, max_attempts FROM tasks "
                                   "WHERE state IN ('leased','running') AND lease_until < ?", (now,)).fetchall()
            for r in rows:
                if r["state"] == "running":
                    new = "needs_review"
                elif r["attempt"] < r["max_attempts"]:
                    new = "queued"
                else:
                    new = "failed"
                self.db.execute("UPDATE tasks SET state=?, lease_owner=NULL, lease_until=NULL, updated_at=? "
                                "WHERE task_id=?", (new, now, r["task_id"]))
                self._event(r["task_id"], "sweep", f"{r['state']} -> {new}")
                out["requeued" if new == "queued" else new] += 1
        return out

    # --- pedidos sueltos desde el iPhone (texto, sin plan ni firma del Mac) -----------
    # No son tareas: el Mac los recoge y los trata como si se los hubieras dicho a Siri, así que pasan
    # por el planificador, las reglas y las aprobaciones de siempre. La Pi solo los guarda.
    MAX_PEDIDO = 1000
    MAX_ABIERTOS = 50

    def pedido(self, text: str, via: str) -> int:
        text = " ".join(str(text or "").split())
        if not text:
            raise QueueError("pedido vacío")
        if len(text) > self.MAX_PEDIDO:
            raise QueueError("pedido demasiado largo")
        if not re.match(r"^[a-z0-9-]{1,20}$", via or ""):
            raise QueueError("origen no válido")
        with self._tx():
            n = self.db.execute("SELECT COUNT(*) FROM pedidos WHERE state='nuevo'").fetchone()[0]
            if n >= self.MAX_ABIERTOS:
                raise QueueError("demasiados pedidos sin recoger")
            cur = self.db.execute("INSERT INTO pedidos (text, via, at) VALUES (?,?,?)", (text, via, self.clock()))
            self._event(None, "pedido", f"{via} #{cur.lastrowid}")
        return cur.lastrowid

    def pedidos_tomar(self, owner: str, limit: int = 5) -> list[dict]:
        """El Mac se lleva los pedidos nuevos (más antiguos primero). Cada uno se entrega una sola vez."""
        now = self.clock()
        with self._tx():
            rows = self.db.execute("SELECT id, text, via, at FROM pedidos WHERE state='nuevo' ORDER BY id LIMIT ?",
                                   (int(limit),)).fetchall()
            for r in rows:
                self.db.execute("UPDATE pedidos SET state='tomado', taken_at=? WHERE id=? AND state='nuevo'",
                                (now, r["id"]))
                self._event(None, "pedido_tomado", f"{owner} #{r['id']}")
        return [dict(r) for r in rows]

    def pedidos_abiertos(self) -> int:
        with self.lock:
            return self.db.execute("SELECT COUNT(*) FROM pedidos WHERE state='nuevo'").fetchone()[0]

    def get(self, task_id: str) -> dict | None:
        with self.lock:
            row = self.db.execute("SELECT * FROM tasks WHERE task_id=?", (task_id,)).fetchone()
            return dict(row) if row else None

    def counts(self) -> dict:
        with self.lock:
            return {r["state"]: r["n"] for r in self.db.execute("SELECT state, COUNT(*) n FROM tasks GROUP BY state")}


class _Tx:
    def __init__(self, db, lock):
        self.db, self.lock = db, lock

    def __enter__(self):
        self.lock.acquire()
        self.db.execute("BEGIN IMMEDIATE")

    def __exit__(self, exc_type, exc, tb):
        try:
            self.db.execute("ROLLBACK" if exc_type else "COMMIT")
        finally:
            self.lock.release()
        return False
