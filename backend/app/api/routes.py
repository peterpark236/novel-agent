from __future__ import annotations

import json
import logging
import re
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from ..agents.chapter_writer import build_chapter_draft, revise_chapter
from ..agents.character_designer import build_characters_async
from ..agents.lead_writer import build_lead_async
from ..agents.planner import build_story_plan_async
from ..agents.planner import _normalize_plan
from ..agents.humanizer import humanize_zh_async
from ..core.checkpoint import get_checkpoint_saver
from ..core.graph import build_story_graph
from ..schemas import CharacterUpdateRequest, GenerateRequest, LeadRequest, ResumeRequest, RetryFailedChaptersRequest, StoryInitRequest, StoryResponse, StoryStepActionRequest
from ..agents.rag import format_rag_context, retrieve_rag_context, retrieve_rag_matches


router = APIRouter(prefix="/api/story", tags=["story"])
logger = logging.getLogger(__name__)
sessions: dict[str, dict[str, Any]] = {}
GRAPH_APP = None
CHECKPOINT_CONTEXT = None
CHECKPOINT_SAVER = None


def _ensure_state(session_id: str) -> dict[str, Any]:
    if session_id in sessions:
        return sessions[session_id]
    raise HTTPException(status_code=404, detail="session not found")


def _persist(session_id: str, state: dict[str, Any]) -> StoryResponse:
    sessions[session_id] = state
    return StoryResponse(**state)


def _normalize_story_text(text: str) -> str:
    if not text:
        return text
    text = text.replace("\r", "")
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r'([“”])\n+([“”])', r"\1\2", text)
    text = re.sub(r'([。！？!?])\n+([“”])', r"\1\n\2", text)
    text = re.sub(r"\n+(?=[，。！？!?])", "", text)
    return text.strip()


async def _get_graph_app():
    global CHECKPOINT_CONTEXT, CHECKPOINT_SAVER, GRAPH_APP
    if GRAPH_APP is not None:
        return GRAPH_APP
    CHECKPOINT_CONTEXT = get_checkpoint_saver()
    CHECKPOINT_SAVER = await CHECKPOINT_CONTEXT.__aenter__()
    graph = build_story_graph()
    GRAPH_APP = graph.compile(checkpointer=CHECKPOINT_SAVER)
    return GRAPH_APP


def _load_session_state(session_id: str) -> dict[str, Any]:
    return sessions.get(session_id, {})


def _update_session_state(session_id: str, state: dict[str, Any]) -> None:
    sessions[session_id] = state


def _build_initial_state(
    *,
    session_id: str,
    title: str,
    user_prompt: str,
    target_words: int = 12000,
    is_rag_mode: bool = False,
    reference_file_path: str | None = None,
    reference_text: str = "",
) -> dict[str, Any]:
    reference_context = format_rag_context(retrieve_rag_context(user_prompt, reference_text)) if is_rag_mode else ""
    return {
        "session_id": session_id,
        "title": title,
        "user_prompt": user_prompt,
        "target_words": target_words,
        "is_rag_mode": is_rag_mode,
        "reference_file_path": reference_file_path,
        "reference_text": reference_text,
        "reference_context": reference_context,
        "rag_context": reference_context,
        "rag_matches": [{"text": item.text, "purpose": item.purpose, "score": item.score} for item in retrieve_rag_matches(user_prompt, reference_text)] if is_rag_mode else [],
        "story_plan_ready": False,
        "story_plan": {},
        "story_bible": {},
        "story_memory": {
            "character_states": {},
            "timeline": [],
            "open_threads": [],
            "resolved_threads": [],
            "continuity_warnings": [],
            "chapter_summaries": [],
        },
        "current_chapter_plan": {},
        "outline": [],
        "characters": [],
        "lead_paragraph": "",
        "final_story": "",
        "humanized_story": "",
        "current_step": "plot",
        "node_name": "plot",
        "node_status": "waiting_review",
        "interrupt_point": "plot_ready",
        "node_message": "等待生成剧情总纲",
        "progress": [{"node_name": "plot", "node_status": "waiting_review", "interrupt_point": "plot_ready", "node_message": "等待生成剧情总纲"}],
        "chapter_stream": [],
        "chapter_plan_stream": [],
        "chapter_results": [],
        "chapter_validation": [],
        "draft_chapters": [],
        "story_text": "",
        "history_summary": "",
        "timeline": [],
        "open_threads": [],
        "chapter_facts": [],
        "continuity_warnings": [],
        "plot_audit": {},
    }


