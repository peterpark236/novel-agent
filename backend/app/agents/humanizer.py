from __future__ import annotations


from ..core.llm import call_chat_model


REPLACEMENTS = {
    "此外，": "",
    "然而，": "",
    "不仅仅是": "不是",
    "——": "，",
    "—": "，",
    "非常重要的": "重要的",
    "至关重要的": "关键的",
    "展示了": "说明了",
    "显著地": "明显地",
}


async def humanize_zh_async(text: str, story_bible: dict | None = None, characters: list[dict] | None = None) -> str:
    if not text.strip():
        return text
    prompt = f"""
请对下面的中文小说正文做最终自然化修订。

【故事圣经】
{story_bible or {}}

【角色设定】
{characters or []}

【正文】
{text}

要求：
1. 保留原剧情和章节顺序。
2. 修复明显生硬、重复、AI 腔表达。
3. 顺手修正轻微逻辑跳跃，但不要重写成另一个故事。
4. 保持角色口吻一致。
5. 只返回修订后的小说正文。
"""
    try:
        return (await call_chat_model(prompt, system_prompt="你是中文小说终审编辑。")).strip()
    except Exception:
        return humanize_zh(text)


def humanize_zh(text: str) -> str:
    for old, new in REPLACEMENTS.items():
        text = text.replace(old, new)
    return "\n".join(line.strip() for line in text.strip().splitlines())
