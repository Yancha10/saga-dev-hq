"""Garantías de seguridad de la Fase 1: el dry-run no lanza procesos ni usa red,
el guard detecta vías de pago sin mostrar valores y doctor no modifica nada."""
import contextlib
import io
import json
import os
import socket
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hq import billing, cli, doctor
from hq.envsafe import clean_env

from helpers import FIX, ROOT, plan_text, sub

SECRET = "sk-ant-PRUEBA-NO-REAL-1234567890"


def _forbidden(*a, **k):
    raise AssertionError("el dry-run intentó lanzar un proceso o abrir la red")


class TestDryRunAislado(unittest.TestCase):
    def test_route_dry_run_sin_procesos_ni_red(self):
        with tempfile.TemporaryDirectory() as tmp:
            plan = Path(tmp) / "PLAN.md"
            plan.write_text(plan_text(sub(cls="ui", files=["a.tsx"])))
            out = Path(tmp) / "route.json"
            env = {"PATH": "", "HOME": tmp, "HQ_SKILL_DIRS": ""}
            with mock.patch.dict(os.environ, env, clear=True), \
                 mock.patch.object(subprocess, "Popen", _forbidden), \
                 mock.patch.object(subprocess, "run", _forbidden), \
                 mock.patch.object(socket, "socket", _forbidden), \
                 contextlib.redirect_stdout(io.StringIO()):
                code = cli.main(["route", str(plan), "--dry-run", "--quota-dir", str(FIX / "quota_fresh"),
                                 "--now", "2026-11-29T10:05:00Z", "-o", str(out)])
            self.assertEqual(code, 0)
            data = json.loads(out.read_text())
            self.assertTrue(data["dry_run"])
            self.assertEqual(data["decision"], "proceed")

    def test_sin_dry_run_se_niega(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["route", str(ROOT / "templates/PLAN.example.md")]), 3)


class TestBilling(unittest.TestCase):
    def test_limpio(self):
        with tempfile.TemporaryDirectory() as home:
            self.assertEqual(billing.check(env={}, home=Path(home), run_commands=False), [])

    def test_variable_de_entorno(self):
        with tempfile.TemporaryDirectory() as home:
            f = billing.check(env={"ANTHROPIC_API_KEY": SECRET}, home=Path(home), run_commands=False)
            self.assertEqual(f[0]["what"], "ANTHROPIC_API_KEY")
            self.assertNotIn(SECRET, json.dumps(f))

    def test_api_key_helper_y_env_en_ajustes(self):
        with tempfile.TemporaryDirectory() as home:
            (Path(home) / ".claude").mkdir()
            (Path(home) / ".claude/settings.json").write_text(json.dumps(
                {"apiKeyHelper": "/bin/echo x", "env": {"OPENAI_API_KEY": SECRET}}))
            whats = {x["what"] for x in billing.check(env={}, home=Path(home), run_commands=False)}
            self.assertEqual(whats, {"apiKeyHelper", "env.OPENAI_API_KEY"})

    def test_archivo_de_shell_y_env_del_repo(self):
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as repo:
            (Path(home) / ".zshrc").write_text(f"export GEMINI_API_KEY={SECRET}\n")
            (Path(repo) / ".env").write_text(f"OPENAI_API_KEY={SECRET}\n")
            f = billing.check(env={}, home=Path(home), repo=Path(repo), run_commands=False)
            self.assertEqual({x["where"] for x in f}, {"~/.zshrc", "repo/.env"})
            self.assertNotIn(SECRET, json.dumps(f))

    def test_codex_con_clave_de_api(self):
        with tempfile.TemporaryDirectory() as home:
            (Path(home) / ".codex").mkdir()
            (Path(home) / ".codex/config.toml").write_text('forced_login_method = "api"\n')
            f = billing.check(env={}, home=Path(home), run_commands=False)
            self.assertEqual(billing.blocking(f)[0]["what"], "forced_login_method=api")

    def test_entorno_limpio_para_agentes(self):
        env = {"PATH": "/bin", "HOME": "/h", "ANTHROPIC_API_KEY": SECRET, "SSH_AUTH_SOCK": "/tmp/s"}
        self.assertEqual(clean_env(env), {"PATH": "/bin", "HOME": "/h"})


class TestDoctorSoloLectura(unittest.TestCase):
    def test_no_modifica_nada(self):
        with tempfile.TemporaryDirectory() as home:
            (Path(home) / ".codex").mkdir()
            (Path(home) / ".codex/AGENTS.md").write_text("instrucciones\n")
            before = {p: p.read_bytes() for p in Path(home).rglob("*") if p.is_file()}
            with mock.patch.dict(os.environ, {"PATH": "", "HOME": home}, clear=True):
                checks = doctor.run(home=Path(home))
            after = {p: p.read_bytes() for p in Path(home).rglob("*") if p.is_file()}
            self.assertEqual(before, after)
            names = {c["check"]: c["state"] for c in checks}
            self.assertEqual(names["codex"], "fail")
            self.assertEqual(names["facturación"], "ok")


if __name__ == "__main__":
    unittest.main()
