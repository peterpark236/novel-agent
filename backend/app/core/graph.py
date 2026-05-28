from __future__ import annotations

from typing import Any, TypedDict

from langgraph.graph import END, StateGraph

from ..agents.chapter_writer import (
    audit_plot_logic,
    build_chapter_draft,
    enforce_chapter_length,
    extract_chapter_facts,
    revise_chapter,
    revise_story_for_plot_logic,
    update_story_memory,
)
from ..agents.character_designer import build_characters_async
from ..agents.humanizer import humanize_zh_async
from ..agents.lead_writer import build_lead_async
from ..agents.planner import build_chapter_plan_async, build_story_plan_async
from ..agents.rag import retrieve_rag_matches
from .llm import call_chat_model


class StoryGraphState(TypedDict, total=False):
    session_id: str
    title: str
    user_prompt: str
    target_words: int
    is_rag_mode: bool
    reference_file_path: str | None
    reference_text: str
    reference_context: str
    story_plan_ready: bool
    story_plan: dict[str, Any]
    story_bible: dict[str, Any]
    story_memory: dict[str, Any]
    outline: list[dict[str, Any]]
    characters: list[dict[str, Any]]
    lead_paragraph: str
    chapter_index: int
    current_chapter_plan: dict[str, Any]
    chapter_plan_stream: list[dict[str, Any]]
    chapter_stream: list[dict[str, Any]]
    chapter_results: list[dict[str, Any]]
    chapter_validation: list[dict[str, Any]]
    draft_chapters: list[str]
    final_story: str
    reviewed_story: str
    humanized_story: str
    history_summary: str
    timeline: list[dict[str, Any]]
    open_threads: list[dict[str, Any]]
    chapter_facts: list[dict[str, Any]]
    continuity_warnings: list[dict[str, Any]]
    current_step: str
    node_name: str
    node_status: str
    interrupt_point: str
    node_message: str
    progress: list[dict[str, Any]]
    resume_after: str
    chapter_draft: str
    chapter_revision: str
    plot_audit: dict[str, Any]


async def _emit_progress(state: StoryGraphState, *, node_name: str, node_status: str, interrupt_point: str, node_message: str) -> None:
    progress = state.setdefault("progress", [])
    item = {
        "node_name": node_name,
        "node_status": node_status,
        "interrupt_point": interrupt_point,
        "node_message": node_message,
    }
    progress.append(item)
    state["node_name"] = node_name
    state["node_status"] = node_status
    state["interrupt_point"] = interrupt_point
    state["node_message"] = node_message
    state["current_step"] = node_name


async def _mark_chapter_failed(
    state: StoryGraphState,
    *,
    chapter_no: Any,
    idx: int,
    outline: list[dict[str, Any]],
    reason: str,
) -> StoryGraphState:
    state.setdefault("chapter_results", []).append({"chapter": chapter_no, "status": "failed", "reason": reason})
    state.setdefault("chapter_validation", []).append({"chapter": chapter_no, "status": "failed", "reason": reason})
    state.setdefault("continuity_warnings", []).append({"chapter": chapter_no, "reason": reason})
    await _emit_progress(
        state,
        node_name="chapter",
        node_status="failed",
        interrupt_point=f"chapter_{chapter_no}_failed",
        node_message=f"第 {chapter_no} 章生成失败：{reason}",
    )
    state["chapter_index"] = idx + 1
    state["resume_after"] = "chapter" if state["chapter_index"] < len(outline) else "review"
    return state


def _format_characters(characters: list[dict[str, Any]]) -> str:
    if not characters:
        return "无"
    return "\n".join(
        f"- {c.get('name', '')}：{c.get('background', '')} / {c.get('personality', '')} / 目标：{c.get('motivation', '')}"
        for c in characters
    )


def _summarize_history(history_summary: str, chapter_text: str) -> str:
    next_summary = (history_summary + "\n" + chapter_text[:800]).strip()
    return next_summary[-2200:]


def _trim_story_to_target(text: str, target_words: int) -> str:
    hard_limit = max(1200, int(target_words * 1.15))
    text = text.strip()
    if len(text) <= hard_limit:
        return text
    clipped = text[:hard_limit]
    chapter_end = clipped.rfind("\n\n")
    sentence_end = max(clipped.rfind(mark) for mark in ("\u3002", "\uff01", "\uff1f", "\n"))
    cut = max(chapter_end, sentence_end)
    if cut >= int(hard_limit * 0.75):
        clipped = clipped[: cut + 1]
    return clipped.rstrip()


