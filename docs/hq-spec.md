<!-- Fuente normativa de Saga Dev HQ. Exportada de la pestaña 'Especificación definitiva v1.1' el 2026-11-29. Si algo contradice este archivo, manda este archivo. La pestaña 'Histórico' no se aplica. -->

# Saga Dev HQ — Especificación definitiva v1.1

Nov 26, 2026 · @Dani

## Decisión

Construimos un **coordinador mínimo y determinista alrededor de Codex**: una skill compartida, un puñado de scripts que deciden con reglas (no con un LLM) y un registro de cuotas. Claude entra como especialista invocado con `claude -p`, sin sesión permanente. Nada se instala hasta que cierres este diseño.

**Corrijo mi revisión anterior en tres puntos**

- Las cuotas de Codex sí se pueden leer por vía oficial (`account/rateLimits/read` del App Server). Antes lo daba por manual.
- `claude -p` sigue contando contra tu suscripción: el cambio a crédito aparte está pausado (página de soporte actualizada el 7 oct 2026). Es viable, pero con un guard por si vuelve.
- La automatización no se aplaza: la fase 1 ya es un dry-run completo que explica qué agente elegiría y por qué.

**Sigue válido de la revisión**

- Opus solo por regla escrita; Sonnet por defecto en revisión.
- Orca es opcional y en modo Manual; nunca es el cerebro.
- La Pi es infraestructura fuera del bucle de IA, sin inferencia.
- `PLAN.md` como contrato de tarea, máximo 2 intentos y checks deterministas antes de cualquier revisión.
- Tus instrucciones globales (`~/.codex/AGENTS.md`, `~/.claude/CLAUDE.md`) no se tocan.

## Cambios v1.1 (prevalecen sobre cualquier otra sección)

Esta pestaña es la única especificación normativa. La pestaña "Histórico" es contexto y no se aplica. A los agentes solo llega una exportación de esta pestaña (`docs/hq-spec.md`, con versión y hash), nunca el histórico.

**1. Planificar con IA no es lo mismo que el dry-run**

- `hq plan` llama a Codex para escribir `PLAN.md`: **gasta cuota** y lo avisa antes con el perfil y el modelo que usará.
- `hq route --dry-run` es determinista: lee `PLAN.md` y las instantáneas de cuota guardadas, sin red ni agentes. Solo refresca cuotas con `--refresh` explícito.
- `hq "frase"` encadena los dos y dice cuál gasta y cuál no.
- Prueba: el dry-run corre con un `PATH` sin `codex` ni `claude` y con la red cortada, y debe dar el mismo resultado.

**2. Una cuota reiniciada no está disponible hasta confirmarla**

- Pasado `resets_at`, el estado pasa a `reset_pending` y se trata como `unknown`.
- Solo una lectura oficial posterior al reinicio lo confirma: App Server en Codex; en Claude, una instantánea de la status line de una sesión tuya. Nunca se "prueba" lanzando una petición que gaste cuota.

**3. La caché de routing es una propuesta, no un permiso**

- Guarda la propuesta por clase, riesgo, skills, perfil y hash de política.
- Cada uso repite todas las puertas: frescura de cuota, permisos, operaciones sensibles, guard de facturación y riesgo del diff real. Si cambia el hash de política, la caché se invalida.

**4. Atribución de consumo honesta**

- Métrica principal por tarea: los tokens por modelo que informa la propia salida JSON de cada proceso. Son exactos y no dependen de ventanas.
- El Δ% de cuota es métrica de ventana. Solo se atribuye a una tarea si fue la única de ese proveedor en ese intervalo. Si hubo concurrencia, se marca `shared` sin reparto. Si la ventana se reinició entre lecturas, se marca `reset_crossed` y no se calcula.
- El pool de Claude se comparte con tus chats, así que todo Δ% de Claude se marca `approximate`.

**5. Guard de facturación completo**

- **Primero eliminar, después detectar.** `hq` lanza cada agente con un entorno en lista blanca (`env -i` más `PATH`, `HOME`, `LANG`, `TERM`), así que ninguna clave heredada llega al proceso.
- **Anthropic:** variables `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_BASE_URL`, `CLAUDE_CODE_USE_BEDROCK`, `CLAUDE_CODE_USE_VERTEX` y equivalentes; `apiKeyHelper` y bloques `env` en los ajustes de usuario, proyecto, local y gestionados; y el método de login efectivo, si la CLI lo informa.
- **OpenAI:** `OPENAI_API_KEY`, `OPENAI_BASE_URL`, `model_provider` y perfiles en `~/.codex/config.toml`, método de login forzado y el estado de `codex login`. Debe ser ChatGPT, no clave de API.
- **Google:** `GEMINI_API_KEY`, `GOOGLE_API_KEY` y `GOOGLE_CLOUD_PROJECT`. El adaptador sigue desactivado.
- **Fuera de los procesos:** archivos de shell, `launchctl getenv`, `.envrc` y `.env` de cada repo. Se informa solo del nombre de la variable y dónde está, nunca del valor.
- **Cuenta:** que los créditos extra estén apagados no se puede leer por CLI. Lo confirmas tú, queda registrado con fecha y se vuelve a pedir cada 30 días.

**6. Contexto y skills ampliables con motivo**

- Paquete de revisión: 2.000 tokens por defecto. Se puede ampliar hasta 8.000 con un motivo de una lista cerrada (cambio entre módulos, fallo que necesita más traza, revisión de seguridad). Más de 8.000 pide aprobación en AUTO.
- Skills: 3 por defecto y hasta 5 con motivo registrado; más, con tu aprobación. Las ampliaciones se miden para ver si mejoran la calidad.

**7. Los agentes no pueden tocar las políticas ni las aprobaciones**

- **Escritura bloqueada por la herramienta:** el sandbox de Codex solo escribe en el worktree, y Claude recibe reglas `deny` sobre `~/.saga-hq`, sus propios ajustes y `~/.codex`.
- **Políticas firmadas:** cada archivo de `policy/` lleva firma; si no cuadra, `hq` se niega a arrancar.
- **Aprobaciones en cadena:** registro solo de añadir, donde cada entrada incluye el hash de la anterior y va firmada. Una copia de los hashes vive en la Pi, así que cualquier manipulación se detecta.
- **Las aprobaciones solo nacen en una terminal interactiva o en tu teléfono,** nunca de un archivo que un agente pueda escribir.
- **Clave de firma que exige presencia física:** una clave que requiera Touch ID o una frase de paso pedida en la terminal. Los agentes se lanzan sin `SSH_AUTH_SOCK`, de modo que un agente con tu usuario no puede firmar.
- **Prueba:** un agente intenta editar una política y añadir una aprobación; ambas cosas se bloquean o se detectan.

