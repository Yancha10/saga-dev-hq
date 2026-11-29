"""Enrutado determinista (spec: "Flujo", "Perfiles", cambios 1-6 de v1.1).

Función pura: recibe plan, política, cuotas, hallazgos de facturación e índice de skills.
No lanza procesos, no usa red y no lee nada por su cuenta. Por eso el dry-run no gasta cuota.
"""
from __future__ import annotations

from datetime import datetime

from . import RISKS
from .globs import match_any
from .policy import Policy
from . import quota as q

ORDER = {"proceed": 0, "ask": 1, "abort": 2}


def _worse(a: str, b: str) -> str:
    return a if ORDER[a] >= ORDER[b] else b


def _needs_review(mode: str, risk: str) -> bool:
    r = RISKS.index(risk)
    return {"none": False, "high_only": r >= 2, "medium_up": r >= 1, "all": True}[mode]


def _skills_for(st: dict, goal: str, pol: Policy, index: dict | None) -> tuple[list, list, list, list[str]]:
    """Devuelve (skills, mcp, checks extra, notas)."""
    rules = pol.skills_rules
    chosen = list(dict.fromkeys(st["skills"]))
    mcp: list[str] = []
    checks: list[str] = []
    notes: list[str] = []
    for rule in rules.get("rule", []):
        hit = False
        if rule.get("globs") and any(match_any(f, rule["globs"]) for f in st["files"]):
            hit = True
        if st["class"] in rule.get("classes", []):
            hit = True
        if any(s in goal for s in rule.get("goal_contains", [])):
            hit = True
        if not hit:
            continue
        for s in rule.get("skills", []):
            if s not in chosen:
                chosen.append(s)
                notes.append(f"skill {s} añadida por la regla {rule['name']}")
        mcp += [m for m in rule.get("mcp", []) if m not in mcp]
        checks += [c for c in rule.get("checks", []) if c not in checks]
    known = None if index is None else set(index.get("skills", {}))
    missing = [s for s in chosen if known is not None and s not in known]
    if missing:
        notes.append("skills no instaladas, se descartan: " + ", ".join(missing))
        chosen = [s for s in chosen if s not in missing]
    elif known is None:
        notes.append("índice de skills no disponible: nombres sin verificar")
    return chosen, mcp, checks, notes


