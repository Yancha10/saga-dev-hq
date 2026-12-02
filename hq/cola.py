"""Cliente de la cola de la Pi en el Mac (spec: "Cola persistente y confianza").

- `encolar`: el Mac firma la tarea (Touch ID, namespace hq-task) y la manda a la Pi. Si la Pi no
  responde, queda en la bandeja de salida y se reenvía con la misma clave (la Pi descarta duplicados).
- `recoger`: pull, nunca push. El Mac pide una tarea, verifica que la firma es suya, busca el plan
  por su hash en el repo local y la ejecuta con jarvis run. La Pi nunca entra en el Mac.
Config en ~/.saga-hq/pi.json: {"url": "https://jarvis-pi.<tailnet>.ts.net/q", "repos": {"Yancha10/x": "/ruta"}}
"""
from __future__ import annotations

import json
import re
import subprocess
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

NAMESPACE = "hq-task"
KINDS_LOCAL = ("run",)


class ColaError(Exception):
    pass


def canonical(task: dict) -> str:
    keep = ("task_id", "repo", "plan_hash", "profile", "kind", "cloud_ok", "created_at")
    return json.dumps({k: task[k] for k in keep}, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def repo_slug(repo: Path) -> str:
    url = subprocess.run(["git", "-C", str(repo), "remote", "get-url", "origin"], capture_output=True,
                         text=True).stdout.strip()
    m = re.search(r"github\.com[:/]([^/]+/[^/]+?)(\.git)?$", url)
    if not m:
        raise ColaError("el repo no tiene un origin de GitHub")
    return m.group(1)


class Client:
    def __init__(self, hq_home: Path, signer=None, verifier=None, opener=None):
        self.home = hq_home
        conf = hq_home / "pi.json"
        self.conf = json.loads(conf.read_text()) if conf.exists() else {}
        self.signer, self.verifier = signer, verifier
        self.opener = opener or urllib.request.build_opener(urllib.request.ProxyHandler({})).open
        self.outbox = hq_home / "outbox"

    def _token(self) -> str:
        device = self.conf.get("device", "mac")  # la Pi usa su propio token, «pi»
        p = self.home / f"pi-token-{device}"
        if not p.exists():
            raise ColaError(f"falta el token: jarvis pi token {device}")
        return p.read_text().strip()

    def _call(self, action: str, body: dict) -> dict:
        if not self.conf.get("url"):
            raise ColaError("falta ~/.saga-hq/pi.json con la url de la cola")
        req = urllib.request.Request(self.conf["url"].rstrip("/") + "/" + action, data=json.dumps(body).encode(),
                                     method="POST", headers={"Authorization": f"Bearer {self._token()}",
                                                             "Content-Type": "application/json"})
        try:
            with self.opener(req, timeout=15) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            raise ColaError(f"la Pi respondió {e.code}: {e.read()[:200]!r}") from e

    # --- encolar --------------------------------------------------------------------
    def build(self, plan: dict, repo: Path, profile: str, kind: str = "run") -> dict:
        from .run import slug
        h = plan["plan_hash"]
        return {"task_id": f"{slug(plan['goal'])[:40]}-{h[7:13]}", "repo": repo_slug(repo), "plan_hash": h,
                "profile": profile, "kind": kind, "cloud_ok": False,
                "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}

    def enqueue(self, task: dict) -> str:
        if self.signer is None:
            raise ColaError("sin firmante")
        item = {"task": task, "signature": self.signer(canonical(task))}
        self.outbox.mkdir(parents=True, exist_ok=True)
        (self.outbox / f"{task['task_id']}.json").write_text(json.dumps(item))
        return self.flush().get(task["task_id"], "en bandeja de salida")

    def flush(self) -> dict:
        out = {}
        for f in sorted(self.outbox.glob("*.json")) if self.outbox.exists() else []:
            item = json.loads(f.read_text())
            try:
                out[item["task"]["task_id"]] = self._call("enqueue", item)["status"]
                f.unlink()
            except (ColaError, OSError):
                out[item["task"]["task_id"]] = "en bandeja de salida"
        return out

    # --- pedidos sueltos del iPhone -------------------------------------------------------
    def pedidos(self, limit: int = 5) -> list[dict]:
        return self._call("pedidos", {"limit": limit}).get("pedidos", [])

    # --- recoger ---------------------------------------------------------------------
    def find_plan(self, task: dict) -> Path:
        from .plan import extract  # noqa: F401  (valida que el módulo existe)
        import hashlib
        path = self.conf.get("repos", {}).get(task["repo"])
        if not path:
            raise ColaError(f"repo {task['repo']} no está en la lista local de pi.json")
        for p in sorted((Path(path) / ".hq/plans").glob("*.md")):
            if "sha256:" + hashlib.sha256(p.read_text(encoding="utf-8").encode()).hexdigest() == task["plan_hash"]:
                return p
        raise ColaError("el plan de esa tarea no está en este Mac")

    def take(self) -> dict | None:
        """Pide una tarea y la valida. Devuelve {"task", "attempt", "plan_path"} o None."""
        lease = self._call("lease", {"kinds": list(KINDS_LOCAL)}).get("lease")
        if not lease:
            return None
        task = lease["task"]
        problem = None
        if task.get("kind") not in KINDS_LOCAL:
            problem = f"kind {task.get('kind')} no permitido en este Mac"
        elif self.verifier is None or not self.verifier(canonical(task), lease["signature"]):
            problem = "la firma no es de este Mac: tarea rechazada"
        if problem:
            self._call("result", {"task_id": task["task_id"], "attempt": lease["attempt"], "outcome": "failed",
                                  "detail": problem})
            raise ColaError(problem)
        try:
            plan_path = self.find_plan(task)
        except ColaError as e:
            self._call("result", {"task_id": task["task_id"], "attempt": lease["attempt"], "outcome": "failed",
                                  "detail": str(e)})
            raise
        self._call("start", {"task_id": task["task_id"], "attempt": lease["attempt"]})
        return {"task": task, "attempt": lease["attempt"], "plan_path": plan_path}

    def finish(self, task_id: str, attempt: int, code: int, detail: str = "") -> str:
        outcome = "done" if code == 0 else "needs_review" if code in (30, 33) else "failed"
        return self._call("result", {"task_id": task_id, "attempt": attempt, "outcome": outcome,
                                     "detail": detail})["status"]
