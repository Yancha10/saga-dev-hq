"""hq-run: ejecución supervisada de un PLAN.md (spec: Fase 3).

Orden fijo, sin atajos:
  1. Validar plan, leer cuotas, guard de facturación y enrutar (como el dry-run).
  2. Si la ruta dice `ask`: pedir aprobación ligada al hash del plan y parar (exit 31).
     Al relanzar con la aprobación hecha, se consume (un solo uso) y sigue.
  3. Worktree en la rama `hq/<tarea>`; main nunca se toca.
  4. Por subtarea: Codex implementa bajo hq-guard (timeout, entorno limpio), se comprueba
     que no ha tocado rutas sensibles no previstas, checks deterministas, reintento con el
     fallo como contexto, corte si se repite el mismo diff o el mismo fallo.
  5. Revisión de Claude en solo lectura según el perfil.
  6. Commit, push de la rama y PR en borrador. Métricas en ~/.saga-hq/metrics.
"""
from __future__ import annotations

import csv
import json
import os
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from . import billing, checks as checks_mod, envsafe, guard, pack as pack_mod, policy, quota, review
from .approvals import ApprovalError, Store
from .globs import match_any
from .plan import check_file
from .route import route
from .skills import build_index


def donde_aprobar(platform: str | None = None) -> str:
    """Dónde aprueba Dani: en el Mac el host «Jarvis» de Termius; en la Pi, el host de la Pi."""
    import sys
    return "Termius → Pi" if (platform or sys.platform).startswith("linux") else "Termius → Jarvis"

EXIT_OK, EXIT_ABORT, EXIT_CHECKS, EXIT_APPROVAL, EXIT_REVIEW = 0, 11, 30, 31, 33

CODEX_PROMPT = """Trabajas dentro de Saga Dev HQ en una rama aislada. Implementa SOLO esta subtarea.

Objetivo general: {goal}
Subtarea {id}: {title} (clase {cls}, riesgo {risk})
Archivos previstos: {files}
Skills recomendadas: {skills}

Reglas:
- No toques archivos fuera de lo necesario para esta subtarea.
- No modifiques CI, dependencias, secretos, migraciones ni políticas salvo que estén en los archivos previstos.
- No hagas commit ni push: HQ se encarga.
- Si algo no se puede hacer, explícalo en tu respuesta final en vez de improvisar.
{extra}"""


class RunError(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _git(repo: Path, *args: str, check: bool = True) -> str:
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if check and r.returncode != 0:
        raise RunError(EXIT_ABORT, f"git {' '.join(args)}: {r.stderr.strip()[:300]}")
    return r.stdout


def slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower().translate(str.maketrans("áéíóúüñ", "aeiouun"))).strip("-")
    return s[:40].rstrip("-") or "tarea"


