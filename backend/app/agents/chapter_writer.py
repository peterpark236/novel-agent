from __future__ import annotations

from typing import Any

from ..core.llm import call_chat_model, call_json_model
from .humanizer import humanize_zh


def _chapter_target_bounds(chapter_plan: dict) -> tuple[int, int, int]:
    target_words = int(chapter_plan.get("word_count_target") or 2500)
    min_words = max(600, int(target_words * 0.85))
    max_words = max(min_words + 200, int(target_words * 1.2))
    return target_words, min_words, max_words


def _max_tokens_for_chapter(chapter_plan: dict) -> int:
    target_words, _, max_words = _chapter_target_bounds(chapter_plan)
    return max(900, min(6000, int(max(max_words, target_words) * 1.8)))


def _legacy_trim_to_chapter_limit(text: str, chapter_plan: dict) -> str:
    _, _, max_words = _chapter_target_bounds(chapter_plan)
    hard_limit = max_words + 240
    text = text.strip()
    if len(text) <= hard_limit:
        return text
    clipped = text[:hard_limit]
    sentence_end = max(clipped.rfind(mark) for mark in ("\u3002", "\uff01", "\uff1f", "\n"))
    if sentence_end >= int(hard_limit * 0.65):
        clipped = clipped[: sentence_end + 1]
    return clipped.rstrip()


async def _legacy_enforce_chapter_length(chapter_text: str, chapter_plan: dict, title: str, history_summary: str = "") -> str:
    target_words, min_words, max_words = _chapter_target_bounds(chapter_plan)
    chapter_text = chapter_text.strip()
    if len(chapter_text) <= max_words + 240:
        return chapter_text
    prompt = f"""
请把下面这一章压缩到约 {target_words} 个中文字符，最长不要超过 {max_words} 个中文字符。
必须保留本章核心事件、人物动机、关键伏笔和结尾钩子，不要新增剧情，不要解释。

【标题】{title}
【前文摘要】{history_summary}
【本章计划】{chapter_plan}
【原章节正文】{chapter_text}
"""
    try:
        compressed = await call_chat_model(
            prompt,
            system_prompt="你是严格控制篇幅的中文小说压缩编辑。",
            max_tokens=_max_tokens_for_chapter(chapter_plan),
        )
        return _legacy_trim_to_chapter_limit(compressed, chapter_plan)
    except Exception:
        return _legacy_trim_to_chapter_limit(chapter_text, chapter_plan)


def _fallback_revised_story(chapter_text: str) -> str:
    return humanize_zh(chapter_text)


class ChapterLengthError(RuntimeError):
    pass


async def enforce_chapter_length(chapter_text: str, chapter_plan: dict, title: str, history_summary: str = "") -> str:
    target_words, _, max_words = _chapter_target_bounds(chapter_plan)
    chapter_text = chapter_text.strip()
    if len(chapter_text) <= max_words + 240:
        return chapter_text

    current = chapter_text
    for attempt in range(2):
        keep_clause = "必须保留本章核心事件、人物动机、关键伏笔和结尾钩子。"
        if attempt == 1:
            keep_clause = "必须明确保留：1. 本章承接的前文事实；2. 本章核心冲突和选择；3. 人物状态变化；4. 伏笔/悬念；5. 下一章可承接的结尾。"
        prompt = f"""
请把下面这一章压缩到约 {target_words} 个中文字符，最长不要超过 {max_words} 个中文字符。
{keep_clause}
不要新增剧情，不要解释，不要输出提纲，只输出压缩后的章节正文。

【标题】{title}
【前文摘要】{history_summary}
【本章计划】{chapter_plan}
【原章节正文】{current}
"""
        compressed = await call_chat_model(
            prompt,
            system_prompt="你是严格控制篇幅且保留因果链的中文小说压缩编辑。",
            max_tokens=_max_tokens_for_chapter(chapter_plan),
        )
        current = compressed.strip()
        if len(current) <= max_words + 240:
            return current

    raise ChapterLengthError(f"章节压缩后仍超长：{len(current)} > {max_words + 240}")


