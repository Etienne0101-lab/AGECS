"""Configuration: TOML file (tomllib) + environment overrides.

Environment names mirror MCA-X where they overlap (MCA_X_BACKEND_URL,
MCA_X_API_KEY, MCA_X_API_KEYS, MCA_X_DEV_MODE, LLAMACPP_BASE_URL,
MCA_X_LLM_BASE_URL, ...) so an operator can point AGECS at the same
backend / local llama.cpp server with no new variables to learn.

Fail-closed auth parsing matches MCA-X: MCA_X_API_KEYS entries are
``key:role:tenant`` with role in reader|writer|admin and keys of at
least 12 characters. Network endpoints default to empty = air-gapped.
"""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .clock import Clock, FixedClock, SystemClock

ROLES = ("reader", "writer", "admin")


class ConfigError(Exception):
    pass


def _truthy(v) -> bool:
    return str(v or "").lower() in ("1", "true", "yes", "on")


def parse_api_keys(raw: str) -> dict:
    """Parse MCA_X_API_KEYS='key:role:tenant,...' -> {key: (role, tenant)}."""
    keys: dict = {}
    for entry in (raw or "").split(","):
        entry = entry.strip()
        if not entry:
            continue
        parts = entry.split(":")
        if len(parts) != 3 or not parts[0]:
            raise ConfigError(
                "MCA_X_API_KEYS entries must be 'key:role:tenant' "
                f"(roles: {'|'.join(ROLES)}); got a malformed entry")
        if parts[1] not in ROLES:
            raise ConfigError(f"MCA_X_API_KEYS role must be one of {ROLES}, got '{parts[1]}'")
        if len(parts[0]) < 12:
            raise ConfigError("MCA_X_API_KEYS keys must be at least 12 characters")
        keys[parts[0]] = (parts[1], parts[2])
    return keys


@dataclass(slots=True)
class Config:
    root: Path
    tenant_id: str = "default"
    deterministic: bool = False
    # Opt-in network (empty = air-gapped default).
    backend_url: str = ""          # MCA_X_BACKEND_URL
    backend_api_key: str = ""      # MCA_X_API_KEY
    llm_base_url: str = ""         # LLAMACPP_BASE_URL or MCA_X_LLM_BASE_URL
    llm_api_key: str = ""          # LLAMACPP_API_KEY or MCA_X_LLM_API_KEY
    llm_model: str = ""            # AGECS_LLM_MODEL / MCA_X_LLM_MODEL
    llamacpp_bin: str = ""         # AGECS_LLAMACPP_BIN (subprocess adapter)
    llamacpp_gguf: str = ""        # AGECS_LLAMACPP_GGUF
    # Inspection server.
    host: str = "127.0.0.1"
    port: int = 8765
    allow_writes: bool = False
    dev_mode: bool = False         # MCA_X_DEV_MODE=1 explicit override
    api_keys: dict = field(default_factory=dict)
    # Deterministic policy constants (not model outputs).
    support_threshold: float = 0.5
    mmr_lambda: float = 0.7
    top_k: int = 8

    @property
    def db_path(self) -> Path:
        return self.root / "agecs.db"

    @property
    def grammars_dir(self) -> Path:
        return self.root / "grammars"

    def clock(self) -> Clock:
        return FixedClock() if self.deterministic else SystemClock()

    @property
    def network_configured(self) -> bool:
        return bool(self.backend_url or self.llm_base_url)


def load_config(root, deterministic: bool = False, env=None, **overrides) -> Config:
    """Load <root>/config.toml if present, then apply env, then overrides."""
    root = Path(root)
    env = os.environ if env is None else env
    values: dict = {"root": root, "deterministic": deterministic}

    toml_path = root / "config.toml"
    if toml_path.is_file():
        try:
            with toml_path.open("rb") as fh:
                data = tomllib.load(fh)
        except (OSError, tomllib.TOMLDecodeError) as e:
            raise ConfigError(f"cannot parse {toml_path}: {e}") from e
        section = data.get("agecs", data)
        allowed = {f for f in Config.__dataclass_fields__} - {"root", "api_keys"}
        for k, v in section.items():
            if k in allowed:
                values[k] = v

    env_map = {
        "backend_url": ("MCA_X_BACKEND_URL", "AGECS_BACKEND_URL"),
        "backend_api_key": ("MCA_X_API_KEY", "AGECS_BACKEND_API_KEY"),
        "llm_base_url": ("LLAMACPP_BASE_URL", "MCA_X_LLM_BASE_URL", "AGECS_LLM_BASE_URL"),
        "llm_api_key": ("LLAMACPP_API_KEY", "MCA_X_LLM_API_KEY", "AGECS_LLM_API_KEY"),
        "llm_model": ("AGECS_LLM_MODEL", "MCA_X_LLM_MODEL"),
        "llamacpp_bin": ("AGECS_LLAMACPP_BIN",),
        "llamacpp_gguf": ("AGECS_LLAMACPP_GGUF",),
        "tenant_id": ("MCA_X_TENANT", "AGECS_TENANT"),
        "host": ("AGECS_HOST",),
    }
    for field_name, names in env_map.items():
        for name in names:
            if env.get(name):
                values[field_name] = env[name]
                break
    if env.get("AGECS_PORT"):
        try:
            values["port"] = int(env["AGECS_PORT"])
        except ValueError as e:
            raise ConfigError(f"AGECS_PORT is not an integer: {e}") from e
    if _truthy(env.get("MCA_X_DEV_MODE")):
        values["dev_mode"] = True
    values["api_keys"] = parse_api_keys(env.get("MCA_X_API_KEYS", ""))
    values.update({k: v for k, v in overrides.items() if v is not None})
    cfg = Config(**values)
    cfg.backend_url = cfg.backend_url.rstrip("/")
    cfg.llm_base_url = cfg.llm_base_url.rstrip("/")
    if not (1 <= cfg.port <= 65535):
        raise ConfigError("port must be 1..65535")
    return cfg
