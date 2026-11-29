# Informe de la Fase 0 (28-29 nov 2026)

Diagnóstico de solo lectura del MacBook Pro M1 (16 GB, macOS 27.3). Fija las versiones sobre las que se diseñan comandos y schemas.

## Funciona

| Pieza | Versión / estado | Relevancia para HQ |
| --- | --- | --- |
| Codex CLI | 0.171.0, sesión de ChatGPT | `exec --json`, `--output-schema`, `--sandbox` y `review` disponibles |
| Codex App Server | `account/rateLimits/read`, `/updated`, `account/usage/read`, `account/read` y `rateLimitsByLimitId` en el schema | Lectura oficial de cuotas en Fase 2 |
| Claude Code | 2.1.330, `authMethod=claude.ai` (plan Pro) | `-p`, `--output-format`, `--permission-mode`, listas de herramientas, `auth status` |
| Facturación | Ninguna variable de API en entorno, `launchctl` ni archivos de shell | Guard en verde |
| MCP | Figma y Playwright en Codex y Claude | Skills y checks visuales |
| Herramientas | git 2.52, gh 2.106, Node 24.18, Python 3.13, sqlite3, jq, Playwright 1.65.1 | Base del paquete |
| Orca | App 1.4.281 (sin CLI en PATH) | Opcional |

## Pendiente o con problemas

- `--max-turns` no existe en Claude 2.1.330: los límites los aplicará `hq-guard` por tiempo.
- `gh` sin sesión: hará falta `gh auth login` para la Fase 3.
- Command Line Tools no compatibles con macOS 27: actualizar antes de la Fase 3.
- Modelo por defecto de Codex `gpt-6.1-sol` con esfuerzo alto y sin perfiles: HQ fijará modelo y esfuerzo por llamada.
- `~/.claude/CLAUDE.md` no existe; solo hay `~/.codex/AGENTS.md` (60 líneas).
- Skills duplicadas en `~/.agents/skills` y `~/.claude/skills`; `impeccable` diverge.
- Los hooks y la status line de Claude son de Orca: HQ debe encadenarse a ellos, no sustituirlos.
- Cinco Pythons (python.org 3.14, Homebrew 3.10, 3.11 y 3.13, y pyenv): ordenar sin romper nada.
- Firma de commits sin configurar. Decisión: Touch ID.

## Limpieza previa del Mac

De 1 GB a 23 GB libres. Antivirus de McAfee desactivado (VPN activa), G Hub, RightSight, Zoom, Office y Chrome Remote Desktop retirados, y unos 30 GB de cachés y restos eliminados.

## Decisiones de Dani

- Claude Pro. Opus queda desactivado en las reglas (`opus_available = false`) hasta comprobarlo.
- Firma con Touch ID.
- Créditos extra apagados en ChatGPT y Claude.
- Repo piloto: este mismo (`saga-dev-hq`).
