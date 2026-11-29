"""Carga de políticas (TOML) y hash de política."""
from __future__ import annotations

import hashlib
import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

POLICY_FILES = ("profiles.toml", "routing.toml", "sensitive-ops.toml", "skills-rules.toml")
REQUIRED_PROFILE_KEYS = (
    "effort", "review", "opus", "parallel", "attempts",
    "stop_threshold", "on_unknown", "gemini", "skip_review_low_small",
)
REVIEW_MODES = ("none", "high_only", "medium_up", "all")
OPUS_MODES = ("never", "ask", "rule")
UNKNOWN_MODES = ("abort", "ask")


class PolicyError(ValueError):
    pass


def default_policy_dir() -> Path:
    env = os.environ.get("HQ_POLICY_DIR")
    if env:
        return Path(env).expanduser()
    return Path(__file__).resolve().parent.parent / "policy"


@dataclass(frozen=True)
class Policy:
    profiles: dict
    routing: dict
    sensitive: dict
    skills_rules: dict
    hash: str
    directory: Path

    def profile(self, name: str | None) -> tuple[str, dict]:
        name = (name or self.profiles.get("default", "auto")).lower()
        prof = self.profiles.get("profiles", {}).get(name)
        if prof is None:
            raise PolicyError(f"perfil desconocido: {name}")
        return name, prof

    @property
    def models(self) -> dict:
        return self.profiles.get("models", {})


def load(directory: Path | None = None) -> Policy:
    directory = Path(directory) if directory else default_policy_dir()
    h = hashlib.sha256()
    data = {}
    for name in POLICY_FILES:
        path = directory / name
        if not path.is_file():
            raise PolicyError(f"falta el archivo de política: {path}")
        raw = path.read_bytes()
        h.update(name.encode() + b"\0" + raw + b"\0")
        try:
            data[name] = tomllib.loads(raw.decode("utf-8"))
        except tomllib.TOMLDecodeError as e:
            raise PolicyError(f"{name}: TOML inválido: {e}") from e
    pol = Policy(
        profiles=data["profiles.toml"],
        routing=data["routing.toml"],
        sensitive=data["sensitive-ops.toml"],
        skills_rules=data["skills-rules.toml"],
        hash="sha256:" + h.hexdigest()[:16],
        directory=directory,
    )
    validate(pol)
    return pol


def validate(pol: Policy) -> None:
    profiles = pol.profiles.get("profiles", {})
    if not profiles:
        raise PolicyError("profiles.toml no define perfiles")
    if pol.profiles.get("default", "auto") not in profiles:
        raise PolicyError("el perfil por defecto no existe")
    for name, prof in profiles.items():
        for key in REQUIRED_PROFILE_KEYS:
            if key not in prof:
                raise PolicyError(f"perfil {name}: falta {key}")
        if set(prof["effort"]) != {"low", "medium", "high"}:
            raise PolicyError(f"perfil {name}: effort debe cubrir low, medium y high")
        if prof["review"] not in REVIEW_MODES:
            raise PolicyError(f"perfil {name}: review inválido")
        if prof["opus"] not in OPUS_MODES:
            raise PolicyError(f"perfil {name}: opus inválido")
        if prof["on_unknown"] not in UNKNOWN_MODES:
            raise PolicyError(f"perfil {name}: on_unknown inválido")
        if not 0 < int(prof["stop_threshold"]) <= 100:
            raise PolicyError(f"perfil {name}: stop_threshold fuera de rango")
    if not pol.routing.get("classes"):
        raise PolicyError("routing.toml no define clases")
