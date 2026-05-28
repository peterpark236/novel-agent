from __future__ import annotations

from pydantic import BaseModel, Field


class StoryInitRequest(BaseModel):
    session_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    user_prompt: str = Field(min_length=1)
    target_words: int = Field(default=12000, ge=1000, le=30000)
    is_rag_mode: bool = False
    reference_file_path: str | None = None
    reference_text: str | None = None


class CharacterUpdateRequest(BaseModel):
    session_id: str
    title: str
    characters: list[dict]


class LeadRequest(BaseModel):
    session_id: str
    title: str
    user_prompt: str | None = None
    target_words: int = Field(default=12000, ge=1000, le=30000)
    is_rag_mode: bool = False
    reference_file_path: str | None = None
    reference_text: str | None = None


class GenerateRequest(BaseModel):
    session_id: str
    title: str
    target_words: int = Field(default=12000, ge=1000, le=30000)


class RetryFailedChaptersRequest(BaseModel):
    session_id: str
    title: str


class ResumeRequest(BaseModel):
    session_id: str
    title: str
    node_name: str
    interrupt_point: str
    action: str = Field(pattern="^(accept|reject|edit)$")
    content: str | None = None


class StoryStepActionRequest(BaseModel):
    session_id: str
    title: str
    node_name: str
    interrupt_point: str
    action: str = Field(pattern="^(accept|reject|edit)$")
    content: str | None = None


class StoryResponse(BaseModel):
    session_id: str
    title: str = ""
    current_step: str
    story_plan_ready: bool = False
    story_plan: dict[str, object] = {}
    story_bible: dict[str, object] = {}
    story_memory: dict[str, object] = {}
    current_chapter_plan: dict[str, object] = {}
    outline: list[dict] = []
    characters: list[dict] = []
    lead_paragraph: str = ""
    final_story: str = ""
    humanized_story: str = ""
    reference_style_profile: str = ""
    current_retrieved_lore: str = ""
    rag_matches: list[dict[str, object]] = []
    history_summary: str = ""
    timeline: list[dict] = []
    open_threads: list[dict] = []
    chapter_facts: list[dict] = []
    continuity_warnings: list[dict] = []
    plot_audit: dict[str, object] = {}
    node_name: str = ""
    node_status: str = ""
    interrupt_point: str = ""
    node_message: str = ""
    progress: list[dict] = []
    chapter_stream: list[dict] = []
    chapter_plan_stream: list[dict] = []
    resume_payload: dict = {}
