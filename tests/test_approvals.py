import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from hq import approvals as ap

H = "a" * 64
T0 = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)
PUB = "ecdsa-sha2-nistp256 AAAAE2VjZHNhLXNoYTItbmlzdHAyNTYAAAAIbmlzdHAyNTY= Termius"


class ApprovalsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = ap.Store(Path(self.tmp.name) / "approvals")

    def tearDown(self):
        self.tmp.cleanup()

    def test_flujo_completo_y_un_solo_uso(self):
        r = self.store.request("s3", H, "migración de la BD", now=T0)
        code, text = ap.ssh_command(self.store, "iphone", "pendientes", T0)
        self.assertEqual(code, 0)
        self.assertIn(r["id"], text)
        code, text = ap.ssh_command(self.store, "iphone", f"aprobar {r['id']}", T0)
        self.assertEqual(code, 0, text)
        self.assertEqual(self.store.status(r["id"], H), "approved")
        self.assertEqual(self.store.status(r["id"], "b" * 64), "hash_mismatch")
        self.store.consume(r["id"], H, T0)
        with self.assertRaises(ap.ApprovalError):
            self.store.consume(r["id"], H, T0)
        # no se puede aprobar dos veces la misma petición
        code, _ = ap.ssh_command(self.store, "iphone", f"aprobar {r['id']}", T0)
        self.assertEqual(code, 1)

    def test_aprobar_sin_id_si_solo_hay_una(self):
        r = self.store.request("s9", H, "algo", now=T0)
        code, text = ap.ssh_command(self.store, "iphone", "pendientes", T0)
        self.assertIn(f"[{r['id']}]", text)
        self.assertIn("«aprobar»", text)
        code, text = ap.ssh_command(self.store, "iphone", "sí", T0)
        self.assertEqual(code, 0, text)
        self.assertEqual(self.store.status(r["id"], H), "approved")
        r2 = self.store.request("a", H, "x", now=T0)
        self.store.request("b", H, "y", now=T0)
        code, text = ap.ssh_command(self.store, "iphone", "aprobar", T0)
        self.assertEqual(code, 2)
        self.assertIn("varias", text)
        self.assertEqual(ap.ssh_command(self.store, "iphone", f"aprobar [{r2['id']}]", T0)[0], 0)

    def test_rechazo_y_caducidad(self):
        r1 = self.store.request("s1", H, "x", now=T0)
        ap.ssh_command(self.store, "iphone", f"rechazar {r1['id']}", T0)
        self.assertEqual(self.store.status(r1["id"], H), "rejected")
        r2 = self.store.request("s2", H, "y", ttl_hours=1, now=T0)
        code, text = ap.ssh_command(self.store, "iphone", f"aprobar {r2['id']}", T0 + timedelta(hours=2))
        self.assertEqual(code, 1)
        self.assertIn("caducado", text)

    def test_ordenes_raras_no_hacen_nada(self):
        for cmd in ["bash", "aprobar", "rechazar", "aprobar ../../x", "aprobar abc; rm -rf ~", "pendientes extra", 'aprobar "a b"']:
            code, _ = ap.ssh_command(self.store, "iphone", cmd, T0)
            self.assertNotEqual(code, 0, cmd)
        self.assertEqual(self.store.entries(), [])

    def test_registro_manipulado_se_detecta(self):
        r = self.store.request("s1", H, "x", now=T0)
        self.store.decide(r["id"], True, "iphone", "ssh", T0)
        e = json.loads(self.store.ledger.read_text())
        e["approved"] = False
        self.store.ledger.write_text(json.dumps(e) + "\n")
        with self.assertRaises(ap.ApprovalError):
            self.store.verify()

    def test_sesion_interactiva(self):
        r = self.store.request("s4", H, "dependencia nueva", now=None)
        out, lines = [], iter([f"aprobar {r['id']}", "bash -i", "salir"])
        ap.interactive(self.store, "iphone", read=lambda _p: next(lines), write=out.append)
        self.assertIn(r["id"], out[0])
        self.assertTrue(out[1].startswith("Aprobada"))
        self.assertIn("Órdenes", out[2])
        self.assertEqual(self.store.status(r["id"], H), "approved")

    def test_linea_authorized_keys(self):
        line = ap.authorized_line(PUB, "iphone", "/opt/homebrew/bin/python3.13", Path("/Users/d/SagaDevHQ/saga-dev-hq"))
        self.assertTrue(line.startswith('restrict,pty,command="PYTHONPATH=/Users/d/SagaDevHQ/saga-dev-hq '))
        self.assertIn("ssh-approve --key iphone", line)
        self.assertTrue(line.endswith("saga-hq-iphone"))
        for bad in ["ssh-rsa AAAA x", "hola", 'ecdsa-sha2-nistp256 AAA"; rm x']:
            with self.assertRaises(ap.ApprovalError):
                ap.authorized_line(bad, "iphone", "/py", Path("/r"))
        ak = Path(self.tmp.name) / ".ssh/authorized_keys"
        ak.parent.mkdir()
        ak.write_text("ssh-ed25519 AAAAotra mi-otra-llave\n")
        self.assertEqual(ap.install_key(ak, line), "añadida")
        self.assertEqual(ap.install_key(ak, line), "sustituida")
        lines = ak.read_text().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0], "ssh-ed25519 AAAAotra mi-otra-llave")


