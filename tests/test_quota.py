import unittest
from datetime import timedelta

from hq import quota as q

from helpers import FIX, NOW


class TestQuota(unittest.TestCase):
    def test_fresh(self):
        s = q.status(q.load_dir(FIX / "quota_fresh")["codex"], NOW, 80)
        self.assertEqual(s["state"], "ok")
        self.assertTrue(all(d["state"] == "fresh" for d in s["detail"]))

    def test_stale_suma_margen(self):
        s = q.status(q.load_dir(FIX / "quota_stale")["codex"], NOW, 80)
        self.assertEqual(s["detail"][0]["state"], "stale")
        self.assertEqual(s["detail"][0]["effective_pct"], 85.0)
        self.assertEqual(s["state"], "over")

    def test_reinicio_no_confirmado_no_es_capacidad(self):
        s = q.status(q.load_dir(FIX / "quota_reset")["codex"], NOW, 80)
        self.assertEqual(s["state"], "unknown")
        self.assertEqual(s["detail"][0]["state"], "reset_pending")

    def test_sin_instantanea(self):
        self.assertEqual(q.status(None, NOW, 80)["state"], "unknown")

    def test_bloqueado(self):
        snap = dict(q.load_dir(FIX / "quota_fresh")["codex"])
        snap["blocked_until"] = (NOW + timedelta(hours=2)).isoformat()
        self.assertEqual(q.status(snap, NOW, 80)["state"], "blocked")

    def test_ventana_de_modelo_cuenta(self):
        snap = dict(q.load_dir(FIX / "quota_fresh")["codex"])
        snap["windows"] = snap["windows"] + [{"scope": "model:spark", "used_pct": 99, "resets_at": "2026-11-29T15:00:00Z"}]
        self.assertEqual(q.status(snap, NOW, 80)["state"], "ok")
        self.assertEqual(q.status(snap, NOW, 80, model="spark")["state"], "over")

    def test_fuente_desconocida(self):
        snap = dict(q.load_dir(FIX / "quota_fresh")["codex"], source="unknown")
        self.assertEqual(q.status(snap, NOW, 80)["state"], "unknown")

    def test_archivo_roto_es_sin_dato(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "codex.json").write_text("{roto")
            self.assertEqual(q.load_dir(Path(tmp)), {})


if __name__ == "__main__":
    unittest.main()