def _chapter_echo_check(chapter_text: str) -> tuple[bool, str]:
    prompt_markers = ["你是", "请创作", "请补写", "【角色设定】", "【前情提要】", "【本章计划】", "system_prompt", "prompt"]
    hits = sum(1 for marker in prompt_markers if marker in chapter_text[:260])
    if hits >= 3:
        return False, "疑似回显提示词"
    return True, ""


def _chapter_keyword_coverage(chapter_text: str, goal: str) -> tuple[bool, str]:
    if not goal:
        return True, ""
    keywords = [token for token in __import__("re").split(r'[\s、，。！？!?；;：:\\/\-—\(\)（）]+', goal) if len(token) >= 2]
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
        goal_tokens = [token for token in __import__("re").split(r'[\s、，。！？!?；;：:\\/\-—\(\)（）]+', expected_goal) if len(token) >= 2]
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


async def plot_node(state: StoryGraphState) -> StoryGraphState:
    if state.get("story_plan") and state.get("outline"):
        await _emit_progress(state, node_name="plot", node_status="accepted", interrupt_point="plot_ready", node_message="沿用已确认剧情总纲")
        return state
    plan = await build_story_plan_async(
        state["user_prompt"],
        state.get("target_words", 12000),
        state.get("title", ""),
        state.get("reference_context", ""),
    )
    state["story_plan"] = plan
    state["story_bible"] = plan.get("story_bible", {})
    state["story_memory"] = {
        "character_states": {},
        "timeline": [],
        "open_threads": [],
        "resolved_threads": [],
        "continuity_warnings": [],
        "chapter_summaries": [],
    }
    state["outline"] = plan.get("chapter_targets", [])
    state["story_plan_ready"] = True
    await _emit_progress(state, node_name="plot", node_status="waiting_review", interrupt_point="plot_ready", node_message="剧情总纲已生成，等待确认")
    return state


async def character_node(state: StoryGraphState) -> StoryGraphState:
    if state.get("characters"):
        await _emit_progress(state, node_name="character", node_status="accepted", interrupt_point="characters_ready", node_message="沿用已确认角色")
        return state
    state["characters"] = await build_characters_async(
        state["user_prompt"],
        state.get("reference_text", ""),
        state.get("story_bible", {}),
        state.get("story_plan", {}),
    )
    await _emit_progress(state, node_name="character", node_status="waiting_review", interrupt_point="characters_ready", node_message="角色已生成，等待确认")
    return state


async def reference_node(state: StoryGraphState) -> StoryGraphState:
    reference_text = state.get("reference_text", "")
    if state.get("is_rag_mode") and reference_text:
        matched = retrieve_rag_matches(f"{state.get('title', '')}\n{state.get('user_prompt', '')}", reference_text)
        state["reference_context"] = "\n\n---\n\n".join(item.text for item in matched)
    else:
        state["reference_context"] = ""
    await _emit_progress(state, node_name="reference", node_status="waiting_review", interrupt_point="reference_ready", node_message="参考上下文已整理，等待确认")
    return state


async def lead_node(state: StoryGraphState) -> StoryGraphState:
    if state.get("lead_paragraph"):
        await _emit_progress(state, node_name="lead", node_status="accepted", interrupt_point="lead_ready", node_message="沿用已确认导语")
        return state
    state["lead_paragraph"] = await build_lead_async(
        state["user_prompt"],
        state.get("title", ""),
        state.get("story_plan", {}),
        state.get("characters", []),
        state.get("reference_context", ""),
    )
    await _emit_progress(state, node_name="lead", node_status="waiting_review", interrupt_point="lead_ready", node_message="导语已生成，等待确认")
    return state


async def chapter_node(state: StoryGraphState) -> StoryGraphState:
    state.setdefault("chapter_stream", [])
    state.setdefault("draft_chapters", [])
    state.setdefault("chapter_results", [])
    state.setdefault("chapter_validation", [])
    state.setdefault("timeline", [])
    state.setdefault("open_threads", [])
    state.setdefault("chapter_facts", [])
    state.setdefault("continuity_warnings", [])
    state.setdefault("chapter_plan_stream", [])
    state.setdefault("story_memory", {
        "character_states": {},
        "timeline": [],
        "open_threads": [],
        "resolved_threads": [],
        "continuity_warnings": [],
        "chapter_summaries": [],
    })
    state.setdefault("chapter_index", 0)
    await _emit_progress(state, node_name="chapter", node_status="streaming", interrupt_point="chapter_stream", node_message="分章正文开始生成")
    state["resume_after"] = "chapter"
    return state


