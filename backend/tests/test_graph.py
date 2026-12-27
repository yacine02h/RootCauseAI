"""End-to-end graph test (offline): parse -> analyze -> plan -> pause -> revise -> approve -> act.

Run with: ``python -m tests.test_graph`` from ``backend/``.
GitHub is disabled (no repo, no token) so the survey is fully deterministic; the
live GitHub integration is exercised separately in ``test_github_live.py``.
"""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

_TMP = tempfile.mkdtemp(prefix="triagegraph-test-")
os.environ["TRIAGE_DATA_DIR"] = _TMP
os.environ["TRIAGE_REPORTS_DIR"] = str(Path(_TMP) / "reports")
os.environ["MEMORY_BACKEND"] = "local"
os.environ["GITHUB_TOKEN"] = ""
os.environ["GITHUB_DEFAULT_REPO"] = ""
os.environ["OPENAI_API_KEY"] = ""

from langgraph.types import Command

from app.core.deps import reset_dependencies
from app.graph.workflow import build_triage_graph
from app.tools.log_parser import parse_incident_log
from tests.samples import SAMPLE_LOGS

reset_dependencies()


async def _run_investigation() -> dict:
    graph = build_triage_graph()
    config = {"configurable": {"thread_id": "test-thread-1"}}
    state = {
        "incident_id": "test-thread-1",
        "raw_log": SAMPLE_LOGS["python"],
        "repo": "",
        "service": "payments-api",
        "revision": 0,
        "status": "queued",
        "trace": [],
        "errors": [],
    }
    streamed: list[dict] = []
    interrupted = False

    async for chunk in graph.astream(state, config, stream_mode=["custom", "updates"]):
        mode, data = chunk
        if mode == "custom":
            streamed.append(data)
        elif mode == "updates" and "__interrupt__" in data:
            interrupted = True

    assert interrupted, "the graph must pause at the human approval node"
    snapshot = await graph.aget_state(config)
    assert snapshot.next == ("human_approval",), snapshot.next
    assert snapshot.interrupts, "expected a pending interrupt payload"

    values = snapshot.values
    assert values["parsed"]["exception_type"] == "ConnectionError"
    assert values["git"]["ok"] is False and "No repository" in values["git"]["error"]
    assert values["memory"], "incident memory should have matched the seeded incident"
    assert values["rca"]["is_recurring"] is True
    assert values["rca"]["severity"] == "high"
    assert values["rca"]["previous_incident"]["id"] == "INC-1042"
    assert values["plan"]["steps"], "expected a remediation plan"
    assert values["revision"] == 0

    event_types = [event["type"] for event in streamed]
    for expected in (
        "node_started",
        "tool_result",
        "finding",
        "node_finished",
        "approval_required",
    ):
        assert expected in event_types, f"missing streamed event type {expected}: {event_types}"

    # --- reject with feedback: graph must re-plan and pause again -------------
    await _drive(
        graph, config, Command(resume={"decision": "edit", "feedback": "add a rollback drill"})
    )
    snapshot = await graph.aget_state(config)
    assert snapshot.next == ("human_approval",), snapshot.next
    assert snapshot.values["revision"] == 1
    assert snapshot.values["plan"]["steps"][0]["title"] == "Address the reviewer's feedback"
    assert "add a rollback drill" in snapshot.values["plan"]["steps"][0]["detail"]
    assert len(snapshot.values["approval"]["history"]) == 1

    # --- approve: the action node runs once and finishes the graph -----------
    await _drive(graph, config, Command(resume={"decision": "approve"}))
    snapshot = await graph.aget_state(config)
    assert snapshot.next == (), f"graph should be finished, next={snapshot.next}"
    return dict(snapshot.values)


async def _drive(graph, config: dict, payload) -> None:
    async for _chunk in graph.astream(payload, config, stream_mode=["custom", "updates"]):
        continue


def test_full_triage_workflow() -> None:
    values = asyncio.run(_run_investigation())

    assert values["status"] == "completed"
    action = values["action"]
    assert action["dry_run"] is True, "without GITHUB_TOKEN the action node must dry-run"
    assert Path(action["report_path"]).exists(), "the RCA report should be on disk"
    report = Path(action["report_path"]).read_text(encoding="utf-8")
    assert "# Root Cause Analysis" in report
    assert "INC-1042" in report
    assert "add a rollback drill" in report
    assert action["memory_id"], "the resolved incident must be stored in memory"
    assert len(values["approval"]["history"]) == 2
    assert [item["decision"] for item in values["approval"]["history"]] == ["edit", "approve"]

    # the new incident must be retrievable from memory afterwards
    from app.core.deps import get_memory

    hits = get_memory().search("ConnectionError connection refused gateway.internal", k=5)
    assert any(hit.get("incident_id") == "test-thread-1" for hit in hits), hits


def test_parse_only_signature_matches_seed() -> None:
    parsed = parse_incident_log(SAMPLE_LOGS["python"])
    from app.core.deps import get_memory

    hits = get_memory().search(
        f"{parsed['exception_type']} {parsed['message']}", k=1, fingerprint=parsed["fingerprint"]
    )
    assert hits and hits[0]["fingerprint_match"] is True


def main() -> int:
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
        print(f"  PASS  {test.__name__}")
    print(f"{len(tests)} graph tests passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
