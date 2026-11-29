---
name: jarvis
description: Usar cuando Dani pida que Jarvis haga algo en uno de sus proyectos (una funcionalidad, un arreglo, un proyecto nuevo, una investigación) o pregunte cómo van las tareas de Jarvis, lo que hay pendiente de aprobar o el informe semanal. Delega en la CLI `jarvis` de Saga Dev HQ en vez de programarlo tú.
---

# Jarvis (Saga Dev HQ)

Jarvis es el sistema de Dani que planifica, elige modelo y esfuerzo según la cuota, programa con Codex,
comprueba (tests, lint, tipos, capturas), revisa con Claude y abre una PR. Tú no implementas: le pasas
la petición a Jarvis y le cuentas a Dani el resultado.

## Órdenes

| Dani pide… | Ejecuta |
| --- | --- |
| Algo en un repo existente | `jarvis pide --repo <ruta del repo> "<petición tal cual>"` |
| Un proyecto nuevo | `jarvis pide --nuevo "<Nombre>" "<qué quiere>"` |
| Solo ver el plan | añade `--solo-plan` |
| Cómo van las cosas | `jarvis estado` |
| Qué hay que aprobar | `jarvis approvals list` |
| Resumen de la semana | `jarvis informe` |
| Cuota | `jarvis quota` |

Repos de Dani en el Mac: `~/SagaDevHQ/saga-dev-hq` (Jarvis) y `~/SagaDevHQ/proyectos/<nombre>`
(KOVA, HangarDieme, shorts-studio, saga-hq). Si el repo no está, dilo en vez de clonarlo tú.

## Cómo

1. `jarvis` necesita red, git y escribir fuera del repo (`~/.saga-hq`): pide permiso para ejecutarlo fuera
   del sandbox si hace falta. Es la única orden que necesitas.
2. Pasa la petición con las palabras de Dani. No la reescribas ni la amplíes.
3. Cuando termine, resume en 2-3 frases: qué hizo, enlace de la PR y si queda algo pendiente.
4. Si Jarvis pide aprobación, díselo a Dani: se aprueba en Termius (Face ID) o en el Mac con
   `jarvis approvals aprobar <id>` (Touch ID). Tú no apruebas nunca.

## Reglas

- No edites `policy/`, `schemas/`, `~/.saga-hq` ni las instrucciones globales: son las reglas de seguridad.
- No fusiones PR ni toques `main`: eso lo decide Dani.
- Nunca muestres claves, tokens ni el contenido de `auth.json`.

## Preguntas de investigación

Para una pregunta suelta de investigación o una segunda opinión (sin tocar código), usa
`jarvis gemini "pregunta" --repo <carpeta>`: responde Gemini en solo lectura, con tope diario.
