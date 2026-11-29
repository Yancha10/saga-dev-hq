"""hq run de punta a punta con Codex y Claude falsos (spec: criterios de la Fase 3)."""
import json
import os
import stat
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from hq import guard, pack
from hq.approvals import Store
from hq.run import EXIT_APPROVAL, EXIT_CHECKS, EXIT_OK, EXIT_REVIEW, Runner, RunError
from tests.helpers import INDEX, ROOT, plan_text, sub

FAKE_CODEX = textwrap.dedent(r'''
    #!{py}
    import sys, pathlib, json
    prompt = sys.stdin.read()
    here = pathlib.Path(__file__).parent
    mode = (here / "mode").read_text().strip()
    n = here / "count"; c = int(n.read_text()) + 1 if n.exists() else 1; n.write_text(str(c))
    wt = pathlib.Path(sys.argv[sys.argv.index("-C") + 1])
    (here / "prompt.txt").write_text(prompt)
    (here / "env.json").write_text(json.dumps(dict(__import__("os").environ)))
    src = wt / "src"; src.mkdir(exist_ok=True)
    if mode == "ok":
        (src / "a.py").write_text("def suma(a, b):\n    return a + b\n")
    elif mode == "fix_second":
        (src / "a.py").write_text("def suma(a, b):\n    return a - b\n" if c == 1 else "def suma(a, b):\n    return a + b\n")
    elif mode == "same":
        (src / "a.py").write_text("def suma(a, b):\n    return a - b\n")
    elif mode == "sensitive":
        (src / "a.py").write_text("x = 1\n"); (wt / "package.json").write_text("{{}}\n")
    elif mode == "sleep":
        import time; time.sleep(30)
    print(json.dumps({{"type": "done"}}))
''')

FAKE_CLAUDE = textwrap.dedent(r'''
    #!{py}
    import sys, json, pathlib
    sys.stdin.read()
    verdict = (pathlib.Path(__file__).parent / "verdict").read_text().strip()
    inner = json.dumps({{"verdict": verdict, "summary": "revisado", "findings": [{{"severity": "low", "file": "src/a.py", "line": 1, "summary": "nombre mejorable"}}]}})
    print(json.dumps({{"type": "result", "is_error": False, "result": "Aquí va:\n" + inner}}))
''')


def _exe(path: Path, body: str):
    path.write_text(body.format(py=sys.executable).lstrip())
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


class RunTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.home = t / "hqhome"
        self.repo = t / "repo"
        self.bin = t / "bin"
        self.bin.mkdir()
        _exe(self.bin / "codex", FAKE_CODEX)
        _exe(self.bin / "claude", FAKE_CLAUDE)
        (self.bin / "mode").write_text("ok")
        (self.bin / "verdict").write_text("approve")
        self.repo.mkdir()
        g = lambda *a: subprocess.run(["git", "-C", str(self.repo), *a], check=True, capture_output=True)
        g("init", "-q", "-b", "main")
        g("config", "user.email", "t@t"); g("config", "user.name", "t")
        (self.repo / ".hq").mkdir()
        (self.repo / ".hq/checks.toml").write_text(
            '[checks]\ntests = "python3 -B -c \\"import sys; sys.path.insert(0, \'src\'); import a; assert a.suma(2, 3) == 5\\""\n')
        (self.repo / "README.md").write_text("x\n")
        g("add", "-A"); g("commit", "-qm", "init")
        self.env = {"PATH": f"{self.bin}:{os.environ['PATH']}", "HOME": str(t), "MI_TOKEN_PRIVADO": "no-debe-llegar", "SSH_AUTH_SOCK": "/tmp/x"}
        self.out = []

    def tearDown(self):
        self.tmp.cleanup()

    def runner(self, *subtasks, profile="eco", **kw):
        plan = self.repo / "PLAN.md"
        plan.write_text(plan_text(*subtasks, goal="Sumar bien"))
        env = kw.pop("env", self.env)
        return Runner(plan, self.home, profile=profile, codex=str(self.bin / "codex"), claude=str(self.bin / "claude"),
                      push=False, policy_dir=ROOT / "policy", timeout=kw.pop("timeout", 60),
                      say=self.out.append, env=env, billing_commands=False, skill_index=INDEX)

    def quota_ok(self):
        from datetime import datetime, timedelta, timezone
        now = datetime.now(timezone.utc)
        q = self.home / "state/quota"; q.mkdir(parents=True, exist_ok=True)
        for p in ("codex", "claude"):
            (q / f"{p}.json").write_text(json.dumps({
                "provider": p, "observed_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "source": "official",
                "windows": [{"scope": "all", "window_min": 300, "used_pct": 10,
                             "resets_at": (now + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")}],
                "blocked_until": None}))

    def test_tarea_pequena_de_punta_a_punta(self):
        self.quota_ok()
        (self.repo / "node_modules/x").mkdir(parents=True)  # dependencias instaladas, sin versionar
        r = self.runner(sub("s1", "logic", "low", files=("src/a.py",)))
        code = r.execute()
        self.assertEqual(code, EXIT_OK, "\n".join(self.out))
        log = subprocess.run(["git", "-C", str(r.wt), "log", "--oneline", "-1"], capture_output=True, text=True).stdout
        self.assertIn("hq(s1)", log)
        main = subprocess.run(["git", "-C", str(self.repo), "log", "--oneline", "main"], capture_output=True, text=True).stdout
        self.assertEqual(len(main.splitlines()), 1, "main no debe cambiar")
        self.assertTrue(r.branch.startswith("hq/sumar-bien-"))
        self.assertTrue((r.wt / "node_modules").is_symlink())
        tracked = subprocess.run(["git", "-C", str(r.wt), "ls-files"], capture_output=True, text=True).stdout
        self.assertNotIn("node_modules", tracked)
        env = json.loads((self.bin / "env.json").read_text())
        self.assertNotIn("MI_TOKEN_PRIVADO", env); self.assertNotIn("SSH_AUTH_SOCK", env)
        self.assertTrue((self.home / "metrics/runs.csv").exists())

    def test_reintenta_con_el_fallo_y_lo_arregla(self):
        self.quota_ok()
        (self.bin / "mode").write_text("fix_second")
        r = self.runner(sub("s1", "logic", "low"), profile="turbo")
        self.assertEqual(r.execute(), EXIT_OK, "\n".join(self.out))
        self.assertIn("falló estos checks", (self.bin / "prompt.txt").read_text())

    def test_mismo_diff_se_corta(self):
        self.quota_ok()
        (self.bin / "mode").write_text("same")
        r = self.runner(sub("s1", "logic", "low"), profile="turbo")
        with self.assertRaises(RunError) as e:
            r.execute()
        self.assertEqual(e.exception.code, guard.EXIT_LOOP)

    def test_un_intento_en_eco_y_checks_fallan(self):
        self.quota_ok()
        (self.bin / "mode").write_text("same")
        self.assertEqual(self.runner(sub("s1", "logic", "low")).execute(), EXIT_CHECKS)

    def test_ruta_sensible_no_prevista_para(self):
        self.quota_ok()
        (self.bin / "mode").write_text("sensitive")
        with self.assertRaises(RunError) as e:
            self.runner(sub("s1", "logic", "low")).execute()
        self.assertEqual(e.exception.code, EXIT_APPROVAL)
        self.assertIn("package.json", str(e.exception))

    def test_timeout_mata_al_agente(self):
        self.quota_ok()
        (self.bin / "mode").write_text("sleep")
        with self.assertRaises(RunError) as e:
            self.runner(sub("s1", "logic", "low"), timeout=2).execute()
        self.assertEqual(e.exception.code, guard.EXIT_TIMEOUT)

    def test_variable_de_api_aborta(self):
        self.quota_ok()
        env = dict(self.env, ANTHROPIC_API_KEY="sk-ant-xxxxxxxxxxxxxxxxxxxx")
        with self.assertRaises(RunError) as e:
            self.runner(sub("s1", "logic", "low"), env=env).execute()
        self.assertEqual(e.exception.code, guard.EXIT_BILLING)

    def test_aprobacion_desde_el_iphone_y_un_solo_uso(self):
        self.quota_ok()
        st = sub("s1", "logic", "medium")
        self.assertEqual(self.runner(st, profile="auto").execute(), EXIT_APPROVAL)
        pid = json.loads(next((self.home / "runs").glob("*/approval.json")).read_text())["id"]
        self.assertEqual(self.runner(st, profile="auto").execute(), EXIT_APPROVAL)  # sigue pendiente, misma petición
        self.assertEqual(json.loads(next((self.home / "runs").glob("*/approval.json")).read_text())["id"], pid)
        Store(self.home / "state/approvals").decide(pid, True, "iphone", "ssh")
        code = self.runner(st, profile="auto").execute()
        self.assertEqual(code, EXIT_OK, "\n".join(self.out))
        self.assertTrue(any("revisando" in o for o in self.out), "riesgo medio en auto: revisa Claude")
        self.assertEqual(Store(self.home / "state/approvals").status(pid, json.loads(
            next((self.home / "runs").glob("*/plan.json")).read_text())["plan_hash"]), "consumed")

    def test_espera_la_aprobacion_y_sigue_sola(self):
        import threading, time
        self.quota_ok()
        st = sub("s1", "logic", "medium")
        r = self.runner(st, profile="auto")
        r.wait_minutes, r.poll_seconds = 1, 0.1

        def aprobar_desde_el_movil():
            for _ in range(100):
                f = list((self.home / "runs").glob("*/approval.json"))
                if f:
                    Store(self.home / "state/approvals").decide(json.loads(f[0].read_text())["id"], True, "iphone", "ssh")
                    return
                time.sleep(0.05)
        threading.Thread(target=aprobar_desde_el_movil).start()
        self.assertEqual(r.execute(), EXIT_OK, "\n".join(self.out))
        self.assertTrue(any("Te espero" in o for o in self.out))

    def test_espera_y_rechazo(self):
        import threading, time
        self.quota_ok()
        r = self.runner(sub("s1", "logic", "medium"), profile="auto")
        r.wait_minutes, r.poll_seconds = 1, 0.1

        def rechazar():
            for _ in range(100):
                f = list((self.home / "runs").glob("*/approval.json"))
                if f:
                    Store(self.home / "state/approvals").decide(json.loads(f[0].read_text())["id"], False, "iphone", "ssh")
                    return
                time.sleep(0.05)
        threading.Thread(target=rechazar).start()
        with self.assertRaises(RunError) as e:
            r.execute()
        self.assertIn("rechazaste", str(e.exception))

    def test_revision_pide_cambios(self):
        self.quota_ok()
        (self.bin / "verdict").write_text("changes")
        st = sub("s1", "logic", "medium")
        r = self.runner(st, profile="turbo")
        self.assertEqual(r.execute(), EXIT_REVIEW)
        rv = json.loads(next((self.home / "runs").glob("*/s1/review.json")).read_text())
        self.assertEqual(rv["verdict"], "changes")
        pk = next((self.home / "runs").glob("*/s1/pack.md")).read_text()
        self.assertIn("## Diff", pk)
        self.assertLess(len(pk), pack.DEFAULT_CAP + 200)


FAKE_GEMINI = textwrap.dedent(r'''
    #!{py}
    import sys, json, os, pathlib
    assert "--mode" in sys.argv and sys.argv[sys.argv.index("--mode") + 1] == "plan"
    assert "GEMINI_API_KEY" not in os.environ
    (pathlib.Path(__file__).parent / "gemini_called").write_text("1")
    print(json.dumps({{"status": "SUCCESS", "response": "# Conclusión\nUsa SQLite.\n\n## Fuentes\n- https://sqlite.org"}}))
''')


class GeminiRunTest(RunTest):
    def setUp(self):
        super().setUp()
        _exe(self.bin / "agy", FAKE_GEMINI)
        (Path(self.env["HOME"]) / ".gemini/antigravity-cli").mkdir(parents=True)

    def test_investigacion_con_gemini(self):
        self.quota_ok()
        r = self.runner(sub("s1", "research", "low", files=("docs/eleccion-bd.md",)), profile="eco")
        self.assertEqual(r.execute(), EXIT_OK, "\n".join(self.out))
        self.assertTrue((self.bin / "gemini_called").exists())
        self.assertFalse((self.bin / "count").exists(), "Codex no debe intervenir")
        log = subprocess.run(["git", "-C", str(r.wt), "show", "--stat", "HEAD"], capture_output=True, text=True).stdout
        self.assertIn("docs/eleccion-bd.md", log)

    def test_gemini_con_api_no_se_usa(self):
        self.quota_ok()
        (Path(self.env["HOME"]) / ".gemini/antigravity-cli/settings.json").write_text(
            json.dumps({"modelProvider": "gemini"}))
        (self.repo / ".hq/checks.toml").write_text("[checks]\n")
        r = self.runner(sub("s1", "research", "low", files=("src/a.py",)), profile="eco")
        r.execute()
        self.assertFalse((self.bin / "gemini_called").exists())
        self.assertTrue(any("solo la usa con tu sesión de Google" in o for o in self.out))

    def test_tope_diario(self):
        from hq import gemini
        import datetime as dt
        self.quota_ok()
        hq = Path(self.env.get("HQ_HOME") or Path(self.env["HOME"]) / ".saga-hq")
        hq.mkdir(parents=True, exist_ok=True)
        (hq / "gemini-uso.json").write_text(json.dumps({dt.date.today().isoformat(): gemini.MAX_DIA}))
        (self.repo / ".hq/checks.toml").write_text("[checks]\n")
        r = self.runner(sub("s1", "research", "low", files=("src/a.py",)), profile="eco")
        r.execute()
        self.assertFalse((self.bin / "gemini_called").exists())
        self.assertTrue(any("tope diario" in o for o in self.out))


class ReviewParseTest(unittest.TestCase):
    def test_ignora_avisos_antes_del_json(self):
        from hq import review
        inner = json.dumps({"verdict": "approve", "summary": "bien", "findings": []})
        raw = "[mcp-sdk] aviso cualquiera {con llaves}\n" + json.dumps({"is_error": False, "result": inner}) + "\n"
        self.assertEqual(review.parse(raw)["verdict"], "approve")


class PackTest(unittest.TestCase):
    def test_sin_secretos_y_con_tope(self):
        diff = ("diff --git a/.env b/.env\n+OPENAI_API_KEY=sk-abcdefghijklmnopqrstuvwx\n"
                "diff --git a/src/a.py b/src/a.py\n+token = 'ghp_abcdefghijklmnopqrstuvwxyz0123'\n" + "+x\n" * 5000)
        st = {"id": "s1", "title": "t", "class": "logic", "risk": "low", "sensitive": []}
        p = pack.build("g", st, diff, [{"name": "tests", "state": "ok", "detail": "exit 0"}], ["¿q?"])
        self.assertNotIn("sk-abcdefghij", p["text"])
        self.assertNotIn("ghp_abcdef", p["text"])
        self.assertIn(".env", p["text"])  # se nombra como omitido, sin contenido
        self.assertTrue(p["truncated"])
        self.assertLessEqual(p["chars"], pack.DEFAULT_CAP + 100)


if __name__ == "__main__":
    unittest.main()


class GeminiEnvTest(unittest.TestCase):
    def test_quita_claves_de_api(self):
        from hq import gemini
        env = gemini.clean_env({"PATH": "/x", "GEMINI_API_KEY": "k", "GOOGLE_API_KEY": "k"})
        self.assertEqual(env, {"PATH": "/x"})
