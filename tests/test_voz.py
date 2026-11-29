import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from hq import approvals as ap
from hq import voz

PUB = "ecdsa-sha2-nistp256 AAAAE2VjZHNhLXNoYTItbmlzdHAyNTYAAAAIbmlzdHAyNTY= x"


class VozTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name) / "h"; self.home.mkdir()
        self.repo = Path(self.tmp.name) / "studio"; self.repo.mkdir()
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        (self.home / "voz.json").write_text(json.dumps({"proyectos": {"saga studio": str(self.repo),
                                                                      "jarvis": "/no/existe"}}))
        self.launched = []

    def tearDown(self):
        self.tmp.cleanup()

    def h(self, text):
        return voz.handle(text, self.home, launcher=lambda t, r, h: self.launched.append((t, r)))

    def test_intenciones(self):
        self.assertEqual(voz.intent("¿Cómo van las tareas?"), "estado")
        self.assertEqual(voz.intent("Estado"), "estado")
        self.assertEqual(voz.intent("¿Hay algo pendiente?"), "pendientes")
        self.assertEqual(voz.intent("Añade modo oscuro a Saga Studio"), "pide")

    def test_pide_en_el_proyecto_nombrado(self):
        out = self.h("añade modo oscuro a Saga Studio")
        self.assertIn("me pongo con ello en saga studio", out)
        self.assertEqual(self.launched, [("añade modo oscuro a Saga Studio", str(self.repo))])

    def test_sin_proyecto_pregunta_y_no_lanza(self):
        out = self.h("haz una web nueva")
        self.assertIn("¿En qué proyecto?", out)
        self.assertEqual(self.launched, [])
        self.assertIn("No encuentro", self.h("arregla jarvis"))

    def test_por_voz_no_se_aprueba(self):
        store = ap.Store(self.home / "state/approvals")
        r = store.request("migrar", "a" * 64, "x")
        out = self.h("¿qué hay pendiente de aprobar?")
        self.assertIn("Termius", out)
        self.assertEqual(store.status(r["id"], "a" * 64), "pending")

    def test_respuesta_hablable(self):
        run = self.home / "runs/a"; run.mkdir(parents=True)
        (run / "plan.json").write_text(json.dumps({"goal": "Añadir `jarvis informe` [ok]"}))
        (run / "events.jsonl").write_text(json.dumps({"kind": "done", "outcome": "listo", "pr": "https://x/pull/5"}))
        out = self.h("cómo van")
        self.assertIn("terminada", out)
        self.assertNotIn("http", out)
        self.assertNotIn("`", out)

    def test_llave_de_siri_solo_puede_voz(self):
        line = ap.authorized_line(PUB, "siri", "/py", Path("/r"), mode="voz")
        self.assertTrue(line.startswith('restrict,command="PYTHONPATH=/r /py -m hq voz"'))
        self.assertNotIn("pty", line)
        self.assertNotIn("ssh-approve", line)


if __name__ == "__main__":
    unittest.main()


class VozStdinTest(unittest.TestCase):
    def test_lee_lo_dictado_por_la_entrada_estandar(self):
        import os as _os
        r, w = _os.pipe()
        _os.write(w, "¿Cómo van las tareas?\n".encode())
        _os.close(w)
        with _os.fdopen(r) as f:
            self.assertEqual(voz.read_input(f, timeout=1), "¿Cómo van las tareas?")
