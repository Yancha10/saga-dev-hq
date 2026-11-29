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

## Jarvis

`jarvis` es el nombre del asistente y del comando (en el Mac: `/opt/homebrew/bin/jarvis`).

| Orden | Qué hace |
| --- | --- |
| `jarvis run PLAN.md` | Ejecuta el plan: rama `hq/*`, Codex, checks, revisión de Claude, PR en borrador. Si necesita aprobación, espera hasta 60 min (`--wait`) y sigue solo cuando apruebas. |
| `jarvis route PLAN.md --dry-run` | Explica qué haría, sin lanzar nada ni gastar cuota. |
| `jarvis quota [refresh]` | Estado de las cuotas de Codex y Claude. |
| `jarvis approvals [list|aprobar <id>|rechazar <id>|verify]` | Aprobaciones. En el Mac, `aprobar` firma con Touch ID. |
| `jarvis pi ssh-key` / `jarvis pi token` | Preparar la Raspberry Pi (ver `pi/README.md`). |
| `jarvis doctor` | Diagnóstico de solo lectura. |

Desde el iPhone: Termius → **Jarvis** (Face ID) → `aprobar` si solo hay una petición, o `aprobar <id>`.

Códigos de salida de `jarvis run`: 0 listo · 11 se detiene · 20 timeout · 21 bucle · 22 facturación · 30 checks fallan · 31 aprobación pendiente · 33 la revisión pide cambios.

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
