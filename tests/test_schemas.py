"""Las salidas cumplen los campos obligatorios de sus contratos (sin dependencias externas)."""
import json
import unittest

from hq import quota as q
from hq.plan import check
from hq.route import route

from helpers import FIX, INDEX, NOW, ROOT, plan_text, pol, sub


def schema(name):
    return json.loads((ROOT / "schemas" / f"{name}.schema.json").read_text())


class TestContratos(unittest.TestCase):
    def setUp(self):
        self.pol = pol()
        self.plan = check(plan_text(sub(cls="ui", files=["a.tsx"]), sub(id="s2", risk="medium")), self.pol)
        self.route = route(self.plan, self.pol, q.load_dir(FIX / "quota_fresh"), [], INDEX, NOW)

    def test_plan(self):
        s = schema("plan")
        self.assertTrue(set(s["required"]) <= set(self.plan))
        for st in self.plan["subtasks"]:
            self.assertTrue(set(s["properties"]["subtasks"]["items"]["required"]) <= set(st))

    def test_route(self):
        s = schema("route")
        self.assertTrue(set(s["required"]) <= set(self.route))
        for st in self.route["subtasks"]:
            self.assertTrue(set(s["properties"]["subtasks"]["items"]["required"]) <= set(st))

    def test_fixtures_de_cuota(self):
        req = set(schema("quota")["required"])
        for d in ("quota_fresh", "quota_stale", "quota_reset"):
            for snap in q.load_dir(FIX / d).values():
                self.assertTrue(req <= set(snap))


if __name__ == "__main__":
    unittest.main()
