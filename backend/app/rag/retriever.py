from __future__ import annotations

from pathlib import Path

from ..core.config import load_app_config
from ..core.llm import call_chat_model


async def retrieve_reference_lore(reference_text: str, query: str) -> str:
    if not reference_text.strip():
        return ""

    config = load_app_config()
    prompt = (
        "请从参考小说中提取与当前剧情最相关的片段，只返回简洁的参考段落，不要解释。\n\n"
        f"【当前剧情】\n{query}\n\n"
        f"【参考小说】\n{reference_text[:8000]}"
    )
    return await call_chat_model(prompt, system_prompt="你是小说检索助手。")
