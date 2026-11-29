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


class NuevoTest(unittest.TestCase):
    def test_voz_nuevo_proyecto(self):
        with tempfile.TemporaryDirectory() as d:
            got = []
            out = voz.handle("Nuevo proyecto llamado Recetas, una web para guardar recetas", Path(d),
                             launcher=lambda t, r, h, nuevo=None: got.append((t, nuevo)))
            self.assertIn("creo el proyecto Recetas", out)
            self.assertEqual(got, [("una web para guardar recetas", "Recetas")])
            out = voz.handle("crea una app para el gimnasio", Path(d), launcher=lambda *a, **k: got.append(a))
            self.assertIn("¿Cómo se llama?", out)

    def test_crear_repo_con_gh_falso(self):
        import os, stat, sys
        from hq import nuevo
        with tempfile.TemporaryDirectory() as d:
            t = Path(d)
            remote = t / "remote.git"
            subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
            gh = t / "gh"
            gh.write_text(f"""#!{sys.executable}
import sys, subprocess
a = sys.argv[1:]
open({str(t / 'gh.log')!r}, 'a').write(' '.join(a) + '\\n')
if a[:2] == ['repo', 'clone']:
    subprocess.run(['git', 'clone', '-q', {str(remote)!r}, a[3]], check=True)
""")
            gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
            env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
                       GIT_COMMITTER_EMAIL="t@t")
            path = nuevo.create("Mis Recetas", "Web de recetas", t / "home", t / "proyectos", gh=str(gh), env=env)
            self.assertEqual(path.name, "mis-recetas")
            self.assertIn("repo create Yancha10/mis-recetas --private", (t / "gh.log").read_text())
            log = subprocess.run(["git", "-C", str(remote), "log", "--oneline", "main"], capture_output=True, text=True)
            self.assertIn("Base inicial", log.stdout)
            conf = json.loads((t / "home/voz.json").read_text())
            self.assertEqual(conf["proyectos"]["mis recetas"], str(path))
            with self.assertRaises(nuevo.NuevoError):
                nuevo.create("Mis Recetas", "x", t / "home", t / "proyectos", gh=str(gh), env=env)