class Runner:
    def __init__(self, plan_path: Path, hq_home: Path, *, profile: str | None = None, codex: str = "codex",
                 claude: str = "claude", push: bool = True, policy_dir: Path | None = None,
                 timeout: int = 1800, say=print, env: dict | None = None, billing_commands: bool = True,
                 skill_index: dict | None = None, wait_minutes: float = 0, poll_seconds: float = 10):
        self.plan_path = plan_path.resolve()
        self.repo = Path(_git(self.plan_path.parent, "rev-parse", "--show-toplevel").strip())
        self.home = hq_home
        self.profile = profile
        self.codex, self.claude = codex, claude
        self.push = push
        self.pol = policy.load(policy_dir)
        self.timeout = timeout
        self.say = say
        self.base_env = env if env is not None else dict(os.environ)
        self.events: list[dict] = []
        self.billing_commands = billing_commands
        self.skill_index = skill_index
        self.wait_minutes = wait_minutes
        self.slot_wait = 3600
        self.poll_seconds = poll_seconds

    # --- utilidades ---------------------------------------------------------
    def event(self, kind: str, **data):
        e = {"at": _now(), "kind": kind, **data}
        self.events.append(e)
        if hasattr(self, "run_dir"):
            with open(self.run_dir / "events.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps(e, ensure_ascii=False) + "\n")

    def notify(self, title: str, message: str, **kw):
        from . import notify
        notify.send(self.home, title, message, **kw)

    def agent_env(self) -> dict:
        return envsafe.clean_env(self.base_env, {"HQ_RUN": "1", "GIT_TERMINAL_PROMPT": "0"})

    # --- 1-2: ruta y aprobación ---------------------------------------------
    def prepare(self) -> dict:
        self.plan = check_file(self.plan_path, self.pol)
        quotas = quota.load_dir(self.home / "state/quota")
        findings = billing.check(env=self.base_env, home=Path(self.base_env.get("HOME", Path.home())),
                                 repo=self.repo, run_commands=self.billing_commands)
        if billing.blocking(findings):
            raise RunError(guard.EXIT_BILLING, "guard de facturación: " + ", ".join(
                f"{f['what']} en {f['where']}" for f in billing.blocking(findings)))
        idx = self.skill_index if self.skill_index is not None else build_index()
        self.route = route(self.plan, self.pol, quotas, findings, idx if idx["skills"] else None,
                           quota.now_utc(), profile=self.profile, dry_run=False)
        key = self.plan["plan_hash"][7:19]
        self.run_dir = self.home / "runs" / key
        self.run_dir.mkdir(parents=True, exist_ok=True)
        (self.run_dir / "plan.json").write_text(json.dumps(self.plan, ensure_ascii=False, indent=2), encoding="utf-8")
        (self.run_dir / "route.json").write_text(json.dumps(self.route, ensure_ascii=False, indent=2), encoding="utf-8")
        if self.route["decision"] == "abort":
            why = [r for st in self.route["subtasks"] if st["decision"] == "abort" for r in st["reasons"]]
            raise RunError(EXIT_ABORT, "la ruta se detiene: " + "; ".join(why[-3:]))
        return self.route

    def approval_gate(self) -> str | None:
        """Devuelve None si se puede seguir; si no, el id de la petición pendiente."""
        if self.route["decision"] != "ask":
            return None
        store = Store(self.home / "state/approvals")
        state_file = self.run_dir / "approval.json"
        h = self.plan["plan_hash"]
        if state_file.exists():
            pid = json.loads(state_file.read_text())["id"]
            st = store.status(pid, h)
            if st == "approved":
                store.consume(pid, h)
                state_file.unlink()
                self.event("approval_used", id=pid)
                self.say(f"Aprobación {pid} usada (un solo uso). Sigo.")
                return None
            if st in ("rejected", "hash_mismatch", "consumed"):
                state_file.unlink()
                if st == "rejected":
                    raise RunError(EXIT_ABORT, f"rechazaste la petición {pid}; no se ejecuta")
            elif any(r["id"] == pid for r in store.list_pending()):
                return pid
        summary = "; ".join(self.route["approvals"]) or "aprobar el plan"
        req = store.request(slug(self.plan["goal"]), h, summary[:200])
        state_file.write_text(json.dumps({"id": req["id"]}))
        self.event("approval_requested", id=req["id"], summary=summary)
        self.notify("Jarvis necesita tu aprobación", f"{self.plan['goal']}\n{summary}\n{donde_aprobar()} → aprobar",
                    priority="high", tags=["key"])
        return req["id"]

    def wait_for(self, pid: str) -> str | None:
        """Espera a que decidas desde el iPhone y sigue sola. Devuelve el id si se acaba el tiempo."""
        import time
        store = Store(self.home / "state/approvals")
        h = self.plan["plan_hash"]
        self.say(f"Jarvis: necesito tu aprobación ({'; '.join(self.route['approvals'])}).\n"
                 f"Desde el iPhone ({donde_aprobar()}): aprobar {pid}. Te espero {self.wait_minutes:g} min.")
        deadline = time.monotonic() + self.wait_minutes * 60
        while time.monotonic() < deadline:
            st = store.status(pid, h)
            if st != "pending":
                return self.approval_gate()
            if not any(r["id"] == pid for r in store.list_pending()):
                break
            time.sleep(self.poll_seconds)
        return pid

    # --- 3: worktree ----------------------------------------------------------
    def worktree(self) -> Path:
        self.branch = f"hq/{slug(self.plan['goal'])}-{self.plan['plan_hash'][7:13]}"
        self.wt = self.home / "worktrees" / self.branch.replace("/", "_")
        if self.wt.exists():
            raise RunError(EXIT_ABORT, f"ya existe un worktree para esta tarea: {self.wt}. Bórralo con "
                                       f"`git worktree remove {self.wt}` si quieres repetirla.")
        self.base = _git(self.repo, "rev-parse", "HEAD").strip()
        self.base_branch = _git(self.repo, "rev-parse", "--abbrev-ref", "HEAD").strip()
        self.wt.parent.mkdir(parents=True, exist_ok=True)
        _git(self.repo, "worktree", "add", "-b", self.branch, str(self.wt), self.base)
        exclude = Path(_git(self.wt, "rev-parse", "--git-path", "info/exclude").strip())
        exclude = exclude if exclude.is_absolute() else self.wt / exclude
        exclude.parent.mkdir(parents=True, exist_ok=True)
        with open(exclude, "a", encoding="utf-8") as f:
            f.write("\n/.hq-shots/\n")
        # Dependencias ya instaladas: se comparten con el worktree (enlace), no se reinstalan ni se versionan.
        for dep in ("node_modules", ".venv", "venv"):
            if (self.repo / dep).is_dir() and not (self.wt / dep).exists():
                (self.wt / dep).symlink_to(self.repo / dep, target_is_directory=True)
                exclude = Path(_git(self.wt, "rev-parse", "--git-path", "info/exclude").strip())
                exclude = exclude if exclude.is_absolute() else self.wt / exclude
                exclude.parent.mkdir(parents=True, exist_ok=True)
                with open(exclude, "a", encoding="utf-8") as f:
                    f.write(f"\n/{dep}\n")
        self.event("worktree", branch=self.branch, base=self.base)
        return self.wt

    # --- 4: implementar con intentos ----------------------------------------
    def changed_files(self) -> list[str]:
        _git(self.wt, "add", "-A")
        return [l for l in _git(self.wt, "diff", "--cached", "--name-only", "HEAD").splitlines() if l]

    def unexpected_sensitive(self, st_plan: dict, files: list[str]) -> list[str]:
        declared = set(st_plan["files"])
        bad = []
        for f in files:
            if f in declared:
                continue
            for rule in self.pol.sensitive.get("rule", []):
                if match_any(f, rule.get("globs", [])):
                    bad.append(f"{f} ({rule['name']})")
        return bad

    def implement(self, st_plan: dict, st_route: dict) -> dict:
        loop = guard.LoopDetector()
        definitions = checks_mod.load(self.wt)
        extra = ""
        logs = self.run_dir / st_plan["id"]
        result = {"id": st_plan["id"], "attempts": 0, "checks": [], "state": "failed"}
        for attempt in range(1, st_route["attempts"] + 1):
            result["attempts"] = attempt
            prompt = CODEX_PROMPT.format(goal=self.plan["goal"], id=st_plan["id"], title=st_plan["title"],
                                         cls=st_plan["class"], risk=st_plan["risk"],
                                         files=", ".join(st_plan["files"]) or "(sin declarar)",
                                         skills=", ".join(st_route["skills"]) or "ninguna", extra=extra)
            impl = st_route["implementer"]
            if st_plan["class"] == "research" and attempt == 1:
                from . import gemini
                ok, exe = gemini.available(Path(self.base_env.get("HOME", Path.home())), self.base_env)
                if ok:
                    self.say(f"[{st_plan['id']}] Gemini investigando…")
                    g = gemini.run(exe, self.plan["goal"], st_plan, self.wt, self.agent_env(),
                                   logs / "gemini.jsonl", timeout=self.timeout)
                    self.event("gemini", subtask=st_plan["id"], ok=g["ok"], detail=g.get("detail", g.get("file")))
                    if g["ok"]:
                        files = self.changed_files()
                        res = checks_mod.run_all(st_route["checks"], self.wt, definitions, self.agent_env(), logs)
                        result.update(state="ok" if not checks_mod.failed(res) else "failed", checks=res,
                                      files=files, agent="gemini")
                        if result["state"] == "ok":
                            return result
                    self.say(f"[{st_plan['id']}] Gemini no pudo ({g.get('detail', 'checks')}); sigue Codex")
                else:
                    self.say(f"[{st_plan['id']}] {exe}; investiga Codex")
            cmd = [self.codex, "exec", "-C", str(self.wt), "-s", "workspace-write", "--json",
                   "-c", "approval_policy=\"never\"", "-c", f"model_reasoning_effort=\"{impl['effort']}\""]
            if impl.get("model"):
                cmd += ["-m", impl["model"]]
            cmd.append("-")
            self.say(f"[{st_plan['id']}] intento {attempt}: Codex trabajando (esfuerzo {impl['effort']})…")
            r = guard.run(cmd, self.wt, self.agent_env(), self.timeout, logs / f"codex-{attempt}.jsonl", stdin=prompt)
            self.event("codex", subtask=st_plan["id"], attempt=attempt, exit=r["exit"], seconds=r["seconds"],
                       timed_out=r["timed_out"])
            if r["timed_out"]:
                raise RunError(guard.EXIT_TIMEOUT, f"{st_plan['id']}: Codex superó {self.timeout}s")
            files = self.changed_files()
            if not files:
                extra = "\nEl intento anterior no cambió ningún archivo. Haz el cambio pedido."
                self.say(f"[{st_plan['id']}] sin cambios en el intento {attempt}")
                continue
            bad = self.unexpected_sensitive(st_plan, files)
            if bad:
                result.update(state="sensitive", files=files, detail=bad)
                raise RunError(EXIT_APPROVAL, f"{st_plan['id']} tocó rutas sensibles no previstas: {', '.join(bad)}. "
                                              "No se continúa: revisa el worktree o amplía el plan.")
            diff = _git(self.wt, "diff", "--cached", "HEAD")
            if loop.same_diff(diff):
                raise RunError(guard.EXIT_LOOP, f"{st_plan['id']}: el intento {attempt} repite el mismo diff")
            res = checks_mod.run_all(st_route["checks"], self.wt, definitions, self.agent_env(), logs)
            result["checks"], result["files"] = res, files
            fails = checks_mod.failed(res)
            self.event("checks", subtask=st_plan["id"], attempt=attempt,
                       results={c["name"]: c["state"] for c in res})
            if not fails:
                result["state"] = "ok"
                return result
            failure = "\n".join(f"{c['name']}: {c['tail']}" for c in fails)
            if loop.same_failure(failure):
                raise RunError(guard.EXIT_LOOP, f"{st_plan['id']}: el mismo check falla igual dos veces")
            self.say(f"[{st_plan['id']}] fallan: {', '.join(c['name'] for c in fails)}")
            extra = "\nEl intento anterior falló estos checks. Corrígelos:\n" + failure[-2500:]
        return result

    # --- 5: revisión -----------------------------------------------------------
    def review(self, st_plan: dict, st_route: dict, result: dict) -> dict | None:
        if not st_route["reviewer"]:
            return None
        diff = _git(self.wt, "diff", "--cached", "HEAD")
        p = pack_mod.build(self.plan["goal"], st_plan, diff, result["checks"], pack_mod.questions_for(st_plan))
        (self.run_dir / st_plan["id"]).mkdir(parents=True, exist_ok=True)
        (self.run_dir / st_plan["id"] / "pack.md").write_text(p["text"], encoding="utf-8")
        if p["exit"]:
            return {"verdict": "error", "summary": "pack.md excede el tope", "findings": []}
        model = st_route["reviewer"]["model"]
        self.say(f"[{st_plan['id']}] Claude {model} revisando ({p['chars']} caracteres de contexto)…")
        v = review.run(self.claude, model, p["text"], self.wt, self.agent_env(),
                       self.run_dir / st_plan["id"] / "review-raw.json")
        (self.run_dir / st_plan["id"] / "review.json").write_text(json.dumps(v, ensure_ascii=False, indent=2),
                                                                   encoding="utf-8")
        self.event("review", subtask=st_plan["id"], verdict=v["verdict"], findings=len(v["findings"]))
        return v

    # --- 6: commit, push, PR ----------------------------------------------------
    def commit(self, st_plan: dict):
        _git(self.wt, "add", "-A")
        _git(self.wt, "commit", "-q", "-m", f"hq({st_plan['id']}): {st_plan['title'] or st_plan['class']}\n\n"
                                             f"Plan {self.plan['plan_hash'][7:19]} · Jarvis (Saga Dev HQ)")

    def publish(self, summary: str) -> str | None:
        if not self.push:
            return None
        r = subprocess.run(["git", "-C", str(self.wt), "push", "-q", "-u", "origin", self.branch],
                           capture_output=True, text=True, env=dict(self.base_env, GIT_TERMINAL_PROMPT="0"))
        if r.returncode != 0:
            self.say(f"No pude subir la rama: {r.stderr.strip()[:200]}")
            return None
        if not shutil.which("gh", path=self.base_env.get("PATH")):
            return None
        body = summary + "\n\n_Hecho por Jarvis (Saga Dev HQ). Revisa y fusiona tú._"
        r = subprocess.run(["gh", "pr", "create", "--draft", "--head", self.branch, "--base", self.base_branch, "--title",
                            f"HQ: {self.plan['goal'][:70]}", "--body", body], cwd=self.wt,
                           capture_output=True, text=True, env=self.base_env)
        return r.stdout.strip() if r.returncode == 0 else None

    def metrics(self, results: list[dict], minutes: float, outcome: str):
        path = self.home / "metrics" / "runs.csv"
        path.parent.mkdir(parents=True, exist_ok=True)
        new = not path.exists()
        with open(path, "a", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            if new:
                w.writerow(["run_id", "fecha", "perfil", "subtarea", "clase", "riesgo", "agente", "modelo",
                            "esfuerzo", "intentos", "checks_ok", "hallazgos_revision", "minutos",
                            "aprobaciones_pedidas", "resultado"])
            for res in results:
                st = next(s for s in self.route["subtasks"] if s["id"] == res["id"])
                w.writerow([self.plan["plan_hash"][7:19], _now(), self.route["profile"], res["id"], st["class"],
                            st["risk"], res.get("agent", "codex"), st["implementer"].get("model") or "defecto",
                            st["implementer"]["effort"], res["attempts"],
                            all(c["state"] != "fail" for c in res.get("checks", [])),
                            len((res.get("review") or {}).get("findings", [])), round(minutes, 1),
                            len(self.route["approvals"]), outcome])

    # --- todo junto ---------------------------------------------------------------
    def execute(self) -> int:
        t0 = datetime.now(timezone.utc)
        self.prepare()
        pid = self.approval_gate()
        if pid and self.wait_minutes > 0:
            pid = self.wait_for(pid)
        if pid:
            self.say(f"Necesito tu aprobación antes de empezar: {'; '.join(self.route['approvals'])}\n"
                     f"Desde el iPhone ({donde_aprobar()}): aprobar {pid}\n"
                     f"Después vuelve a lanzar: jarvis run {self.plan_path.name}")
            return EXIT_APPROVAL
        from . import slots
        limit = int(self.pol.profile(self.route["profile"])[1].get("parallel", 1))
        self.slot = slots.acquire(self.home / "slots", limit, wait_seconds=self.slot_wait, say=self.say)
        if self.slot is None:
            raise RunError(EXIT_ABORT, "no se liberó ninguna plaza de ejecución a tiempo")
        try:
            return self._execute_in_slot(t0)
        finally:
            self.slot.release()

    def _execute_in_slot(self, t0) -> int:
        self.worktree()
        self.say(f"Jarvis: rama {self.branch} creada. main no se toca.")
        results, outcome = [], "listo"
        code = EXIT_OK
        for st_plan in self.plan["subtasks"]:
            st_route = next(s for s in self.route["subtasks"] if s["id"] == st_plan["id"])
            res = self.implement(st_plan, st_route)
            results.append(res)
            if res["state"] != "ok":
                outcome, code = "checks_fallan", EXIT_CHECKS
                self.say(f"[{st_plan['id']}] no supera los checks tras {res['attempts']} intentos. Paro aquí.")
                break
            v = self.review(st_plan, st_route, res)
            res["review"] = v
            self.commit(st_plan)
            if v and v["verdict"] in ("changes", "block", "error"):
                outcome, code = f"revision_{v['verdict']}", EXIT_REVIEW
                self.say(f"[{st_plan['id']}] revisión: {v['verdict']} — {v['summary']}")
                break
            missing = [c["name"] for c in res["checks"] if c["state"] == "missing"]
            note = f" (sin definir: {', '.join(missing)})" if missing else ""
            self.say(f"[{st_plan['id']}] listo en {res['attempts']} intento(s){note}"
                     + (f"; revisión: {v['summary']}" if v else ""))
        minutes = (datetime.now(timezone.utc) - t0).total_seconds() / 60
        summary = self.summary(results, outcome)
        (self.run_dir / "resumen.md").write_text(summary, encoding="utf-8")
        url = self.publish(summary) if any(r["state"] == "ok" for r in results) else None
        self.metrics(results, minutes, outcome)
        self.event("done", outcome=outcome, pr=url)
        if outcome == "listo":
            self.notify("Jarvis: tarea lista", f"{self.plan['goal']}\nRevisa y fusiona la PR.", click=url,
                        tags=["white_check_mark"])
        else:
            self.notify("Jarvis se ha parado", f"{self.plan['goal']}\nMotivo: {outcome}", priority="high", click=url,
                        tags=["warning"])
        self.say(f"\n{summary}" + (f"\nPR en borrador: {url}" if url else ""))
        return code

    def summary(self, results: list[dict], outcome: str) -> str:
        lines = [f"## {self.plan['goal']}", f"Rama `{self.branch}` · perfil {self.route['profile']} · {outcome}", ""]
        for r in results:
            ch = ", ".join(f"{c['name']} {c['state']}" for c in r.get("checks", [])) or "sin checks"
            rv = r.get("review")
            lines.append(f"- **{r['id']}**: {r['state']} en {r['attempts']} intento(s); {ch}"
                         + (f"; revisión {rv['verdict']}: {rv['summary']}" if rv else ""))
            for fnd in (rv or {}).get("findings", [])[:5]:
                lines.append(f"  - [{fnd.get('severity')}] {fnd.get('file', '')}: {fnd.get('summary', '')}")
        return "\n".join(lines) + "\n"
