"""Incident-memory tests. Run with: python -m tests.test_memory  (from backend/)."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings
from app.memory.embeddings import HashingEmbedder, cosine_similarity
from app.memory.store import LocalJsonMemory
from app.tools.log_parser import parse_incident_log
from tests.samples import SAMPLE_LOGS

SETTINGS = get_settings()


def _memory(tmp: Path) -> LocalJsonMemory:
    return LocalJsonMemory(tmp / "memory.json", SETTINGS.seed_file)


def test_seed_loads_and_matches_known_incident() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        memory = _memory(Path(tmp))
        assert len(memory.all()) == 5, len(memory.all())
        parsed = parse_incident_log(SAMPLE_LOGS["python"], service="payments-api")
        query = (
            f"{parsed['exception_type']} {parsed['category']} {parsed['message']} {parsed['file']}"
        )
        hits = memory.search(query, k=3, fingerprint=parsed["fingerprint"])
        assert hits, "expected a memory hit for the connection error"
        top = hits[0]
        assert top["id"] == "INC-1042", top
        assert top["fingerprint_match"] is True
        assert top["score"] >= 0.82


def test_persists_new_incidents_across_restart() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)
        memory = _memory(path)
        memory.add(
            {
                "id": "INC-TEST",
                "summary": "cache stampede on the pricing service",
                "service": "pricing",
                "exception_type": "TimeoutError",
                "file": "app/cache.py",
                "category": "dependency_timeout",
                "root_cause": "no jitter on the TTL",
            }
        )
        reloaded = LocalJsonMemory(path / "memory.json", SETTINGS.seed_file)
        assert any(record["id"] == "INC-TEST" for record in reloaded.all())
        hits = reloaded.search("cache stampede pricing service timeout", k=1)
        assert hits and hits[0]["id"] == "INC-TEST", hits


def test_embedding_is_deterministic_and_ranked() -> None:
    embedder = HashingEmbedder()
    left = embedder.embed("connection refused gateway.internal")
    right = embedder.embed("connection refused gateway.internal")
    other = embedder.embed("nil pointer dereference session flush")
    assert left == right
    assert cosine_similarity(left, right) > 0.999
    assert cosine_similarity(left, other) < 0.5


def main() -> int:
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
        print(f"  PASS  {test.__name__}")
    print(f"{len(tests)} memory tests passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
