# Saga Dev HQ

Coordinador mínimo y determinista para trabajar con Codex y Claude sin gestionar cada agente a mano. Pides una funcionalidad en lenguaje natural; HQ decide con reglas fijas (no con otro modelo) qué agente, modelo, esfuerzo y skills usar, respetando tus cuotas, permisos y facturación. A ti solo te llegan las decisiones importantes.

La especificación normativa es [`docs/hq-spec.md`](docs/hq-spec.md). Si algo de este repo la contradice, manda la especificación.

## Estado: Fase 1 — dry-run

| Qué | Estado |
| --- | --- |
| `hq doctor`: diagnóstico de solo lectura | Hecho |
| `hq plan-check`: valida `PLAN.md` y sube el riesgo con señales objetivas | Hecho |
| `hq route --dry-run`: explica qué agente haría cada subtarea y por qué | Hecho |
| Perfiles ECO, AUTO, TURBO y PREMIUM | Hecho (`policy/profiles.toml`) |
| Frescura de cuotas (fresh, stale, reset_pending, unknown, blocked) | Hecho, con instantáneas manuales |
| Guard de facturación y entorno en lista blanca | Hecho |
| Lectura real de cuotas (App Server de Codex, status line de Claude) | Fase 2 |
| Ejecución supervisada, firma con Touch ID, aprobaciones | Fase 3 |
| Raspberry Pi, avisos y laboratorio visual | P0–P2 |

En esta fase HQ **no lanza agentes, no usa la red y no gasta cuota**. Hay pruebas que lo garantizan.

## Uso

Sin instalar nada (Python 3.11+ de serie, sin dependencias):

```bash
python3 -m hq doctor
python3 -m hq plan-check templates/PLAN.example.md
python3 -m hq route templates/PLAN.example.md --dry-run
python3 -m hq route PLAN.md --dry-run --profile eco --json
python3 -m hq quota
```

`hq route` devuelve 0 si puede seguir, 10 si necesita tu decisión y 11 si se detendría.

## Cómo funciona

1. **Plan.** Codex (con la skill `saga-hq`) escribe `PLAN.md`: texto libre y un bloque `hq-plan` en TOML con subtareas, clase, riesgo, archivos y skills. Ver `templates/PLAN.example.md`.
2. **Validación.** `plan-check` comprueba el formato y sube el riesgo si toca rutas sensibles (`policy/sensitive-ops.toml`), muchos archivos o una clase delicada. Nunca lo baja.
3. **Enrutado.** `route` cruza riesgo, perfil, cuotas y facturación con las reglas, añade skills y MCP por señales objetivas (`policy/skills-rules.toml`) y escribe `route.json` con el motivo de cada decisión.

## Estructura

```text
hq/            paquete (solo biblioteca estándar)
policy/        perfiles, clases, operaciones sensibles y reglas de skills (TOML)
schemas/       contratos JSON: quota, plan y route
skills/saga-hq skill compartida para Codex y Claude
templates/     PLAN.example.md
docs/          especificación normativa e informe de la Fase 0
tests/         pruebas (python3 -m unittest discover -s tests -t tests)
```

## Pruebas

```bash
python3 -m unittest discover -s tests -t tests
```

Cubren validación de planes, escalado del riesgo, frescura de cuotas, decisiones por perfil, topes de skills, guard de facturación sin filtrar secretos, aislamiento del dry-run (sin procesos ni red) y que `doctor` no modifica nada.
