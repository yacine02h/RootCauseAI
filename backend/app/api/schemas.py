"""Request/response models for the public API."""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


class TriageRequest(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    log_text: str = Field(
        ...,
        min_length=10,
        max_length=200_000,
        description="Raw log lines or stack trace from the failing service.",
        examples=[
            'Traceback (most recent call last):\n  File "/srv/app/clients/gateway.py", line 63, in post\n'
            "ConnectionError: Connection refused: gateway.internal:443"
        ],
    )
    repo: str | None = Field(
        None,
        description="GitHub repository as `owner/name`. Falls back to GITHUB_DEFAULT_REPO.",
        examples=["acme/payments-api"],
    )
    service: str | None = Field(
        None, max_length=80, description="Service name; auto-detected from the log when omitted."
    )

    @field_validator("repo")
    @classmethod
    def _validate_repo(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return None
        if not _REPO_RE.match(value):
            raise ValueError("repo must look like `owner/name`")
        return value


class TriageAccepted(BaseModel):
    incident_id: str
    status: str
    stream_url: str = Field(description="SSE endpoint streaming the live trace.")
    status_url: str = Field(description="Poll the investigation snapshot.")


class ApprovalRequest(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    decision: Literal["approve", "reject", "edit"]
    feedback: str | None = Field(
        None, max_length=2000, description="Why the plan was rejected/edited."
    )
    edited_plan: dict[str, Any] | None = Field(
        None, description="Optional replacement plan (used with decision=edit)."
    )


class ApprovalAccepted(BaseModel):
    incident_id: str
    decision: str
    status: str
    message: str


class HealthResponse(BaseModel):
    status: str
    app: str
    llm_enabled: bool
    llm_model: str
    github_write_enabled: bool
    memory_backend: str
    memory_incidents: int
    reports_dir: str


class IncidentSummary(BaseModel):
    incident_id: str
    status: str
    repo: str | None = None
    service: str | None = None
    revision: int = 0
    created_at: str | None = None
    updated_at: str | None = None
