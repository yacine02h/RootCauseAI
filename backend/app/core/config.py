"""Typed application settings, sourced from environment variables / `.env`."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parents[2]
load_dotenv(BACKEND_DIR / ".env")


def _env_str(name: str, default: str | None = None) -> str | None:
    raw = os.getenv(name)
    if raw is None:
        return default
    raw = raw.strip()
    return raw or default


def _env_int(name: str, default: int) -> int:
    raw = _env_str(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    raw = _env_str(name)
    if raw is None:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _env_list(name: str, default: tuple[str, ...]) -> tuple[str, ...]:
    raw = _env_str(name)
    if raw is None:
        return default
    items = tuple(part.strip() for part in raw.split(",") if part.strip())
    return items or default


@dataclass(frozen=True)
class Settings:
    """Immutable runtime configuration. One instance per process."""

    app_name: str = "TriageGraph"
    api_prefix: str = "/api"

    # LLM
    openai_api_key: str | None = None
    openai_base_url: str | None = None
    llm_model: str = "gpt-4o-mini"
    llm_temperature: float = 0.0

    # GitHub
    github_token: str | None = None
    github_default_repo: str | None = None
    github_api_base: str = "https://api.github.com"
    github_timeout_seconds: float = 12.0
    max_commits: int = 5
    max_diff_chars: int = 3500
    code_context_lines: int = 12

    # Memory / RAG
    memory_backend: str = "local"
    chroma_host: str | None = None
    chroma_port: int = 8000
    chroma_collection: str = "triagegraph_incidents"
    memory_hits: int = 3
    recurring_threshold: float = 0.82

    # HTTP
    cors_origins: tuple[str, ...] = (
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:8080",
    )
    sse_heartbeat_seconds: float = 15.0

    # Filesystem
    backend_dir: Path = BACKEND_DIR
    data_dir: Path = BACKEND_DIR / "data"
    reports_dir: Path = BACKEND_DIR / "reports"
    memory_file: Path = BACKEND_DIR / "data" / "incident_memory.json"
    seed_file: Path = BACKEND_DIR / "data" / "seed_incidents.json"

    extra: dict[str, str] = field(default_factory=dict)

    @property
    def llm_enabled(self) -> bool:
        return bool(self.openai_api_key)

    @property
    def github_read_enabled(self) -> bool:
        return True  # unauthenticated GitHub reads work (rate limited)

    @property
    def github_write_enabled(self) -> bool:
        return bool(self.github_token)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    data_dir = Path(_env_str("TRIAGE_DATA_DIR") or (BACKEND_DIR / "data"))
    reports_dir = Path(_env_str("TRIAGE_REPORTS_DIR") or (BACKEND_DIR / "reports"))
    return Settings(
        openai_api_key=_env_str("OPENAI_API_KEY"),
        openai_base_url=_env_str("OPENAI_BASE_URL"),
        llm_model=_env_str("LLM_MODEL", "gpt-4o-mini") or "gpt-4o-mini",
        llm_temperature=_env_float("LLM_TEMPERATURE", 0.0),
        github_token=_env_str("GITHUB_TOKEN"),
        github_default_repo=_env_str("GITHUB_DEFAULT_REPO"),
        github_api_base=_env_str("GITHUB_API_BASE", "https://api.github.com")
        or "https://api.github.com",
        github_timeout_seconds=_env_float("GITHUB_TIMEOUT_SECONDS", 12.0),
        max_commits=_env_int("MAX_COMMITS", 5),
        max_diff_chars=_env_int("MAX_DIFF_CHARS", 3500),
        code_context_lines=_env_int("CODE_CONTEXT_LINES", 12),
        memory_backend=(_env_str("MEMORY_BACKEND", "local") or "local").lower(),
        chroma_host=_env_str("CHROMA_HOST"),
        chroma_port=_env_int("CHROMA_PORT", 8000),
        chroma_collection=_env_str("CHROMA_COLLECTION", "triagegraph_incidents")
        or "triagegraph_incidents",
        memory_hits=_env_int("MEMORY_HITS", 3),
        recurring_threshold=_env_float("RECURRING_THRESHOLD", 0.82),
        cors_origins=_env_list(
            "CORS_ORIGINS",
            (
                "http://localhost:5173",
                "http://127.0.0.1:5173",
                "http://localhost:8080",
            ),
        ),
        sse_heartbeat_seconds=_env_float("SSE_HEARTBEAT_SECONDS", 15.0),
        backend_dir=BACKEND_DIR,
        data_dir=data_dir,
        reports_dir=reports_dir,
        memory_file=data_dir / "incident_memory.json",
        seed_file=BACKEND_DIR / "data" / "seed_incidents.json",
    )