def _state_from_lead_request(payload: LeadRequest) -> dict[str, Any]:
    state = sessions.get(payload.session_id)
    if state is not None:
        return state
    if not payload.user_prompt:
        raise HTTPException(status_code=404, detail="session not found")
    reference_text = payload.reference_text or ""
    if not reference_text and payload.reference_file_path:
        reference_text = Path(payload.reference_file_path).read_text(encoding="utf-8", errors="ignore")
    state = _build_initial_state(
        session_id=payload.session_id,
        title=payload.title,
        user_prompt=payload.user_prompt,
        target_words=payload.target_words,
        is_rag_mode=payload.is_rag_mode,
        reference_file_path=payload.reference_file_path,
        reference_text=reference_text,
    )
    sessions[payload.session_id] = state
    return state


def _get_story_response_state(state: dict[str, Any]) -> dict[str, Any]:
    payload = dict(state)
    payload.setdefault("story_plan_ready", bool(payload.get("story_plan")))
    payload.setdefault("story_plan", payload.get("story_plan", {}))
    payload.setdefault("story_bible", payload.get("story_bible", {}))
    payload.setdefault("story_memory", payload.get("story_memory", {}))
    payload.setdefault("current_chapter_plan", payload.get("current_chapter_plan", {}))
    payload.setdefault("outline", payload.get("outline", []))
    payload.setdefault("characters", payload.get("characters", []))
    payload.setdefault("lead_paragraph", payload.get("lead_paragraph", ""))
    payload.setdefault("final_story", payload.get("final_story", ""))
    payload.setdefault("humanized_story", payload.get("humanized_story", ""))
    payload.setdefault("reference_style_profile", payload.get("reference_style_profile", ""))
    payload.setdefault("current_retrieved_lore", payload.get("current_retrieved_lore", payload.get("reference_context", "")))
    payload.setdefault("rag_matches", payload.get("rag_matches", []))
    payload.setdefault("history_summary", payload.get("history_summary", ""))
    payload.setdefault("timeline", payload.get("timeline", []))
    payload.setdefault("open_threads", payload.get("open_threads", []))
    payload.setdefault("chapter_facts", payload.get("chapter_facts", []))
    payload.setdefault("continuity_warnings", payload.get("continuity_warnings", []))
    payload.setdefault("plot_audit", payload.get("plot_audit", {}))
    payload.setdefault("node_name", payload.get("node_name", ""))
    payload.setdefault("node_status", payload.get("node_status", ""))
    payload.setdefault("interrupt_point", payload.get("interrupt_point", ""))
    payload.setdefault("node_message", payload.get("node_message", ""))
    payload.setdefault("progress", payload.get("progress", []))
    payload.setdefault("chapter_stream", payload.get("chapter_stream", []))
    payload.setdefault("chapter_plan_stream", payload.get("chapter_plan_stream", []))
    payload.setdefault("resume_payload", payload.get("resume_payload", {}))
    payload.setdefault("current_step", payload.get("current_step", "plot"))
    payload.setdefault("title", payload.get("title", ""))
    return payload


def _append_progress(state: dict[str, Any], node_name: str, node_status: str, interrupt_point: str, node_message: str) -> None:
    state.setdefault("progress", []).append(
        {
            "node_name": node_name,
            "node_status": node_status,
            "interrupt_point": interrupt_point,
            "node_message": node_message,
        }
    )
    state["node_name"] = node_name
    state["node_status"] = node_status
    state["interrupt_point"] = interrupt_point
    state["node_message"] = node_message
    state["current_step"] = node_name


def _chapter_echo_check(chapter_text: str) -> tuple[bool, str]:
    prompt_markers = ["你是", "请创作", "请补写", "【角色设定】", "【前情提要】", "【本章计划】", "system_prompt", "prompt"]
    hits = sum(1 for marker in prompt_markers if marker in chapter_text[:260])
    if hits >= 3:
        return False, "疑似回显提示词"
    return True, ""


