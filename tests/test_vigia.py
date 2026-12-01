import unittest
from datetime import datetime, timedelta, timezone

from pi.vigia import evaluar, evaluar_velocidad

T0 = datetime(2026, 12, 2, 10, 0, tzinfo=timezone.utc)
URL = "https://danioterophoto.com"


def ok(tls=90):
    return {"ok": True, "status": 200, "ms": 300, "tls_days": tls}


def ko(status=0):
    return {"ok": False, "status": status, "ms": 20000, "tls_days": None}


class VigiaRed(unittest.TestCase):
    def test_todo_bien_sin_avisos(self):
        st, av = evaluar({}, {"internet": True, "sites": {URL: ok()}}, T0)
        self.assertEqual(av, [])
        self.assertEqual(st["sites"][URL]["fallos"], 0)

    def test_web_caida_avisa_una_vez_y_luego_vuelve(self):
        st, av1 = evaluar({}, {"internet": True, "sites": {URL: ko(503)}}, T0)
        self.assertEqual(av1, [])  # un fallo suelto no avisa
        st, av2 = evaluar(st, {"internet": True, "sites": {URL: ko(503)}}, T0 + timedelta(minutes=5))
        self.assertEqual(len(av2), 1)
        self.assertIn("caída", av2[0][0])
        self.assertIn("503", av2[0][1])
        st, av3 = evaluar(st, {"internet": True, "sites": {URL: ko(503)}}, T0 + timedelta(minutes=10))
        self.assertEqual(av3, [])  # no repite
        st, av4 = evaluar(st, {"internet": True, "sites": {URL: ok()}}, T0 + timedelta(minutes=25))
        self.assertEqual(len(av4), 1)
        self.assertIn("ha vuelto", av4[0][0])
        self.assertIn("25 min", av4[0][1])

    def test_fallo_suelto_y_recupera_no_avisa(self):
        st, _ = evaluar({}, {"internet": True, "sites": {URL: ko()}}, T0)
        st, av = evaluar(st, {"internet": True, "sites": {URL: ok()}}, T0 + timedelta(minutes=5))
        self.assertEqual(av, [])

    def test_internet_caido_avisa_al_volver(self):
        st, av = evaluar({}, {"internet": False, "sites": {}}, T0)
        st, av = evaluar(st, {"internet": False, "sites": {}}, T0 + timedelta(minutes=5))
        self.assertEqual(av, [])
        st, av = evaluar(st, {"internet": True, "sites": {URL: ok()}}, T0 + timedelta(minutes=40))
        self.assertEqual(len(av), 1)
        self.assertIn("internet ha vuelto", av[0][0])
        self.assertIn("40 min", av[0][1])

    def test_sin_internet_no_cuenta_fallos_de_webs(self):
        st, _ = evaluar({}, {"internet": True, "sites": {URL: ok()}}, T0)
        st, av = evaluar(st, {"internet": False, "sites": {}}, T0 + timedelta(minutes=5))
        self.assertEqual(st["sites"][URL]["fallos"], 0)

    def test_certificado_avisa_una_vez_al_dia(self):
        st, av = evaluar({}, {"internet": True, "sites": {URL: ok(tls=10)}}, T0)
        self.assertEqual(len(av), 1)
        self.assertIn("certificado", av[0][0])
        st, av = evaluar(st, {"internet": True, "sites": {URL: ok(tls=10)}}, T0 + timedelta(hours=2))
        self.assertEqual(av, [])
        st, av = evaluar(st, {"internet": True, "sites": {URL: ok(tls=9)}}, T0 + timedelta(days=1))
        self.assertEqual(len(av), 1)


class VigiaVelocidad(unittest.TestCase):
    def test_sin_historia_no_avisa(self):
        st, av = evaluar_velocidad({}, 5, 5, T0)
        self.assertEqual(av, [])
        self.assertEqual(len(st["velocidad"]), 1)

    def test_avisa_si_baja_a_menos_de_la_mitad(self):
        st = {}
        for i, v in enumerate([300, 310, 290]):
            st, _ = evaluar_velocidad(st, v, 50, T0 + timedelta(days=i))
        st, av = evaluar_velocidad(st, 100, 50, T0 + timedelta(days=3))
        self.assertEqual(len(av), 1)
        self.assertIn("100 Mbps", av[0][1])
        st, av = evaluar_velocidad(st, 280, 50, T0 + timedelta(days=4))
        self.assertEqual(av, [])

    def test_historia_limitada(self):
        st = {}
        for i in range(20):
            st, _ = evaluar_velocidad(st, 300, 50, T0 + timedelta(days=i))
        self.assertEqual(len(st["velocidad"]), 14)


if __name__ == "__main__":
    unittest.main()
