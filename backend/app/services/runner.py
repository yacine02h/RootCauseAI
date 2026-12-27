"""Drives graph runs and relays their trace events to the SSE hub.

The runner owns:
* the registry of investigations (status, timestamps, revision),
* the asyncio tasks that execute ``graph.astream(...)``,
* the bridge between LangGraph's custom stream and :class:`TraceHub`.

Pausing is native LangGraph behaviour: ``human_approval`` calls ``interrupt()``
and the checkpointer keeps the thread. ``approve()`` resumes it with
``Command(resume=...)`` — the graph then either re-plans or runs the action.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from functools import lru_cache
from typing import Any

from langgraph.types import Command

from ..core.config import Settings, get_settings
from ..core.events import TraceHub, get_hub, new_event, utc_now_iso
from ..graph.state import initial_state, summarize_state
from ..graph.workflow import build_triage_graph

logger = logging.getLogger(__name__)


class IncidentNotFound(KeyError):
    """Raised when an incident id is unknown to this process."""


class InvalidStateTransition(RuntimeError):
    """Raised when an approval arrives for an incident that is not paused."""


class TriageRunner:
    def __init__(self, *, hub: TraceHub, graph: Any, settings: Settings) -> None:
        self._hub = hub
        self._graph = graph
        self._settings = settings
        self._registry: dict[str, dict[str, Any]] = {}
        self._tasks: dict[str, asyncio.Task] = {}

    # -- registry ---------------------------------------------------------
    def exists(self, incident_id: str) -> bool:
        return incident_id in self._registry

    def record(self, incident_id: str) -> dict[str, Any]:
        try:
            return dict(self._registry[incident_id])
        except KeyError as exc:
            raise IncidentNotFound(incident_id) from exc

    def list_incidents(self) -> list[dict[str, Any]]:
        return sorted(
            (dict(record) for record in self._registry.values()),
            key=lambda item: item.get("created_at") or "",
            reverse=True,
        )

    def _set_status(self, incident_id: str, status: str, **extra: Any) -> None:
        record = self._registry.get(incident_id)
        if record is None:
            return
        record["status"] = status
        record["updated_at"] = utc_now_iso()
        record.update(extra)

    # -- public api -------------------------------------------------------
    async def start(self, *, log_text: str, repo: str, service: str | None = None) -> str:
        incident_id = uuid.uuid4().hex[:12]
        self._registry[incident_id] = {
            "incident_id": incident_id,
            "status": "queued",
            "repo": repo,
            "service": service,
            "revision": 0,
            "created_at": utc_now_iso(),
            "updated_at": utc_now_iso(),
            "error": None,
        }
        self._hub.publish(
            incident_id,
            new_event(
                "incident_created",
                title="Investigation queued",
                detail=f"repo={repo or 'n/a'} · service={service or 'auto-detected'}",
                payload={"repo": repo, "service": service},
            ),
        )
        state = initial_state(incident_id=incident_id, raw_log=log_text, repo=repo, service=service)
        self._tasks[incident_id] = asyncio.create_task(self._drive(incident_id, state))
        return incident_id

    async def approve(
        self,
        incident_id: str,
        *,
        decision: str,
        feedback: str | None = None,
        edited_plan: dict[str, Any] | None = None,
    ) -> None:
        record = self._registry.get(incident_id)
        if record is None:
            raise IncidentNotFound(incident_id)

        # The approval request is published just before the graph actually pauses,
        # so a very fast client can arrive while the run is still winding down.
        # Wait for it instead of rejecting a legitimate approval.
        task = self._tasks.get(incident_id)
        if task is not None and not task.done():
            try:
                await asyncio.wait_for(asyncio.shield(task), timeout=10)
            except (TimeoutError, asyncio.CancelledError):
                raise InvalidStateTransition(
                    f"incident {incident_id} is still processing"
                ) from None
            except Exception:  # noqa: BLE001 - the task already recorded the failure
                pass

        record = self._registry[incident_id]
        if record["status"] != "awaiting_approval":
            raise InvalidStateTransition(
                f"incident {incident_id} is '{record['status']}', not awaiting approval"
            )

        resume = {
            "decision": decision,
            "feedback": feedback,
            "edited_plan": edited_plan,
            "actor": "reviewer",
        }
        self._set_status(incident_id, "resuming")
        self._tasks[incident_id] = asyncio.create_task(
            self._drive(incident_id, Command(resume=resume))
        )

    async def snapshot(self, incident_id: str) -> dict[str, Any] | None:
        record = self._registry.get(incident_id)
        if record is None:
            return None
        config = {"configurable": {"thread_id": incident_id}}
        state = await self._graph.aget_state(config)
        values = dict(state.values or {})
        return {
            "incident_id": incident_id,
            "status": record["status"],
            "created_at": record["created_at"],
            "updated_at": record["updated_at"],
            "revision": record.get("revision", 0),
            "pending_approval": [item.value for item in state.interrupts] or None,
            "state": summarize_state(values),
            "trace": values.get("trace") or [],
        }

    async def shutdown(self) -> None:
        tasks = [task for task in self._tasks.values() if not task.done()]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    # -- internals --------------------------------------------------------
    async def _drive(self, incident_id: str, payload: Any) -> None:
        config = {"configurable": {"thread_id": incident_id}}
        self._set_status(incident_id, "running")
        try:
            async for chunk in self._graph.astream(
                payload, config, stream_mode=["custom", "updates"]
            ):
                mode, data = chunk
                if mode == "custom" and isinstance(data, dict) and data.get("type"):
                    self._hub.publish(incident_id, data)
        except asyncio.CancelledError:  # pragma: no cover - shutdown path
            raise
        except Exception as exc:
            logger.exception("Investigation %s failed", incident_id)
            self._set_status(incident_id, "failed", error=str(exc))
            self._hub.publish(
                incident_id,
                new_event(
                    "incident_failed",
                    title="Investigation failed",
                    detail=str(exc)[:500],
                    payload={"error": str(exc)},
                ),
            )
            return

        snapshot = await self._graph.aget_state(config)
        values = dict(snapshot.values or {})
        self._registry[incident_id]["revision"] = values.get("revision", 0)

        if snapshot.interrupts:
            self._set_status(incident_id, "awaiting_approval")
            return

        if values.get("status") == "completed":
            self._set_status(incident_id, "completed")
            self._hub.publish(
                incident_id,
                new_event(
                    "incident_completed",
                    title="Investigation complete",
                    detail=(values.get("rca") or {}).get("summary"),
                    payload=summarize_state(values),
                ),
            )
            return

        self._set_status(incident_id, "idle")


@lru_cache(maxsize=1)
def get_runner() -> TriageRunner:
    settings = get_settings()
    return TriageRunner(hub=get_hub(), graph=build_triage_graph(), settings=settings)