async def chapter_worker(state: StoryGraphState) -> StoryGraphState:
    outline = state.get("outline", [])
    idx = state.get("chapter_index", 0)
    if idx >= len(outline):
        state["resume_after"] = "review"
        return state

    item = outline[idx]
    chapter_no = item.get("chapter", idx + 1)
    try:
        chapter_plan = await build_chapter_plan_async(
            state.get("user_prompt", ""),
            state.get("title", ""),
            state.get("story_bible", {}),
            state.get("story_memory", {}),
            outline,
            idx,
            state.get("characters", []),
            state.get("reference_context", ""),
        )
    except Exception as exc:
        return await _mark_chapter_failed(
            state,
            chapter_no=chapter_no,
            idx=idx,
            outline=outline,
            reason=f"章节计划生成失败：{exc}",
        )
    chapter_plan["chapter"] = item.get("chapter", idx + 1)
    state["current_chapter_plan"] = chapter_plan
    state.setdefault("chapter_plan_stream", []).append(chapter_plan)
    await _emit_progress(state, node_name="chapter_plan", node_status="ready", interrupt_point=f"chapter_{item.get('chapter')}_plan", node_message=f"第 {item.get('chapter')} 章计划已生成")

    reference_context = state.get("reference_context", "")
    try:
        chapter_text = await build_chapter_draft(
            chapter_plan=chapter_plan,
            title=state.get("title", ""),
            story_bible=state.get("story_bible", {}),
            characters=state.get("characters", []),
            history_summary=state.get("history_summary", ""),
            timeline=state.get("timeline", []),
            open_threads=state.get("open_threads", []),
            reference_context=reference_context,
        )
    except Exception as exc:
        return await _mark_chapter_failed(
            state,
            chapter_no=chapter_no,
            idx=idx,
            outline=outline,
            reason=f"章节正文生成失败：{exc}",
        )
    try:
        chapter_text = await enforce_chapter_length(
            chapter_text,
            chapter_plan,
            state.get("title", ""),
            state.get("history_summary", ""),
        )
    except Exception as exc:
        return await _mark_chapter_failed(
            state,
            chapter_no=chapter_no,
            idx=idx,
            outline=outline,
            reason=f"章节超长且压缩失败：{exc}",
        )
    if not chapter_text.strip():
        return await _mark_chapter_failed(
            state,
            chapter_no=chapter_no,
            idx=idx,
            outline=outline,
            reason="章节正文为空",
        )

    ok, reason = _chapter_echo_check(chapter_text)
    if not ok:
        try:
            chapter_text = await revise_chapter(chapter_text, state.get("title", ""), state.get("story_bible", {}), state.get("characters", []), state.get("history_summary", ""), chapter_plan, {"reason": reason})
        except Exception as exc:
            return await _mark_chapter_failed(
                state,
                chapter_no=chapter_no,
                idx=idx,
                outline=outline,
                reason=f"章节返修失败：{exc}",
            )
        try:
            chapter_text = await enforce_chapter_length(
                chapter_text,
                chapter_plan,
                state.get("title", ""),
                state.get("history_summary", ""),
            )
        except Exception as exc:
            return await _mark_chapter_failed(
                state,
                chapter_no=chapter_no,
                idx=idx,
                outline=outline,
                reason=f"章节返修后超长且压缩失败：{exc}",
            )

    consistency_issue = _chapter_consistency_issue(chapter_text, state.get("title", ""), state.get("history_summary", ""), item.get("goal", ""), state.get("characters", []))
    revision_note = ""
    if consistency_issue:
        revision_note = consistency_issue
        try:
            chapter_text = await revise_chapter(
                chapter_text,
                state.get("title", ""),
                state.get("story_bible", {}),
                state.get("characters", []),
                state.get("history_summary", ""),
                chapter_plan,
                {"reason": consistency_issue, "chapter_plan": chapter_plan, "history_summary": state.get("history_summary", "")},
            )
        except Exception as exc:
            state.setdefault("continuity_warnings", []).append({"chapter": chapter_no, "reason": f"章节自动返修失败：{exc}"})
        try:
            chapter_text = await enforce_chapter_length(
                chapter_text,
                chapter_plan,
                state.get("title", ""),
                state.get("history_summary", ""),
            )
        except Exception as exc:
            return await _mark_chapter_failed(
                state,
                chapter_no=chapter_no,
                idx=idx,
                outline=outline,
                reason=f"章节自动返修后超长且压缩失败：{exc}",
            )
        consistency_issue = _chapter_consistency_issue(chapter_text, state.get("title", ""), state.get("history_summary", ""), item.get("goal", ""), state.get("characters", []))

    if consistency_issue:
        state["chapter_results"].append({"chapter": item.get("chapter"), "status": "failed", "reason": consistency_issue})
        state["chapter_validation"].append({"chapter": item.get("chapter"), "status": "failed", "reason": consistency_issue})
        state["continuity_warnings"].append({"chapter": item.get("chapter"), "reason": consistency_issue})
        await _emit_progress(state, node_name="chapter", node_status="failed", interrupt_point=f"chapter_{item.get('chapter')}_failed", node_message=f"第 {item.get('chapter')} 章一致性校验未通过：{consistency_issue}")
        state["chapter_index"] = idx + 1
        state["resume_after"] = "chapter" if state["chapter_index"] < len(outline) else "review"
        return state

    try:
        chapter_text = await enforce_chapter_length(
            chapter_text.strip(),
            chapter_plan,
            state.get("title", ""),
            state.get("history_summary", ""),
        )
    except Exception as exc:
        return await _mark_chapter_failed(
            state,
            chapter_no=chapter_no,
            idx=idx,
            outline=outline,
            reason=f"章节入库前超长且压缩失败：{exc}",
        )
    state["draft_chapters"].append(chapter_text)
    state["chapter_stream"].append({"chapter": item.get("chapter"), "content": chapter_text})
    facts = await extract_chapter_facts(chapter_text, state.get("title", ""), chapter_plan, state.get("characters", []))
    state["chapter_facts"].append({"chapter": item.get("chapter"), **facts})
    if facts.get("chapter_facts"):
        state["timeline"].extend({"chapter": item.get("chapter"), "event": fact} for fact in facts.get("chapter_facts", []))
    if facts.get("open_threads"):
        existing_threads = state.get("open_threads", [])
        seen = {str(item.get("text", item)) for item in existing_threads if isinstance(item, dict)}
        next_threads = list(existing_threads)
        for thread in facts.get("open_threads", []):
            thread_text = str(thread)
            if thread_text not in seen:
                next_threads.append({"chapter": item.get("chapter"), "text": thread_text})
                seen.add(thread_text)
        state["open_threads"] = next_threads
    if facts.get("continuity_risks"):
        state["continuity_warnings"].extend({"chapter": item.get("chapter"), "reason": warn} for warn in facts.get("continuity_risks", []))
    state["history_summary"] = _summarize_history(state.get("history_summary", ""), chapter_text)
    try:
        state["story_memory"] = await update_story_memory(
            state.get("story_memory", {}),
            item.get("chapter"),
            chapter_plan,
            chapter_text,
            facts if isinstance(facts, dict) else {},
            state.get("characters", []),
        )
    except Exception as exc:
        state.setdefault("continuity_warnings", []).append({"chapter": chapter_no, "reason": f"故事记忆更新失败：{exc}"})
    state["chapter_results"].append({"chapter": item.get("chapter"), "status": "completed", "word_count": len(chapter_text), "target_words": item.get("word_count_target", 0), "revision_note": revision_note})
    state["chapter_validation"].append({"chapter": item.get("chapter"), "status": "completed", "word_count": len(chapter_text), "target_words": item.get("word_count_target", 0), "prompt_echo": False, "revision_note": revision_note})
    await _emit_progress(state, node_name="chapter", node_status="streaming", interrupt_point=f"chapter_{item.get('chapter')}_done", node_message=f"第 {item.get('chapter')} 章已生成")
    state["chapter_index"] = idx + 1
    state["resume_after"] = "chapter" if state["chapter_index"] < len(outline) else "review"
    return state


