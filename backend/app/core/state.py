from __future__ import annotations

from typing import Any, TypedDict


class StoryState(TypedDict, total=False):
    session_id: str
    user_prompt: str
    target_words: int
    characters: list[dict[str, Any]]
    lead_paragraph: str
    outline: list[dict[str, Any]]
    drafts: list[str]
    final_story: str
    history_summary: str
    current_step: str
    is_rag_mode: bool
    reference_file_path: str | None
    reference_style_profile: str
    current_retrieved_lore: str
    humanized_story: str
