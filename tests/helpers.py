from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from hq import policy

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "tests" / "fixtures"
NOW = datetime(2026, 11, 29, 10, 5, tzinfo=timezone.utc)


def pol():
    return policy.load(ROOT / "policy")


def plan_text(*subtasks: str, goal: str = "Objetivo de prueba", profile: str | None = None) -> str:
    prof = f'\nprofile = "{profile}"' if profile else ""
    body = "\n\n".join(subtasks)
    return f"# Plan\n\n```hq-plan\n[task]\ngoal = \"{goal}\"{prof}\n\n{body}\n```\n"


def sub(id="s1", cls="logic", risk="low", files=("src/a.py",), skills=(), reason="") -> str:
    files_s = ", ".join(f'"{f}"' for f in files)
    skills_s = ", ".join(f'"{s}"' for s in skills)
    return (f'[[subtask]]\nid = "{id}"\ntitle = "t {id}"\nclass = "{cls}"\nrisk = "{risk}"\n'
            f'files = [{files_s}]\nskills = [{skills_s}]\nskills_reason = "{reason}"')


INDEX = {"skills": {n: {"description": "", "locations": {}} for n in (
    "design-taste-frontend", "review-animations", "hyperframes", "taste", "impeccable",
    "emil-design-eng", "apple-design", "animate")}, "divergent": []}