def route(plan: dict, pol: Policy, quotas: dict[str, dict], billing_findings: list[dict],
          index: dict | None, now: datetime, profile: str | None = None, dry_run: bool = True) -> dict:
    pname, prof = pol.profile(profile or plan.get("profile"))
    threshold = float(prof["stop_threshold"])
    claude = pol.models.get("claude", {})
    codex_model = pol.models.get("codex", {}).get("model") or None
    caps = pol.skills_rules.get("caps", {})
    cap_default = int(caps.get("default", 3))
    cap_justified = int(caps.get("justified", 5))

    blocking_billing = [f for f in billing_findings if f.get("severity") == "fail"]
    out_subtasks = []
    overall = "proceed"
    approvals: list[str] = []

    for st in plan["subtasks"]:
        reasons: list[str] = []
        decision = "proceed"
        risk = st["risk"]
        if st["risk_reasons"]:
            reasons.append(f"riesgo {risk}: " + "; ".join(st["risk_reasons"]))
        else:
            reasons.append(f"riesgo {risk} (declarado en el plan)")

        implementer = {"agent": "codex", "model": codex_model, "effort": prof["effort"][risk]}
        reasons.append(f"Codex implementa con esfuerzo {implementer['effort']} (perfil {pname}, riesgo {risk})")

        reviewer = None
        if _needs_review(prof["review"], risk):
            model = claude.get("review", "sonnet")
            if risk == "high" and prof["opus"] == "rule":
                if claude.get("opus_available"):
                    model = claude.get("premium", "opus")
                    reasons.append("Opus revisa: perfil premium y riesgo alto")
                else:
                    reasons.append("Opus no está confirmado en tu plan: revisa Sonnet")
            elif risk == "high" and prof["opus"] == "ask":
                reasons.append("riesgo alto: Sonnet revisa; escalar a Opus requiere tu aprobación")
            reviewer = {"agent": "claude", "model": model}
            if reviewer["model"] == claude.get("review", "sonnet"):
                reasons.append(f"Claude {model} revisa (modo de revisión {prof['review']})")
        else:
            note = "sin revisión de Claude: bastan los checks"
            if prof.get("skip_review_low_small") and risk == "low":
                note += " (riesgo bajo)"
            reasons.append(note)

        skills, mcp, extra_checks, skill_notes = _skills_for(st, plan["goal"], pol, index)
        reasons += skill_notes
        if len(skills) > cap_justified:
            decision = _worse(decision, "ask")
            reasons.append(f"{len(skills)} skills superan el máximo de {cap_justified}: necesita tu aprobación")
        elif len(skills) > cap_default and not st.get("skills_reason"):
            decision = _worse(decision, "ask")
            reasons.append(f"más de {cap_default} skills sin motivo (skills_reason)")

        checks = list(dict.fromkeys(pol.routing["classes"][st["class"]].get("checks", []) + extra_checks))

        evidence = {}
        needed = [("codex", codex_model)] + ([("claude", reviewer["model"])] if reviewer else [])
        for provider, model in needed:
            s = q.status(quotas.get(provider), now, threshold, model)
            evidence[provider] = s
            if s["state"] == "blocked":
                decision = _worse(decision, "abort")
                reasons.append(f"{provider}: {s['reason']}")
            elif s["state"] == "unknown" and provider == "claude":
                # Solo revisa: si la cuota estuviera agotada, la revisión queda pendiente (nunca se paga de más).
                reasons.append("claude: cuota desconocida; revisa igualmente y, si no hay cuota, la revisión queda "
                               "pendiente para ti")
            elif s["state"] == "unknown":
                decision = _worse(decision, prof["on_unknown"])
                verb = "se detiene" if prof["on_unknown"] == "abort" else "pregunta"
                reasons.append(f"{provider}: cuota desconocida ({s['reason']}); el perfil {pname} {verb}")
            elif s["state"] == "over":
                d = "abort" if pname in ("eco", "turbo") else "ask"
                decision = _worse(decision, d)
                reasons.append(f"{provider}: {s['reason']}")
            else:
                reasons.append(f"{provider}: cuota {s['reason']}")

        if st["sensitive"]:
            decision = _worse(decision, "ask")
            approvals.append(f"{st['id']}: operación sensible ({', '.join(st['sensitive'])})")
        if pname in ("auto", "premium") and risk in ("medium", "high"):
            decision = _worse(decision, "ask")
            approvals.append(f"{st['id']}: aprobar el plan (riesgo {risk})")

        if blocking_billing:
            decision = "abort"
            reasons.append("guard de facturación: " + ", ".join(f"{f['what']} en {f['where']}" for f in blocking_billing))

        overall = _worse(overall, decision)
        out_subtasks.append({
            "id": st["id"], "title": st["title"], "class": st["class"], "risk": risk,
            "implementer": implementer, "reviewer": reviewer,
            "skills": skills, "mcp": mcp, "checks": checks,
            "attempts": int(prof["attempts"]),
            "decision": decision, "reasons": reasons, "quota_evidence": evidence,
        })

    return {
        "schema": "hq.route/1",
        "dry_run": dry_run,
        "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "profile": pname,
        "policy_hash": pol.hash,
        "plan_hash": plan["plan_hash"],
        "goal": plan["goal"],
        "parallel": int(prof["parallel"]),
        "decision": overall,
        "approvals": approvals,
        "billing": billing_findings,
        "subtasks": out_subtasks,
    }


def narrate(r: dict) -> str:
    """Explicación en español llano del dry-run."""
    head = {"proceed": "Listo para ejecutar", "ask": "Necesita tu decisión", "abort": "Se detendría"}
    lines = [
        f"Objetivo: {r['goal']}",
        f"Perfil {r['profile'].upper()} · {len(r['subtasks'])} subtareas · {head[r['decision']]}"
        + (" · DRY-RUN: no se lanza nada" if r["dry_run"] else ""),
        "",
    ]
    for st in r["subtasks"]:
        rev = f"revisa Claude {st['reviewer']['model']}" if st["reviewer"] else "sin revisión de Claude"
        lines.append(f"[{st['id']}] {st['title'] or st['class']} — riesgo {st['risk']} — "
                     f"Codex ({st['implementer']['effort']}), {rev} → {head[st['decision']].lower()}")
        if st["skills"] or st["mcp"]:
            lines.append("    skills: " + (", ".join(st["skills"]) or "—") + (" · MCP: " + ", ".join(st["mcp"]) if st["mcp"] else ""))
        for reason in st["reasons"]:
            lines.append(f"    · {reason}")
    if r["approvals"]:
        lines += ["", "Te preguntaría:"] + [f"  - {a}" for a in r["approvals"]]
    if r["billing"]:
        lines += ["", "Facturación:"] + [f"  - [{f['severity']}] {f['what']} en {f['where']}" for f in r["billing"]]
    return "\n".join(lines)