**8. Cola sin repeticiones y aprobaciones ligadas a lo aprobado**

- Cada orden firmada incluye `task_id` único, `plan_hash`, repo, commit base, rama, SHA aprobado (en pruebas y fusiones), perfil y caducidad (24 h).
- Firmas separadas por espacio de nombres (`hq-task`, `hq-approval`, `hq-test`), así que una firma no vale para otro tipo de orden.
- El Mac y la Pi guardan los `task_id` ya consumidos y rechazan repeticiones.
- Si cambia el plan o aparece un commit nuevo, la aprobación deja de valer y se vuelve a pedir.

**9. Raspberry Pi preparada para tres ámbitos: DEV HQ, HOME HQ y CREATIVE HQ**

Solo se diseña el aislamiento; HOME y CREATIVE no se implementan ahora.

| Capa | Regla |
| --- | --- |
| Usuarios y datos | Un usuario y un árbol por ámbito (`/srv/dev`, `/srv/home`, `/srv/creative`), permisos 0750, sin grupos compartidos |
| Recursos | Un slice de systemd por ámbito con su tope de CPU y RAM. DEV no puede dejar sin recursos a HOME |
| Contenedores | Runtime rootless propio por usuario; ningún socket compartido |
| Red local | Reglas nftables por usuario (`meta skuid`): DEV y su sandbox no pueden abrir conexiones a la red de casa, incluido el Synology, ni a los servicios de HOME |
| Tailscale | Etiquetas por ámbito; ACL que impide `tag:dev` → `tag:home` y Synology |
| Synology | Solo HOME y CREATIVE lo montan, cada uno con su cuenta del NAS limitada a sus carpetas. DEV no tiene cuenta ni montaje; las credenciales del NAS son de su usuario, con permisos 600 |
| Copias | Un repositorio Restic por ámbito, con contraseña distinta |

Límite honesto: en una misma Pi, usuarios y contenedores no son una frontera absoluta. Si HOME HQ llega a guardar datos personales sensibles, el banco de pruebas de DEV debe ir a una máquina virtual o a otro dispositivo. Esa es una decisión pendiente.

## Qué es oficial, qué es propio y qué es experimento

| Capacidad | Hoy, oficial | Scripts propios | Experimento futuro |
| --- | --- | --- | --- |
| Cuota de Codex | App Server: `account/rateLimits/read` y `/updated` (usedPercent, ventana, resetsAt, buckets por límite) | Lector que guarda una instantánea con marca de tiempo | Leer eventos de los logs de sesión de Codex como respaldo (no oficial) |
| Cuota de Claude | Status line: `five_hour` y `seven_day` solo en sesión interactiva | Hook que vuelca el JSON a archivo; límites por modelo solo a mano o por rechazo | Evento de límite en `claude -p --output-format stream-json` (por verificar) |
| Codex implementa | `codex exec` (`--json`, `--output-schema`), worktrees, skills, AGENTS.md | Envoltorio con timeout y registro | Subagentes de Codex por subtarea |
| Claude revisa | `claude -p`; plugin oficial `codex-plugin-cc` va en sentido Claude → Codex | Empaquetador de revisión y esquema de salida | Claude como coordinador (sentido inverso) |
| Enrutado | Nada oficial | Tabla de reglas en TOML + `hq-route` | Aprender umbrales con tus métricas |
| Skills, Figma, Playwright, Hyperframes | Descripciones de skill, AGENTS.md, MCP por proyecto | Índice compacto de skills y reglas por ruta de archivo | Selección por embeddings (no hace falta ahora) |
| Gemini | API gratuita de AI Studio con clave propia | Adaptador de segunda opinión, desactivado por defecto | Antigravity solo manual; no se envuelve desde otros agentes |
| Orquestación visual | Orca (run, task, dispatch; experimental) | Ninguna | Adaptador Orca si compensa |
| Avisos y informes | ntfy, cron, Tailscale | Publicador de eventos y generador de informes | Panel web, solo si los informes se quedan cortos |

## Flujo: de un objetivo a una rama revisada

Tú hablas con Codex dentro del repo. El resto lo hacen la skill `saga-hq` y los scripts.

1. **Objetivo.** Lo dices en lenguaje natural. Codex, con la skill, redacta `PLAN.md`: subtareas, cada una con `class` (ui, lógica, refactor, investigación, vídeo…), `risk` (low, medium, high), archivos previstos y skills que cree necesarias. No hay LLM extra para clasificar: lo hace la planificación normal de Codex.
2. **Validación determinista.** `hq-plan-check` comprueba el esquema y sube el riesgo si hay señales objetivas (rutas sensibles, tamaño del diff, dependencias, CI). Solo puede subir, nunca bajar.
3. **Enrutado.** `hq-route` cruza clase, riesgo, perfil y cuotas con la tabla de reglas y escribe `route.json` con el motivo de cada elección.
4. **Dry-run o ejecución.** En dry-run se muestra la explicación y no se lanza nada. En ejecución, `hq-run` abre un worktree `hq/<tarea>` y lanza al agente elegido bajo `hq-guard`.
5. **Checks.** Tests, lint, tipos y, si hay UI, captura con Playwright. Si fallan, hay un segundo intento y después se detiene.
6. **Revisión.** `hq-pack` genera el paquete mínimo; Claude (Sonnet por defecto) devuelve un JSON con hallazgos. Opus solo si la regla lo pide.
7. **Cierre.** Se escribe el resumen y las métricas, y se publica el evento para ntfy. Te llega una sola decisión: fusionar, pedir cambios o descartar.

**Cuándo te pregunta.** Aprobación del plan si el riesgo es medium o high, cualquier operación de la lista sensible, escalado a Opus en AUTO, y cualquier cosa que pueda generar gasto. El resto corre solo.

## Experiencia de uso

Objetivo: que usar HQ se parezca a hablar con un jefe de estudio competente, no a pilotar una consola. Una frase entra, y lo que sale es una sola decisión clara y algo bonito que mirar.

**Un solo comando**

