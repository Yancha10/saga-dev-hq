import csv
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from hq import informe


NOW = datetime(2026, 11, 29, 10, 5, tzinfo=timezone.utc)
# Contrato real de Runner.metrics, incluidas las columnas que no se agregan.
COLUMNS = ("run_id fecha perfil subtarea clase riesgo agente modelo esfuerzo intentos "
           "checks_ok hallazgos_revision minutos aprobaciones_pedidas resultado").split()


class TestInforme(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "runs.csv"

    def row(self, **values):
        return dict(dict.fromkeys(COLUMNS, ""), run_id="run-1", fecha=NOW.isoformat(),
                    perfil="eco", subtarea="s1", intentos="1", checks_ok="True",
                    hallazgos_revision="0", minutos="2.5", resultado="listo") | values

    def write(self, *rows):
        with self.path.open("w", encoding="utf-8", newline="") as source:
            writer = csv.DictWriter(source, fieldnames=COLUMNS)
            writer.writeheader()
            writer.writerows(rows)

    def test_resumen_realista_y_solo_lectura(self):
        self.write(self.row(), self.row(subtarea="s2", intentos="2", hallazgos_revision="3"),
                   self.row(run_id="run-2", perfil="turbo", resultado="checks_fallan",
                            checks_ok="False", intentos="3", minutos="4.0"))
        before = self.path.read_bytes()
        text = informe.generate(self.path, NOW)
        for expected in ("# Informe semanal de Jarvis", "Subtareas registradas: 3",
                         "Intentos: 6", "sin fallos registrados: 2 de 3", "Hallazgos de revisión: 3",
                         "| Listo | 2 |", "| Fallos en comprobaciones | 1 |",
                         "| eco | 2 |", "| turbo | 1 |", "no se suman", "no confirma"):
            self.assertIn(expected, text)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertTrue(text.endswith("\n"))

    def test_limites_de_siete_dias_y_futuro(self):
        start = NOW - timedelta(days=7)
        self.write(*(self.row(subtarea=name, fecha=date.isoformat()) for name, date in (
            ("inicio", start), ("fin", NOW), ("anterior", start - timedelta(microseconds=1)),
            ("futuro", NOW + timedelta(microseconds=1)))))
        text = informe.generate(self.path, NOW)
        self.assertIn("Subtareas registradas: 2", text)
        self.assertIn("| inicio |", text)
        self.assertIn("| fin |", text)
        self.assertNotIn("| anterior |", text)
        self.assertNotIn("| futuro |", text)

    def test_zonas_horarias_y_fechas_sin_zona(self):
        self.write(self.row(fecha="2026-11-22T12:05:00+02:00"),
                   self.row(fecha="2026-11-29T10:05:00Z"),
                   self.row(fecha="2026-11-29T10:05:00"))
        text = informe.generate(self.path, NOW.astimezone(timezone(timedelta(hours=2))))
        self.assertIn("Subtareas registradas: 3", text)
        self.assertEqual(text, informe.generate(self.path, NOW.replace(tzinfo=None)))

    def test_reloj_por_defecto(self):
        self.write(self.row())
        with patch("hq.informe.now_utc", return_value=NOW):
            self.assertEqual(informe.generate(self.path), informe.generate(self.path, NOW))

    def test_sin_datos(self):
        for mode in ("ausente", "vacío", "cabecera", "antiguo"):
            with self.subTest(mode=mode):
                if mode == "vacío":
                    self.path.write_text("")
                elif mode == "cabecera":
                    self.write()
                elif mode == "antiguo":
                    self.write(self.row(fecha=(NOW - timedelta(days=8)).isoformat()))
                self.assertIn("No hay subtareas registradas", informe.generate(self.path, NOW))
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_errores_de_datos_explicitos(self):
        for values, message in (({"fecha": "ayer"}, "fecha inválida"),
                                ({"intentos": "1.5"}, "métricas inválidas"),
                                ({"hallazgos_revision": "-1"}, "métricas inválidas"),
                                ({"minutos": "NaN"}, "métricas inválidas"),
                                ({"minutos": "Infinity"}, "métricas inválidas"),
                                ({"minutos": "-1"}, "métricas inválidas"),
                                ({"checks_ok": ""}, "métricas inválidas"),
                                ({"run_id": ""}, "métricas inválidas")):
            with self.subTest(values=values):
                self.write(self.row(**values))
                with self.assertRaisesRegex(ValueError, message + " en la línea 2"):
                    informe.generate(self.path, NOW)

    def test_cabecera_incorrecta_y_filas_truncadas_o_extra(self):
        self.path.write_text("fecha,resultado\n")
        with self.assertRaisesRegex(ValueError, "faltan columnas"):
            informe.generate(self.path, NOW)
        for row in ("solo un campo\n", ",".join(["x"] * (len(COLUMNS) + 1)) + "\n"):
            self.path.write_text(",".join(COLUMNS) + "\n" + row)
            with self.assertRaisesRegex(ValueError, "fila incompleta o con columnas extra"):
                informe.generate(self.path, NOW)

    def test_csv_malformado_y_error_de_lectura_no_se_ocultan(self):
        self.path.write_text(",".join(COLUMNS) + '\n"sin cerrar')
        with self.assertRaises(csv.Error):
            informe.generate(self.path, NOW)
        with patch("hq.informe.Path.open", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                informe.generate(self.path, NOW)

    def test_texto_no_rompe_markdown_y_resultado_desconocido_se_conserva(self):
        self.write(self.row(subtarea="s|1\n[enlace](url)<script>", resultado="estado_nuevo"))
        text = informe.generate(self.path, NOW)
        self.assertIn(r"s\|1 \[enlace\]\(url\)&lt;script&gt;", text)
        self.assertIn(r"estado\_nuevo", text)
        self.assertNotIn("<script>", text)

    def test_orden_determinista_y_filas_repetidas_no_se_pierden(self):
        rows = [self.row(subtarea="s2"), self.row(subtarea="s1"), self.row(subtarea="s1")]
        self.write(*rows)
        text = informe.generate(self.path, NOW)
        self.write(*reversed(rows))
        self.assertEqual(text, informe.generate(str(self.path), NOW))
        self.assertIn("Subtareas registradas: 3", text)
        self.assertLess(text.index("| s1 |"), text.index("| s2 |"))

    def test_bom_utf8(self):
        self.write(self.row())
        self.path.write_bytes(b"\xef\xbb\xbf" + self.path.read_bytes())
        self.assertIn("Subtareas registradas: 1", informe.generate(self.path, NOW))


if __name__ == "__main__":
    unittest.main()
