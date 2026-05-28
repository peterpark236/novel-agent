from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import tomllib


ROOT_DIR = Path(__file__).resolve().parents[4]
DEFAULT_SECRETS_PATHS = [
    ROOT_DIR / "backend" / "secrets.toml",
    ROOT_DIR / "secrets.toml",
    Path.cwd() / "secrets.toml",
]


@dataclass(slots=True)
class ModelConfig:
    api_base: str
    api_key: str
    model: str


@dataclass(slots=True)
class AppConfig:
    main_model: ModelConfig
    embedding_model: ModelConfig
    qwen_embedding_model: ModelConfig


@dataclass(slots=True)
class ModelMessage:
    role: str
    content: str


def _load_section(data: dict[str, Any], key: str) -> ModelConfig:
    section = data.get(key)
    if not isinstance(section, dict):
        raise ValueError(f"Missing TOML section: {key}")
    return ModelConfig(
        api_base=str(section.get("api_base", "")),
        api_key=str(section.get("api_key", "")),
        model=str(section.get("model", "")),
    )


def load_app_config(path: Path | None = None) -> AppConfig:
    candidates = [path] if path else DEFAULT_SECRETS_PATHS
    for config_path in candidates:
        if config_path and config_path.exists():
            with config_path.open("rb") as f:
                data = tomllib.load(f)
            return AppConfig(
                main_model=_load_section(data, "DeepSeek-V4"),
                embedding_model=_load_section(data, "embedding"),
                qwen_embedding_model=_load_section(data, "Qwen3"),
            )
    raise FileNotFoundError(f"secrets.toml not found in any of: {', '.join(str(p) for p in candidates if p)}")
