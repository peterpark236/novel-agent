from __future__ import annotations


from ..core.llm import call_chat_model


async def build_lead_async(user_prompt: str, title: str = "", story_plan: dict | None = None, characters: list[dict] | None = None, reference_context: str = "") -> str:
    prompt = f"""
请为一篇中文中短篇小说写导语/开篇钩子。

【标题】{title or "未命名"}
【用户创意】
{user_prompt}

【故事计划】
{story_plan or {}}

【角色】
{characters or []}

【参考文本】
{reference_context or "无"}

要求：
1. 120-260 字。
2. 要有画面、悬念和人物处境。
3. 不要解释创作意图。
4. 不要使用“故事开始于”“这是一个关于”等元叙述。
5. 只返回导语正文。
"""
    try:
        return (await call_chat_model(prompt, system_prompt="你是擅长中文小说开篇钩子的写手。")).strip()
    except Exception:
        return build_lead(user_prompt)


def build_lead(user_prompt: str) -> str:
    return f"那天的变化来得很快，快到{user_prompt}里所有人的判断都失了准头。"