if __name__ == "__main__":
    unittest.main()


class SignedDecisionTest(unittest.TestCase):
    def test_decision_firmada_guarda_la_firma_de_lo_decidido(self):
        with tempfile.TemporaryDirectory() as d:
            store = ap.Store(Path(d) / "approvals")
            r = store.request("s1", H, "x", now=T0)
            seen = []
            e = store.decide(r["id"], True, "mac", "touchid", T0, signer=lambda t: seen.append(t) or "FIRMA")
            self.assertEqual(e["sig"], "FIRMA")
            self.assertEqual(seen[0], ap.signed_text(e))
            store.verify()

    def test_firma_cancelada_no_consume_la_peticion(self):
        with tempfile.TemporaryDirectory() as d:
            store = ap.Store(Path(d) / "approvals")
            r = store.request("s1", H, "x", now=T0)

            def cancel(_t):
                raise RuntimeError("cancelado")
            with self.assertRaises(RuntimeError):
                store.decide(r["id"], True, "mac", "touchid", T0, signer=cancel)
            self.assertEqual(store.list_pending(T0)[0]["id"], r["id"])
            self.assertEqual(store.entries(), [])


@unittest.skipUnless(__import__("shutil").which("ssh-keygen"), "ssh-keygen no disponible")
class RealSignatureTest(unittest.TestCase):
    def test_firma_y_verificacion_reales(self):
        import subprocess
        from hq import signing
        with tempfile.TemporaryDirectory() as d:
            key = Path(d) / "k"
            subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True)
            allowed = Path(d) / "allowed"
            allowed.write_text("dani " + " ".join(key.with_suffix(".pub").read_text().split()[:2]) + "\n")
            sig = signing.sign("hola", key)
            self.assertTrue(signing.verify("hola", sig, allowed, "dani"))
            self.assertFalse(signing.verify("adiós", sig, allowed, "dani"))


class EstadoTest(unittest.TestCase):
    def test_estado_lista_tareas_y_sale_en_termius(self):
        import json as j
        from hq import estado
        with tempfile.TemporaryDirectory() as d:
            home = Path(d)
            run = home / "runs/abc"; run.mkdir(parents=True)
            (run / "plan.json").write_text(j.dumps({"goal": "Modo oscuro"}))
            (run / "events.jsonl").write_text(j.dumps({"kind": "done", "outcome": "listo",
                                                       "pr": "https://github.com/x/pull/9"}) + "\n")
            run2 = home / "runs/def"; run2.mkdir()
            (run2 / "plan.json").write_text(j.dumps({"goal": "Migrar BD"}))
            (run2 / "approval.json").write_text("{}")
            t = estado.text(home)
            self.assertIn("Modo oscuro", t)
            self.assertIn("pull/9", t)
            self.assertIn("esperando tu aprobación", t)
            store = ap.Store(home / "state/approvals")
            code, out = ap.ssh_command(store, "iphone", "estado", T0)
            self.assertEqual(code, 0)
            self.assertIn("Modo oscuro", out)
            lines = []
            ap.interactive(store, "iphone", read=lambda _p: "salir", write=lines.append)
            self.assertIn("Modo oscuro", "\n".join(lines))
