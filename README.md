# Saga Dev HQ

Coordinador mínimo y determinista para trabajar con Codex y Claude sin gestionar cada agente a mano. Pides una funcionalidad en lenguaje natural; HQ decide con reglas fijas (no con otro modelo) qué agente, modelo, esfuerzo y skills usar, respetando tus cuotas, permisos y facturación. A ti solo te llegan las decisiones importantes.

La especificación normativa es [`docs/hq-spec.md`](docs/hq-spec.md). Si algo de este repo la contradice, manda la especificación.

## Estado: Fase 3 — ejecución supervisada

| Qué | Estado |
| --- | --- |
| Diagnóstico, validación de planes y `route --dry-run` | Hecho |
| Perfiles ECO, AUTO, TURBO y PREMIUM; guard de facturación; entorno en lista blanca | Hecho |
| Cuotas reales (App Server de Codex, status line de Claude) | Hecho |
| `jarvis run`: rama `hq/*`, Codex, checks, revisión de Claude, PR en borrador | Hecho |
| Aprobaciones desde el iPhone (SSH + Face ID) y en el Mac (Touch ID), registro encadenado | Hecho |
| Protección de `main` en GitHub | Hecho |
| Pedir tareas en lenguaje natural (`jarvis pide`), proyectos nuevos y voz con Siri | Hecho |
| Comprobación visual (capturas con Chrome), Gemini para investigar, varias tareas a la vez | Hecho |
| Gemini vía Antigravity (`agy`, sesión de Google, modo solo lectura, tope de 15 consultas al día) y `jarvis gemini "pregunta"` | Hecho |
| Raspberry Pi P0: cola firmada, avisos, auditorías (`pi/`) | Preparado, falta el hardware |
| Laboratorio visual y banco de pruebas (P1–P2) | Pendiente |

`jarvis route --dry-run` sigue sin lanzar agentes ni gastar cuota; hay pruebas que lo garantizan.

## Uso

Sin instalar nada (Python 3.11+ de serie, sin dependencias):

```bash
python3 -m hq doctor
python3 -m hq plan-check templates/PLAN.example.md
python3 -m hq route templates/PLAN.example.md --dry-run
python3 -m hq route PLAN.md --dry-run --profile eco --json
python3 -m hq quota
python3 -m hq informe
```

`hq route` devuelve 0 si puede seguir, 10 si necesita tu decisión y 11 si se detendría.

## Jarvis

`jarvis` es el nombre del asistente y del comando (en el Mac: `/opt/homebrew/bin/jarvis`).

| Orden | Qué hace |
| --- | --- |
| `jarvis pide "añade modo oscuro"` | Pide en lenguaje natural: Codex escribe el plan (en solo lectura), Jarvis lo valida y lo ejecuta. `--solo-plan` para revisarlo antes. |
| `jarvis pide --nuevo "Nombre" "qué quieres"` | Proyecto nuevo: repo privado en GitHub, base inicial y a construir. También por voz: «nuevo proyecto llamado …». |
| `jarvis run PLAN.md` | Ejecuta el plan: rama `hq/*`, Codex, checks, revisión de Claude, PR en borrador. Si necesita aprobación, espera hasta 60 min (`--wait`) y sigue solo cuando apruebas. |
| `jarvis route PLAN.md --dry-run` | Explica qué haría, sin lanzar nada ni gastar cuota. |
| `jarvis quota [refresh]` | Estado de las cuotas de Codex y Claude. |
| `jarvis informe` | Resume los últimos siete días de `metrics/runs.csv` en Markdown y español. |
| `jarvis approvals [list|aprobar <id>|rechazar <id>|verify]` | Aprobaciones. En el Mac, `aprobar` firma con Touch ID. |
| `jarvis avisos activar` / `probar` | Avisos al iPhone por ntfy (aprobación pendiente, tarea lista, parada). |
| `jarvis informe` | Resumen en Markdown de los últimos siete días. |
| `jarvis cola encolar|enviar|recoger` | Cola de la Raspberry Pi (encolar firma con Touch ID). |
| `jarvis pi ssh-key` / `jarvis pi token` | Preparar la Raspberry Pi (ver `pi/README.md`). |
| `jarvis doctor` | Diagnóstico de solo lectura. |

Desde el iPhone: Termius → **Jarvis** (Face ID) → `aprobar` si solo hay una petición, o `aprobar <id>`.

Códigos de salida de `jarvis run`: 0 listo · 11 se detiene · 20 timeout · 21 bucle · 22 facturación · 30 checks fallan · 31 aprobación pendiente · 33 la revisión pide cambios.

### Informe semanal

`jarvis informe` lee `$HQ_HOME/metrics/runs.csv` (por defecto, `~/.saga-hq/metrics/runs.csv`) y escribe el informe en la salida estándar, sin modificar el registro ni lanzar agentes. Incluye las subtareas registradas desde hace siete días hasta el instante actual, con ambos extremos incluidos y fechas en UTC. Los minutos se muestran por ejecución y no se suman, porque se repiten por subtarea.

```bash
jarvis informe
jarvis informe > informe-semanal.md
jarvis informe --now 2026-11-29T10:05:00Z
```

