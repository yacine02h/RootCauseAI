"""HTTP surface: trigger a triage, stream the trace over SSE, approve the action."""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import PlainTextResponse, StreamingResponse

from ..core.config import get_settings
from ..core.deps import get_memory
from ..core.events import TraceHub
from ..services.runner import IncidentNotFound, InvalidStateTransition, TriageRunner
from .schemas import (
    ApprovalAccepted,
    ApprovalRequest,
    HealthResponse,
    IncidentSummary,
    TriageAccepted,
    TriageRequest,
)

logger = logging.getLogger(__name__)
router = APIRouter()


def _runner(request: Request) -> TriageRunner:
    return request.app.state.runner


def _hub(request: Request) -> TraceHub:
    return request.app.state.hub


def _format_sse(event: dict[str, Any]) -> str:
    if event.get("type") == "heartbeat":
        return ": keep-alive\n\n"
    payload = json.dumps(event, ensure_ascii=False, default=str)
    return f"event: trace\ndata: {payload}\n\n"


@router.get("/health", response_model=HealthResponse, tags=["ops"])
async def health() -> HealthResponse:
    settings = get_settings()
    try:
        memory_count = len(get_memory().all())
    except Exception:  # noqa: BLE001
        memory_count = 0
    return HealthResponse(
        status="ok",
        app=settings.app_name,
        llm_enabled=settings.llm_enabled,
        llm_model=settings.llm_model,
        github_write_enabled=settings.github_write_enabled,
        memory_backend=settings.memory_backend,
        memory_incidents=memory_count,
        reports_dir=str(settings.reports_dir),
    )


@router.post(
    "/triage",
    response_model=TriageAccepted,
    status_code=status.HTTP_202_ACCEPTED,
    tags=["triage"],
    summary="Start a triage investigation",
)
async def create_triage(payload: TriageRequest, request: Request) -> TriageAccepted:
    settings = get_settings()
    repo = payload.repo or settings.github_default_repo or ""
    incident_id = await _runner(request).start(
        log_text=payload.log_text, repo=repo, service=payload.service
    )
    prefix = settings.api_prefix
    return TriageAccepted(
        incident_id=incident_id,
        status="queued",
        stream_url=f"{prefix}/triage/{incident_id}/stream",
        status_url=f"{prefix}/triage/{incident_id}",
    )


@router.get("/triage/{incident_id}", tags=["triage"], summary="Snapshot of an investigation")
async def get_triage(incident_id: str, request: Request) -> dict[str, Any]:
    snapshot = await _runner(request).snapshot(incident_id)
    if snapshot is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown incident '{incident_id}'")
    return snapshot


@router.get(
    "/triage/{incident_id}/stream",
    tags=["triage"],
    summary="Live trace (Server-Sent Events)",
    responses={
        200: {
            "content": {"text/event-stream": {}},
            "description": "Each `trace` event is JSON: type/node/title/detail/payload/seq/ts.",
        },
        404: {"description": "Unknown incident"},
    },
)
async def stream_triage(incident_id: str, request: Request) -> StreamingResponse:
    runner = _runner(request)
    if not runner.exists(incident_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown incident '{incident_id}'")

    hub = _hub(request)
    heartbeat = get_settings().sse_heartbeat_seconds

    async def event_stream() -> AsyncIterator[str]:
        yield ": connected\n\n"
        try:
            async for event in hub.subscribe(incident_id, heartbeat=heartbeat):
                if await request.is_disconnected():
                    break
                yield _format_sse(event)
        except Exception:
            logger.exception("SSE stream failed for %s", incident_id)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",  # do not let nginx buffer the stream
        },
    )


@router.post(
    "/triage/{incident_id}/approve",
    response_model=ApprovalAccepted,
    status_code=status.HTTP_202_ACCEPTED,
    tags=["triage"],
    summary="Resume the paused graph with a human decision",
)
async def approve_triage(
    incident_id: str, payload: ApprovalRequest, request: Request
) -> ApprovalAccepted:
    try:
        await _runner(request).approve(
            incident_id,
            decision=payload.decision,
            feedback=payload.feedback,
            edited_plan=payload.edited_plan,
        )
    except IncidentNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown incident '{incident_id}'") from exc
    except InvalidStateTransition as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc

    return ApprovalAccepted(
        incident_id=incident_id,
        decision=payload.decision,
        status="resuming",
        message=(
            "The graph is resuming with your approval."
            if payload.decision == "approve"
            else "The graph is re-planning with your feedback."
        ),
    )


@router.get("/incidents", tags=["triage"], summary="Investigations handled by this process")
async def list_incidents(request: Request) -> list[IncidentSummary]:
    return [IncidentSummary(**record) for record in _runner(request).list_incidents()]


@router.get(
    "/triage/{incident_id}/report",
    response_class=PlainTextResponse,
    tags=["triage"],
    summary="Markdown RCA report (written after the human approves)",
)
async def get_report(incident_id: str) -> PlainTextResponse:
    report_path = get_settings().reports_dir / f"{incident_id}.md"
    if not report_path.exists():
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "No report yet — it is written once a human approves the plan.",
        )
    return PlainTextResponse(report_path.read_text(encoding="utf-8"), media_type="text/markdown")


@router.get("/memory", tags=["memory"], summary="Incident memory contents")
async def list_memory(limit: int = 50) -> dict[str, Any]:
    records = get_memory().all()
    trimmed = [
        {key: value for key, value in record.items() if key != "signature"} for record in records
    ]
    return {"count": len(records), "incidents": trimmed[: max(1, min(limit, 200))]}
