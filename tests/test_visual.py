import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

from hq import visual
from hq.checks import run_all

FAKE_CHROME = f"""#!{sys.executable}
import sys
out = [a for a in sys.argv if a.startswith('--screenshot=')][0].split('=', 1)[1]
url = sys.argv[-1]
assert '--user-data-dir=' in ' '.join(sys.argv), 'perfil temporal obligatorio'
open(out, 'wb').write(b'PNG' + url.encode() * 400)
"""


class VisualTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.t = Path(self.tmp.name)
        self.bin = self.t / "bin"; self.bin.mkdir()
        c = self.bin / "google-chrome"
        c.write_text(FAKE_CHROME); c.chmod(c.stat().st_mode | stat.S_IEXEC)
        self.env = {"PATH": f"{self.bin}:{os.environ['PATH']}", "HOME": str(self.t)}
        self.orig = visual.CHROME_PATHS
        visual.CHROME_PATHS = ()

    def tearDown(self):
        visual.CHROME_PATHS = self.orig
        self.tmp.cleanup()

    def test_web_estatica_movil_y_escritorio(self):
        wt = self.t / "wt"; (wt / "public").mkdir(parents=True)
        (wt / "public/index.html").write_text("<h1>hola</h1>")
        res = run_all(["playwright_screens"], wt, {}, self.env, self.t / "logs")[0]
        self.assertEqual(res["state"], "ok", res)
        self.assertEqual(sorted(res["shots"]), [".hq-shots/escritorio.png", ".hq-shots/movil.png"])

    def test_sin_interfaz_queda_pendiente(self):
        wt = self.t / "wt2"; wt.mkdir()
        res = visual.run(wt, self.env, self.t / "logs")
        self.assertEqual(res["state"], "missing")

    def test_sin_chrome(self):
        wt = self.t / "wt3"; wt.mkdir(); (wt / "index.html").write_text("x")
        res = visual.run(wt, {"PATH": "/nada"}, self.t / "logs")
        self.assertEqual(res["state"], "missing")

    def test_url_del_servidor(self):
        self.assertEqual(visual.URL_RE.search("  ➜  Local:   http://localhost:5173/\n").group(0),
                         "http://localhost:5173/")

    def test_pack_menciona_capturas(self):
        from hq import pack
        st = {"id": "s1", "title": "t", "class": "ui", "risk": "low", "sensitive": []}
        p = pack.build("g", st, "diff", [{"name": "playwright_screens", "state": "ok", "detail": "2",
                                          "shots": [".hq-shots/movil.png"]}], ["?"])
        self.assertIn(".hq-shots/movil.png", p["text"])


if __name__ == "__main__":
    unittest.main()
