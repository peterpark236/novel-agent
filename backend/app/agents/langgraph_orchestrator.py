from __future__ import annotations

from typing import Any

from ..core.events import StreamEvent
from ..core.llm import build_model_payload
from ..core.state import StoryState
from ..rag.retriever import retrieve_reference_lore
from .chapter_writer import build_chapters
from .character_designer import build_characters
from .humanizer import humanize_zh
from .lead_writer import build_lead
from .planner import build_outline


class StoryOrchestrator:
    def __init__(self) -> None:
        self.sessions: dict[str, StoryState] = {}

    def _response(self, state: StoryState) -> StoryState:
        return state

    async def init_story(self, session_id: str, user_prompt: str, target_words: int, is_rag_mode: bool = False, reference_file_path: str | None = None) -> StoryState:
        state: StoryState = {
            "session_id": session_id,
            "user_prompt": user_prompt,
            "target_words": target_words,
            "is_rag_mode": is_rag_mode,
            "reference_file_path": reference_file_path,
            "outline": build_outline(user_prompt, target_words),
            "characters": build_characters(user_prompt),
            "lead_paragraph": "",
            "drafts": [],
            "final_story": "",
            "history_summary": "",
            "current_step": "outline_ready",
            "reference_style_profile": "",
            "current_retrieved_lore": "",
            "humanized_story": "",
        }
        self.sessions[session_id] = state
        return self._response(state)

    async def generate_lead(self, session_id: str) -> StoryState:
        state = self.sessions[session_id]
        payload = build_model_payload(prompt=f"生成小说导语：{state['user_prompt']}", system_prompt="你是中文网文导语写手。")
        _ = payload
        state["lead_paragraph"] = humanize_zh(await build_lead_async(state["user_prompt"]))
        state["current_step"] = "lead_ready"
        return self._response(state)

    async def generate_story(self, session_id: str) -> StoryState:
        state = self.sessions[session_id]
        lead = state.get("lead_paragraph") or await build_lead_async(state["user_prompt"])
        reference_lore = ""
        if state.get("is_rag_mode") and state.get("reference_file_path"):
            reference_text = Path(state["reference_file_path"]).read_text(encoding="utf-8", errors="ignore")
            reference_lore = await retrieve_reference_lore(reference_text, state["user_prompt"])
            state["current_retrieved_lore"] = reference_lore
        raw_story, humanized_story = await build_chapters(
            state["outline"],
            lead,
            state["characters"],
            state.get("history_summary", ""),
            reference_lore,
        )
        state["drafts"] = [raw_story]
        state["final_story"] = raw_story
        state["humanized_story"] = humanized_story
        state["current_step"] = "story_ready"
        return self._response(state)

    def update_characters(self, session_id: str, characters: list[dict[str, Any]]) -> StoryState:
        state = self.sessions[session_id]
        state["characters"] = characters
        state["current_step"] = "characters_updated"
        return self._response(state)

    def get_state(self, session_id: str) -> StoryState:
        return self.sessions[session_id]

    def events_for_session(self, session_id: str) -> list[dict[str, Any]]:
        state = self.sessions[session_id]
        return [
            StreamEvent(type="agent_status", payload={"agent": "Orchestrator", "status": state["current_step"]}).to_dict(),
            StreamEvent(type="story_chunk_delta", payload={"content": state.get("humanized_story", state.get("final_story", ""))}).to_dict(),
        ]


async def build_lead_async(prompt: str) -> str:
    from .lead_writer import build_lead

    return build_lead(prompt)
