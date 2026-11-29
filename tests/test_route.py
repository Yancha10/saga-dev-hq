import unittest

from hq import quota as q
from hq.plan import check
from hq.route import narrate, route

from helpers import FIX, INDEX, NOW, plan_text, pol, sub

FRESH = q.load_dir(FIX / "quota_fresh")


def run(text, quotas=FRESH, billing=(), profile=None, index=INDEX, policy=None):
    p = policy or pol()
    return route(check(text, p), p, quotas, list(billing), index, NOW, profile=profile)


class TestRoute(unittest.TestCase):
    def test_ui_bajo_en_auto_procede_sin_claude(self):
        r = run(plan_text(sub(cls="ui", files=["src/A.tsx"])))
        st = r["subtasks"][0]
        self.assertEqual(r["decision"], "proceed")
        self.assertIsNone(st["reviewer"])
        self.assertIn("design-taste-frontend", st["skills"])
        self.assertIn("playwright_screens", st["checks"])
        self.assertTrue(r["dry_run"])

    def test_medio_en_auto_pide_aprobacion_y_revisa_sonnet(self):
        r = run(plan_text(sub(risk="medium")))
        st = r["subtasks"][0]
        self.assertEqual(st["reviewer"]["model"], "sonnet")
        self.assertEqual(r["decision"], "ask")
        self.assertTrue(any("aprobar el plan" in a for a in r["approvals"]))

    def test_sensible_siempre_pregunta(self):
        r = run(plan_text(sub(files=["package.json"])), profile="turbo")
        self.assertEqual(r["subtasks"][0]["decision"], "ask")

    def test_eco_con_cuota_desconocida_aborta(self):
        r = run(plan_text(sub()), quotas={}, profile="eco")
        self.assertEqual(r["decision"], "abort")

    def test_auto_con_cuota_desconocida_pregunta(self):
        r = run(plan_text(sub()), quotas={})
        self.assertEqual(r["decision"], "ask")

    def test_claude_desconocido_no_frena_la_revision(self):
        quotas = {k: v for k, v in FRESH.items() if k != "claude"}
        r = run(plan_text(sub(risk="medium")), quotas=quotas, profile="turbo")
        st = r["subtasks"][0]
        self.assertEqual(r["decision"], "proceed")
        self.assertEqual(st["reviewer"]["model"], "sonnet")
        self.assertTrue(any("revisa igualmente" in x for x in st["reasons"]))

    def test_reinicio_pendiente_no_cuenta_como_disponible(self):
        r = run(plan_text(sub()), quotas=q.load_dir(FIX / "quota_reset"), profile="eco")
        self.assertEqual(r["decision"], "abort")

    def test_facturacion_bloquea_siempre(self):
        r = run(plan_text(sub()), billing=[{"where": "entorno", "what": "ANTHROPIC_API_KEY", "severity": "fail"}])
        self.assertEqual(r["decision"], "abort")
        self.assertNotIn("sk-", narrate(r))

    def test_aviso_de_facturacion_no_bloquea(self):
        r = run(plan_text(sub(cls="ui", files=["a.tsx"])),
                billing=[{"where": "x", "what": "model_provider=otro", "severity": "warn"}])
        self.assertEqual(r["decision"], "proceed")

    def test_premium_sin_opus_confirmado_usa_sonnet(self):
        r = run(plan_text(sub(risk="high", files=["src/core.py"])), profile="premium")
        self.assertEqual(r["subtasks"][0]["reviewer"]["model"], "sonnet")

    def test_premium_con_opus_confirmado_usa_opus(self):
        p = pol()
        models = dict(p.profiles["models"])
        models["claude"] = dict(models["claude"], opus_available=True)
        from dataclasses import replace
        p2 = replace(p, profiles=dict(p.profiles, models=models))
        r = run(plan_text(sub(risk="high", files=["src/core.py"])), profile="premium", policy=p2)
        self.assertEqual(r["subtasks"][0]["reviewer"]["model"], "opus")

    def test_eco_nunca_usa_opus(self):
        r = run(plan_text(sub(risk="high", files=["src/core.py"])), profile="eco")
        self.assertNotEqual((r["subtasks"][0]["reviewer"] or {}).get("model"), "opus")

    def test_skills_por_encima_del_tope_sin_motivo(self):
        r = run(plan_text(sub(skills=["taste", "impeccable", "emil-design-eng", "apple-design"])))
        self.assertEqual(r["subtasks"][0]["decision"], "ask")

    def test_skills_con_motivo_hasta_cinco(self):
        r = run(plan_text(sub(cls="ui", files=["a.tsx"],
                              skills=["taste", "impeccable", "emil-design-eng", "apple-design"], reason="rediseño completo")))
        self.assertEqual(r["subtasks"][0]["decision"], "proceed")

    def test_skill_inexistente_se_descarta(self):
        r = run(plan_text(sub(cls="ui", files=["a.tsx"], skills=["no-existe"])))
        self.assertNotIn("no-existe", r["subtasks"][0]["skills"])

    def test_video_activa_hyperframes(self):
        r = run(plan_text(sub(cls="video", files=["comp/index.html"])))
        self.assertIn("hyperframes", r["subtasks"][0]["skills"])

    def test_url_de_figma_activa_mcp(self):
        r = run(plan_text(sub(cls="ui", files=["a.tsx"]), goal="Implementar https://www.figma.com/design/abc"))
        self.assertIn("figma", r["subtasks"][0]["mcp"])

    def test_cuota_por_encima_del_umbral(self):
        r = run(plan_text(sub()), quotas=q.load_dir(FIX / "quota_stale"), profile="auto")
        self.assertEqual(r["decision"], "ask")

    def test_determinista(self):
        text = plan_text(sub(cls="ui", files=["a.tsx"]), sub(id="s2", risk="medium"))
        self.assertEqual(run(text), run(text))

    def test_narracion_en_espanol(self):
        out = narrate(run(plan_text(sub())))
        self.assertIn("DRY-RUN", out)
        self.assertIn("Codex", out)


if __name__ == "__main__":
    unittest.main()
