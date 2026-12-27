"""Optional LLM access.

The agent is designed to degrade gracefully: when no ``OPENAI_API_KEY`` is
configured, ``invoke_json`` returns ``None`` and the nodes fall back to their
deterministic heuristics. That keeps the whole graph runnable (and testable)
without any paid dependency, while the same code path uses the model as soon
as a key is present.
"""

from __future__ import annotations

import json
import logging
import re
from functools import lru_cache
from typing import Any

from .config import get_settings

logger = logging.getLogger(__name__)

_FENCE_RE = re.compile(r"```(?:json)?\s*(.+?)```", re.DOTALL | re.IGNORECASE)


@lru_cache(maxsize=1)
def get_chat_model() -> Any | None:
    """Return a chat model instance, or ``None`` when the LLM is disabled."""

    settings = get_settings()
    if not settings.openai_api_key:
        return None
    try:
        from langchain_openai import ChatOpenAI
    except ImportError:  # pragma: no cover - dependency is in requirements.txt
        logger.warning("langchain-openai is not installed; falling back to heuristics")
        return None
    return ChatOpenAI(
        model=settings.llm_model,
        api_key=settings.openai_api_key,
        base_url=settings.openai_base_url,
        temperature=settings.llm_temperature,
        timeout=60,
        max_retries=1,
    )


def extract_json(text: str | None) -> dict[str, Any] | None:
    """Best-effort JSON object extraction from a model response."""

    if not text:
        return None
    candidate = text.strip()
    fence = _FENCE_RE.search(candidate)
    if fence:
        candidate = fence.group(1).strip()
    try:
        parsed = json.loads(candidate)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        pass
    start = candidate.find("{")
    if start == -1:
        return None
    depth = 0
    for index in range(start, len(candidate)):
        char = candidate[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                try:
                    parsed = json.loads(candidate[start : index + 1])
                except json.JSONDecodeError:
                    return None
                return parsed if isinstance(parsed, dict) else None
    return None


def _message_text(response: Any) -> str:
    content = getattr(response, "content", response)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for part in content:
            if isinstance(part, dict):
                parts.append(str(part.get("text", "")))
            else:
                parts.append(str(part))
        return "".join(parts)
    return str(content)


async def invoke_json(system_prompt: str, user_prompt: str) -> dict[str, Any] | None:
    """Ask the model for a JSON object. Returns ``None`` on any failure."""

    model = get_chat_model()
    if model is None:
        return None
    try:
        from langchain_core.messages import HumanMessage, SystemMessage
    except ImportError:  # pragma: no cover
        return None
    try:
        response = await model.ainvoke(
            [SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)]
        )
    except Exception as exc:  # noqa: BLE001 - never let a model hiccup kill the graph
        logger.warning("LLM invocation failed, falling back to heuristics: %s", exc)
        return None
    payload = extract_json(_message_text(response))
    if payload is None:
        logger.warning("LLM returned a non-JSON payload; falling back to heuristics")
    return payload
