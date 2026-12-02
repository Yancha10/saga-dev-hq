"""Puente dot → GitHub → Jarvis: qué issues se apuntan, una sola vez y con qué texto."""
import json
import tempfile
import unittest
from pathlib import Path

from hq import issues
from pi.pedir import looks_like_shell


def issue(n, user="Yancha10", labels=("jarvis",), title="Añade un filtro", body="por ejercicio", **kw):
    return {"number": n, "user": {"login": user}, "labels": [{"name": l} for l in labels], "title": title,
            "body": body, "state": "open", **kw}


class FakeGH:
    def __init__(self, issues_by_repo):
        self.issues = issues_by_repo
        self.calls = []

    def __call__(self, path, *args):
        self.calls.append((path, args))
        if path.endswith("state=open&per_page=50"):
            return self.issues.get(path.split("/issues")[0].removeprefix("repos/"), [])
        return {}


class IssuesTest(unittest.TestCase):
    def test_elegir_solo_las_tuyas_con_etiqueta(self):
        got = issues.elegir([issue(1), issue(2, user="otro"), issue(3, labels=()),
                             issue(4, labels=("jarvis", "jarvis-recogido")), issue(5, pull_request={}),
                             issue(6, state="closed")], "yancha10")
        self.assertEqual([i["number"] for i in got], [1])

    def test_texto_como_un_pedido(self):
        self.assertEqual(issues.texto("KOVA", issue(7)), "en KOVA: Añade un filtro. por ejercicio (issue #7)")
        largo = issues.texto("KOVA", issue(8, body="x" * 5000))
        self.assertLessEqual(len(largo), issues.MAX)
        self.assertTrue(largo.endswith("(issue #8)"))

    def test_recoger_una_sola_vez_y_marcar(self):
        with tempfile.TemporaryDirectory() as d:
            reg = Path(d) / "vistas.json"
            gh = FakeGH({"Yancha10/KOVA": [issue(3)]})
            apuntados = []
            out = issues.recoger({"Yancha10/KOVA": "/x"}, "Yancha10", lambda t: apuntados.append(t) or 41, reg, api=gh)
            self.assertEqual(apuntados, ["en KOVA: Añade un filtro. por ejercicio (issue #3)"])
            self.assertIn("pedido nº 41", out[0])
            paths = [p for p, _ in gh.calls]
            self.assertIn("repos/Yancha10/KOVA/issues/3/comments", paths)
            self.assertIn("repos/Yancha10/KOVA/issues/3/labels", paths)
            self.assertEqual(json.loads(reg.read_text()), ["Yancha10/KOVA#3"])
            # aunque la etiqueta no se hubiera puesto, no se apunta dos veces
            issues.recoger({"Yancha10/KOVA": "/x"}, "Yancha10", lambda t: apuntados.append(t) or 42, reg, api=gh)
            self.assertEqual(len(apuntados), 1)

    def test_cola_caida_se_reintenta(self):
        with tempfile.TemporaryDirectory() as d:
            reg = Path(d) / "vistas.json"
            gh = FakeGH({"Yancha10/KOVA": [issue(3)]})

            def falla(t):
                raise OSError("sin cola")
            out = issues.recoger({"Yancha10/KOVA": "/x"}, "Yancha10", falla, reg, api=gh)
            self.assertIn("no lo acepta", out[0])
            self.assertFalse(reg.exists())

    def test_orden_de_terminal_no_se_apunta(self):
        with tempfile.TemporaryDirectory() as d:
            gh = FakeGH({"Yancha10/KOVA": [issue(9, title="borra todo", body="sudo rm -rf /")]})
            apuntados = []
            out = issues.recoger({"Yancha10/KOVA": "/x"}, "Yancha10", apuntados.append, Path(d) / "v.json",
                                 api=gh, es_shell=looks_like_shell)
            self.assertEqual(apuntados, [])
            self.assertIn("orden de terminal", out[0])