def _build_chapter_prompt(
    chapter_plan: dict,
    title: str,
    story_bible: dict | None,
    characters: list[dict] | None,
    history_summary: str,
    timeline: list[dict] | None,
    open_threads: list[dict] | None,
    reference_context: str,
) -> str:
    target_words, min_words, max_words = _chapter_target_bounds(chapter_plan)
    return f"""
硬性字数要求：本章目标约 {target_words} 个中文字符，必须控制在 {min_words} 到 {max_words} 个中文字符之间；不要超长发挥，不要把后续章节内容提前写完。

请创作《{title}》第 {chapter_plan.get("chapter", "")} 章正文。

【故事圣经】
{story_bible or {}}

【角色设定】
{characters or []}

【已发生事实摘要】
{history_summary or "无"}

【时间线】
{timeline or []}

【未收束伏笔】
{open_threads or []}

【参考文本】
{reference_context or "无"}

【本章计划】
{chapter_plan}

写作要求：
1. 必须承接前文，不要引入与设定冲突的新事实。
2. 必须围绕本章目标推进剧情、关系或代价。
3. 章节内部要有起承转合。
4. 中文自然，减少模板腔。
5. 只输出章节正文。
"""


async def build_chapter_draft(
    chapter_plan: dict,
    title: str,
    story_bible: dict | None,
    characters: list[dict] | None,
    history_summary: str,
    timeline: list[dict] | None = None,
    open_threads: list[dict] | None = None,
    reference_context: str = "",
) -> str:
    prompt = _build_chapter_prompt(
        chapter_plan=chapter_plan,
        title=title,
        story_bible=story_bible,
        characters=characters,
        history_summary=history_summary,
        timeline=timeline,
        open_threads=open_threads,
        reference_context=reference_context,
    )
    chapter_text = await call_chat_model(
        prompt,
        system_prompt="你是擅长中文中短篇小说的章节写手。",
        max_tokens=_max_tokens_for_chapter(chapter_plan),
    )
    return chapter_text.strip()
    return (await call_chat_model(prompt, system_prompt="你是擅长中文中短篇小说的章节写手。")).strip()


async def extract_chapter_facts(
    chapter_text: str,
    title: str,
    chapter_plan: dict,
    characters: list[dict] | None,
) -> dict[str, Any]:
    prompt = f"""
请从下面章节中抽取事实，供后续章节连续性使用。必须输出 JSON。

【标题】{title}
【本章计划】
{chapter_plan}

【角色设定】
{characters or []}

【章节正文】
{chapter_text}

输出格式：
{{
  "chapter_facts": ["本章新发生的关键事实"],
  "character_updates": [{{"name": "角色名", "status": "当前状态或变化"}}],
  "open_threads": ["本章留下的伏笔/未解决问题"],
  "timeline": [{{"event": "事件", "order": 1}}],
  "continuity_risks": ["可能影响后续连贯性的点"]
}}
"""
    try:
        data = await call_json_model(prompt, system_prompt="你是小说事实抽取器，只输出合法 JSON。")
        return data if isinstance(data, dict) else {}
    except Exception:
        return {
            "chapter_facts": [chapter_text[:200]],
            "character_updates": [],
            "open_threads": [],
            "timeline": [],
            "continuity_risks": [],
        }


