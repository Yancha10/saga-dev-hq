import unittest
import argparse
import io
from contextlib import redirect_stdout
from datetime import timedelta
from unittest.mock import patch

from hq import quota as q
from hq.cli import cmd_quota

from helpers import FIX, NOW


class TestQuota(unittest.TestCase):
    def test_reset_countdown(self):
        for delta, expected in (
            (timedelta(days=2, hours=3, minutes=4, seconds=5), "2 d 3 h 4 min 5 s"),
            (timedelta(hours=5), "5 h"),
            (timedelta(minutes=1), "1 min"),
            (timedelta(seconds=1), "1 s"),
            (timedelta(microseconds=1), "1 s"),
        ):
            with self.subTest(delta=delta):
                self.assertEqual(q.reset_countdown((NOW + delta).isoformat(), NOW),
                                 f"reinicio en {expected}")

    def test_reset_countdown_reinicio_alcanzado(self):
        for delta in (timedelta(0), timedelta(seconds=-1)):
            with self.subTest(delta=delta):
                self.assertEqual(q.reset_countdown((NOW + delta).isoformat(), NOW),
                                 "fecha de reinicio alcanzada")

    def test_reset_countdown_sin_fecha_valida(self):
        for value in (None, "", "fecha inválida"):
            with self.subTest(value=value):
                self.assertEqual(q.reset_countdown(value, NOW), "reinicio desconocido")

    def test_reset_countdown_zonas_horarias(self):
        for value in ("2026-11-29T11:05:00Z", "2026-11-29T13:05:00+02:00",
                      "2026-11-29T11:05:00"):
            with self.subTest(value=value):
                self.assertEqual(q.reset_countdown(value, NOW), "reinicio en 1 h")

    def test_cli_muestra_cada_ventana_incluso_bloqueada(self):
        snaps = q.load_dir(FIX / "quota_fresh")
        snaps["codex"]["blocked_until"] = (NOW + timedelta(hours=2)).isoformat()
        snaps["codex"]["windows"].append({"scope": "model:spark", "window_min": 60})
        snaps["claude"]["windows"] = [
            {"scope": "bucket:test", "resets_at": NOW.isoformat()},
            {"scope": "all", "resets_at": "inválida"},
        ]
        out = io.StringIO()
        with patch("hq.cli.quota.load_dir", return_value=snaps), \
                patch("hq.cli.quota.now_utc", return_value=NOW), redirect_stdout(out):
            self.assertEqual(cmd_quota(argparse.Namespace(action="show", quota_dir=str(FIX))), 0)
        text = out.getvalue()
        self.assertIn("codex   blocked", text)
        self.assertIn("all / 300 min: reinicio en 2 h 55 min", text)
        self.assertIn("all / 10080 min: reinicio en 3 d 13 h 55 min", text)
        self.assertIn("model:spark / 60 min: reinicio desconocido", text)
        self.assertIn("bucket:test / duración desconocida: fecha de reinicio alcanzada", text)
        self.assertIn("all / duración desconocida: reinicio desconocido", text)
        self.assertIn("gemini  unknown", text)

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
