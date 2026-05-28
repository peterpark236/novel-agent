from __future__ import annotations

from pathlib import Path

import aiosqlite
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

PROJECT_DIR = Path(__file__).resolve().parents[3]
CHECKPOINT_PATH = PROJECT_DIR / "backend" / "novel_agent_checkpoints.sqlite"


def _patch_aiosqlite_connection() -> None:
    if hasattr(aiosqlite.Connection, "is_alive"):
        return

    def is_alive(self: aiosqlite.Connection) -> bool:
        return True

    aiosqlite.Connection.is_alive = is_alive  # type: ignore[attr-defined]


def get_checkpoint_saver() -> AsyncSqliteSaver:
    _patch_aiosqlite_connection()
    CHECKPOINT_PATH.parent.mkdir(parents=True, exist_ok=True)
    return AsyncSqliteSaver.from_conn_string(str(CHECKPOINT_PATH))
