"""Mac ↔ Pi: encolar firmado, bandeja de salida, recoger con verificación (servidor real en local)."""
import hashlib
import json
import subprocess
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

from hq import cola
from hq.plan import check
from pi.hq_queue import queue as pq
from pi.hq_queue.server import make_handler
from tests.helpers import plan_text, pol, sub

sign = lambda t: "SIG:" + hashlib.sha256(t.encode()).hexdigest()
verify = lambda t, s: s == sign(t)


class ColaTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.home = t / "home"; self.home.mkdir()
        (self.home / "pi-token-mac").write_text("tok")
        self.q = pq.Queue(t / "q.db", verifier=verify)
        tokens = {hashlib.sha256(b"tok").hexdigest(): {"device": "mac",
                                                     "can": ["enqueue", "lease", "start", "heartbeat", "result"]}}
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.q, tokens))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.repo = t / "repo"; self.repo.mkdir()
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        subprocess.run(["git", "-C", str(self.repo), "remote", "add", "origin", "git@github.com:Yancha10/demo.git"],
                       check=True)
        (self.repo / ".hq/plans").mkdir(parents=True)
        text = plan_text(sub("s1"), goal="Demo de cola")
        (self.repo / ".hq/plans/demo.md").write_text(text)
        self.plan = check(text, pol())
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        (self.home / "pi.json").write_text(json.dumps({"url": self.url, "repos": {"Yancha10/demo": str(self.repo)}}))

    def tearDown(self):
        self.srv.shutdown(); self.srv.server_close(); self.q.close(); self.tmp.cleanup()

    def client(self, **kw):
        return cola.Client(self.home, signer=kw.get("signer", sign), verifier=kw.get("verifier", verify))

    def test_canonico_igual_en_mac_y_pi(self):
        c = self.client()
        task = c.build(self.plan, self.repo, "eco")
        self.assertEqual(cola.canonical(task), pq.canonical(task))
        self.assertEqual(task["repo"], "Yancha10/demo")

    def test_encolar_recoger_terminar(self):
        c = self.client()
        task = c.build(self.plan, self.repo, "eco")
        self.assertEqual(c.enqueue(task), "encolada")
        got = c.take()
        self.assertEqual(got["plan_path"].name, "demo.md")
        self.assertEqual(c.finish(task["task_id"], got["attempt"], 0), "guardado")
        self.assertEqual(self.q.get(task["task_id"])["state"], "done")

    def test_bandeja_de_salida_si_la_pi_no_responde(self):
        c = self.client()
        task = c.build(self.plan, self.repo, "eco")
        c.conf["url"] = "http://127.0.0.1:9"  # nadie escucha
        self.assertEqual(c.enqueue(task), "en bandeja de salida")
        self.assertTrue((self.home / "outbox" / f"{task['task_id']}.json").exists())
        c.conf["url"] = self.url
        self.assertEqual(c.flush(), {task["task_id"]: "encolada"})
        self.assertEqual(c.flush(), {})

    def test_firma_ajena_se_rechaza_al_recoger(self):
        task = self.client().build(self.plan, self.repo, "eco")
        self.client().enqueue(task)
        with self.assertRaises(cola.ColaError):
            self.client(verifier=lambda t, s: False).take()
        self.assertEqual(self.q.get(task["task_id"])["state"], "failed")

    def test_plan_que_no_esta_en_el_mac(self):
        c = self.client()
        task = c.build(self.plan, self.repo, "eco")
        c.enqueue(task)
        (self.repo / ".hq/plans/demo.md").write_text("cambiado")
        with self.assertRaises(cola.ColaError):
            c.take()


if __name__ == "__main__":
    unittest.main()
