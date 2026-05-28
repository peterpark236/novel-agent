from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass
class RagMatch:
    text: str
    score: float
    purpose: str


def split_rag_text(text: str, chunk_size: int = 260, overlap: int = 60) -> list[str]:
    cleaned = re.sub(r'\r', '', text or '').strip()
    if not cleaned:
        return []
    parts = re.split(r'\n{2,}', cleaned)
    chunks: list[str] = []
    buffer = ''
    for part in parts:
        part = part.strip()
        if not part:
            continue
        if len(buffer) + len(part) + 2 <= chunk_size:
            buffer = f'{buffer}\n\n{part}'.strip()
        else:
            if buffer:
                chunks.append(buffer)
            if len(part) <= chunk_size:
                buffer = part
            else:
                step = max(1, chunk_size - overlap)
                for i in range(0, len(part), step):
                    chunks.append(part[i:i + chunk_size])
                buffer = ''
    if buffer:
        chunks.append(buffer)
    return chunks


def _keywords(text: str) -> set[str]:
    tokens = set(re.findall(r'[\u4e00-\u9fff]{2,4}', text))
    return {t for t in tokens if t not in {'故事', '小说', '角色', '剧情', '人物', '参考文本', '生成角色', '导语', '章节'}}


def _infer_purpose(query: str, text: str) -> str:
    combined = f'{query}\n{text}'
    if re.search(r'角色|人物|性格|背景|身份', combined):
        return '用于角色'
    if re.search(r'导语|开篇|引子|第一句|开头', combined):
        return '用于导语'
    return '用于正文'


def retrieve_rag_matches(query: str, reference_text: str, top_k: int = 3) -> list[RagMatch]:
    chunks = split_rag_text(reference_text)
    if not chunks:
        return []
    query_terms = _keywords(query)
    scored: list[RagMatch] = []
    for chunk in chunks:
        chunk_terms = _keywords(chunk)
        overlap = len(query_terms & chunk_terms)
        density = overlap / max(1, len(chunk_terms))
        length_bonus = min(1.0, len(chunk) / 400)
        score = overlap * 3 + density * 2 + length_bonus
        scored.append(RagMatch(text=chunk, score=score, purpose=_infer_purpose(query, chunk)))
    scored.sort(key=lambda item: item.score, reverse=True)
    selected = [item for item in scored[:top_k] if item.score > 0]
    if selected:
        return selected
    return [RagMatch(text=chunk, score=0.0, purpose=_infer_purpose(query, chunk)) for chunk in chunks[:top_k]]


def retrieve_rag_context(query: str, reference_text: str, top_k: int = 3) -> list[str]:
    return [item.text for item in retrieve_rag_matches(query, reference_text, top_k=top_k)]


def format_rag_context(chunks: list[str]) -> str:
    if not chunks:
        return '无'
    return '\n\n---\n\n'.join(chunks)
