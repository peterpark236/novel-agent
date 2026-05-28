from __future__ import annotations

import json
import os
import re
from typing import Any

import httpx

from .config import load_app_config


class LLMClientError(RuntimeError):
    pass


async def call_chat_model(prompt: str, system_prompt: str = "", max_tokens: int | None = None) -> str:
    try:
        config = load_app_config()
    except FileNotFoundError as exc:
        raise LLMClientError("secrets.toml not found") from exc

    if not config.main_model.api_base or not config.main_model.api_key or not config.main_model.model:
        raise LLMClientError("main_model config is incomplete")

    payload: dict[str, Any] = {
        "model": config.main_model.model,
        "messages": [
            {"role": "system", "content": system_prompt or "你是一个擅长中文小说创作的写手。"},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.8,
    }
    if max_tokens is not None:
        payload["max_tokens"] = max(256, int(max_tokens))
    headers = {"Authorization": f"Bearer {config.main_model.api_key}"}
    timeout = httpx.Timeout(connect=30.0, read=600.0, write=60.0, pool=30.0)
    trust_env = os.getenv("NOVEL_AGENT_LLM_TRUST_ENV", "true").strip().lower() in {"1", "true", "yes", "on"}
    try:
        async with httpx.AsyncClient(timeout=timeout, trust_env=trust_env) as client:
            response = await client.post(f"{config.main_model.api_base}/chat/completions", json=payload, headers=headers)
    except httpx.TimeoutException as exc:
        raise LLMClientError("LLM request timed out; the model service did not return within 600 seconds") from exc
    except httpx.HTTPError as exc:
        raise LLMClientError(f"LLM request error: {exc}") from exc
    if response.status_code >= 400:
        raise LLMClientError(f"LLM request failed: {response.status_code} {response.text}")
    data = response.json()
    content = data["choices"][0]["message"]["content"]
    if not isinstance(content, str) or not content.strip():
        raise LLMClientError("LLM returned empty content")
    return content


def extract_json_payload(text: str) -> Any:
    cleaned = (text or "").strip()
    if not cleaned:
        raise ValueError("empty llm payload")

    fenced = re.search(r"```(?:json)?\s*(.*?)\s*```", cleaned, re.S | re.I)
    if fenced:
        cleaned = fenced.group(1).strip()

    candidates = [cleaned]
    if cleaned and cleaned[0] not in "{[":
        start_candidates = [idx for idx in [cleaned.find("{"), cleaned.find("["), cleaned.find("\n{"), cleaned.find("\n[")] if idx >= 0]
        if start_candidates:
            start = min(start_candidates)
            end = max(cleaned.rfind("}"), cleaned.rfind("]"))
            if end > start:
                candidates.insert(0, cleaned[start:end + 1])

    last_error: Exception | None = None
    for candidate in candidates:
        try:
            return json.loads(candidate)
        except Exception as exc:  # tolerant parser
            last_error = exc
    raise ValueError(f"invalid llm json payload: {last_error}")


async def call_json_model(prompt: str, system_prompt: str = "", max_tokens: int | None = None) -> Any:
    return extract_json_payload(await call_chat_model(prompt, system_prompt=system_prompt, max_tokens=max_tokens))


def build_model_payload(prompt: str, system_prompt: str = "") -> dict[str, str]:
    config = load_app_config()
    return {
        "api_base": config.main_model.api_base,
        "api_key": config.main_model.api_key,
        "model": config.main_model.model,
        "system_prompt": system_prompt,
        "prompt": prompt,
    }