def _chapter_keyword_coverage(chapter_text: str, goal: str) -> tuple[bool, str]:
    if not goal:
        return True, ""
    keywords = [token for token in re.split(r'[\s、，。！？!?；;：:\\/\-—\(\)（）]+', goal) if len(token) >= 2]
    if not keywords:
        return True, ""
    matched = sum(1 for keyword in keywords[:10] if keyword in chapter_text)
    if matched == 0 and len(chapter_text) < 180:
        return False, "章节目标覆盖度偏低"
    return True, ""


def _chapter_character_consistency(chapter_text: str, characters: list[dict[str, Any]]) -> tuple[bool, str]:
    if not characters:
        return True, ""
    names = [str(item.get("name", "")).strip() for item in characters if str(item.get("name", "")).strip()]
    mention_names = [name for name in names if name in chapter_text]
    if names and len(mention_names) == 0 and len(chapter_text) >= 700:
        return False, "主要角色名字未出现，可能存在人物跑偏"
    return True, ""


def _chapter_progression_check(chapter_text: str, previous_summary: str, expected_goal: str = "") -> tuple[bool, str]:
    if len(chapter_text) < 180:
        return False, "章节内容过短，推进不足"
    if previous_summary and len(previous_summary) > 30:
        overlap = len(set(previous_summary[:220]) & set(chapter_text[:220]))
        if overlap < 2:
            return False, "与前文摘要相似度过低"
    if expected_goal:
        goal_tokens = [token for token in re.split(r'[\s、，。！？!?；;：:\\/\-—\(\)（）]+', expected_goal) if len(token) >= 2]
        if goal_tokens and not any(token in chapter_text for token in goal_tokens[:5]) and len(chapter_text) < 260:
            return False, "章节推进痕迹不足"
    return True, ""


def _chapter_consistency_issue(
    chapter_text: str,
    expected_title: str,
    previous_summary: str,
    expected_goal: str = "",
    characters: list[dict[str, Any]] | None = None,
) -> str:
    if expected_goal and len(chapter_text) < 180:
        return "章节内容过短，可能不完整"
    if expected_title and expected_title not in chapter_text and len(chapter_text) < 260:
        return "章节内容过短，可能不完整"
    ok, reason = _chapter_keyword_coverage(chapter_text, expected_goal)
    if not ok:
        return reason
    if characters:
        ok, reason = _chapter_character_consistency(chapter_text, characters)
        if not ok:
            return reason
    ok, reason = _chapter_progression_check(chapter_text, previous_summary, expected_goal)
    if not ok:
        return reason
    return ""


def _safe_story_plan(user_prompt: str, target_words: int, title: str, reference_context: str = "") -> dict[str, Any]:
    from ..agents.planner import build_story_plan

    plan = build_story_plan(user_prompt, target_words, title)
    plan["story_bible"] = plan.get("story_bible", {})
    if reference_context:
        plan["story_bible"]["reference_context"] = reference_context
    return plan


def _normalize_existing_story_plan(state: dict[str, Any]) -> None:
    plan = state.get("story_plan")
    if not isinstance(plan, dict) or not plan.get("chapter_targets"):
        return
    normalized = _normalize_plan(plan, state.get("user_prompt", ""), int(state.get("target_words", 12000)), state.get("title", ""))
    state["story_plan"] = normalized
    state["story_bible"] = normalized.get("story_bible", state.get("story_bible", {}))
    state["outline"] = normalized.get("chapter_targets", [])


@router.get("/debug_state")
def debug_state(session_id: str) -> dict[str, Any]:
    state = _ensure_state(session_id)
    return state


