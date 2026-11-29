---
name: saga-hq
description: Usar cuando Dani pida un proyecto o una funcionalidad en un repo gestionado por Saga Dev HQ, o diga "hq", "planifica esto" o "qué agente haría esto". Escribe PLAN.md con el bloque hq-plan y explica el dry-run. En Fase 1 no lanza agentes.
---

# Saga Dev HQ — planificación y dry-run

Tu trabajo es convertir un objetivo en lenguaje natural en un `PLAN.md` válido y enseñar a Dani qué haría HQ con él. No implementas nada todavía: en la Fase 1 HQ no ejecuta agentes.

## Pasos

1. Lee el objetivo y el repo lo justo para saber qué archivos se tocarán. No leas más de lo necesario.
2. Escribe `PLAN.md` en la raíz del repo. Texto breve para personas y un único bloque ```hq-plan en TOML (formato en `templates/PLAN.example.md` del repo saga-dev-hq).
   - Divide en subtareas que no se pisen: cada una con `id`, `title`, `class`, `risk`, `files` y `skills`.
   - `class`: ui, logic, refactor, test, docs, research, video o infra.
   - `risk`: sé honesto. HQ solo puede subirlo, nunca bajarlo.
   - `skills`: como máximo 3 de las instaladas que de verdad apliquen. Más de 3 exige `skills_reason`.
3. Ejecuta `hq route PLAN.md --dry-run` y enseña la explicación tal cual.
4. Si el resultado es "Necesita tu decisión", resume en una línea qué tiene que decidir Dani.

## Reglas

- No edites `policy/`, `schemas/` ni nada en `~/.saga-hq`: son las reglas de seguridad de HQ.
- No edites `~/.codex/AGENTS.md` ni `~/.claude/CLAUDE.md`.
- `hq plan` gasta cuota (eres tú planificando); el dry-run no. Dilo si te lo preguntan.
- Nunca muestres claves, tokens ni el contenido de `auth.json`.
