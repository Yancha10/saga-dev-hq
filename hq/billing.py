"""Guard de facturación (spec v1.1, cambio 5).

Solo lee: nombres de variables y estructura de archivos de configuración. Nunca devuelve
ni imprime valores. `run_commands=False` evita cualquier proceso externo (modo dry-run).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

ENV_VARS = (
    "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL",
    "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY",
    "CLAUDE_CODE_OAUTH_TOKEN",
    "OPENAI_API_KEY", "OPENAI_BASE_URL", "CODEX_API_KEY",
    "GEMINI_API_KEY", "GOOGLE_API_KEY", "GOOGLE_CLOUD_PROJECT",
)
SHELL_FILES = (".zshrc", ".zprofile", ".zshenv", ".bashrc", ".bash_profile", ".profile",
               ".config/fish/config.fish")
CLAUDE_SETTINGS = (".claude/settings.json", ".claude/settings.local.json")
MANAGED_SETTINGS = Path("/Library/Application Support/ClaudeCode/managed-settings.json")


def _finding(where: str, what: str, severity: str = "fail") -> dict:
    return {"where": where, "what": what, "severity": severity}


def check(env: dict | None = None, home: Path | None = None, repo: Path | None = None,
          run_commands: bool = True) -> list[dict]:
    env = dict(os.environ if env is None else env)
    home = Path(home or Path.home())
    found: list[dict] = []

    for v in ENV_VARS:
        if env.get(v):
            found.append(_finding("entorno", v))

    for rel in SHELL_FILES:
        p = home / rel
        try:
            text = p.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for v in ENV_VARS:
            if re.search(rf"^\s*(export\s+|set\s+-gx\s+)?{v}[=\s]", text, re.M):
                found.append(_finding(f"~/{rel}", v))

    settings = [home / r for r in CLAUDE_SETTINGS] + [MANAGED_SETTINGS]
    if repo:
        settings += [Path(repo) / ".claude/settings.json", Path(repo) / ".claude/settings.local.json"]
    for p in settings:
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if data.get("apiKeyHelper"):
            found.append(_finding(str(p).replace(str(home), "~"), "apiKeyHelper"))
        for v in (data.get("env") or {}):
            if v in ENV_VARS:
                found.append(_finding(str(p).replace(str(home), "~"), f"env.{v}"))

    cfg = home / ".codex/config.toml"
    try:
        codex = tomllib.loads(cfg.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        codex = {}
    provider = codex.get("model_provider")
    if provider not in (None, "openai"):
        found.append(_finding("~/.codex/config.toml", f"model_provider={provider}", "warn"))
    if str(codex.get("forced_login_method", "")).lower() in ("api", "apikey"):
        found.append(_finding("~/.codex/config.toml", "forced_login_method=api"))
    if str(codex.get("preferred_auth_method", "")).lower() == "apikey":
        found.append(_finding("~/.codex/config.toml", "preferred_auth_method=apikey"))
    for name, prof in (codex.get("profiles") or {}).items():
        if isinstance(prof, dict) and prof.get("model_provider") not in (None, "openai"):
            found.append(_finding("~/.codex/config.toml", f"profiles.{name}.model_provider", "warn"))

    if repo:
        for name in (".env", ".envrc"):
            p = Path(repo) / name
            try:
                text = p.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            for v in ENV_VARS:
                if re.search(rf"^\s*(export\s+)?{v}=", text, re.M):
                    found.append(_finding(f"repo/{name}", v))

    if run_commands and sys.platform == "darwin":
        for v in ENV_VARS:
            try:
                r = subprocess.run(["launchctl", "getenv", v], capture_output=True, text=True, timeout=5)
            except (OSError, subprocess.SubprocessError):
                break
            if r.stdout.strip():
                found.append(_finding("launchctl", v))
    return found


def blocking(findings: list[dict]) -> list[dict]:
    return [f for f in findings if f["severity"] == "fail"]
