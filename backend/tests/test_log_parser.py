"""Parser tests. Run with: python -m tests.test_log_parser  (from backend/)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.tools.log_parser import normalize_message, parse_incident_log
from tests.samples import SAMPLE_LOGS


def test_python_traceback() -> None:
    parsed = parse_incident_log(SAMPLE_LOGS["python"])
    assert parsed["language"] == "python", parsed["language"]
    assert parsed["exception_type"] == "ConnectionError"
    assert parsed["file"].endswith("clients/gateway.py")
    assert parsed["line"] == 63
    assert parsed["function"] == "post"
    assert parsed["severity"] == "high"
    assert parsed["category"] == "connection"
    assert parsed["service"] == "payments-api"
    assert parsed["first_timestamp"].startswith("2026-12-26")


def test_node_stack() -> None:
    parsed = parse_incident_log(SAMPLE_LOGS["node"])
    assert parsed["language"] == "javascript", parsed["language"]
    assert parsed["exception_type"] == "TypeError"
    assert parsed["file"] == "/app/src/billing/breakdown.ts"
    assert parsed["line"] == 42
    assert parsed["function"] == "computeBreakdown"
    assert parsed["category"] == "null_reference"


def test_java_caused_by() -> None:
    parsed = parse_incident_log(SAMPLE_LOGS["java"])
    assert parsed["language"] == "java", parsed["language"]
    assert parsed["exception_type"] == "SQLTransientConnectionException"
    assert parsed["file"] == "HikariPool.java"
    assert parsed["line"] == 696
    assert parsed["category"] == "database"
    assert parsed["severity"] == "high"


def test_go_panic() -> None:
    parsed = parse_incident_log(SAMPLE_LOGS["go"])
    assert parsed["language"] == "go", parsed["language"]
    assert parsed["exception_type"] == "panic"
    assert parsed["file"].endswith("internal/session/session.go")
    assert parsed["line"] == 118
    assert parsed["category"] == "null_reference"
    assert parsed["severity"] == "critical"


def test_fingerprint_is_stable_across_volatile_tokens() -> None:
    first = parse_incident_log(
        "ERROR failed calling http://api.internal:8080/v1/orders/550e8400-e29b-41d4-a716-446655440000 "
        "ConnectionError: upstream timeout after 3001 ms"
    )
    second = parse_incident_log(
        "ERROR failed calling http://api.internal:8080/v1/orders/6f1c9b2a-1111-4222-8333-abcdefabcdef "
        "ConnectionError: upstream timeout after 5877 ms"
    )
    assert first["fingerprint"] == second["fingerprint"]
    assert normalize_message("Timeout after 3001 ms") == "timeout after <n> ms"


def test_empty_payload_does_not_crash() -> None:
    parsed = parse_incident_log("")
    assert parsed["exception_type"] == "UnknownError"
    assert parsed["line_count"] == 0


def main() -> int:
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
        print(f"  PASS  {test.__name__}")
    print(f"{len(tests)} parser tests passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
