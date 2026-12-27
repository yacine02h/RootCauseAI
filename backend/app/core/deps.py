"""Lazy singletons shared by the graph nodes.

Keeping construction behind ``lru_cache`` factories makes the graph nodes pure
functions of state, and lets tests swap implementations with ``cache_clear()``.
"""

from __future__ import annotations

from functools import lru_cache

from ..memory.store import IncidentMemory, build_memory
from ..tools.github_tool import GitHubClient
from .config import get_settings
from .llm import get_chat_model


@lru_cache(maxsize=1)
def get_github_client() -> GitHubClient:
    settings = get_settings()
    return GitHubClient(
        settings.github_token,
        api_base=settings.github_api_base,
        timeout=settings.github_timeout_seconds,
        max_diff_chars=settings.max_diff_chars,
    )


@lru_cache(maxsize=1)
def get_memory() -> IncidentMemory:
    return build_memory(get_settings())


def reset_dependencies() -> None:
    """Clear cached singletons (used after changing env vars, and by tests)."""

    get_github_client.cache_clear()
    get_memory.cache_clear()
    get_chat_model.cache_clear()
    get_settings.cache_clear()
