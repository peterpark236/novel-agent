from __future__ import annotations

import re
from typing import Any

from ..core.llm import call_json_model


def _extract_keywords(text: str, limit: int = 6) -> list[str]:
    tokens = re.findall(r'[\u4e00-\u9fff]{2,4}', text)
    seen: list[str] = []
    for token in tokens:
        if token not in seen and token not in {'故事', '小说', '角色', '剧情', '人物', '参考文本'}:
            seen.append(token)
        if len(seen) >= limit:
            break
    return seen or ['雨夜', '旧城', '秘密', '重逢', '选择']


def _fallback_characters(user_prompt: str, reference_text: str = '') -> list[dict]:
    source = reference_text.strip() or user_prompt.strip()
    keywords = _extract_keywords(source)
    base_names = ['林澈', '许棠', '陆沉', '周遥', '沈知夏', '顾言', '江予安']
    roles = ['主角', '重要配角', '对手', '盟友', '关键线索人', '情感牵引者', '观察者']
    chars: list[dict] = []
    for idx in range(3):
        name = base_names[idx]
        keyword = keywords[idx % len(keywords)]
        role = roles[idx]
        if idx == 0:
            bg = f'与“{keyword}”相关的核心人物，直接推动主线展开。'
            personality = '克制、敏感、执行力强'
        elif idx == 1:
            bg = f'围绕“{keyword}”形成情感与利益冲突，是故事中的重要牵引者。'
            personality = '理性、细腻、嘴硬心软'
        else:
            bg = f'和“{keyword}”有关的反向力量，会制造压力和转折。'
            personality = '强势、警觉、善于布局'
        chars.append({'name': name, 'role': role, 'background': bg, 'personality': personality})
    return chars


def _normalize_characters(data: Any, user_prompt: str, reference_text: str = '') -> list[dict]:
    raw = data.get("characters") if isinstance(data, dict) else data
    if not isinstance(raw, list) or not raw:
        return _fallback_characters(user_prompt, reference_text)
    characters: list[dict[str, Any]] = []
    for index, item in enumerate(raw[:8], start=1):
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or f"角色{index}").strip()
        if not name:
            name = f"角色{index}"
        characters.append(
            {
                "name": name,
                "role": str(item.get("role") or ("主角" if index == 1 else "重要角色")),
                "background": str(item.get("background") or item.get("backstory") or ""),
                "personality": str(item.get("personality") or ""),
                "motivation": str(item.get("motivation") or item.get("goal") or ""),
                "secret": str(item.get("secret") or ""),
                "arc": str(item.get("arc") or item.get("growth") or ""),
                "relationship": item.get("relationship") if isinstance(item.get("relationship"), dict) else {},
                "voice": str(item.get("voice") or ""),
                "continuity_notes": item.get("continuity_notes") if isinstance(item.get("continuity_notes"), list) else [],
            }
        )
    return characters or _fallback_characters(user_prompt, reference_text)


async def build_characters_async(user_prompt: str, reference_text: str = '', story_bible: dict | None = None, story_plan: dict | None = None) -> list[dict]:
    prompt = f"""
请担任“人物设定师”。基于小说设定生成角色卡，必须服务于后续章节连续性。

【用户创意】
{user_prompt}

【故事圣经】
{story_bible or {}}

【章节计划】
{story_plan or {}}

【参考文本】
{reference_text[:5000] if reference_text else "无"}

输出必须是 JSON，不要 Markdown，不要解释：
{{
  "characters": [
    {{
      "name": "姓名",
      "role": "主角/重要配角/对手/线索人物",
      "background": "背景，含过去经历",
      "personality": "性格，不要空泛",
      "motivation": "当前最想要什么",
      "secret": "隐瞒的信息或矛盾",
      "arc": "从开篇到结局的变化",
      "relationship": {{"其他角色名": "关系和矛盾"}},
      "voice": "说话风格",
      "continuity_notes": ["写作中必须保持一致的事实"]
    }}
  ]
}}

要求：
1. 生成 3-6 个角色。
2. 不要固定姓名，不要模板化。
3. 每个角色必须有清晰动机和会制造剧情推进的矛盾。
4. 角色关系要能支撑章节之间的因果。
"""
    try:
        data = await call_json_model(prompt, system_prompt="你是专业中文小说人物设定师，只输出合法 JSON。")
        return _normalize_characters(data, user_prompt, reference_text)
    except Exception:
        return _fallback_characters(user_prompt, reference_text)


def build_characters(user_prompt: str, reference_text: str = '') -> list[dict]:
    return _fallback_characters(user_prompt, reference_text)