@router.post("/init", response_model=StoryResponse)
async def init_story(payload: StoryInitRequest) -> StoryResponse:
    reference_text = payload.reference_text or ""
    if not reference_text and payload.reference_file_path:
        reference_text = Path(payload.reference_file_path).read_text(encoding="utf-8", errors="ignore")
    reference_context = format_rag_context(retrieve_rag_context(payload.user_prompt, reference_text)) if payload.is_rag_mode else ""
    state = {
        "session_id": payload.session_id,
        "title": payload.title,
        "user_prompt": payload.user_prompt,
        "target_words": payload.target_words,
        "is_rag_mode": payload.is_rag_mode,
        "reference_file_path": payload.reference_file_path,
        "reference_text": reference_text,
        "reference_context": reference_context,
        "rag_context": reference_context,
        "rag_matches": [{"text": item.text, "purpose": item.purpose, "score": item.score} for item in retrieve_rag_matches(payload.user_prompt, reference_text)] if payload.is_rag_mode else [],
        "story_plan_ready": False,
        "story_plan": {},
        "story_bible": {},
        "story_memory": {
            "character_states": {},
            "timeline": [],
            "open_threads": [],
            "resolved_threads": [],
            "continuity_warnings": [],
            "chapter_summaries": [],
        },
        "current_chapter_plan": {},
        "outline": [],
        "characters": [],
        "lead_paragraph": "",
        "final_story": "",
        "humanized_story": "",
        "current_step": "plot",
        "node_name": "plot",
        "node_status": "waiting_review",
        "interrupt_point": "plot_ready",
        "node_message": "等待生成剧情总纲",
        "progress": [{"node_name": "plot", "node_status": "waiting_review", "interrupt_point": "plot_ready", "node_message": "等待生成剧情总纲"}],
        "chapter_stream": [],
        "chapter_plan_stream": [],
        "chapter_results": [],
        "chapter_validation": [],
        "draft_chapters": [],
        "story_text": "",
        "history_summary": "",
        "timeline": [],
        "open_threads": [],
        "chapter_facts": [],
        "continuity_warnings": [],
        "plot_audit": {},
    }
    _update_session_state(payload.session_id, state)
    return StoryResponse(**_get_story_response_state(state))


@router.post("/step_action", response_model=StoryResponse)
async def step_action(payload: StoryStepActionRequest) -> StoryResponse:
    state = _ensure_state(payload.session_id)
    state["resume_payload"] = {"node_name": payload.node_name, "interrupt_point": payload.interrupt_point, "action": payload.action, "content": payload.content, "title": payload.title}
    if payload.action == "edit" and payload.content:
        if payload.node_name == "plot":
            state["user_prompt"] = payload.content
            state["story_plan"] = _safe_story_plan(payload.content, state.get("target_words", 12000), state.get("title", ""), state.get("reference_context", ""))
            state["outline"] = state["story_plan"].get("chapter_targets", [])
        elif payload.node_name == "character":
            state["characters"] = payload.content
        elif payload.node_name == "lead":
            state["lead_paragraph"] = payload.content
    if payload.action == "reject":
        state["node_status"] = "rejected"
        state["node_message"] = f"{payload.node_name} 已拒绝"
    if payload.action == "accept":
        state["node_status"] = "accepted"
        state["node_message"] = f"{payload.node_name} 已确认"
    _update_session_state(payload.session_id, state)
    return StoryResponse(**_get_story_response_state(state))


@router.post("/resume", response_model=StoryResponse)
async def resume_story(payload: ResumeRequest) -> StoryResponse:
    state = _ensure_state(payload.session_id)
    state["title"] = payload.title
    state["resume_payload"] = payload.model_dump()
    action = payload.action
    if payload.node_name == "plot":
        if action == "edit" and payload.content:
            state["user_prompt"] = payload.content
            state["story_plan"] = _safe_story_plan(payload.content, state.get("target_words", 12000), payload.title, state.get("reference_context", ""))
            state["outline"] = state["story_plan"].get("chapter_targets", [])
        elif action == "reject":
            state["node_status"] = "rejected"
            state["node_message"] = "剧情已拒绝"
        else:
            state["node_status"] = "accepted"
            state["node_message"] = "剧情已确认"
            state["interrupt_point"] = "plot_ready"
    elif payload.node_name == "character":
        if action == "edit" and payload.content:
            state["characters"] = payload.content
        elif action == "reject":
            state["node_status"] = "rejected"
            state["node_message"] = "角色已拒绝"
        else:
            state["node_status"] = "accepted"
            state["node_message"] = "角色已确认"
            state["interrupt_point"] = "characters_ready"
    elif payload.node_name == "lead":
        if action == "edit" and payload.content:
            state["lead_paragraph"] = payload.content
            state["node_status"] = "edited"
            state["node_message"] = "导语已编辑"
        elif action == "reject":
            state["node_status"] = "rejected"
            state["node_message"] = "导语已拒绝"
        else:
            if payload.content:
                state["lead_paragraph"] = payload.content
            _append_progress(state, "chapter", "ready", "chapter_ready", "导语已确认，可以开始生成小说")
    _update_session_state(payload.session_id, state)
    return StoryResponse(**_get_story_response_state(state))


