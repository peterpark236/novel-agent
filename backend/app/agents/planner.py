from __future__ import annotations

from typing import Any


from ..core.llm import call_json_model


def _coerce_chapter_count(target_words: int) -> int:
    return max(4, min(10, target_words // 3000))


def _rebalance_chapter_targets(chapter_targets: list[dict[str, Any]], target_words: int) -> list[dict[str, Any]]:
    if not chapter_targets:
        return chapter_targets
    fallback_count = len(chapter_targets)
    base_target = max(900, target_words // fallback_count)
    weights: list[float] = []
    for index in range(fallback_count):
        if index == 0:
            weights.append(1.05)
        elif index == fallback_count - 1:
            weights.append(0.9)
        else:
            weights.append(1.0)
    total_weight = sum(weights) or float(fallback_count)
    remaining = target_words
    for index, item in enumerate(chapter_targets):
        if index == fallback_count - 1:
            next_target = max(700, remaining)
        else:
            next_target = max(700, round(target_words * weights[index] / total_weight))
            remaining -= next_target
        item["chapter"] = index + 1
        item["word_count_target"] = min(max(next_target, 700), max(base_target + 800, 1200))
    drift = target_words - sum(int(item.get("word_count_target", 0)) for item in chapter_targets)
    if chapter_targets:
        chapter_targets[-1]["word_count_target"] = max(700, int(chapter_targets[-1]["word_count_target"]) + drift)
    return chapter_targets


def _fallback_story_plan(user_prompt: str, target_words: int, title: str = "") -> dict:
    chapter_count = _coerce_chapter_count(target_words)
    base_target = max(900, target_words // chapter_count)
    core_premise = user_prompt or title or "等待补充剧情"
    arc = [
        "开局建立人物与冲突",
        "中段推进关系与代价",
        "后段放大矛盾并收束结局",
    ]
    chapter_targets = []
    for idx in range(1, chapter_count + 1):
        if idx == 1:
            phase = "开篇"
            goal = f"围绕“{core_premise}”建立主角、初始环境和核心矛盾，快速吸引读者，并埋下第一个行动动机。"
            summary = "交代世界/人物/矛盾，制造明确钩子。"
            multiplier = 1.1
        elif idx == chapter_count:
            phase = "收束"
            goal = f"围绕“{core_premise}”完成主要冲突收束、情绪回落与结局铺垫，给读者明确的结束感。"
            summary = "收束冲突、回收伏笔、完成情绪落点。"
            multiplier = 0.9
        else:
            phase = "推进"
            if idx <= chapter_count // 2:
                goal = f"围绕“{core_premise}”推进人物关系发展，制造新的阻碍、误会或选择，并推动主角靠近核心目标。"
                summary = "推进人物关系与目标冲突，增加阻力。"
            else:
                goal = f"围绕“{core_premise}”升级冲突并推进关键转折，明确代价、变化与后续局势。"
                summary = "升级矛盾、触发转折、明确代价。"
            multiplier = 1.0
        chapter_targets.append(
            {
                "chapter": idx,
                "phase": phase,
                "goal": goal,
                "summary": summary,
                "beat": f"第 {idx} 章节奏重点：{summary}",
                "word_count_target": int(base_target * multiplier),
            }
        )
    chapter_targets = _rebalance_chapter_targets(chapter_targets, target_words)
    return {
        "title": title,
        "core_premise": core_premise,
        "chapter_count": chapter_count,
        "target_words": target_words,
        "overall_arc": arc,
        "chapter_targets": chapter_targets,
        "story_bible": {
            "genre": "中短篇小说",
            "theme": "选择与代价",
            "world_rules": [],
            "tone": "中文网文，节奏明确",
            "continuity_rules": ["主要角色动机必须前后一致", "章节之间必须承接上一章已发生事实"],
        },
    }


def _normalize_plan(data: Any, user_prompt: str, target_words: int, title: str = "") -> dict:
    if not isinstance(data, dict):
        raise ValueError("story plan must be a JSON object")
    fallback = _fallback_story_plan(user_prompt, target_words, title)
    chapter_count = _coerce_chapter_count(target_words)
    chapter_targets = data.get("chapter_targets") or data.get("outline") or []
    if not isinstance(chapter_targets, list) or not chapter_targets:
        chapter_targets = fallback["chapter_targets"]
    chapter_targets = chapter_targets[:chapter_count]
    normalized_targets: list[dict[str, Any]] = []
    base_target = max(900, target_words // max(1, len(chapter_targets)))
    for index, item in enumerate(chapter_targets, start=1):
        item = item if isinstance(item, dict) else {"goal": str(item)}
        normalized_targets.append(
            {
                "chapter": int(item.get("chapter") or index),
                "phase": str(item.get("phase") or ("开篇" if index == 1 else "收束" if index == len(chapter_targets) else "推进")),
                "goal": str(item.get("goal") or item.get("plot") or item.get("summary") or fallback["chapter_targets"][min(index - 1, len(fallback["chapter_targets"]) - 1)]["goal"]),
                "summary": str(item.get("summary") or item.get("beat") or ""),
                "beat": str(item.get("beat") or item.get("turning_point") or ""),
                "must_include": item.get("must_include") if isinstance(item.get("must_include"), list) else [],
                "avoid": item.get("avoid") if isinstance(item.get("avoid"), list) else [],
                "word_count_target": int(base_target),
            }
        )
    normalized_targets = _rebalance_chapter_targets(normalized_targets, target_words)
    return {
        "title": str(data.get("title") or title),
        "core_premise": str(data.get("core_premise") or data.get("premise") or user_prompt or title),
        "chapter_count": len(normalized_targets),
        "target_words": target_words,
        "overall_arc": data.get("overall_arc") if isinstance(data.get("overall_arc"), list) else fallback["overall_arc"],
        "story_bible": data.get("story_bible") if isinstance(data.get("story_bible"), dict) else fallback["story_bible"],
        "chapter_targets": normalized_targets,
    }


async def build_story_plan_async(user_prompt: str, target_words: int, title: str = "", reference_context: str = "") -> dict:
    chapter_count = _coerce_chapter_count(target_words)
    prompt = f"""
请担任“小说总策划”。根据用户创意生成一份可直接用于逐章创作的中短篇小说蓝图。

【标题】{title or "未命名"}
【用户创意】
{user_prompt}

【目标字数】{target_words}
【建议章节数】{chapter_count}
【参考文本/风格素材】
{reference_context or "无"}

输出必须是 JSON，不要 Markdown，不要解释。结构如下：
{{
  "title": "小说标题",
  "core_premise": "一句话核心设定",
  "overall_arc": ["起", "承", "转", "合"],
  "story_bible": {{
    "genre": "题材",
    "theme": "主题",
    "tone": "叙事风格",
    "world_rules": ["世界/现实规则"],
    "continuity_rules": ["写作时必须遵守的连续性规则"],
    "ending_direction": "结局方向"
  }},
  "chapter_targets": [
    {{
      "chapter": 1,
      "phase": "开篇/推进/转折/收束",
      "goal": "本章具体剧情目标，必须承接前后文",
      "summary": "本章摘要",
      "beat": "本章情绪和节奏重点",
      "must_include": ["必须出现的事实/伏笔"],
      "avoid": ["本章不能做的事"],
      "word_count_target": 3000
    }}
  ]
}}

要求：
1. 章节之间必须有清晰因果，不要每章像独立短文。
2. 每章目标必须具体到人物行动、冲突、选择和后果。
3. 不要制造无法解释的巧合。
4. chapter_targets 数量尽量等于建议章节数。
"""
    try:
        data = await call_json_model(prompt, system_prompt="你是严谨的中文小说总策划，只输出合法 JSON。")
        return _normalize_plan(data, user_prompt, target_words, title)
    except Exception:
        return _fallback_story_plan(user_prompt, target_words, title)


async def build_chapter_plan_async(
    user_prompt: str,
    title: str,
    story_bible: dict[str, Any],
    story_memory: dict[str, Any],
    outline: list[dict[str, Any]],
    chapter_index: int,
    current_characters: list[dict[str, Any]] | None = None,
    reference_context: str = "",
) -> dict:
    chapter = outline[chapter_index] if 0 <= chapter_index < len(outline) else {}
    prompt = f"""
请为《{title or "未命名"}》生成当前章节的详细计划，只输出 JSON。

【用户创意】
{user_prompt}

【故事圣经】
{story_bible}

【连续性记忆表】
{story_memory}

【当前章节索引】
{chapter_index + 1}

【章节骨架】
{chapter}

【全部章节骨架】
{outline}

【角色】
{current_characters or []}

【参考文本】
{reference_context or "无"}

输出格式：
{{
  "chapter": 1,
  "phase": "开篇/推进/转折/收束",
  "goal": "当前章节要完成的具体剧情动作",
  "summary": "一句话摘要",
  "beat": "节奏与情绪重点",
  "must_include": ["本章必须出现的事实"],
  "avoid": ["本章不能出现的错误"],
  "word_count_target": 2500,
  "continuity_focus": ["需要特别承接的前文事实"],
  "foreshadowing": ["本章埋下的新伏笔"]
}}

要求：
1. 详细计划必须承接前文记忆，不要像独立短文。
2. 要明确当前章的因果目标。
3. 如果上一章留下伏笔，这一章必须有所回应。
4. 只输出 JSON。
"""
    fallback = outline[chapter_index] if 0 <= chapter_index < len(outline) else {}
    try:
        from ..core.llm import call_json_model

        data = await call_json_model(prompt, system_prompt="你是小说章节策划，只输出合法 JSON。")
        if isinstance(data, dict):
            data.setdefault("chapter", fallback.get("chapter", chapter_index + 1))
            data.setdefault("phase", fallback.get("phase", "推进"))
            data.setdefault("goal", fallback.get("goal", ""))
            data.setdefault("summary", fallback.get("summary", ""))
            data.setdefault("beat", fallback.get("beat", ""))
            data.setdefault("must_include", fallback.get("must_include", []))
            data.setdefault("avoid", fallback.get("avoid", []))
            data.setdefault("word_count_target", fallback.get("word_count_target", 0))
            data.setdefault("continuity_focus", [])
            data.setdefault("foreshadowing", [])
            data["chapter"] = fallback.get("chapter", chapter_index + 1)
            data["phase"] = data.get("phase") or fallback.get("phase", "推进")
            data["goal"] = data.get("goal") or fallback.get("goal", "")
            data["summary"] = data.get("summary") or fallback.get("summary", "")
            data["beat"] = data.get("beat") or fallback.get("beat", "")
            data["must_include"] = data.get("must_include") if isinstance(data.get("must_include"), list) else fallback.get("must_include", [])
            data["avoid"] = data.get("avoid") if isinstance(data.get("avoid"), list) else fallback.get("avoid", [])
            data["word_count_target"] = data.get("word_count_target") or fallback.get("word_count_target", 0)
            data["continuity_focus"] = data.get("continuity_focus") if isinstance(data.get("continuity_focus"), list) else []
            data["foreshadowing"] = data.get("foreshadowing") if isinstance(data.get("foreshadowing"), list) else []
            return data
    except Exception:
        pass
    return {
        "chapter": fallback.get("chapter", chapter_index + 1),
        "phase": fallback.get("phase", "推进"),
        "goal": fallback.get("goal", "根据前文推进当前章节"),
        "summary": fallback.get("summary", "承接前文并推动剧情"),
        "beat": fallback.get("beat", ""),
        "must_include": fallback.get("must_include", []),
        "avoid": fallback.get("avoid", []),
        "word_count_target": fallback.get("word_count_target", 0),
        "continuity_focus": [],
        "foreshadowing": [],
    }


def build_story_plan(user_prompt: str, target_words: int, title: str = "") -> dict:
    return _fallback_story_plan(user_prompt, target_words, title)


def build_outline(user_prompt: str, target_words: int) -> list[dict]:
    return build_story_plan(user_prompt, target_words).get("chapter_targets", [])
