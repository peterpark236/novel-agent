from __future__ import annotations

from pathlib import Path

from ..core.config import AppConfig, load_app_config


def get_config(path: Path | None = None) -> AppConfig:
    return load_app_config(path)
