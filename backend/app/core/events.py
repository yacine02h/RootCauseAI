"""Trace event model + in-process pub/sub hub that backs the SSE endpoint.

Design notes
------------
* Every trace event is a plain JSON-serialisable dict so it can be streamed to
  the TypeScript client, persisted, or shipped to a broker without changes.
* ``TraceHub`` keeps a bounded replay buffer per incident, so a client that
  connects late (or reconnects) still receives the full timeline. Sequence
  numbers let the UI de-duplicate replayed events.
* Single-process by design: swapping in Redis pub/sub only requires
  re-implementing ``publish``/``subscribe``.
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any

TERMINAL_EVENT_TYPES = frozenset({"incident_completed", "incident_failed"})


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def new_event(
    event_type: str,
    *,
    node: str | None = None,
    title: str | None = None,
    detail: str | None = None,
    payload: dict[str, Any] | None = None,
    duration_ms: float | None = None,
    incident_id: str | None = None,
) -> dict[str, Any]:
    """Build a trace event. ``seq``/``ts``/``incident_id`` are filled in by the hub."""

    return {
        "type": event_type,
        "incident_id": incident_id,
        "node": node,
        "title": title,
        "detail": detail,
        "payload": payload or {},
        "duration_ms": round(duration_ms, 1) if duration_ms is not None else None,
        "ts": utc_now_iso(),
    }


class TraceHub:
    """Fan-out trace bus with per-incident replay history."""

    def __init__(self, *, max_events_per_incident: int = 600) -> None:
        self._max_events = max_events_per_incident
        self._history: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self._seq: dict[str, int] = defaultdict(int)
        self._subscribers: dict[str, set[asyncio.Queue]] = defaultdict(set)

    # -- producer side ----------------------------------------------------
    def publish(self, incident_id: str, event: dict[str, Any]) -> dict[str, Any]:
        self._seq[incident_id] += 1
        record = {
            **event,
            "incident_id": incident_id,
            "seq": self._seq[incident_id],
            "ts": event.get("ts") or utc_now_iso(),
        }
        history = self._history[incident_id]
        history.append(record)
        if len(history) > self._max_events:
            del history[: len(history) - self._max_events]
        for queue in list(self._subscribers.get(incident_id, ())):
            try:
                queue.put_nowait(record)
            except asyncio.QueueFull:  # slow consumer: drop, replay buffer still has it
                continue
        return record

    # -- consumer side ----------------------------------------------------
    def history(self, incident_id: str) -> list[dict[str, Any]]:
        return list(self._history.get(incident_id, ()))

    async def subscribe(
        self, incident_id: str, *, heartbeat: float = 15.0
    ) -> AsyncIterator[dict[str, Any]]:
        """Replay history, then yield live events. Yields ``{"type": "heartbeat"}``
        on idle so the HTTP layer can keep the connection alive."""

        queue: asyncio.Queue = asyncio.Queue(maxsize=1000)
        # No ``await`` between registering and snapshotting -> no gap, no duplicate.
        self._subscribers[incident_id].add(queue)
        backlog = list(self._history.get(incident_id, ()))
        try:
            for event in backlog:
                yield event
            if any(event.get("type") in TERMINAL_EVENT_TYPES for event in backlog):
                return
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=heartbeat)
                except TimeoutError:
                    yield {"type": "heartbeat"}
                    continue
                yield event
                if event.get("type") in TERMINAL_EVENT_TYPES:
                    return
        finally:
            subscribers = self._subscribers.get(incident_id)
            if subscribers is not None:
                subscribers.discard(queue)
                if not subscribers:
                    self._subscribers.pop(incident_id, None)

    def reset(self) -> None:
        """Test helper: wipe all state."""

        self._history.clear()
        self._seq.clear()
        self._subscribers.clear()


@lru_cache(maxsize=1)
def get_hub() -> TraceHub:
    return TraceHub()