@router.post("/generate_characters", response_model=StoryResponse)
async def generate_characters(payload: LeadRequest) -> StoryResponse:
    state = _state_from_lead_request(payload)
    state["title"] = payload.title
    if payload.user_prompt:
        state["user_prompt"] = payload.user_prompt
    state["target_words"] = payload.target_words
    plan = state.get("story_plan", {})
    state["characters"] = await build_characters_async(state.get("user_prompt", ""), state.get("reference_text", ""), plan.get("story_bible", {}), plan)
    state["node_name"] = "character"
    state["node_status"] = "waiting_review"
    state["interrupt_point"] = "characters_ready"
    state["node_message"] = "角色已生成，等待确认"
    _append_progress(state, "character", "waiting_review", "characters_ready", "角色已生成，等待确认")
    _update_session_state(payload.session_id, state)
    return StoryResponse(**_get_story_response_state(state))


@router.post("/update_characters", response_model=StoryResponse)
async def update_characters(payload: CharacterUpdateRequest) -> StoryResponse:
    state = _ensure_state(payload.session_id)
    state["title"] = payload.title
    state["characters"] = payload.characters
    _update_session_state(payload.session_id, state)
    return StoryResponse(**_get_story_response_state(state))


@router.post("/generate_lead", response_model=StoryResponse)
async def generate_lead(payload: LeadRequest) -> StoryResponse:
    state = _state_from_lead_request(payload)
    state["title"] = payload.title
    if payload.user_prompt:
        state["user_prompt"] = payload.user_prompt
    state["target_words"] = payload.target_words
    plan = state.get("story_plan", {})
    state["lead_paragraph"] = await build_lead_async(state.get("user_prompt", ""), payload.title, plan, state.get("characters", []), state.get("reference_context", ""))
    state["node_name"] = "lead"
    state["node_status"] = "waiting_review"
    state["interrupt_point"] = "lead_ready"
    state["node_message"] = "导语已生成，等待确认"
    _append_progress(state, "lead", "waiting_review", "lead_ready", "导语已生成，等待确认")
    _update_session_state(payload.session_id, state)
    return StoryResponse(**_get_story_response_state(state))


@router.post("/generate", response_model=StoryResponse)
async def generate_story(payload: GenerateRequest) -> StoryResponse:
    state = _ensure_state(payload.session_id)
    logger.info("story generation started: session_id=%s title=%s target_words=%s", payload.session_id, payload.title, payload.target_words)
    state["target_words"] = payload.target_words
    state["title"] = payload.title
    _normalize_existing_story_plan(state)
    state["chapter_stream"] = []
    state["current_chapter_plan"] = {}
    state["chapter_plan_stream"] = []
    state["draft_chapters"] = []
    state["chapter_results"] = []
    state["chapter_validation"] = []
    state["plot_audit"] = {}
    state["current_step"] = "chapter"
    state["node_name"] = "chapter"
    state["node_status"] = "streaming"
    state["interrupt_point"] = "chapter_stream"
    state["node_message"] = "分章正文开始生成"
    _append_progress(state, "chapter", "streaming", "chapter_stream", "开始生成小说")
    if state.get("is_rag_mode") and state.get("reference_text"):
        matched_chunks = retrieve_rag_matches(f"{state.get('user_prompt', '')}\n{state.get('title', '')}\n{state.get('lead_paragraph', '')}", state.get("reference_text", ""))
        state["rag_matches"] = [{"text": item.text, "purpose": item.purpose, "score": item.score} for item in matched_chunks]
        state["reference_context"] = format_rag_context([item.text for item in matched_chunks])
    _update_session_state(payload.session_id, state)
    graph_app = await _get_graph_app()
    graph_input = {
        **state,
        "chapter_index": 0,
        "chapter_stream": [],
        "chapter_plan_stream": [],
        "draft_chapters": [],
        "chapter_results": [],
        "chapter_validation": [],
        "timeline": state.get("timeline", []),
        "open_threads": state.get("open_threads", []),
        "chapter_facts": [],
        "continuity_warnings": state.get("continuity_warnings", []),
        "story_memory": state.get("story_memory", {
            "character_states": {},
            "timeline": [],
            "open_threads": [],
            "resolved_threads": [],
            "continuity_warnings": [],
            "chapter_summaries": [],
        }),
        "plot_audit": {},
        "history_summary": "",
    }
    chapter_count = max(1, len(graph_input.get("outline", [])))
    recursion_limit = max(50, chapter_count * 4 + 12)
    config = {
        "configurable": {"thread_id": f"{payload.session_id}:generate:{len(state.get('progress', []))}"},
        "recursion_limit": recursion_limit,
    }
    final_state = graph_input
    try:
        async for graph_state in graph_app.astream(graph_input, config=config, stream_mode="values"):
            if not isinstance(graph_state, dict):
                continue
            final_state = graph_state
            _update_session_state(payload.session_id, {**state, **graph_state})
    except Exception as exc:
        logger.exception("story generation interrupted: session_id=%s", payload.session_id)
        final_state = sessions.get(payload.session_id, final_state)
        final_state.setdefault("chapter_results", [])
        final_state.setdefault("chapter_validation", [])
        final_state.setdefault("continuity_warnings", []).append({"chapter": None, "reason": f"生成流程中断：{exc}"})
        _append_progress(final_state, "chapter", "partial", "story_partial", f"生成流程中断，已保留当前结果：{exc}")
    state = {**state, **final_state}
    state["story_text"] = "\n\n".join(f"第{chunk.get('chapter')}章\n{chunk.get('content', '')}" for chunk in state.get("chapter_stream", []))
    _update_session_state(payload.session_id, state)
    return StoryResponse(**_get_story_response_state(state))


