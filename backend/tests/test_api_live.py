"""End-to-end HTTP + SSE test against a real uvicorn process.

Run with: ``python -m tests.test_api_live`` from ``backend/``.
Covers: POST /api/triage -> SSE trace stream -> human approval (edit) ->
re-plan -> approval (approve) -> action node -> report + memory.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

BACKEND_DIR = Path(__file__).resolve().parents[1]
PORT = 8123
BASE = f"http://127.0.0.1:{PORT}"
sys.path.insert(0, str(BACKEND_DIR))

from tests.samples import SAMPLE_LOGS


def _start_server(tmp: Path) -> subprocess.Popen:
    env = {
        **os.environ,
        "TRIAGE_DATA_DIR": str(tmp / "data"),
        "TRIAGE_REPORTS_DIR": str(tmp / "reports"),
        "MEMORY_BACKEND": "local",
        "GITHUB_TOKEN": "",
        "GITHUB_DEFAULT_REPO": "",
        "OPENAI_API_KEY": "",
        "SSE_HEARTBEAT_SECONDS": "5",
    }
    return subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(PORT),
            "--log-level",
            "warning",
        ],
        cwd=str(BACKEND_DIR),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )


def _wait_for_health(client: httpx.Client, timeout: float = 30.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if client.get(f"{BASE}/api/health").status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.3)
    raise AssertionError("uvicorn did not become healthy in time")


def _read_until(client: httpx.Client, url: str, predicate, collected: list[dict]) -> dict:
    """Consume the SSE stream until ``predicate(event)`` is true."""

    with client.stream("GET", url, timeout=httpx.Timeout(40.0, read=40.0)) as response:
        assert response.status_code == 200, response.status_code
        assert response.headers["content-type"].startswith("text/event-stream")
        for line in response.iter_lines():
            if not line.startswith("data: "):
                continue
            event = json.loads(line[len("data: ") :])
            collected.append(event)
            if predicate(event):
                return event
    raise AssertionError("stream ended before the expected event arrived")


def test_http_triage_flow() -> None:
    with tempfile.TemporaryDirectory() as tmp_name:
        tmp = Path(tmp_name)
        server = _start_server(tmp)
        try:
            with httpx.Client(timeout=30.0) as client:
                _wait_for_health(client)
                health = client.get(f"{BASE}/api/health").json()
                assert health["status"] == "ok"
                assert health["llm_enabled"] is False
                assert health["github_write_enabled"] is False
                assert health["memory_incidents"] == 5, "seed memory should be loaded"

                accepted = client.post(
                    f"{BASE}/api/triage",
                    json={"log_text": SAMPLE_LOGS["python"], "service": "payments-api"},
                )
                assert accepted.status_code == 202, accepted.text
                body = accepted.json()
                incident_id = body["incident_id"]
                assert body["stream_url"] == f"/api/triage/{incident_id}/stream"

                events: list[dict] = []
                first_pause = _read_until(
                    client,
                    f"{BASE}{body['stream_url']}",
                    lambda event: event["type"] == "approval_required",
                    events,
                )
                request_id = first_pause["payload"]["request_id"]
                assert request_id == f"{incident_id}-rev0"
                assert first_pause["payload"]["rca"]["is_recurring"] is True
                assert first_pause["payload"]["rca"]["previous_incident"]["id"] == "INC-1042"
                assert first_pause["payload"]["plan"]["steps"]

                snapshot = client.get(f"{BASE}{body['status_url']}").json()
                assert snapshot["status"] == "awaiting_approval"
                assert snapshot["pending_approval"][0]["request_id"] == request_id

                # --- reject with feedback: the graph must re-plan -------------
                rejected = client.post(
                    f"{BASE}/api/triage/{incident_id}/approve",
                    json={"decision": "edit", "feedback": "add a rollback drill to the runbook"},
                )
                assert rejected.status_code == 202, rejected.text

                events_after_edit: list[dict] = []
                second_pause = _read_until(
                    client,
                    f"{BASE}{body['stream_url']}",
                    lambda event: (
                        event["type"] == "approval_required"
                        and event["payload"]["request_id"] == f"{incident_id}-rev1"
                    ),
                    events_after_edit,
                )
                assert second_pause["payload"]["revision"] == 1
                steps = second_pause["payload"]["plan"]["steps"]
                assert steps[0]["title"] == "Address the reviewer's feedback"
                assert "rollback drill" in steps[0]["detail"]

                approved = client.post(
                    f"{BASE}/api/triage/{incident_id}/approve", json={"decision": "approve"}
                )
                assert approved.status_code == 202, approved.text

                events_after_approve: list[dict] = []
                completed = _read_until(
                    client,
                    f"{BASE}{body['stream_url']}",
                    lambda event: event["type"] == "incident_completed",
                    events_after_approve,
                )
                payload = completed["payload"]
                assert payload["status"] == "completed"
                assert payload["action"]["dry_run"] is True
                assert payload["action"]["memory_id"]

                # SSE replay: a fresh subscriber still receives the whole timeline
                replayed: list[dict] = []
                _read_until(
                    client,
                    f"{BASE}{body['stream_url']}",
                    lambda event: event["type"] == "incident_completed",
                    replayed,
                )
                types = [event["type"] for event in replayed]
                assert types.count("approval_required") == 2
                assert types[0] == "incident_created"
                assert [event["seq"] for event in replayed] == sorted(
                    event["seq"] for event in replayed
                )

                report = client.get(f"{BASE}/api/triage/{incident_id}/report")
                assert report.status_code == 200
                assert "# Root Cause Analysis" in report.text
                assert "INC-1042" in report.text

                memory = client.get(f"{BASE}/api/memory").json()
                assert memory["count"] == 6, "the resolved incident must be appended to memory"

                conflict = client.post(
                    f"{BASE}/api/triage/{incident_id}/approve", json={"decision": "approve"}
                )
                assert conflict.status_code == 409, conflict.text

                missing = client.get(f"{BASE}/api/triage/does-not-exist")
                assert missing.status_code == 404
        finally:
            server.terminate()
            try:
                server.wait(timeout=10)
            except subprocess.TimeoutExpired:  # pragma: no cover
                server.kill()


def main() -> int:
    test_http_triage_flow()
    print("  PASS  test_http_triage_flow")
    print("1 live API test passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