async def update_story_memory(
    story_memory: dict[str, Any],
    chapter_no: int | None,
    chapter_plan: dict,
    chapter_text: str,
    extracted_facts: dict[str, Any],
    characters: list[dict] | None,
) -> dict[str, Any]:
    memory = {
        "character_states": dict(story_memory.get("character_states", {})) if isinstance(story_memory.get("character_states"), dict) else {},
        "timeline": list(story_memory.get("timeline", [])) if isinstance(story_memory.get("timeline"), list) else [],
        "open_threads": list(story_memory.get("open_threads", [])) if isinstance(story_memory.get("open_threads"), list) else [],
        "resolved_threads": list(story_memory.get("resolved_threads", [])) if isinstance(story_memory.get("resolved_threads"), list) else [],
        "continuity_warnings": list(story_memory.get("continuity_warnings", [])) if isinstance(story_memory.get("continuity_warnings"), list) else [],
        "chapter_summaries": list(story_memory.get("chapter_summaries", [])) if isinstance(story_memory.get("chapter_summaries"), list) else [],
    }
    prompt = f"""
请根据新章节更新小说连续性记忆表。必须输出 JSON。

【已有记忆】
{memory}

【角色设定】
{characters or []}

【章节号】{chapter_no}
【章节计划】
{chapter_plan}

【事实抽取】
{extracted_facts}

【章节正文】
{chapter_text}

输出格式：
{{
  "character_states": {{"角色名": {{"status": "当前处境", "motivation": "当前动机", "relationship_changes": ["关系变化"], "knowledge": ["已知信息"]}}}},
  "timeline": [{{"chapter": 1, "event": "事件", "cause": "原因", "effect": "后果"}}],
  "open_threads": [{{"chapter": 1, "thread": "未解决伏笔", "owner": "相关角色", "urgency": "low/medium/high"}}],
  "resolved_threads": [{{"chapter": 1, "thread": "已解决伏笔", "resolution": "如何解决"}}],
  "continuity_warnings": [{{"chapter": 1, "risk": "潜在逻辑风险", "severity": "low/medium/high"}}],
  "chapter_summaries": [{{"chapter": 1, "summary": "本章因果摘要"}}]
}}

要求：
1. 合并已有记忆，不要丢掉旧时间线和旧伏笔。
2. 角色状态要反映本章之后的变化。
3. 时间线要写明因果。
4. 只输出 JSON。
"""
    try:
        data = await call_json_model(prompt, system_prompt="你是小说连续性记忆管理员，只输出合法 JSON。")
        if isinstance(data, dict):
            return data
    except Exception:
        pass

    for fact in extracted_facts.get("chapter_facts", []) if isinstance(extracted_facts, dict) else []:
        memory["timeline"].append({"chapter": chapter_no, "event": str(fact), "cause": "", "effect": ""})
    for thread in extracted_facts.get("open_threads", []) if isinstance(extracted_facts, dict) else []:
        if str(thread) not in {str(item.get("thread", item)) for item in memory["open_threads"] if isinstance(item, dict)}:
            memory["open_threads"].append({"chapter": chapter_no, "thread": str(thread), "owner": "", "urgency": "medium"})
    memory["chapter_summaries"].append({"chapter": chapter_no, "summary": chapter_text[:240]})
    return memory


async def audit_plot_logic(
    title: str,
    story_bible: dict | None,
    characters: list[dict] | None,
    story_memory: dict[str, Any],
    story_text: str,
) -> dict[str, Any]:
    prompt = f"""
请担任“剧情逻辑审查员”，检查整篇中文小说是否存在硬逻辑错误、章节不连贯、人物动机跳变、伏笔断裂。

【标题】{title}
【故事圣经】
{story_bible or {}}

【角色设定】
{characters or []}

【连续性记忆表】
{story_memory}

【正文】
{story_text}

输出必须是 JSON：
{{
  "passed": true,
  "score": 0.0,
  "issues": [
    {{
      "severity": "low/medium/high",
      "chapter": 1,
      "type": "人物动机/时间线/因果/伏笔/设定冲突/章节承接",
      "problem": "问题描述",
      "fix": "建议修复方式"
    }}
  ],
  "global_revision_brief": "给修订编辑的总修订指令"
}}

判定标准：
1. 只要有 high 级别硬伤，passed 必须为 false。
2. 章节之间缺少因果承接，至少 medium。
3. 人物突然改变目标且没有铺垫，至少 medium。
4. 只输出 JSON。
"""
    try:
        data = await call_json_model(prompt, system_prompt="你是严格的小说剧情逻辑审查员，只输出合法 JSON。")
        if isinstance(data, dict):
            data["passed"] = bool(data.get("passed")) and not any(str(item.get("severity", "")).lower() == "high" for item in data.get("issues", []) if isinstance(item, dict))
            return data
    except Exception as exc:
        return {"passed": True, "score": 0.7, "issues": [], "global_revision_brief": f"审查失败，跳过自动返修：{type(exc).__name__}"}
    return {"passed": True, "score": 0.7, "issues": [], "global_revision_brief": ""}


