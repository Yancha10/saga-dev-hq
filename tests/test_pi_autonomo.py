"""La Pi trabaja sola con el Mac apagado: su token, solo pedidos, dónde aprobar y el lanzador."""
import hashlib
import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from hq import cli, cola, voz
from hq.run import donde_aprobar
from pi.hq_queue import queue as pq
from pi.hq_queue.server import make_handler


class PiAutonomaTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.home = t / "home"; self.home.mkdir()
        (self.home / "pi-token-pi").write_text("tok-pi")
        self.q = pq.Queue(t / "q.db")
        tokens = {hashlib.sha256(b"tok-pi").hexdigest(): {"device": "pi", "can": ["pedidos"]}}
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.q, tokens))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        (self.home / "pi.json").write_text(json.dumps({"url": url, "device": "pi", "repos": {}}))

    def tearDown(self):
        self.srv.shutdown(); self.srv.server_close(); self.q.close(); self.tmp.cleanup()

    def test_la_pi_usa_su_token_y_solo_lee_pedidos(self):
        c = cola.Client(self.home)
        self.q.pedido("en KOVA, añade un test", "iphone")
        self.assertEqual([p["text"] for p in c.pedidos()], ["en KOVA, añade un test"])
        with self.assertRaises(cola.ColaError):  # no puede llevarse tareas firmadas del Mac
            c._call("lease", {"kinds": ["run"]})

    def test_recoger_solo_pedidos_no_toca_las_tareas(self):
        self.q.pedido("en KOVA, añade un test", "iphone")
        launched = []
        with mock.patch.object(cli, "hq_home", return_value=self.home), \
             mock.patch.object(cli, "_atender_pedidos", side_effect=lambda c: launched.append(c.pedidos()) or 1), \
             mock.patch.object(cola.Client, "take", side_effect=AssertionError("no debe pedir tareas")):
            self.assertEqual(cli.main(["cola", "recoger", "--solo-pedidos"]), 0)
        self.assertEqual(len(launched[0]), 1)

    def test_donde_aprobar(self):
        self.assertEqual(donde_aprobar("darwin"), "Termius → Jarvis")
        self.assertEqual(donde_aprobar("linux"), "Termius → Pi")

    def test_lanzador_encuentra_hq_fuera_del_repo(self):
        got = {}
        with mock.patch.object(voz.subprocess, "Popen", side_effect=lambda args, **kw: got.update(kw)):
            voz.launch("añade un test", str(self.home), self.home)
        root = str(Path(voz.__file__).resolve().parent.parent)
        self.assertTrue(got["env"]["PYTHONPATH"].startswith(root))
        self.assertIn(".local/bin", got["env"]["PATH"])
