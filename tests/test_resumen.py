"""Resumen diario: contenido y envío."""
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from hq import resumen
from tests.test_vigilante import Opener

NOW = datetime(2026, 12, 1, 7, 0, tzinfo=timezone.utc)


class ResumenTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        (self.home / "pi.json").write_text(json.dumps({"url": "https://pi.example/q"}))
        (self.home / "logs").mkdir()
        (self.home / "logs/copia-pi.log").write_text("algo\nCOPIA-OK 2026-12-01 12:20\n")

    def test_resumen_completo(self):
        ls = resumen.lineas(self.home, NOW, Opener(True), free_gb=40)
        self.assertIn("Pi: responde", ls)
        self.assertIn("Disco del Mac: 40 GB libres", ls)
        self.assertIn("Última copia: 2026-12-01 12:20", ls)
        self.assertTrue(any(l.startswith("codex:") for l in ls))

    def test_pi_caida_y_disco_bajo(self):
        ls = resumen.lineas(self.home, NOW, Opener(False), free_gb=3)
        self.assertIn("Pi: NO responde", ls)
        self.assertTrue(any("(poco)" in l for l in ls))

    def test_sin_copia(self):
        (self.home / "logs/copia-pi.log").write_text("nada\n")
        self.assertIn("Última copia: sin copia reciente", resumen.lineas(self.home, NOW, Opener(True), free_gb=40))

    def test_envia_una_notificacion_baja(self):
        sent = []
        resumen.run(self.home, NOW, Opener(True), 40, send=lambda h, t, m, priority="": sent.append((t, priority)))
        self.assertEqual(sent, [("Jarvis · resumen del día", "low")])


if __name__ == "__main__":
    unittest.main()