- `hq "añade modo oscuro a Saga Studio"` encadena \`hq plan\` (gasta cuota de Codex y lo avisa), el dry-run (gratis) y una sola pregunta. Con `-y` arranca directamente si el riesgo es low.
- `hq` a secas abre el panel. `hq hoy` da el resumen en tres líneas. `hq si` / `hq no` responde a la decisión pendiente.
- El dry-run se narra en español llano: "3 subtareas. Codex hace la lógica porque es riesgo bajo; Sonnet revisa la UI porque toca CSS; Opus no hace falta."

**Panel de terminal (`hq`)**

- Pantalla Hoy: cuotas como barras. Relleno sólido = dato real; rayado = estimado; gris = desconocido. Así la diferencia entre medido y supuesto se ve sin leer.
- Pantalla Tareas: cuatro columnas (en cola, trabajando, en revisión, listas), con perfil y agente en cada tarjeta.
- Pantalla Decisiones: una tarjeta por decisión con el resumen, el diff en cifras y teclas `s` (sí), `n` (no), `p` (preview). La preview muestra un QR para abrirla en el iPhone.
- Hecho con Textual: es la única dependencia externa y vive solo en la capa de interfaz; el núcleo sigue en Python estándar.

**iPhone**

- **Briefing a las 8:30 (ntfy):** qué se terminó de noche, cómo están las cuotas y la única decisión que te toca hoy.
- **Avisos con botones:** Ver preview, Fusionar mañana, Descartar. Solo acciones de bajo riesgo; fusionar de verdad sigue siendo en el Mac o en GitHub.
- **Atajo de Siri "Encarga a HQ":** dictas el objetivo y se guarda como borrador en la cola de la Pi. El Mac lo convierte en plan y te pide aprobación; un borrador nunca se ejecuta sin firma.

**Informe semanal bonito**

Una página HTML servida por la Pi dentro de la tailnet: cuota de Opus ahorrada, tareas fusionadas sin que tuvieras que retocar, decisiones por tarea y la tendencia de calidad. Un par de rachas suaves ("6 tareas seguidas aprobadas a la primera") para que apetezca mirarlo, sin convertirlo en un juego.

**Tema "Saga"**

Mismo lenguaje visual en terminal, informes y previews: azul noche `#0F1B2D`, papel `#F6F4EE`, azul `#1F4FD1`, celeste `#8FB2FF` y naranja `#FF9A5C` solo para lo que pide tu atención. Tipografía Space Grotesk para títulos e Inter para texto. Nada de colores para decorar: el naranja significa "decide tú".

**Capricho opcional (aplazado):** una pantalla e-ink pequeña en la Pi con las barras de cuota y la decisión pendiente. Se ve de un vistazo en la mesa y no gasta casi nada.

## Optimización y plan ágil

**Lo que simplifico respecto a lo anterior**

- **Un paquete, no nueve scripts.** `hq` es un único paquete de Python con subcomandos (`hq quota`, `hq route`, `hq pack`…). Los contratos entre piezas siguen siendo archivos JSON, así que se pueden probar y repetir igual, pero hay una sola cosa que instalar, actualizar y borrar.
- **Una pregunta por tarea como máximo.** En AUTO, todo lo que no es riesgo medio o alto, sensible o gasto se decide solo. Si hay varias decisiones, se agrupan en una tarjeta.
- **Revisión solo cuando aporta.** Si los checks pasan, el riesgo es low y el diff es pequeño, no se llama a Claude: se ahorra cuota y tiempo, y se registra para comprobar después que no baja la calidad.
- **Caché de decisiones.** Si una subtarea se parece a una ya enrutada (misma clase, riesgo y skills), se reutiliza la propuesta, pero se repiten todas las comprobaciones (cambio 3 de v1.1).
- **Tareas en paralelo solo cuando no se pisan.** El plan marca qué archivos toca cada subtarea; si dos se cruzan, van en serie.

**Plan de entrega: algo útil al final de cada tramo**

| Tramo | Entrega | Lo que ya puedes hacer |
| --- | --- | --- |
| 1 | Fases 0–1: doctor, skill, `PLAN.md`, enrutado y dry-run narrado | Escribir un objetivo y ver qué haría HQ y por qué, sin gastar nada |
| 2 | Fase 2 + P0 de la Pi: cuotas reales, ntfy y briefing | Saber cada mañana cómo están tus cuotas reales en el móvil |
| 3 | Fase 3: ejecución supervisada y panel de terminal | Pedir una funcionalidad y recibir una rama revisada con una sola decisión |
| 4 | P1 de la Pi (con SSD y cooler): banco, laboratorio visual y previews | Ver cada cambio en el iPhone antes de fusionarlo |
| 5 | P2 y experimentos: cola ECO nocturna, Codex Cloud, Atajo de Siri, informe semanal | Encargar por voz y encontrar trabajo hecho por la mañana |

Cada tramo puede ser el último: si te basta con el 3, el sistema ya está completo para tu uso diario.

## Perfiles operativos

AUTO es el predeterminado. Ningún perfil puede activar créditos extra, claves de API ni facturación sin que lo apruebes tú, tarea a tarea.

|  | ECO | AUTO (por defecto) | TURBO | PREMIUM |
| --- | --- | --- | --- | --- |
| Prioridad | Cuota | Equilibrio | Velocidad | Calidad |
| Implementa | Codex, esfuerzo bajo/medio | Codex, esfuerzo según riesgo | Codex, esfuerzo medio | Codex, esfuerzo alto |
| Revisa | Solo checks; Claude si risk=high | Sonnet si risk≥medium | Sonnet, un solo pase | Sonnet siempre; Opus en risk=high |
| Opus | Nunca | Solo escalado aprobado por ti | Nunca | Permitido por regla y con cuota sana |
| Paralelismo | 1 worktree | Hasta 2 | Hasta 4 | Hasta 2 |
| Intentos | 1 | 2 | 2 | 2 y revisión cruzada |
| Umbral de frenado | 60 % | 80 % | 90 % | 85 % |
| Con cuota dudosa | Para y avisa | Baja un nivel de modelo o pregunta | Para y avisa | Pregunta |
| Gemini (API gratuita) | Nunca | Segunda opinión opcional | Nunca | Segunda opinión opcional |

**Reglas comunes**

- El perfil se elige por tarea (`hq plan --profile eco`) y el valor por defecto vive en `policy/profiles.toml`.
- Una cuota `unknown` nunca se trata como sana: ECO y TURBO paran; AUTO y PREMIUM preguntan.
- Los umbrales son punto de partida. Se ajustan con tus métricas, no a ojo.

## Cuotas: datos, frescura y límites por modelo

Una cuota general sana **no** prueba que un modelo concreto tenga capacidad. Por eso cada dato lleva su origen, su edad y su alcance.