async def plot_audit_node(state: StoryGraphState) -> StoryGraphState:
    story_text = "\n\n".join(state.get("draft_chapters", []))
    if not story_text.strip():
        state["plot_audit"] = {"passed": False, "issues": ["没有可审查的章节正文"]}
        await _emit_progress(
            state,
            node_name="plot_audit",
            node_status="partial",
            interrupt_point="plot_audit_skipped",
            node_message="剧情审查跳过：没有可审查的章节正文",
        )
        return state
    try:
        audit = await audit_plot_logic(
            state.get("title", ""),
            state.get("story_bible", {}),
            state.get("characters", []),
            state.get("story_memory", {}),
            story_text,
        )
    except Exception as exc:
        audit = {"passed": False, "issues": [f"剧情审查失败：{exc}"]}
    state["plot_audit"] = audit
    if not audit.get("passed", True):
        try:
            state["reviewed_story"] = await revise_story_for_plot_logic(
                story_text,
                state.get("title", ""),
                state.get("story_bible", {}),
                state.get("characters", []),
                state.get("story_memory", {}),
                audit,
            )
            state["draft_chapters"] = [state["reviewed_story"]]
            state["chapter_plan_stream"] = state.get("chapter_plan_stream", [])
        except Exception as exc:
            state.setdefault("continuity_warnings", []).append({"chapter": None, "reason": f"剧情返修失败：{exc}"})
            state["reviewed_story"] = story_text
        state["reviewed_story"] = _trim_story_to_target(state.get("reviewed_story", story_text), state.get("target_words", 12000))
        state["draft_chapters"] = [state["reviewed_story"]]
    await _emit_progress(
        state,
        node_name="plot_audit",
        node_status="completed" if audit.get("passed", True) else "needs_revision",
        interrupt_point="plot_audit_done",
        node_message="剧情审查完成" if audit.get("passed", True) else "剧情审查发现问题，已触发返修",
    )
    return state