`--now` fija el final del periodo para reproducir un informe; una fecha sin zona se interpreta en UTC. También funciona con `python3 -m hq informe` y `hq informe`. Si el CSV falta, está vacío o no contiene registros en el periodo, devuelve un informe sin datos con código 0. Los errores de lectura, CSV o fecha se explican en la salida de error y devuelven código 2.

## Aprobar tareas desde el iPhone

El canal implementado usa SSH desde Termius al Mac. Los avisos y botones de ntfy descritos en la especificación son un flujo previsto aparte. Reserva las operaciones de `policy/sensitive-ops.toml` para aprobarlas en el Mac, como exige la especificación.

### Configuración inicial

1. El Mac debe estar encendido, accesible desde el iPhone y aceptar conexiones SSH con tu usuario. Si usas Tailscale, ambos dispositivos deben estar conectados y la red debe permitir esa conexión.
2. En Termius, prepara una llave SSH dedicada y copia su **clave pública** al Mac. Desde una copia estable del repositorio, registra esa clave con:

   ```bash
   jarvis approvals add-phone-key --label iphone --pubkey 'PEGA_AQUÍ_LA_CLAVE_PÚBLICA_COMPLETA'
   ```

   Este comando añade o sustituye la entrada `saga-hq-iphone` en `~/.ssh/authorized_keys`, conservando las demás. La llave queda restringida a `hq ssh-approve`: permite consultar y decidir peticiones, sin abrir una shell general. La entrada guarda las rutas del repositorio y de Python; si las cambias, vuelve a registrarla.
3. Guarda en Termius una conexión llamada **Jarvis** con la dirección del Mac, su puerto SSH, tu usuario y esa llave. Usa una sesión de terminal interactiva, sin comando de inicio personalizado.

La conexión debe usar el mismo usuario y almacén de HQ que creó la petición: por defecto, `~/.saga-hq`. Si ejecutas HQ con `HQ_HOME` personalizado, el proceso SSH también debe recibir ese valor; `add-phone-key` no lo incluye en la orden generada.

### Aprobar o rechazar una petición

1. Cuando `jarvis run PLAN.md` necesita aprobación, muestra el motivo y un identificador de seis caracteres y espera hasta 60 minutos (`--wait`); con `--wait 0` se detiene con código 31. `route --dry-run` solo informa de las decisiones; no crea peticiones.
2. En el iPhone, abre **Termius → Jarvis**. La sesión muestra las peticiones pendientes con su identificador, tarea, resumen y hash abreviado del plan. Comprueba que corresponden al plan que has revisado.
3. En el indicador `jarvis>`, escribe una de estas órdenes, sustituyendo `k7m2xq` por el identificador real:

   | Orden | Resultado |
   | --- | --- |
   | `pendientes` | Vuelve a mostrar las peticiones pendientes. |
   | `aprobar` (o `sí`) | Si solo hay una pendiente, la aprueba. |
| `aprobar k7m2xq` | Aprueba esa petición y confirma con `Aprobada: …`. |
   | `rechazar k7m2xq` | Registra el rechazo y confirma con `Rechazada: …`. |
   | `salir` | Cierra la sesión. |

4. Tras aprobar, Jarvis sigue solo si estaba esperando: comprueba el hash del plan y consume la aprobación una sola vez. Si se le acabó la espera, vuelve a lanzar `jarvis run PLAN.md` y usará la aprobación ya dada. Si rechazaste la petición, se detiene sin ejecutar nada.

Las peticiones caducan a las **24 horas**. Si una ha caducado, relanza `run` en el Mac para obtener otra; si cambias el plan, revisa y usa la nueva petición que corresponda. Una petición ya decidida desaparece de `pendientes` y no puede aprobarse de nuevo. Si no hay peticiones pendientes, la sesión lo indica y se cierra.

En el Mac también puedes decidir con Touch ID (`jarvis approvals aprobar <id>`). Para consultar las pendientes o verificar el registro y sus firmas:

```bash
jarvis approvals list
jarvis approvals verify
```

## Cómo funciona

1. **Plan.** Codex (con la skill `saga-hq`) escribe `PLAN.md`: texto libre y un bloque `hq-plan` en TOML con subtareas, clase, riesgo, archivos y skills. Ver `templates/PLAN.example.md`.
2. **Validación.** `plan-check` comprueba el formato y sube el riesgo si toca rutas sensibles (`policy/sensitive-ops.toml`), muchos archivos o una clase delicada. Nunca lo baja.
3. **Enrutado.** `route` cruza riesgo, perfil, cuotas y facturación con las reglas, añade skills y MCP por señales objetivas (`policy/skills-rules.toml`) y escribe `route.json` con el motivo de cada decisión.

## Estructura

```text
hq/            paquete (solo biblioteca estándar)
policy/        perfiles, clases, operaciones sensibles y reglas de skills (TOML)
schemas/       contratos JSON: quota, plan y route
skills/jarvis   skill compartida para Codex y Claude (también en Orca)
templates/     PLAN.example.md
docs/          especificación normativa e informe de la Fase 0
tests/         pruebas (python3 -m unittest discover -s tests -t tests)
```

## Pruebas

```bash
python3 -m unittest discover -s tests -t tests
```

Cubren validación de planes, escalado del riesgo, frescura de cuotas, decisiones por perfil, topes de skills, guard de facturación sin filtrar secretos, aislamiento del dry-run (sin procesos ni red) y que `doctor` no modifica nada.