@router.post("/retry_failed_chapters", response_model=StoryResponse)
async def retry_failed_chapters(payload: RetryFailedChaptersRequest) -> StoryResponse:
    state = _ensure_state(payload.session_id)
    state["title"] = payload.title
    story_plan = state.get("story_plan") or await build_story_plan_async(state.get("user_prompt", ""), state.get("target_words", 12000), state.get("title", ""), state.get("reference_context", ""))
    state["story_plan"] = story_plan
    outline = story_plan.get("chapter_targets", [])
    failed_numbers = {item.get("chapter") for item in state.get("chapter_results", []) if item.get("status") != "completed"}
    if not failed_numbers:
        return StoryResponse(**_get_story_response_state(state))

    revised_chunks: list[dict[str, Any]] = []
    revised_results: list[dict[str, Any]] = []
    revised_validation: list[dict[str, Any]] = []
    previous_summary = state.get("history_summary", "")
    for chapter_no in sorted(n for n in failed_numbers if n is not None):
        item = next((chapter for chapter in outline if chapter.get("chapter") == chapter_no), None)
        if not item:
            continue
        chapter_plan = {
            "chapter": item.get("chapter"),
            "phase": item.get("phase"),
            "goal": item.get("goal"),
            "summary": item.get("summary"),
            "beat": item.get("beat"),
            "must_include": item.get("must_include", []),
            "avoid": item.get("avoid", []),
            "word_count_target": item.get("word_count_target"),
        }
        chapter_text = await build_chapter_draft(
            chapter_plan=chapter_plan,
            title=state["title"],
            story_bible=story_plan.get("story_bible", {}),
            characters=state.get("characters", []),
            history_summary=previous_summary,
            timeline=state.get("timeline", []),
            open_threads=state.get("open_threads", []),
            reference_context=state.get("reference_context", ""),
        )
        chapter_text = _normalize_story_text(chapter_text.strip())
        chapter_text = await revise_chapter(chapter_text, state["title"], story_plan.get("story_bible", {}), state.get("characters", []), previous_summary, chapter_plan, {"reason": "补写失败章节"})
        consistency_issue = _chapter_consistency_issue(chapter_text, state["title"], previous_summary, chapter_plan.get("goal", ""), state.get("characters", []))
        if consistency_issue:
            revised_results.append({"chapter": chapter_no, "status": "failed", "reason": consistency_issue})
            revised_validation.append({"chapter": chapter_no, "status": "failed", "reason": consistency_issue})
            continue
        revised_chunks.append({"chapter": chapter_no, "content": chapter_text})
        revised_results.append({"chapter": chapter_no, "status": "completed", "word_count": len(chapter_text), "target_words": item.get("word_count_target", 0)})
        revised_validation.append({"chapter": chapter_no, "status": "completed", "word_count": len(chapter_text), "target_words": item.get("word_count_target", 0), "prompt_echo": False})
    revised_chunks.sort(key=lambda item: item.get("chapter") or 0)
    revised_results.sort(key=lambda item: item.get("chapter") or 0)
    revised_validation.sort(key=lambda item: item.get("chapter") or 0)
    state["chapter_stream"] = revised_chunks
    state["chapter_results"] = revised_results
    state["chapter_validation"] = revised_validation
    state["draft_chapters"] = [chunk.get("content", "") for chunk in revised_chunks if chunk.get("content")]
    state["reviewed_story"] = "\n\n".join(state["draft_chapters"])
    state["humanized_story"] = await humanize_zh_async(state["reviewed_story"], story_plan.get("story_bible", {}), state.get("characters", []))
    state["final_story"] = state["humanized_story"]
    completed_count = sum(1 for item in revised_results if item.get("status") == "completed")
    state["node_name"] = "humanizer"
    state["node_status"] = "completed" if completed_count == len(revised_results) and revised_results else "partial"
    state["interrupt_point"] = "story_done" if state["node_status"] == "completed" else "story_partial"
    state["node_message"] = f"失败章节补写完成（{completed_count}/{len(revised_results)} 章）"
    _append_progress(state, "humanizer", state["node_status"], state["interrupt_point"], state["node_message"])
    _update_session_state(payload.session_id, state)
    return StoryResponse(**_get_story_response_state(state))


