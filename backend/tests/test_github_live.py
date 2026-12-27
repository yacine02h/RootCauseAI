"""Live GitHub read-only check (no token needed for public repos).

Run with: ``python -m tests.test_github_live`` from ``backend/``.
Skips gracefully when the network or the anonymous rate limit is unavailable.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

import httpx

from app.graph.heuristics import build_rca_heuristic
from app.tools.github_tool import (
    GitHubClient,
    GitHubError,
    candidate_repo_paths,
    extract_line_excerpt,
)
from app.tools.log_parser import parse_incident_log

SAMPLE = """Traceback (most recent call last):
  File "/srv/app/_client.py", line 940, in send
    response = self._transport.handle_request(request)
httpx.ConnectError: Connection refused
"""


def test_path_candidates() -> None:
    assert candidate_repo_paths("/srv/app/clients/gateway.py")[0] == "app/clients/gateway.py"
    assert "clients/gateway.py" in candidate_repo_paths("/srv/app/clients/gateway.py")
    assert candidate_repo_paths("/home/ci/app/internal/session/session.go")[0] == (
        "internal/session/session.go"
    )
    assert candidate_repo_paths("node_modules/left-pad/index.js") == []
    assert candidate_repo_paths("") == []


def test_line_excerpt() -> None:
    content = "\n".join(f"line {number}" for number in range(1, 40))
    excerpt = extract_line_excerpt(content, 20, context=2)
    assert excerpt["start_line"] == 18 and excerpt["end_line"] == 22
    assert excerpt["text"] == "line 20"
    assert "  18 | line 18" in excerpt["excerpt"]


async def _live() -> dict:
    client = GitHubClient(None, timeout=20.0)
    repo = "encode/httpx"
    commits = await client.recent_commits(repo, path="httpx/_client.py", limit=3)
    assert commits, "expected recent commits for httpx/_client.py"
    detail = await client.commit_detail(repo, commits[0]["sha"], path="httpx/_client.py")
    resolved_path, source = await client.resolve_source(repo, "/srv/httpx/_client.py")
    assert resolved_path == "httpx/_client.py", resolved_path
    assert source and source["content"], "expected file content"

    parsed = parse_incident_log(SAMPLE)
    parsed["file"] = f"/srv/{resolved_path}"
    git = {
        "ok": True,
        "repo": repo,
        "path": resolved_path,
        "commits": commits,
        "suspect": {
            **commits[0],
            "files": detail["files"],
            "additions": sum(item["additions"] for item in detail["files"]),
            "deletions": sum(item["deletions"] for item in detail["files"]),
            "days_before_incident": 3,
            "touches_failing_line": False,
        },
        "code": {
            "path": resolved_path,
            **extract_line_excerpt(source["content"], 940, context=6),
        },
        "error": None,
    }
    rca = build_rca_heuristic(parsed, git, [])
    return {"commits": commits, "detail": detail, "rca": rca}


def test_github_live_read() -> None:
    try:
        result = asyncio.run(_live())
    except (httpx.HTTPError, GitHubError) as exc:
        print(f"  SKIP  test_github_live_read ({exc})")
        return
    assert result["rca"]["suspect_commit"]["sha"], result["rca"]
    assert "most recent change" in result["rca"]["root_cause"]


def main() -> int:
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
        print(f"  PASS  {test.__name__}")
    print(f"{len(tests)} github tests passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
