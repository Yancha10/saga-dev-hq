import tempfile
import unittest
from pathlib import Path

from hq import globs, policy
from hq.plan import PlanError, check

from helpers import ROOT, plan_text, pol, sub


class TestPolicy(unittest.TestCase):
    def test_carga_y_hash_estable(self):
        a, b = pol(), pol()
        self.assertEqual(a.hash, b.hash)
        self.assertEqual(set(a.profiles["profiles"]), {"eco", "auto", "turbo", "premium"})

    def test_hash_cambia_con_la_politica(self):
        with tempfile.TemporaryDirectory() as tmp:
            for f in policy.POLICY_FILES:
                (Path(tmp) / f).write_bytes((ROOT / "policy" / f).read_bytes())
            h1 = policy.load(Path(tmp)).hash
            p = Path(tmp) / "profiles.toml"
            p.write_text(p.read_text().replace("stop_threshold = 80", "stop_threshold = 75"))
            self.assertNotEqual(h1, policy.load(Path(tmp)).hash)

    def test_perfil_incompleto_es_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            for f in policy.POLICY_FILES:
                (Path(tmp) / f).write_bytes((ROOT / "policy" / f).read_bytes())
            p = Path(tmp) / "profiles.toml"
            p.write_text(p.read_text().replace('on_unknown = "ask"\n', "", 1))
            with self.assertRaises(policy.PolicyError):
                policy.load(Path(tmp))


class TestGlobs(unittest.TestCase):
    def test_basename_en_cualquier_carpeta(self):
        self.assertTrue(globs.match("a/b/package.json", "package.json"))
        self.assertTrue(globs.match("src/x.tsx", "*.tsx"))

    def test_estrella_no_cruza_carpetas(self):
        self.assertFalse(globs.match("src/lib/x.ts", "src/*.ts"))
        self.assertTrue(globs.match("src/lib/x.ts", "src/**"))

    def test_sin_falsos_positivos_de_lock(self):
        self.assertFalse(globs.match("src/clock.ts", "yarn.lock"))


class TestPlan(unittest.TestCase):
    def test_plan_valido(self):
        p = check(plan_text(sub()), pol())
        self.assertEqual(p["subtasks"][0]["risk"], "low")
        self.assertTrue(p["plan_hash"].startswith("sha256:"))

    def test_sin_bloque(self):
        with self.assertRaises(PlanError):
            check("# nada", pol())

    def test_errores_acumulados(self):
        with self.assertRaises(PlanError) as cm:
            check(plan_text(sub(id="A B", cls="magia")), pol())
        self.assertGreaterEqual(len(cm.exception.errors), 2)

    def test_ids_repetidos(self):
        with self.assertRaises(PlanError):
            check(plan_text(sub(id="s1"), sub(id="s1")), pol())

    def test_ruta_sensible_sube_a_high(self):
        p = check(plan_text(sub(files=["package.json"])), pol())
        st = p["subtasks"][0]
        self.assertEqual(st["risk"], "high")
        self.assertIn("dependencias", st["sensitive"])

    def test_ci_es_sensible(self):
        st = check(plan_text(sub(files=[".github/workflows/ci.yml"])), pol())["subtasks"][0]
        self.assertIn("ci", st["sensitive"])

    def test_el_riesgo_nunca_baja(self):
        st = check(plan_text(sub(risk="high", files=["README.md"])), pol())["subtasks"][0]
        self.assertEqual(st["risk"], "high")

    def test_sin_archivos_es_medium(self):
        st = check(plan_text(sub(files=[])), pol())["subtasks"][0]
        self.assertEqual(st["risk"], "medium")

    def test_clase_con_riesgo_minimo(self):
        st = check(plan_text(sub(cls="refactor")), pol())["subtasks"][0]
        self.assertEqual(st["risk"], "medium")

    def test_muchos_archivos(self):
        st = check(plan_text(sub(files=[f"f{i}.py" for i in range(20)])), pol())["subtasks"][0]
        self.assertEqual(st["risk"], "medium")

    def test_ejemplo_de_la_plantilla_es_valido(self):
        check((ROOT / "templates/PLAN.example.md").read_text(), pol())


if __name__ == "__main__":
    unittest.main()
