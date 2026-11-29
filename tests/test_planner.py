"""jarvis pide: de lenguaje natural a PLAN.md validado, con Codex falso."""
import json
import os
import stat
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from hq import planner
from hq.plan import check
from tests.helpers import pol

FAKE = textwrap.dedent(r'''
    #!{py}
    import sys, json, pathlib
    prompt = sys.stdin.read()
    here = pathlib.Path(__file__).parent
    n = here / "n"; c = int(n.read_text()) + 1 if n.exists() else 1; n.write_text(str(c))
    (here / "last_prompt").write_text(prompt)
    out = sys.argv[sys.argv.index("-o") + 1]
    assert "read-only" in sys.argv, "el planificador debe ir en solo lectura"
    plans = json.loads((here / "plans.json").read_text())
    pathlib.Path(out).write_text(json.dumps(plans[min(c, len(plans)) - 1]))
''')


def good(files=("src/theme.css",), risk="low", cls="ui"):
    return {"goal": "Modo oscuro con conmutador", "summary": "Variables CSS y un botón.", "questions": [],
            "subtasks": [{"id": "s1", "title": "Variables y conmutador", "class": cls, "risk": risk,
                          "files": list(files), "skills": [], "skills_reason": ""}]}


class PlannerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.bin = t / "bin"; self.bin.mkdir()
        exe = self.bin / "codex"
        exe.write_text(FAKE.format(py=sys.executable).lstrip())
        exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
        self.repo = t / "repo"; self.repo.mkdir()
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        (self.repo / "src").mkdir(); (self.repo / "src/theme.css").write_text("x")
        subprocess.run(["git", "-C", str(self.repo), "add", "-A"], check=True)
        self.env = {"PATH": os.environ["PATH"], "HOME": str(t)}

    def tearDown(self):
        self.tmp.cleanup()

    def plans(self, *ps):
        (self.bin / "plans.json").write_text(json.dumps(list(ps)))

    def test_peticion_a_plan_validado(self):
        self.plans(good())
        path, plan = planner.make_plan("pon modo oscuro", self.repo, pol(), ["design-taste-frontend"],
                                       codex=str(self.bin / "codex"), env=self.env)
        self.assertTrue(path.exists())
        self.assertTrue(str(path).startswith(str(self.repo / ".hq/plans")))
        self.assertEqual(plan["subtasks"][0]["risk"], "low")
        self.assertIn("pon modo oscuro", (self.bin / "last_prompt").read_text())
        self.assertIn("src/theme.css", (self.bin / "last_prompt").read_text())
        check(path.read_text(), pol())  # el archivo escrito vuelve a validar

    def test_el_riesgo_solo_sube(self):
        self.plans(good(files=("package.json",), risk="low", cls="logic"))
        _, plan = planner.make_plan("añade una dependencia", self.repo, pol(), [], codex=str(self.bin / "codex"),
                                    env=self.env)
        self.assertEqual(plan["subtasks"][0]["risk"], "high")
        self.assertIn("dependencias", plan["subtasks"][0]["sensitive"])

    def test_reintento_con_los_errores_de_validacion(self):
        bad = good(); bad["subtasks"][0]["skills"] = ["a", "b", "c", "d", "e", "f"]
        self.plans(dict(good(), subtasks=[dict(good()["subtasks"][0], id="s1"), dict(good()["subtasks"][0], id="s1")]),
                   good())
        path, plan = planner.make_plan("x", self.repo, pol(), [], codex=str(self.bin / "codex"), env=self.env)
        self.assertIn("no pasó la validación", (self.bin / "last_prompt").read_text())
        self.assertEqual((self.bin / "n").read_text(), "2")

    def test_comillas_y_saltos_en_textos(self):
        p = good(); p["goal"] = 'Botón "oscuro"\ncon \\ barra'
        self.plans(p)
        path, plan = planner.make_plan("x", self.repo, pol(), [], codex=str(self.bin / "codex"), env=self.env)
        self.assertEqual(plan["goal"], 'Botón "oscuro"\ncon \\ barra')


if __name__ == "__main__":
    unittest.main()
