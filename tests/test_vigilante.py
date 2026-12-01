"""Vigilante del Mac: avisa solo de cambios."""
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from hq import vigilante

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


class Opener:
    def __init__(self, ok):
        self.ok = ok

    def __call__(self, req, timeout=0):
        if not self.ok:
            raise OSError("caída")

        class R:
            status = 200

            def read(self_):
                return json.dumps({"ok": True}).encode()

            def __enter__(self_):
                return self_

            def __exit__(self_, *a):
                return False
        return R()


class VigilanteTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        (self.home / "pi.json").write_text(json.dumps({"url": "https://pi.example/q"}))
        self.sent = []

    def go(self, ok=True, gb=50.0, now=NOW):
        return vigilante.run(self.home, now, Opener(ok), gb, send=lambda h, t, m, priority="default": self.sent.append(t))

    def test_pi_avisa_a_la_segunda_caida_y_al_volver(self):
        self.go(ok=False)
        self.assertEqual(self.sent, [])
        self.go(ok=False)
        self.assertEqual(self.sent, ["Jarvis · la Pi no responde"])
        self.go(ok=False)
        self.assertEqual(len(self.sent), 1)
        self.go(ok=True)
        self.assertEqual(self.sent[-1], "Jarvis · la Pi ha vuelto")

    def test_disco_avisa_una_vez_al_dia(self):
        self.go(gb=3.0)
        self.go(gb=3.0)
        self.assertEqual(self.sent, ["Jarvis · disco casi lleno"])
        self.go(gb=3.0, now=datetime(2026, 12, 2, 13, 0, tzinfo=timezone.utc))
        self.assertEqual(len(self.sent), 2)

    def test_todo_bien_no_avisa(self):
        self.go()
        self.assertEqual(self.sent, [])


if __name__ == "__main__":
    unittest.main()
