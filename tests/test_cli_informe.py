import csv
import io
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from hq.cli import main


NOW = datetime(2026, 11, 29, 10, 5, tzinfo=timezone.utc)
COLUMNS = ("run_id fecha perfil subtarea clase riesgo agente modelo esfuerzo intentos "
           "checks_ok hallazgos_revision minutos aprobaciones_pedidas resultado").split()


class TestCliInforme(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.csv = self.home / "metrics/runs.csv"
        self.env = patch.dict(os.environ, {"HQ_HOME": str(self.home)})
        self.env.start()
        self.addCleanup(self.env.stop)

    def write_runs(self):
        self.csv.parent.mkdir()
        row = dict.fromkeys(COLUMNS, "") | dict(
            run_id="run-1", fecha=NOW.isoformat(), perfil="eco", subtarea="reciente",
            intentos="2", checks_ok="True", hallazgos_revision="1", minutos="3.5",
            resultado="listo")
        with self.csv.open("w", encoding="utf-8", newline="") as source:
            writer = csv.DictWriter(source, fieldnames=COLUMNS)
            writer.writeheader()
            writer.writerows([row, row | {"fecha": "2026-11-21T10:05:00Z", "subtarea": "antigua"},
                             row | {"fecha": "2026-11-30T10:05:00Z", "subtarea": "futura"}])

    def invoke(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(["informe", *args])
        return code, out.getvalue(), err.getvalue()

    def test_modulo_cli_real_con_hq_home_y_periodo(self):
        self.write_runs()
        before = self.csv.read_bytes()
        result = subprocess.run(
            [sys.executable, "-m", "hq", "informe", "--now", NOW.isoformat()],
            cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True,
            timeout=10, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertTrue(result.stdout.startswith("# Informe semanal de Jarvis\n"))
        self.assertIn("Subtareas registradas: 1", result.stdout)
        self.assertIn("Intentos: 2", result.stdout)
        self.assertIn("| reciente |", result.stdout)
        self.assertNotIn("| antigua |", result.stdout)
        self.assertNotIn("| futura |", result.stdout)
        self.assertEqual(self.csv.read_bytes(), before)
        self.assertEqual(sorted(p.relative_to(self.home).as_posix()
                                for p in self.home.rglob("*")), ["metrics", "metrics/runs.csv"])

    def test_reloj_actual_y_sin_procesos_ni_red(self):
        self.write_runs()
        with patch("hq.informe.now_utc", return_value=NOW), \
                patch("subprocess.Popen", side_effect=AssertionError("No lanzar procesos")), \
                patch("socket.socket", side_effect=AssertionError("No abrir conexiones")):
            code, out, err = self.invoke()
        self.assertEqual((code, err), (0, ""))
        self.assertIn("Subtareas registradas: 1", out)

    def test_home_por_defecto_y_csv_ausente_sin_crear_directorios(self):
        with patch.dict(os.environ, {"HOME": str(self.home)}):
            os.environ.pop("HQ_HOME", None)
            code, out, err = self.invoke("--now", NOW.isoformat())
        self.assertEqual((code, err), (0, ""))
        self.assertIn("No hay subtareas registradas", out)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_csv_vacio(self):
        self.csv.parent.mkdir()
        self.csv.touch()
        code, out, err = self.invoke()
        self.assertEqual((code, err), (0, ""))
        self.assertIn("No hay subtareas registradas", out)

    def test_fecha_invalida_no_lee_csv(self):
        for value in ("ayer", "", "2026-99-29"):
            with self.subTest(value=value), patch("hq.informe.generate") as generate:
                code, out, err = self.invoke("--now", value)
                generate.assert_not_called()
                self.assertEqual((code, out), (2, ""))
                self.assertIn("--now debe ser una fecha ISO válida", err)

    def test_fecha_sin_zona_y_con_desplazamiento(self):
        self.write_runs()
        expected = self.invoke("--now", NOW.isoformat())
        self.assertEqual(expected, self.invoke("--now", "2026-11-29T10:05:00"))
        self.assertEqual(expected, self.invoke("--now", "2026-11-29T12:05:00+02:00"))

    def test_csv_invalido_error_en_stderr_sin_informe_parcial(self):
        self.csv.parent.mkdir()
        for content, message in (("fecha,resultado\n", "faltan columnas"),
                                 (",".join(COLUMNS) + '\n"sin cerrar', "No se pudo generar el informe")):
            with self.subTest(content=content):
                self.csv.write_text(content, encoding="utf-8")
                code, out, err = self.invoke("--now", NOW.isoformat())
                self.assertEqual((code, out), (2, ""))
                self.assertIn(message, err)
                self.assertNotIn("Traceback", err)

    def test_errores_de_lectura_y_codificacion(self):
        for error in (PermissionError("acceso denegado"), IsADirectoryError("es un directorio"),
                      UnicodeDecodeError("utf-8", b"\xff", 0, 1, "inválido")):
            with self.subTest(error=error), patch("hq.informe.Path.open", side_effect=error):
                code, out, err = self.invoke()
                self.assertEqual((code, out), (2, ""))
                self.assertIn("No se pudo generar el informe:", err)
                self.assertNotIn("Traceback", err)

    def test_ayuda_jarvis(self):
        for args in (["--help"], ["informe", "--help"]):
            with self.subTest(args=args), patch.dict(os.environ, {"HQ_PROG": "jarvis"}):
                out = io.StringIO()
                with redirect_stdout(out), self.assertRaises(SystemExit) as raised:
                    main(args)
                self.assertEqual(raised.exception.code, 0)
                self.assertIn("jarvis", out.getvalue())
                self.assertIn("informe", out.getvalue())
                if args[0] == "informe":
                    self.assertIn("--now", out.getvalue())


if __name__ == "__main__":
    unittest.main()
