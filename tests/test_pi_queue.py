"""Cola de la Pi: firma, idempotencia, leases y recuperación (criterios de P0)."""
import hashlib
import json
import tempfile
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from pi.hq_queue.queue import LEASE_SECONDS, Queue, QueueError, canonical
from pi.hq_queue.server import make_handler

PH = "sha256:" + "a" * 64


def task(tid="t-001", kind="run", created="2026-11-29T12:00:00Z"):
    return {"task_id": tid, "repo": "Yancha10/saga-dev-hq", "plan_hash": PH, "profile": "eco", "kind": kind,
            "cloud_ok": False, "created_at": created}


def fake_sign(text):
    return "SIG:" + hashlib.sha256(text.encode()).hexdigest()


def fake_verify(text, sig):
    return sig == fake_sign(text)


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class QueueTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.clock = Clock()
        self.db = Path(self.tmp.name) / "queue.db"
        self.q = Queue(self.db, verifier=fake_verify, clock=self.clock)

    def tearDown(self):
        self.q.close()
        self.tmp.cleanup()

    def put(self, t, **kw):
        return self.q.enqueue(t, fake_sign(canonical(t)), **kw)

    def test_sin_firma_del_mac_no_entra(self):
        t = task()
        with self.assertRaises(QueueError):
            self.q.enqueue(t, "firma-inventada")
        t2 = dict(t, kind="rm -rf /")
        with self.assertRaises(QueueError):
            self.q.enqueue(t2, fake_sign(canonical(t2)))
        self.assertEqual(self.q.counts(), {})

    def test_firma_no_vale_para_otra_tarea(self):
        sig = fake_sign(canonical(task()))
        with self.assertRaises(QueueError):
            self.q.enqueue(dict(task(), profile="turbo"), sig)

    def test_duplicados_e_idempotencia(self):
        self.assertEqual(self.put(task()), "encolada")
        self.assertEqual(self.put(task()), "duplicada")
        l = self.q.lease("mac")
        self.assertTrue(self.q.start("t-001", "mac", l["attempt"]))
        self.assertEqual(self.q.result("t-001", 1, "done"), "guardado")
        self.assertEqual(self.q.result("t-001", 1, "failed"), "repetido")
        self.assertEqual(self.q.get("t-001")["state"], "done")

    def test_lease_caducado_vuelve_si_quedan_intentos(self):
        self.put(task(), max_attempts=2)
        self.q.lease("mac")
        self.clock.t += LEASE_SECONDS + 1
        self.assertEqual(self.q.sweep()["requeued"], 1)
        l = self.q.lease("mac")
        self.assertEqual(l["attempt"], 2)
        self.clock.t += LEASE_SECONDS + 1
        self.assertEqual(self.q.sweep()["failed"], 1)

    def test_running_interrumpida_nunca_se_relanza(self):
        self.put(task(), max_attempts=3)
        l = self.q.lease("mac")
        self.q.start("t-001", "mac", l["attempt"])
        self.clock.t += LEASE_SECONDS + 1
        self.assertEqual(self.q.sweep()["needs_review"], 1)
        self.assertIsNone(self.q.lease("mac"))

    def test_heartbeat_mantiene_el_lease(self):
        self.put(task())
        l = self.q.lease("mac")
        self.clock.t += LEASE_SECONDS - 10
        self.assertTrue(self.q.heartbeat("t-001", "mac", l["attempt"]))
        self.clock.t += 60
        self.assertEqual(self.q.sweep(), {"requeued": 0, "failed": 0, "needs_review": 0})
        self.assertFalse(self.q.heartbeat("t-001", "otro", l["attempt"]))

    def test_resultado_tardio_de_un_intento_viejo_se_ignora(self):
        self.put(task(), max_attempts=2)
        self.q.lease("mac")
        self.clock.t += LEASE_SECONDS + 1
        self.q.sweep()
        self.q.lease("mac")
        self.assertEqual(self.q.result("t-001", 1, "done"), "ignorado")

    def test_corte_electrico_no_pierde_ni_duplica(self):
        self.put(task("t-001"))
        self.put(task("t-002", created="2026-11-29T12:01:00Z"))
        self.q.lease("mac")
        self.q.db.close()  # "corte": sin cierre ordenado del objeto
        q2 = Queue(self.db, verifier=fake_verify, clock=self.clock)
        self.assertEqual(q2.counts(), {"leased": 1, "queued": 1})
        self.assertEqual(q2.lease("mac")["task"]["task_id"], "t-002")
        q2.close()
        self.q = Queue(self.db, verifier=fake_verify, clock=self.clock)


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.q = Queue(Path(self.tmp.name) / "q.db", verifier=fake_verify)
        tokens = {hashlib.sha256(b"tok-mac").hexdigest(): {"device": "mac", "login": "dani@",
                                                         "can": ["enqueue", "lease", "start", "heartbeat", "result"]},
                  hashlib.sha256(b"tok-phone").hexdigest(): {"device": "iphone", "can": []}}
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.q, tokens))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.q.close()
        self.tmp.cleanup()

    def call(self, path, data=None, token="tok-mac", login=None):
        req = urllib.request.Request(self.url + path, data=json.dumps(data or {}).encode() if data is not None else None,
                                     method="POST" if data is not None else "GET")
        req.add_header("Authorization", f"Bearer {token}")
        if login:
            req.add_header("Tailscale-User-Login", login)
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=5) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_flujo_por_http(self):
        t = task()
        self.assertEqual(self.call("/enqueue", {"task": t, "signature": fake_sign(canonical(t))}),
                         (200, {"status": "encolada"}))
        code, out = self.call("/lease", {})
        self.assertEqual(out["lease"]["task"]["task_id"], "t-001")
        self.assertEqual(self.call("/start", {"task_id": "t-001", "attempt": 1})[1], {"ok": True})
        self.assertEqual(self.call("/result", {"task_id": "t-001", "attempt": 1, "outcome": "done"})[1],
                         {"status": "guardado"})
        self.assertEqual(self.call("/health")[1]["counts"], {"done": 1})

    def test_tokens_y_permisos(self):
        t = task()
        body = {"task": t, "signature": fake_sign(canonical(t))}
        self.assertEqual(self.call("/enqueue", body, token="malo")[0], 403)
        self.assertEqual(self.call("/enqueue", body, token="tok-phone")[0], 403)
        self.assertEqual(self.call("/enqueue", body, login="otro@")[0], 403)
        self.assertEqual(self.call("/enqueue", {"task": t, "signature": "x"})[0], 400)


if __name__ == "__main__":
    unittest.main()
