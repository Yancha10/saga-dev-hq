import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from pi import audit, doctor


class AuditTest(unittest.TestCase):
    def test_dias_de_certificado(self):
        cert = {"notAfter": "Dec 10 12:00:00 2026 GMT"}
        now = datetime(2026, 11, 30, 12, tzinfo=timezone.utc)
        self.assertAlmostEqual(audit.days_from_cert(cert, now), 10, places=3)

    def test_enlaces_internos(self):
        html = '<a href="/a">x</a><a href="https://otro.com/b">y</a><a href="c.html#z">z</a><a href="/a">dup</a>'
        self.assertEqual(audit.internal_links("https://web.com/", html),
                         ["https://web.com/a", "https://web.com/c.html"])

    def test_solo_avisa_de_lo_nuevo(self):
        prev = [{"url": "u", "problems": ["viejo"]}]
        cur = [{"url": "u", "problems": ["viejo", "nuevo"]}]
        self.assertEqual(audit.diff_worse(prev, cur), ["u: nuevo"])


class DoctorTest(unittest.TestCase):
    def test_detecta_credenciales_plantadas(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "log.txt").write_text("todo bien\n")
            (Path(d) / "x.env").write_text("OPENAI_API_KEY=sk-" + "a" * 30 + "\n")
            (Path(d) / ".codex").mkdir()
            (Path(d) / ".codex/auth.json").write_text(json.dumps({}))
            hits = doctor.forbidden_files([d])
            self.assertEqual(sorted(Path(h).name for h in hits), ["auth.json", "x.env"])


if __name__ == "__main__":
    unittest.main()


class PiAdminTest(unittest.TestCase):
    def test_token_se_queda_en_el_mac_y_la_pi_solo_ve_el_hash(self):
        import hashlib
        from hq import pi_admin
        with tempfile.TemporaryDirectory() as d:
            e1 = pi_admin.token(Path(d))
            e2 = pi_admin.token(Path(d))
            self.assertEqual(e1, e2)
            tok = (Path(d) / "pi-token-mac").read_text()
            self.assertIn(hashlib.sha256(tok.encode()).hexdigest(), e1)
            self.assertNotIn(tok, pi_admin.tokens_json(e1))
            self.assertEqual(oct((Path(d) / "pi-token-mac").stat().st_mode & 0o777), "0o600")


class SkillVariantsTest(unittest.TestCase):
    def test_variantes_de_la_misma_version_no_son_divergencia(self):
        from hq.skills import build_index
        with tempfile.TemporaryDirectory() as d:
            a = Path(d, "a/imp"); b = Path(d, "b/imp")
            a.mkdir(parents=True); b.mkdir(parents=True)
            (a / "SKILL.md").write_text("---\nname: imp\nmetadata:\n  version: 4.10.0\n---\nA")
            (b / "SKILL.md").write_text("---\nname: imp\nversion: 4.10.0\n---\nB")
            self.assertEqual(build_index([a.parent, b.parent])["divergent"], [])
            (b / "SKILL.md").write_text("---\nname: imp\nversion: 4.9.0\n---\nB")
            self.assertEqual(build_index([a.parent, b.parent])["divergent"], ["imp"])


class DetectChecksTest(unittest.TestCase):
    def test_node_con_pnpm_y_typescript(self):
        from hq.checks import detect
        with tempfile.TemporaryDirectory() as d:
            r = Path(d)
            (r / "package.json").write_text(json.dumps({"scripts": {"test": "vitest run", "lint": "eslint ."}}))
            (r / "pnpm-lock.yaml").write_text("")
            (r / "tsconfig.json").write_text("{}")
            self.assertEqual(detect(r), {"tests": "pnpm run --silent test", "lint": "pnpm run --silent lint",
                                         "types": "npx --no-install tsc --noEmit"})

    def test_npm_sin_tests_reales_y_python(self):
        from hq.checks import detect
        with tempfile.TemporaryDirectory() as d:
            r = Path(d)
            (r / "package.json").write_text(json.dumps({"scripts": {"test": "echo \"Error: no test specified\""}}))
            (r / "tests").mkdir()
            (r / "pyproject.toml").write_text("[tool.ruff]\nline-length = 100\n")
            self.assertEqual(detect(r), {"tests": "python3 -B -m unittest discover -s tests -q", "lint": "ruff check ."})


class NotifyTest(unittest.TestCase):
    def test_sin_configurar_no_avisa_y_configurado_envia_lo_minimo(self):
        from hq import notify
        sent = []

        class R:
            status = 200
            def __enter__(self): return self
            def __exit__(self, *a): return False

        def opener(req, timeout):
            sent.append(json.loads(req.data))
            return R()
        with tempfile.TemporaryDirectory() as d:
            home = Path(d)
            self.assertFalse(notify.send(home, "t", "m", opener=opener))
            c = notify.setup(home)
            self.assertEqual(notify.setup(home), c)  # idempotente
            self.assertGreaterEqual(len(c["topic"]), 20)
            self.assertTrue(notify.send(home, "Jarvis", "x" * 5000, click="https://github.com/x/pull/1", opener=opener))
            self.assertEqual(sent[0]["topic"], c["topic"])
            self.assertEqual(len(sent[0]["message"]), 1000)
            self.assertEqual(sent[0]["actions"][0]["url"], "https://github.com/x/pull/1")


class NoDepsTest(unittest.TestCase):
    def test_sin_node_modules_no_falla_queda_pendiente(self):
        from hq.checks import run_all
        with tempfile.TemporaryDirectory() as d:
            wt = Path(d)
            (wt / "package.json").write_text("{}")
            res = run_all(["tests", "lint"], wt, {"tests": "npm run --silent test", "lint": "npm run --silent lint"},
                          {"PATH": "/usr/bin:/bin"}, wt / "logs")
            self.assertEqual([r["state"] for r in res], ["missing", "missing"])
            self.assertIn("dependencias", res[0]["detail"])


class SlotsTest(unittest.TestCase):
    def test_plazas_limitadas_y_liberadas(self):
        from hq import slots
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            a = slots.try_acquire(root, 2)
            b = slots.try_acquire(root, 2)
            self.assertIsNotNone(a); self.assertIsNotNone(b)
            self.assertIsNone(slots.try_acquire(root, 2))
            self.assertIsNone(slots.acquire(root, 2, wait_seconds=0.3, poll=0.1))
            a.release()
            c = slots.acquire(root, 2, wait_seconds=1, poll=0.1)
            self.assertIsNotNone(c)
            b.release(); c.release()
