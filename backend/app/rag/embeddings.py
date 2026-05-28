from __future__ import annotations

from ..clients.secrets_loader import get_config


def embedding_model_name() -> str:
    return get_config().embedding_model.model
