from __future__ import annotations

from dataclasses import dataclass, asdict
from time import time
from typing import Any


@dataclass(slots=True)
class StreamEvent:
    type: str
    payload: dict[str, Any]
    time: int = int(time() * 1000)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["time"] = int(time() * 1000)
        return data