@router.get("/stream")
def stream_story(session_id: str):
    def event_stream():
        emitted: set[str] = set()

        def emit(event_type: str, payload: Any) -> str:
            return json.dumps({"type": event_type, "payload": payload}, ensure_ascii=False)

        def yield_once(key: str, event_type: str, payload: Any):
            if key in emitted or payload in ({}, [], None, ""):
                return
            emitted.add(key)
            yield f"data: {emit(event_type, payload)}\n\n"

        deadline = time.monotonic() + 600
        while time.monotonic() < deadline:
            state = sessions.get(session_id, {})
            if state.get("story_plan"):
                yield from yield_once("story_plan", "story_plan", state.get("story_plan"))
            if state.get("characters"):
                yield from yield_once("characters", "characters", state.get("characters"))
            if state.get("current_chapter_plan"):
                yield from yield_once(f"chapter_plan:{len(state.get('chapter_plan_stream', []))}:{state.get('current_chapter_plan', {}).get('chapter', '')}", "chapter_plan", state.get("current_chapter_plan"))
            if state.get("chapter_plan_stream"):
                yield from yield_once(f"chapter_plan_stream:{len(state.get('chapter_plan_stream', []))}", "chapter_plan_stream", state.get("chapter_plan_stream"))
            if state.get("chapter_validation"):
                yield from yield_once(f"chapter_validation:{len(state.get('chapter_validation', []))}", "chapter_validation", state.get("chapter_validation"))
            if state.get("chapter_results"):
                yield from yield_once(f"chapter_results:{len(state.get('chapter_results', []))}", "chapter_results", state.get("chapter_results"))
            if state.get("story_memory"):
                yield from yield_once(f"story_memory:{len(state.get('story_memory', {}).get('chapter_summaries', []))}", "story_memory", state.get("story_memory"))
            if state.get("plot_audit"):
                yield from yield_once("plot_audit", "plot_audit", state.get("plot_audit"))

            for index, item in enumerate(state.get("progress", [])):
                yield from yield_once(f"node_state:{index}:{item.get('node_name', '')}:{item.get('interrupt_point', '')}", "node_state", item)

            latest_chunks: dict[Any, dict[str, Any]] = {}
            for chunk in state.get("chapter_stream", []):
                latest_chunks[chunk.get("chapter")] = chunk
            for chapter_no in sorted(latest_chunks.keys()):
                yield from yield_once(f"chapter_chunk:{chapter_no}", "chapter_chunk", latest_chunks[chapter_no])

            yield from yield_once(f"agent_status:{state.get('current_step', '')}:{state.get('node_status', '')}", "agent_status", {"status": state.get("current_step", "")})
            if state.get("humanized_story") or state.get("final_story"):
                yield from yield_once("story_chunk_delta", "story_chunk_delta", {"content": state.get("humanized_story", state.get("final_story", ""))})
            if state.get("interrupt_point") == "story_done":
                break
            time.sleep(1)

    return StreamingResponse(event_stream(), media_type="text/event-stream")