async def revise_story_for_plot_logic(
    story_text: str,
    title: str,
    story_bible: dict | None,
    characters: list[dict] | None,
    story_memory: dict[str, Any],
    audit_result: dict[str, Any],
) -> str:
    if not story_text.strip():
        return story_text
    prompt = f"""
请根据剧情逻辑审查结果修订小说正文。

【标题】{title}
【故事圣经】
{story_bible or {}}

【角色设定】
{characters or []}

【连续性记忆表】
{story_memory}

【审查结果】
{audit_result}

【正文】
{story_text}

要求：
1. 优先修复 high 和 medium 级别问题。
2. 保留章节顺序和主要剧情，不要推翻重写。
3. 修补因果、过渡、人物动机、伏笔承接。
4. 只返回修订后的完整正文。
"""
    try:
        return (await call_chat_model(prompt, system_prompt="你是擅长修复剧情硬伤的小说修订编辑。")).strip()
    except Exception:
        return story_text


async def revise_chapter(
    chapter_text: str,
    title: str,
    story_bible: dict | None,
    characters: list[dict] | None,
    history_summary: str,
    chapter_plan: dict,
    continuity_feedback: dict[str, Any] | None = None,
) -> str:
    prompt = f"""
请根据连续性反馈修订下面章节，只做必要修改，不要重写成另一章。

【标题】{title}
【故事圣经】
{story_bible or {}}

【角色设定】
{characters or []}

【前文摘要】
{history_summary or "无"}

【本章计划】
{chapter_plan}

【连续性反馈】
{continuity_feedback or {}}

【章节正文】
{chapter_text}

要求：
1. 修正人物跑偏、时间线冲突、逻辑跳跃、明显回显。
2. 保留原剧情结构。
3. 只返回修订后的正文。
"""
    try:
        return (await call_chat_model(prompt, system_prompt="你是小说修订编辑。")).strip()
    except Exception:
        return _fallback_revised_story(chapter_text)


async def build_chapters(
    outline: list[dict],
    lead: str,
    characters: list[dict],
    history_summary: str = "",
    reference_lore: str = "",
    title: str = "",
    story_bible: dict | None = None,
) -> tuple[str, str]:
    chunks: list[str] = [lead]
    character_text = "\n".join(f"- {c.get('name', '')}：{c.get('background', '')} / {c.get('personality', '')}" for c in characters)

    for item in outline:
        prompt = (
            f"你是一个精通中文网文节奏的小说写手。请创作第 {item['chapter']} 章。\n\n"
            f"【角色设定】\n{character_text}\n\n"
            f"【前情提要】\n{history_summary or '无'}\n\n"
            f"【参考文本】\n{reference_lore or '无'}\n\n"
            f"【本章要求】\n{item['plot']}\n\n"
            f"【导语】\n{lead}\n\n"
            "要求：中文自然，节奏明确，尽量避免模板化表达。"
        )
        chapter_text = await call_chat_model(prompt, system_prompt="你是擅长中短篇小说创作的写手。")
        chunks.append(chapter_text.strip())
        history_summary = (history_summary + "\n" + chapter_text[:500]).strip()

    raw_story = "\n\n".join(chunks)
    return raw_story, humanize_zh(raw_story)
