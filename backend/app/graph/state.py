"""Typed state shared by every node in the triage graph.

The state is a plain ``TypedDict`` (LangGraph merges node return values into
it). ``trace`` and ``errors`` use additive reducers so any node can append
without clobbering earlier entries; everything else is last-write-wins.
"""

from __future__ import annotations

import operator
from typing import Annotated, Any, TypedDict


class TriageState(TypedDict, total=False):
    # -- inputs -----------------------------------------------------------
    incident_id: str
    raw_log: str
    repo: str
    service: str

    # -- node outputs -----------------------------------------------------
    parsed: dict[str, Any]
    git: dict[str, Any]
    memory: list[dict[str, Any]]
    rca: dict[str, Any]
    plan: dict[str, Any]
    approval: dict[str, Any]
    revision: int
    action: dict[str, Any]

    # -- bookkeeping ------------------------------------------------------
    status: str
    trace: Annotated[list[dict[str, Any]], operator.add]
    errors: Annotated[list[str], operator.add]


def initial_state(
    *, incident_id: str, raw_log: str, repo: str, service: str | None = None
) -> TriageState:
    return {
        "incident_id": incident_id,
        "raw_log": raw_log,
        "repo": repo or "",
        "service": service or "",
        "revision": 0,
        "status": "queued",
        "trace": [],
        "errors": [],
    }


def summarize_state(state: dict[str, Any]) -> dict[str, Any]:
    """Compact view of the investigation, safe to send to clients."""

    raw_log = state.get("raw_log") or ""
    return {
        "incident_id": state.get("incident_id"),
        "repo": state.get("repo"),
        "service": state.get("service") or (state.get("parsed") or {}).get("service"),
        "status": state.get("status"),
        "revision": state.get("revision", 0),
        "parsed": state.get("parsed"),
        "git": state.get("git"),
        "memory": state.get("memory") or [],
        "rca": state.get("rca"),
        "plan": state.get("plan"),
        "approval": state.get("approval"),
        "action": state.get("action"),
        "errors": state.get("errors") or [],
        "log_preview": raw_log[:2000],
        "log_truncated": len(raw_log) > 2000,
    }
