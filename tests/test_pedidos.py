"""Pedidos desde el iPhone a la Pi con el Mac apagado, y recogida en el Mac."""
import hashlib
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from hq import cola
from pi import pedir
from pi.hq_queue.queue import Queue, QueueError
from pi.hq_queue.server import make_handler

MAC, IPHONE = "tok-mac", "tok-iphone"
TOKENS = {
    hashlib.sha256(MAC.encode()).hexdigest(): {"device": "mac",
                                               "can": ["enqueue", "lease", "start", "heartbeat", "result",
                                                       "pedidos"]},
    hashlib.sha256(IPHONE.encode()).hexdigest(): {"device": "iphone", "can": ["pedido"]},
}


class QueuePedidosTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.q = Queue(Path(self.tmp.name) / "q.db", verifier=None)

    def tearDown(self):
        self.q.close(); self.tmp.cleanup()

    def test_apuntar_y_tomar_una_sola_vez(self):
        a = self.q.pedido("  en KOVA,   modo oscuro ", "iphone")
        b = self.q.pedido("en Hangar, imprimir plano", "iphone")
        self.assertEqual(self.q.pedidos_abiertos(), 2)
        got = self.q.pedidos_tomar("mac")
        self.assertEqual([g["id"] for g in got], [a, b])
        self.assertEqual(got[0]["text"], "en KOVA, modo oscuro")
        self.assertEqual(self.q.pedidos_tomar("mac"), [])
        self.assertEqual(self.q.pedidos_abiertos(), 0)

    def test_limites(self):
        with self.assertRaises(QueueError):
            self.q.pedido("   ", "iphone")
        with self.assertRaises(QueueError):
            self.q.pedido("x" * 1001, "iphone")
        with self.assertRaises(QueueError):
            self.q.pedido("hola", "rm -rf")
        for i in range(Queue.MAX_ABIERTOS):
            self.q.pedido(f"p{i}", "iphone")
        with self.assertRaises(QueueError):
            self.q.pedido("uno más", "iphone")

    def test_no_son_tareas(self):
        self.q.pedido("en KOVA, modo oscuro", "iphone")
        self.assertEqual(self.q.counts(), {})
        self.assertIsNone(self.q.lease("mac"))


class ServerPedidosTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.q = Queue(Path(self.tmp.name) / "q.db", verifier=None)
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.q, TOKENS))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        tok = Path(self.tmp.name) / "pedidos-token"; tok.write_text(IPHONE)
        self.patches = [mock.patch.object(pedir, "URL", self.url), mock.patch.object(pedir, "TOKEN", tok)]
        for p in self.patches:
            p.start()
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({})).open

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.srv.shutdown(); self.srv.server_close(); self.q.close(); self.tmp.cleanup()

    def post(self, action, body, token):
        req = urllib.request.Request(f"{self.url}/{action}", data=json.dumps(body).encode(), method="POST",
                                     headers={"Authorization": f"Bearer {token}"})
        with self.opener(req, timeout=5) as r:
            return json.loads(r.read())

    def test_iphone_solo_puede_apuntar(self):
        reply = pedir.handle("En KOVA, que el historial cargue de 20 en 20", "iphone", self.opener)
        self.assertIn("Apuntado", reply)
        for action in ("lease", "pedidos", "enqueue"):
            with self.assertRaises(urllib.error.HTTPError) as e:
                self.post(action, {}, IPHONE)
            self.assertEqual(e.exception.code, 403)

    def test_mac_recoge_y_no_puede_apuntar(self):
        pedir.handle("En Hangar, imprimir el plano", "siri", self.opener)
        got = self.post("pedidos", {}, MAC)["pedidos"]
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["via"], "iphone")
        with self.assertRaises(urllib.error.HTTPError):
            self.post("pedido", {"text": "x"}, MAC)

    def test_estado_y_ayuda(self):
        self.assertIn("No hay pedidos", pedir.handle("estado", "iphone", self.opener))
        pedir.handle("en KOVA, algo", "iphone", self.opener)
        self.assertIn("1 pedido", pedir.handle("estado", "iphone", self.opener))
        self.assertIn("Dime qué quieres", pedir.handle("", "iphone", self.opener))

    def test_error_de_la_cola_se_explica(self):
        reply = pedir.handle("x" * 1200, "iphone", self.opener)
        self.assertIn("No lo he podido apuntar", reply)

    def test_mac_atiende_pedidos_como_voz(self):
        from hq import cli
        home = Path(self.tmp.name) / "home"; home.mkdir()
        (home / "pi-token-mac").write_text(MAC)
        (home / "pi.json").write_text(json.dumps({"url": self.url, "repos": {}}))
        repo = Path(self.tmp.name) / "kova"; (repo / ".git").mkdir(parents=True)
        (home / "voz.json").write_text(json.dumps({"proyectos": {"kova": str(repo)}}))
        pedir.handle("En KOVA, modo oscuro", "iphone", self.opener)
        launched = []
        with mock.patch.object(cli, "hq_home", return_value=home):
            n = cli._atender_pedidos(cola.Client(home), launcher=lambda t, r, h, **k: launched.append((t, r)))
        self.assertEqual(n, 1)
        self.assertEqual(launched, [("En KOVA, modo oscuro", str(repo))])
        with mock.patch.object(cli, "hq_home", return_value=home):
            self.assertEqual(cli._atender_pedidos(cola.Client(home), launcher=lambda *a, **k: None), 0)


class TermiusTest(unittest.TestCase):
    def test_ordenes_de_termius_no_se_apuntan(self):
        for t in ("echo $SHELL exit;", "cat ~/.bash_history exit;",
                  'HISTFILE=; SA_OS_TYPE="Linux" REAL_OS_NAME=`uname`', "uname -a | head"):
            self.assertTrue(pedir.looks_like_shell(t), t)
            self.assertIn("No lo apunto", pedir.handle(t, "iphone"))
        for t in ("En KOVA, que el historial cargue de 20 en 20", "estado",
                  "en hangar añade el plano en wolof y francés"):
            self.assertFalse(pedir.looks_like_shell(t), t)

    def test_llave_de_termius_ignora_ordenes_sueltas(self):
        import io, contextlib, os
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"SSH_ORIGINAL_COMMAND": "en KOVA, modo oscuro"}), \
                mock.patch.object(pedir, "handle", side_effect=AssertionError("no debe apuntar")), \
                contextlib.redirect_stdout(out):
            self.assertEqual(pedir.main(["--via", "iphone"]), 0)
        self.assertIn("Dime qué quieres", out.getvalue())


if __name__ == "__main__":
    unittest.main()