async def review_node(state: StoryGraphState) -> StoryGraphState:
    chapter_text = "\n\n".join(state.get("draft_chapters", []))
    if not chapter_text.strip():
        state["reviewed_story"] = ""
    else:
        review_prompt = f"""
请审阅下面小说正文，做轻量修订。

【故事圣经】
{state.get("story_bible", {})}

【角色设定】
{_format_characters(state.get("characters", []))}

【前情提要】
{state.get("history_summary", "") or "无"}

【未收束伏笔】
{state.get("open_threads", [])}

【正文】
{chapter_text}

要求：
1. 保留原意，不要大改结构。
2. 修正明显生硬、重复、逻辑断裂。
3. 只输出修订后的正文。
"""
        try:
            state["reviewed_story"] = (await call_chat_model(review_prompt, system_prompt="你是小说审稿人。", max_tokens=max(1200, min(12000, int(state.get("target_words", 12000) * 0.9))))).strip()
        except Exception as exc:
            state.setdefault("continuity_warnings", []).append({"chapter": None, "reason": f"整稿审阅失败：{exc}"})
            state["reviewed_story"] = chapter_text
        state["reviewed_story"] = _trim_story_to_target(state.get("reviewed_story", chapter_text), state.get("target_words", 12000))
    await _emit_progress(state, node_name="review", node_status="waiting_review", interrupt_point="review_ready", node_message="审阅完成，等待最终修订")
    state["resume_after"] = "humanizer"
    return state


async def humanizer_node(state: StoryGraphState) -> StoryGraphState:
    reviewed_story = state.get("reviewed_story") or "\n\n".join(state.get("draft_chapters", []))
    try:
        state["humanized_story"] = await humanize_zh_async(reviewed_story, state.get("story_bible", {}), state.get("characters", []))
    except Exception as exc:
        state.setdefault("continuity_warnings", []).append({"chapter": None, "reason": f"人味润色失败：{exc}"})
        state["humanized_story"] = reviewed_story
    state["humanized_story"] = _trim_story_to_target(state.get("humanized_story", reviewed_story), state.get("target_words", 12000))
    state["final_story"] = state["humanized_story"]
    await _emit_progress(state, node_name="humanizer", node_status="completed", interrupt_point="story_done", node_message="小说生成完成")
    state["resume_after"] = "humanizer"
    return state


def build_story_graph():
    graph = StateGraph(StoryGraphState)
    graph.add_node("plot", plot_node)
    graph.add_node("character", character_node)
    graph.add_node("reference", reference_node)
    graph.add_node("lead", lead_node)
    graph.add_node("chapter", chapter_node)
    graph.add_node("chapter_worker", chapter_worker)
    graph.add_node("review", review_node)
    graph.add_node("plot_auditor", plot_audit_node)
    graph.add_node("humanizer", humanizer_node)
    graph.add_edge("plot", "character")
    graph.add_edge("character", "reference")
    graph.add_edge("reference", "lead")
    graph.add_edge("lead", "chapter")
    graph.add_edge("chapter", "chapter_worker")
    graph.add_conditional_edges(
        "chapter_worker",
        lambda state: "review" if state.get("resume_after") == "review" else "chapter",
        {"chapter": "chapter", "review": "review"},
    )
    graph.add_edge("review", "plot_auditor")
    graph.add_edge("plot_auditor", "humanizer")
    graph.add_edge("humanizer", END)
    graph.set_entry_point("plot")
    return graph
