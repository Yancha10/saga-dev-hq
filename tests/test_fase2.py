"""Fase 2: lectores de cuota reales (Codex App Server y status line de Claude)."""
import json
import os
import stat
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from hq import claude_statusline as cs
from hq import codex_quota as cq
from hq import quota as q

from helpers import NOW

RESULT = {
    "rateLimits": {"limitId": "codex", "primary": {"usedPercent": 18, "windowDurationMins": 300, "resetsAt": 1795960000}},
    "rateLimitsByLimitId": {
        "codex": {"limitId": "codex", "primary": {"usedPercent": 18, "windowDurationMins": 300, "resetsAt": 1795960000},
                  "secondary": {"usedPercent": 40, "windowDurationMins": 10080, "resetsAt": 1796400000},
                  "credits": {"hasCredits": False, "unlimited": False, "balance": None}},
        "codex_spark": {"limitId": "codex_spark", "normalModelSlug": "gpt-5.3-codex-spark",
                        "primary": {"usedPercent": 99, "windowDurationMins": 300, "resetsAt": 1795960000},
                        "rateLimitReachedType": "rate_limit_reached"},
    },
    "ordinaryUsageAllowed": True,
}

FAKE_SERVER = textwrap.dedent("""\
    #!{py}
    import json, sys
    if sys.argv[1:] != ["app-server"]:
        sys.exit(2)
    for line in sys.stdin:
        msg = json.loads(line)
        if msg.get("method") == "initialize":
            assert "jsonrpc" not in msg and msg["params"]["clientInfo"]["name"] == "saga-hq"
            print(json.dumps({{"id": msg["id"], "result": {{"userAgent": "fake"}}}}), flush=True)
        elif msg.get("method") == "account/rateLimits/read":
            assert "supportsLunaReserve" not in msg.get("params", {{}})
            print(json.dumps({{"method": "account/rateLimits/updated", "params": {{}}}}), flush=True)
            print(json.dumps({{"id": msg["id"], "result": json.loads({result!r})}}), flush=True)
    """)


class TestCodex(unittest.TestCase):
    def test_conversion(self):
        s = cq.to_snapshot(RESULT, NOW)
        scopes = {(w["scope"], w["window_min"]) for w in s["windows"]}
        self.assertIn(("all", 300), scopes)
        self.assertIn(("all", 10080), scopes)
        self.assertIn(("model:gpt-5.3-codex-spark", 300), scopes)
        self.assertIsNone(s["blocked_until"])
        self.assertEqual(s["blocked_scopes"], ["model:gpt-5.3-codex-spark"])
        self.assertFalse(s["paid_credits_present"])

    def test_cuota_general_sana_no_implica_modelo_sano(self):
        s = cq.to_snapshot(RESULT, NOW)
        self.assertEqual(q.status(s, NOW, 80)["state"], "ok")
        self.assertEqual(q.status(s, NOW, 80, model="gpt-5.3-codex-spark")["state"], "blocked")

    def test_uso_ordinario_bloqueado_con_creditos(self):
        r = json.loads(json.dumps(RESULT))
        r["ordinaryUsageAllowed"] = False
        r["rateLimitsByLimitId"]["codex"]["credits"] = {"hasCredits": True, "unlimited": False, "balance": "12.00"}
        s = cq.to_snapshot(r, NOW)
        self.assertIsNotNone(s["blocked_until"])
        self.assertTrue(s["paid_credits_present"])
        self.assertEqual(q.status(s, NOW, 80)["state"], "blocked")

    def test_solo_vista_simple(self):
        s = cq.to_snapshot({"rateLimits": RESULT["rateLimits"]}, NOW)
        self.assertEqual(s["windows"][0]["scope"], "all")

    def test_protocolo_contra_servidor_falso(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "codex"
            exe.write_text(FAKE_SERVER.format(py=sys.executable, result=json.dumps(RESULT)))
            exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
            res = cq.read(codex=str(exe), timeout=10, env={"PATH": os.environ.get("PATH", ""), "HOME": tmp,
                                                             "OPENAI_API_KEY": "sk-no-debe-pasar"})
            self.assertEqual(res["rateLimits"]["primary"]["usedPercent"], 18)

    def test_servidor_mudo_da_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "codex"
            exe.write_text(f"#!{sys.executable}\nimport time\ntime.sleep(5)\n")
            exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
            with self.assertRaises(cq.CodexQuotaError):
                cq.read(codex=str(exe), timeout=1)


PAYLOAD = {"model": {"id": "claude-sonnet-5-5"},
           "rate_limits": {"five_hour": {"used_percentage": 15, "resets_at": 1795960000},
                           "seven_day": {"used_percentage": 42.5, "resets_at": "2026-12-02T09:00:00Z"}}}


class TestClaudeStatusline(unittest.TestCase):
    def test_conversion(self):
        s = cs.to_snapshot(PAYLOAD, NOW)
        self.assertEqual([w["window_min"] for w in s["windows"]], [300, 10080])
        self.assertEqual(s["windows"][1]["resets_at"], "2026-12-02T09:00:00Z")
        self.assertIn("claude-sonnet-5-5", s["evidence"])

    def test_sin_limites_no_escribe(self):
        self.assertIsNone(cs.to_snapshot({"model": {"id": "x"}}, NOW))

    def test_encadena_la_status_line_anterior(self):
        with tempfile.TemporaryDirectory() as tmp:
            chain = Path(tmp) / "chain.json"
            chain.write_text(json.dumps({"command": "cat > /dev/null; printf 'ORCA OK'"}))
            out = cs.run(json.dumps(PAYLOAD), Path(tmp) / "quota", chain, NOW)
            self.assertEqual(out, "ORCA OK")
            self.assertEqual(json.loads((Path(tmp) / "quota/claude.json").read_text())["provider"], "claude")

    def test_json_roto_no_rompe_la_cadena(self):
        with tempfile.TemporaryDirectory() as tmp:
            chain = Path(tmp) / "chain.json"
            chain.write_text(json.dumps({"command": "printf ORCA"}))
            self.assertEqual(cs.run("{roto", Path(tmp) / "quota", chain, NOW), "ORCA")

    def test_instalar_y_desinstalar_restaura_exacto(self):
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as hq:
            (Path(home) / ".claude").mkdir()
            original = {"theme": "dark", "hooks": {"Stop": []}, "statusLine": {"type": "command", "command": "orca-statusline --x"}}
            (Path(home) / ".claude/settings.json").write_text(json.dumps(original))
            cs.install(Path(home), Path(hq), Path("/repo"), "/usr/bin/python3")
            data = json.loads((Path(home) / ".claude/settings.json").read_text())
            self.assertIn("-m hq statusline", data["statusLine"]["command"])
            self.assertEqual(data["hooks"], original["hooks"])
            self.assertEqual(json.loads((Path(hq) / "statusline-chain.json").read_text())["command"], "orca-statusline --x")
            self.assertEqual(cs.install(Path(home), Path(hq), Path("/repo"), "/usr/bin/python3"), "ya estaba instalada")
            cs.uninstall(Path(home), Path(hq))
            self.assertEqual(json.loads((Path(home) / ".claude/settings.json").read_text()), original)
            self.assertEqual(len(list((Path(hq) / "backups").iterdir())), 1)


if __name__ == "__main__":
    unittest.main()