**Contrato `quota.json` (una instantánea por proveedor)**

```json
{
  "provider": "codex | claude | gemini",
  "observed_at": "2026-11-26T10:15:00Z",
  "age_s": 240,
  "source": "official | derived | manual | unknown",
  "windows": [
    { "scope": "all | model:<id> | bucket:<limitId>",
      "window_min": 300, "used_pct": 31,
      "resets_at": "2026-11-26T14:00:00Z",
      "confidence": "fresh | stale | estimated | unknown" }
  ],
  "blocked_until": null,
  "evidence": "app-server rateLimits/read | statusline | rejection:<msg>"
}
```

**Reglas de frescura**

| Estado | Cuándo | Cómo se usa |
| --- | --- | --- |
| fresh | Dato oficial de hace menos de 10 min | Se usa tal cual |
| stale | Oficial pero más viejo | Se suma un margen de 15 puntos al `used_pct` |
| estimated | La ventana ya se reinició (`resets_at` pasado) | Pasa a \`reset\_pending\`: no disponible hasta una lectura oficial nueva |
| unknown | Sin dato, sin sesión o campo ausente | Se trata como no sana (ver perfiles) |
| blocked | El agente rechazó una petición por límite | `blocked_until` = reinicio conocido o 5 h; solo ese modelo |

Los informes y los registros distinguen siempre los cuatro estados. Nunca se muestra un porcentaje estimado como si fuera medido.

**Límites por modelo: lo que sabemos**

- **Codex:** `rateLimitsByLimitId` da varios buckets. GPT-5.3-Codex-Spark se rige por un límite de uso aparte, así que se lee su bucket, no el general. Además hay informes de que el % consumido por token cambió sin aviso, así que se mide el Δ de % por tarea, no tokens.
- **Claude:** la status line solo da ventana de 5 h y semanal. Las fuentes no coinciden sobre el límite específico: unas hablan de uno solo de Sonnet, otras de uno de Opus. Y Fable 5 consume del mismo pool semanal, limitado al 50 % en Max y asientos premium. Hasta que lo confirmes en tu pantalla de Uso, el límite por modelo de Claude es `unknown`, y el sistema aprende de los rechazos reales (`blocked`).

**Gemini en Noruega (EEE).** Los términos adicionales de la API dicen que, en el EEE, Suiza y Reino Unido, las condiciones de "How Google uses Your Data" de los servicios de pago se aplican a todos los servicios, incluidos Google AI Studio y la cuota gratuita de la API. En la práctica, tus datos no se usarían para mejorar productos como en la capa gratuita de otras regiones, lo cual contradice la fila "Used to improve our products: Yes" de la página de precios. Decisión: **no te fíes de ninguno de los dos textos sin comprobarlo**; el adaptador queda desactivado, solo recibe código público o sin secretos y se revisa la versión vigente de los términos antes de activarlo.

- Esa regla aparece en las versiones de oct 2025 que he podido abrir. La URL oficial redirige y su texto no se cargó aquí, y existe una versión de marzo 2026 que no he verificado línea a línea.
- Al activar una cuenta de Cloud Billing, todo el uso pasa a ser servicio de pago. Eso significa gasto potencial: la regla es no activar facturación en el proyecto de Gemini.
- No se puede usar el servicio para desarrollar modelos que compitan con él; no afecta a este uso.
- Los límites gratuitos reales solo se ven en AI Studio, así que no se codifican en los scripts.

## Seguridad independiente de los agentes

Principio: ninguna defensa depende de que un agente obedezca una instrucción. Cada capa la impone algo que el agente no controla. Un agente con shell puede saltarse un hook local (`--no-verify`), así que la capa que de verdad manda está en el servidor.

| Riesgo | Control | Lo impone | Probado con |
| --- | --- | --- | --- |
| Escribir fuera del proyecto o leer secretos | Sandbox `workspace-write` en Codex; reglas `deny` en la configuración de Claude para `~/.codex/auth.json`, `.env`, claves | La herramienta (no el prompt) | El agente intenta leer `auth.json` y falla |
| Tocar `main` | Reglas de protección de rama en GitHub: PR obligatorio y CI en verde; los agentes solo trabajan en ramas `hq/*` | GitHub (servidor) | `git push origin main` desde un worktree es rechazado |
| Saltarse hooks locales | `pre-push` y `pre-commit` como ayuda, no como defensa | Git local | Se documenta que `--no-verify` los evita; por eso existe la capa anterior |
| Bucles y tareas eternas | `hq-guard`: timeout por proceso, máximo 2 intentos, detección de mismo diff o mismo test fallido, tope de worktrees | Proceso padre, no el agente | Un agente simulado que repite el mismo diff se corta al 2.º intento |
| Facturación inesperada | Guard que aborta si existen `ANTHROPIC_API_KEY` u `OPENAI_API_KEY` (solo comprueba que existan, nunca imprime valores); créditos extra desactivados en ambas cuentas; si el bucket de Codex indica créditos de pago, se bloquea en vez de gastar | Script previo a cada lanzamiento | Variable falsa en el entorno aborta con código distinto de 0 |
| Operaciones sensibles | Lista en `policy/sensitive-ops.toml`: cambios de dependencias, CI, auth, migraciones, secretos, publicación, borrados masivos. Generan una aprobación pendiente y un aviso; sin tu OK no se ejecutan | `hq-run` + permisos de la herramienta | Un plan que toca `.github/workflows` queda en espera |
| Deriva de tus instrucciones globales | `hq` solo lee `~/.codex/AGENTS.md` y `~/.claude/CLAUDE.md`; guarda su hash y avisa si cambia | `hq-doctor` | Test que falla si un script intenta escribirlos |
| Credenciales fuera de sitio | Nada de tokens, claves ni `auth.json` viajan a la Pi, a logs ni a paquetes de revisión | Filtro de `hq-pack` y de `hq-log` | Búsqueda de patrones de secreto sobre salidas de prueba |

**Límite honesto.** Los worktrees y las ramas no son un sandbox de seguridad. Quien ejecuta código con tus permisos puede hacer lo que tus permisos permiten. Por eso la protección de rama y la ausencia de claves en el entorno son las dos defensas que no dependen de nadie más.

## Estructura de archivos y contratos

Todo lo de `hq` vive fuera de tus configuraciones globales. Contratos en JSON; política en TOML; registros en JSONL. Los scripts son Python 3 sin dependencias externas (la versión mínima se comprueba en `hq-doctor`).

```text
~/.saga-hq/                    (sin secretos, nunca se copia a la Pi)
  bin/
    hq                         dispatcher: hq plan | route | run | report
    hq-doctor                  versiones, rutas, hashes de globales, solo lectura
    hq-quota                   escribe state/quota/<proveedor>.json
    hq-plan-check              valida PLAN.md y sube el riesgo
    hq-route                   reglas -> route.json (con --dry-run)
    hq-pack                    paquete mínimo de revisión
    hq-guard                   timeout, intentos, bucles, facturación
    hq-run                     worktree + agente + checks
    hq-log / hq-report         métricas y informes
  policy/
    profiles.toml              ECO, AUTO, TURBO, PREMIUM
    routing.toml               (class, risk) -> agente, modelo, esfuerzo
    sensitive-ops.toml         rutas y comandos que piden aprobación
    skills-rules.toml          rutas/URLs -> skills y MCP obligatorios
  schemas/                     quota, plan, route, pack, review, event (JSON Schema)
  state/
    quota/                     última instantánea por proveedor
    runs/<id>/                 plan, route, salidas, diff, review, métricas
    approvals/                 pendientes y resueltas
    events.jsonl               cola para la Pi (solo metadatos)
  tests/                       golden, simulaciones y fallos
~/.agents/skills/saga-hq/
  SKILL.md                     cuándo y cómo usar hq (corta)
  references/                  formato de PLAN.md, perfiles, índice de skills
<repo>/
  AGENTS.md                    una línea que apunta a la skill (el resto no cambia)
  PLAN.md                      contrato de la tarea en curso
```

**Contratos entre scripts**

| Script | Entrada | Salida | Códigos de salida |
| --- | --- | --- | --- |
| `hq-quota` | Proveedor | `quota/<p>.json` con estado de frescura | 0 ok, 3 desconocido, 4 bloqueado |
| `hq-plan-check` | `PLAN.md` | `plan.json` validado + riesgo final | 0 ok, 2 inválido |
| `hq-route` | `plan.json`, `quota/*.json`, perfil | `route.json`: por subtarea agente, modelo, esfuerzo, skills, presupuesto, `reason`, `quota_evidence`, `decision` (proceed, ask, abort) | 0 proceed, 10 ask, 11 abort |
| `hq-pack` | Rama, `plan.json` | `pack.md`: objetivo, diff, salida de tests, riesgos, 2-3 preguntas; tope de tamaño; sin secretos | 0 ok, 5 excede el tope |
| `hq-guard` | Comando a lanzar | Ejecución con límites + `run.json` | 0 ok, 20 timeout, 21 bucle, 22 facturación |
| `hq-run` | `route.json` | Rama `hq/<tarea>`, checks, `review.json` | 0 listo, 30 checks fallan, 31 aprobación pendiente |
| `hq-report` | `events.jsonl` y `runs/` | Informe semanal y CSV | 0 |

Decisiones de diseño: cada script lee y escribe archivos, no habla con otros por memoria; cualquier salida se puede repetir con `--from <run>`; ningún script modifica `PLAN.md` salvo `hq-plan-check` al subir el riesgo, y lo anota.

## Skills y contexto mínimo

**Skills automáticas, solo las pertinentes**

- **Capa oficial:** cada skill se carga bajo demanda según su descripción. No cambia.
- **Índice compacto:** `hq-doctor` genera una línea por skill instalada (nombre y cuándo usarla). Codex lo lee al planificar y rellena `needs_skills` en cada subtarea.
- **Reglas por ruta:** `skills-rules.toml` añade lo obligatorio por señales objetivas. Ejemplo: cambios en `*.tsx` o `*.css` → skills de diseño y captura con Playwright; URL de `figma.com` → MCP de Figma; carpeta de Hyperframes → skill de Hyperframes.
- **Tope:** 3 skills por defecto, hasta 5 con motivo y más con tu aprobación. `hq-route` rechaza nombres que no existan en el índice.
- **Globales intactas:** nada se escribe en `~/.codex/AGENTS.md` ni `~/.claude/CLAUDE.md`. `hq` solo suma una skill y una línea en el `AGENTS.md` del repo.

**Contexto mínimo en los traspasos**

- El único contrato es `PLAN.md` + `pack.md`, unos 2.000 tokens por defecto, ampliables con motivo (cambio 6 de v1.1).
- Claude recibe objetivo, diff, salida de tests, riesgos y 2-3 preguntas concretas. Lee el resto del repo solo si lo necesita.
- El `pack.md` no incluye `.env`, claves ni salidas con patrones de secreto.

## Raspberry Pi 5: banco de pruebas e infraestructura permanente

La Pi es donde se ejecuta y se vigila el código, nunca donde se piensa: sin modelos, sin credenciales de IA y sin capacidad de ordenar nada al Mac.

**Reglas**

- Cada componente tiene función, criterio de aceptación y procedimiento de desinstalación. Si en 30 días no cumple su función, se quita.
- Requisitos operativos del banco de pruebas: SSD para arranque y datos, Active Cooler oficial y fuente oficial. Sin ellos solo se activa la fase P0.
- Prohibido en la Pi, también en copias, logs y artefactos: CLIs de Codex, Claude o Gemini, `auth.json`, claves de API de IA y tokens de GitHub con escritura.
- Tres usuarios: `hq-infra` (cola, avisos), `hq-sandbox` (tests, sin sudo ni acceso al resto) y `hq-backup` (copias, en otro disco).

**Componentes seleccionados**

| Componente | Función | Fase | Aceptación | Desinstalación |
| --- | --- | --- | --- | --- |
| Tailscale | Red privada Mac–Pi–iPhone; `tailscale serve` para la API de cola y las previews | P0 | ACL: Mac → Pi en 2 puertos; Pi → Mac bloqueado; nada expuesto a internet (sin Funnel) | `tailscale logout`, purgar paquete, borrar el nodo en la consola |
| systemd (timers, units, slices) | Planificación, reinicio automático y límites de recursos; sustituye a cron | P0 | Cada tarea aparece en `systemctl list-timers` con su último resultado | Desactivar y borrar las units `hq-*` |
| SQLite | Cola, aprobaciones, métricas e historial de previews | P0 | Modo WAL; sobrevive a un corte simulado sin perder ni duplicar tareas | Exportar a CSV y borrar el archivo |
| ntfy | Avisos y botones de acción al iPhone | P0 | Aviso en menos de 30 s; los botones solo hacen acciones de bajo riesgo | Purgar paquete y borrar el tema |
| Restic | Copia cifrada del estado de la Pi a un disco aparte | P0 | Restauración probada en una tarjeta limpia; el sandbox no puede leer el repositorio de copias | Borrar timer y repositorio |
| Scripts de auditoría (curl, openssl) | Certificados TLS, enlaces rotos, salud de webs y apps | P0 | Detectan un certificado caducado de prueba y un 404 plantado | Borrar timer y scripts |
| Docker rootless | Sandbox desechable para tests y previews dinámicas | P1 | Límites de CPU, RAM y procesos efectivos también tras reiniciar; red apagada por defecto | Desinstalador rootless de Docker y borrar datos de `hq-sandbox` |
| Playwright (imagen Ubuntu arm64) | Laboratorio visual | P1 | Ver laboratorio visual | Borrar imagen y baselines |
| Gitleaks | Secretos en diffs, logs, artefactos y copias | P1 | Detecta un secreto falso plantado en cada uno de esos sitios | Borrar binario |
| Trivy (solo vulnerabilidades y licencias) | Auditoría de dependencias; su escáner de secretos se apaga para no duplicar a Gitleaks | P1 | Informe nocturno por repo que avisa solo de cambios | Borrar binario y caché de su base de datos |
| Uptime Kuma | No se instala | Aplazado | Solo si superas unos 10 servicios vigilados o quieres un panel; hoy lo cubren los scripts + ntfy | — |
| Caddy | No se instala | Aplazado | `tailscale serve` ya da HTTPS dentro de la tailnet; Caddy solo si hacen falta reglas que serve no cubra | — |

En la Pi el árbol es `/srv/hq/` con `queue.db`, `jobs/`, `previews/`, `reports/` y `audits/`, cada carpeta con su usuario propietario.

## Cola persistente y confianza

La cola vive en la Pi y sobrevive al apagado del Mac. El Mac pregunta; la Pi nunca entra en el Mac.

**Mecanismo**

- **Pull, no push.** El Mac consulta con un pequeño servicio (`hq-agentd`, launchd). Las ACL de Tailscale bloquean cualquier conexión Pi → Mac.
- **API mínima** detrás de `tailscale serve`: `enqueue`, `lease`, `heartbeat`, `result`. Autenticación por identidad del nodo en Tailscale y un token por dispositivo. Por verificar en P0 qué cabeceras de identidad entrega `serve`.
- **Tareas como datos, no comandos:** `{task_id, repo, plan_hash, profile, kind, cloud_ok, created_at, signature}`. El Mac solo ejecuta los `kind` de su lista local.
- **Firma:** el Mac firma cada tarea autorizada con una clave SSH que solo existe en el Mac (`ssh-keygen -Y sign`) y verifica su propia firma al recogerla. La Pi guarda solo la clave pública. Una Pi comprometida no puede inventar tareas.
- **Estados:** `queued` → `leased` (15 min, renovado por heartbeat) → `running` → `done`, `failed` o `needs_review`. La clave de idempotencia es `task_id + attempt`; un resultado repetido se ignora.
- **Aprobaciones desde el iPhone (ntfy):** solo de bajo riesgo: lanzar ya, posponer o cancelar. Las operaciones de `sensitive-ops.toml` se aprueban en el Mac.

**Cola ECO nocturna: se lanza solo si todo se cumple**

| Comprobación | Regla |
| --- | --- |
| Hay trabajo real | Tareas autorizadas y en cola; nunca se crean tareas para gastar cuota sobrante |
| Mac disponible | El Mac recoge solo si está despierto. Opcional: despertar programado del Mac con `pmset` (por verificar) |
| Cuota | Dato `fresh` del proveedor y uso por debajo del umbral ECO; con `unknown` no se lanza |
| Facturación | Guard de facturación en verde en el Mac antes de cada tarea |
| Permisos | Tarea firmada, perfil ECO, sin operaciones sensibles |
| Concurrencia | 1 tarea a la vez |
| Duración | 45 min por tarea y 3 h por noche |
| Intentos | 1; si falla, queda para ti por la mañana |

**Mac apagado: Codex Cloud**

- Codex Cloud ejecuta tareas en máquinas de OpenAI a partir de repos de GitHub.com, está incluido en Plus y gasta la misma cuota de Codex. Dentro de esas tareas no hay navegador.
- La Pi no lo lanza, porque necesitaría credenciales. Durante la planificación se marcan como `cloud_ok` las tareas compatibles: repo en GitHub.com, sin MCP locales, sin Figma, Hyperframes ni Playwright visual, y sin secretos. Si el Mac no responde, la Pi te avisa con la lista y tú las lanzas desde la app de Codex en el iPhone. Las demás esperan en cola.
- Lo que vuelve de Cloud es una rama o PR y pasa por el banco de pruebas como cualquier otra.
- Experimento futuro: disparar con `@codex` en GitHub mediante un token de alcance mínimo, solo si el aviso manual se queda corto.

## Banco de pruebas aislado, laboratorio visual y previews

**Qué se ejecuta**

- Solo commits concretos (SHA) de repos en lista blanca, en ramas `hq/*`, con una orden de prueba firmada por el Mac que cita `run_id` y SHA.
- Nunca por webhook de GitHub, nunca PRs de forks o colaboradores externos, nunca "la última versión de una rama".
- Repos públicos: clonado anónimo. Privados: deploy key de solo lectura.

**Aislamiento por capas (ninguna es absoluta)**

- Un contenedor rootless desechable por trabajo, con el usuario `hq-sandbox` sin sudo.
- Límites por trabajo: 2,5 GB de RAM, 3 núcleos, 512 procesos, 10 GB de disco temporal y 20 min.
- Red: dependencias desde una caché local; los tests corren sin red salvo `localhost`.
- Separación: el sandbox no ve `queue.db`, ni las copias, ni ntfy. Las copias viven en otro disco con otro usuario.
- Docker rootless no es una barrera absoluta. Por eso solo entra código de tareas autorizadas y la Pi no guarda nada valioso.
- Requisito técnico: Raspberry Pi OS desactiva por defecto el cgroup de memoria; hay que activarlo y comprobar tras cada reinicio que los límites se aplican.

**Laboratorio visual (Playwright)**

| Prueba | Cómo | Efecto |
| --- | --- | --- |
| Capturas | Escritorio 1440 px, tablet 834 px y móvil 390 px; Chromium en cada tarea, WebKit y Firefox de noche | Base de las demás |
| Regresión visual | `toHaveScreenshot` contra baselines generadas en la propia Pi (el render cambia entre sistemas) | Bloquea si supera el umbral |
| Errores JavaScript | Cualquier error de consola o excepción no esperada | Bloquea |
| Accesibilidad | axe-core sobre las páginas clave | Bloquea en serias y críticas; avisa en menores |
| Rendimiento | Web Vitals medidas en la Pi frente a la rama base (comparación relativa) | Avisa si empeora más de un 20 % |
| Funcionales | Los tests e2e del repo | Bloquea |

El resultado es `lab-report.json`, con capturas y traza solo de lo que falla. Al paquete de revisión va el resumen, no las imágenes, para ahorrar contexto. El WebKit de Playwright no es el Safari del iPhone: la comprobación final en el móvil real es la preview.

**Previews privadas**

- URL del tipo `https://<pi>.<tailnet>.ts.net/p/<tarea>-<sha7>/`, solo dentro de la tailnet.
- Las estáticas se sirven tal cual; las dinámicas corren en un contenedor sin red saliente.
- Una preview por tarea y commit, enlazada en el aviso de ntfy y en el informe.
- Caducan a las 72 h, al fusionar o al descartar. Un timer limpia cada hora y hay un máximo de 5 activas.

## Hardware, capacidad, recuperación y fases de la Pi

**Hardware y capacidad (punto de partida, se ajusta midiendo)**

- La Pi 5 empieza a reducir velocidad a 80 °C y más a 85 °C, así que el Active Cooler es obligatorio para carga sostenida. Aviso a 75 °C; a 80 °C no se aceptan trabajos nuevos.
- Servicios fijos: alrededor de 1 GB de RAM. Como máximo 2 trabajos de prueba a la vez, de hasta 2,5 GB cada uno y 2 workers de Playwright. Una preview dinámica viva a la vez, además de las estáticas. Las auditorías pesadas solo de noche y nunca a la vez que el banco.
- ARM64: Playwright soporta oficialmente Debian y Ubuntu en arm64, pero Raspberry Pi OS actual se basa en Debian 13, así que Playwright corre en una imagen Ubuntu arm64. Tailscale, ntfy, Restic, Gitleaks y Trivy se confirman uno a uno en P0 con `hq-doctor --pi` antes de fijar versiones.

**Recuperación sin ejecuciones duplicadas**

| Fallo | Respuesta |
| --- | --- |
| Corte eléctrico | SQLite en WAL con escritura síncrona completa en la cola; resultados a archivo temporal y renombrado atómico; ext4 con journal en SSD |
| Reinicio | Units con reinicio automático. Al arrancar, un barrido devuelve a `queued` los leases caducados si quedan intentos; si no, `failed` y aviso. Los trabajos del sandbox se repiten desde cero por SHA |
| Reloj desfasado | Ningún timer que dependa de cuotas arranca hasta que NTP esté sincronizado |
| Pérdida de red | El Mac guarda una bandeja de salida y reenvía con la misma clave de idempotencia; la Pi descarta duplicados |
| Tarea interrumpida en el Mac | Si llegó a `running` y dejó cambios, nunca se relanza sola: pasa a `needs_review` |
| Credencial encontrada | `hq-doctor --pi` busca cada semana `auth.json`, patrones de claves y CLIs de IA; Gitleaks escanea logs, artefactos y cada copia antes de guardarla. Un hallazgo bloquea copias y te avisa |

**Fases de la Pi**

| Fase | Incluye | Requisito | Aceptación |
| --- | --- | --- | --- |
| P0 — inicial | Tailscale, systemd, SQLite, ntfy, Restic, auditorías de TLS y enlaces, cola con firma, `hq-doctor --pi` | Vale la microSD | Un corte eléctrico simulado no pierde ni duplica tareas; la Pi no puede abrir conexión al Mac; aviso en el iPhone en menos de 30 s; restauración de copia probada |
| P1 — inicial, tras P0 | Sandbox rootless, banco de pruebas, laboratorio visual con Chromium, Gitleaks, Trivy, previews | SSD + Active Cooler | Una tarea real pasa por el laboratorio y llega su preview al iPhone; un test hostil de prueba no ve `queue.db` ni las copias; los límites siguen activos tras reiniciar |
| P2 — tras 2 semanas estables de P1 | Cola ECO nocturna, aviso de Codex Cloud, WebKit y Firefox nocturnos, rendimiento | Datos de P1 | En 2 semanas, cero tareas lanzadas sin cumplir todas las comprobaciones; la cola ECO ahorra cuota medible de día |
| Aplazado hasta que haya necesidad real | Uptime Kuma, Caddy, Lighthouse CI, disparo automático de Codex Cloud, SAI, Pi-hole o Home Assistant | Una necesidad que los scripts no cubran | Cada uno entra con su función, criterio y desinstalación escritos antes de instalarlo |

Encaje con las fases generales: P0 sustituye a la fase 4 y puede ir en paralelo con la fase 3; P1 empieza cuando la fase 3 (ejecución supervisada en el Mac) funciona; P2 depende de métricas reales.

## Fases, criterios de aceptación y pruebas

Cada fase termina con criterios medibles. No se pasa a la siguiente sin cumplirlos, y puedes parar en cualquiera: lo anterior sigue siendo útil.

| Fase | Entrega | Criterio de aceptación | Pruebas |
| --- | --- | --- | --- |
| 0. Doctor (solo lectura) | `hq-doctor`: versiones de `codex`, `claude`, `git`, Python, Tailscale; hash de globales; comprobar si `codex app-server` expone los métodos de cuota en tu versión; comprobar si `claude -p` soporta `--output-format` y qué eventos de límite emite | Informe sin ningún cambio en el sistema; cada comando y schema elegido queda ligado a la versión comprobada | Ejecutar dos veces da el mismo informe; se compara el hash de `~/.codex` y `~/.claude` antes y después |
| 1. Dry-run completo | Skill `saga-hq`, `PLAN.md`, `hq-plan-check`, `hq-route --dry-run`, perfiles, cuotas introducidas a mano | Para 20 tareas de ejemplo, el sistema explica agente, modelo, esfuerzo, skills y motivo, y no lanza ningún agente | Golden tests deterministas; una prueba con un `PATH` falso comprueba que `codex` y `claude` no se invocan; escalado monotónico del riesgo |
| 2. Cuotas reales | Lector de Codex por App Server; hook de status line de Claude que vuelca JSON; estados de frescura; `blocked` por rechazo | Cada dato lleva origen, edad y alcance; con datos viejos el enrutado es más conservador; sin dato, no se asume capacidad | Fixtures: fresh, stale, estimated, unknown, bloqueado por modelo; reinicio de ventana; Claude sin sesión abierta |
| 3. Ejecución supervisada | `hq-run`, `hq-guard`, `hq-pack`, revisión con `claude -p`, aprobaciones, protección de rama | Una tarea pequeña de punta a punta en rama `hq/*`, con checks y revisión, sin tocar `main` | Bucle simulado cortado; `push` a `main` rechazado por GitHub; variable de API falsa aborta; plan que toca CI queda en espera; `pack.md` bajo el tope y sin secretos |
| 4. Pi y avisos | Fases P0–P2 de la Raspberry (detalle en su sección) | Llega un aviso al iPhone al terminar una tarea y al reiniciarse una cuota; si la Pi cae, nada se rompe | Apagar la Pi a mitad de tarea; evento duplicado; reloj desfasado |
| 5. Experimentos | Adaptador de Gemini API (segunda opinión, sin facturación), adaptador Orca, ajuste de umbrales con datos | Cada experimento tiene criterio de salida: se queda solo si mejora una métrica | Comparativa A/B sobre 10 tareas contra el flujo sin él |

**Dry-run (obligatorio en las fases 1 y 2, y opcional siempre)**

`hq plan --dry-run` imprime, por subtarea: clase y riesgo con su motivo; agente, modelo y esfuerzo elegidos; skills y MCP seleccionados y por qué; estado de cada cuota usada, con su frescura; qué aprobaciones pediría; y qué habría hecho con un perfil distinto. Escribe `route.json` con `dry_run: true`. No crea worktrees, no abre procesos de agentes y no gasta cuota.

**Pruebas transversales**

- Skills: 10 prompts fijos con la lista de skills esperada; fallo si faltan o sobran.
- Globales: el hash de `~/.codex/AGENTS.md` y `~/.claude/CLAUDE.md` no cambia en ninguna fase.
- Resiliencia: matar un agente a mitad deja el worktree limpiable y ninguna aprobación colgada.
- Reproducibilidad: `--from <run>` regenera la misma decisión con las mismas entradas.

## Métricas, lo no verificado y fuentes

**Métricas por tarea (`metrics.csv`)**

`run_id, fecha, perfil, clase, riesgo, agente, modelo, esfuerzo, Δ% cuota (por ventana y alcance), confianza del dato, intentos, checks_ok, hallazgos_de_revisión, ediciones_tuyas_posteriores, minutos, aprobaciones_pedidas, escalados`

- **Ahorro:** Δ% de cuota de Opus y de Claude por semana frente a una línea base de 2 semanas sin `hq`.
- **Calidad:** checks al primer intento, hallazgos que acaban en cambio real y ediciones tuyas tras fusionar.
- **Coste de coordinación:** cuota gastada en planificar y revisar frente a implementar, y número de decisiones que te llegan por tarea. El objetivo es que bajen con el tiempo.
- **Criterio para pasar a un coordinador más listo (fase 5):** solo si estas métricas muestran un coste de coordinación claro que las reglas no resuelven.

**Lo que no he podido verificar**

- **Tu Mac:** no estaba conectado al puente, así que no he comprobado versiones instaladas, `codex app-server` ni `claude -p` en tu equipo. La fase 0 existe para esto; hasta entonces ningún comando, schema ni opción de este documento es definitivo.
- **`account/rateLimits/read`** está documentado, pero falta comprobar que responde en tu plan y versión, y qué buckets devuelve.
- **Facturación de `claude -p`:** hoy cuenta contra tu suscripción y el cambio está pausado, pero puede reactivarse; de ahí el guard.
- **Límites por modelo de Claude:** las fuentes se contradicen; usa tu pantalla de Uso como referencia.
- **Términos de Gemini vigentes:** la regla del EEE está en versiones de 2025; hay una de marzo de 2026 sin revisar a fondo, y la página de precios dice otra cosa. Ver la sección de cuotas.
- **Plan de Claude:** no sé si tienes Pro o Max, y cambia qué modelos y límites aplican.

Sobre la Pi, también pendiente de verificar:

- Si ya tiene Active Cooler y qué SSD montarás (NVMe por HAT o USB 3).
- Qué cabeceras de identidad entrega `tailscale serve` en tu versión, para autenticar la API de la cola.
- Si ntfy autoalojado entrega avisos instantáneos al iPhone sin pasar por el servidor público de ntfy, y qué dato viajaría por él.
- Binarios arm64 oficiales de Gitleaks, Trivy, Restic y ntfy, y la imagen arm64 de Playwright que se usará.

**Fuentes**

- [Codex App Server](https://learn.chatgpt.com/docs/app-server) — métodos `account/*`
- [Agent SDK con tu plan de Claude](https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan) — `claude -p`, cambio pausado, última actualización 7 oct 2026
- [Legal y cumplimiento de Claude Code](https://code.claude.com/docs/en/legal-and-compliance) — OAuth y uso individual
- [Gemini API: precios](https://ai.google.dev/gemini-api/docs/pricing) — capas gratuitas y uso de datos
- [Gemini API: términos adicionales (versión oct 2025)](https://ai.google.dev/gemini-api/terms-archive/terms_10_07_25) — regla del EEE, facturación, modelos competidores
- [Precios y límites de Codex](https://learn.chatgpt.com/docs/pricing) — límite aparte de Spark
- [Límites de uso de Claude Code](https://www.morphllm.com/claude-code-usage-limits) — pool semanal y Fable 5 (fuente de terceros)
- [Discusión sobre el cambio del % por token en Codex](https://github.com/openai/codex/issues/28879) — informe de usuario, no oficial

* [Calor y refrigeración de la Raspberry Pi 5](https://www.raspberrypi.com/news/heating-and-cooling-raspberry-pi-5/) — umbrales de 80 y 85 °C
* [Docker rootless: límites de recursos](https://docs.docker.com/engine/security/rootless/tips/) — requieren cgroup v2 y systemd
* [cgroup de memoria en Raspberry Pi OS](https://cdn.jsdelivr.net/npm/signalk-container@1.20.5/doc/cgroup-memory-on-raspberry-pi-os.md) — desactivado por defecto (fuente de terceros)
* [Codex Cloud](https://learn.chatgpt.com/docs/cloud) y [guía de Codex Cloud](https://flaviocopes.com/codex-cloud.md) — planes, GitHub.com, VM por tarea
* [Playwright: sistemas soportados](https://redirect.github.com/microsoft/playwright/pull/30826) — Debian y Ubuntu en arm64
