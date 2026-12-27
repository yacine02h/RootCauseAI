"""GitHub REST client used by the ``inspect_git`` and ``execute_action`` nodes.

Reads work anonymously for public repositories (60 req/h). Writing an issue
needs ``GITHUB_TOKEN``; without it the action node records a dry-run result.

Every method raises :class:`GitHubError` on failure (with the HTTP status when
available) so the graph can degrade gracefully instead of crashing.
"""

from __future__ import annotations

import base64
import contextlib
import logging
from typing import Any

import httpx

logger = logging.getLogger(__name__)

_SOURCE_ROOTS = (
    "src",
    "app",
    "lib",
    "pkg",
    "internal",
    "cmd",
    "services",
    "api",
    "backend",
    "server",
)
_SKIP_SEGMENTS = {"node_modules", "site-packages", "dist-packages", ".venv", "venv", "__pycache__"}


class GitHubError(RuntimeError):
    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


def candidate_repo_paths(file_path: str | None) -> list[str]:
    """Map a runtime path from a stack trace onto plausible repo-relative paths.

    Container paths such as ``/srv/app/clients/gateway.py`` do not exist in the
    repository, so we generate suffixes ordered by likelihood and let the
    contents API confirm which one is real.
    """

    if not file_path:
        return []
    normalized = file_path.replace("\\", "/").strip()
    segments = [
        segment for segment in normalized.split("/") if segment and segment not in {".", ".."}
    ]
    if not segments:
        return []
    if any(segment in _SKIP_SEGMENTS for segment in segments):
        return []

    candidates: list[str] = []
    for index in range(len(segments) - 1, -1, -1):
        if segments[index] in _SOURCE_ROOTS:
            candidates.append("/".join(segments[index:]))
            break
    # Longest suffix first (most specific), then progressively shorter ones.
    for depth in range(len(segments), 0, -1):
        suffix = "/".join(segments[-depth:])
        if suffix not in candidates:
            candidates.append(suffix)
    return candidates[:4]


def extract_line_excerpt(content: str, line: int | None, context: int = 12) -> dict[str, Any]:
    """Return a window of source around ``line`` (1-based) plus the exact line."""

    lines = content.splitlines()
    if not lines:
        return {"excerpt": "", "start_line": 1, "end_line": 0, "target_line": None, "text": None}
    total = len(lines)
    target = line if line and 1 <= line <= total else None
    if target is None:
        start, end = 1, min(total, context * 2)
    else:
        start = max(1, target - context)
        end = min(total, target + context)
    excerpt = "\n".join(f"{number:>4} | {lines[number - 1]}" for number in range(start, end + 1))
    return {
        "excerpt": excerpt,
        "start_line": start,
        "end_line": end,
        "target_line": target,
        "text": lines[target - 1].strip() if target else None,
    }


class GitHubClient:
    def __init__(
        self,
        token: str | None = None,
        *,
        api_base: str = "https://api.github.com",
        timeout: float = 12.0,
        max_diff_chars: int = 3500,
    ) -> None:
        self._token = token
        self._api_base = api_base.rstrip("/")
        self._timeout = timeout
        self._max_diff_chars = max_diff_chars

    # -- plumbing ---------------------------------------------------------
    def _headers(self) -> dict[str, str]:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "TriageGraph/1.0",
        }
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        return headers

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> Any:
        url = f"{self._api_base}{path}"
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                response = await client.request(
                    method, url, params=params, json=json_body, headers=self._headers()
                )
        except httpx.HTTPError as exc:
            raise GitHubError(f"GitHub request failed: {exc}") from exc

        if response.status_code >= 400:
            message = response.text[:300]
            with contextlib.suppress(ValueError):  # non-JSON error bodies are fine
                message = response.json().get("message", message)
            raise GitHubError(f"GitHub API {response.status_code}: {message}", response.status_code)
        if response.status_code == 204 or not response.content:
            return None
        return response.json()

    # -- reads ------------------------------------------------------------
    async def recent_commits(
        self, repo: str, *, path: str | None = None, limit: int = 5
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"per_page": max(1, min(limit, 30))}
        if path:
            params["path"] = path
        payload = await self._request("GET", f"/repos/{repo}/commits", params=params)
        if not isinstance(payload, list):
            return []
        return [self._normalize_commit(item) for item in payload]

    async def file_content(self, repo: str, path: str, *, ref: str | None = None) -> dict[str, Any]:
        params = {"ref": ref} if ref else None
        payload = await self._request("GET", f"/repos/{repo}/contents/{path}", params=params)
        if not isinstance(payload, dict) or payload.get("type") != "file":
            raise GitHubError(f"{path} is not a file in {repo}", 404)
        try:
            content = base64.b64decode(payload.get("content", "")).decode("utf-8", errors="replace")
        except Exception as exc:
            raise GitHubError(f"Could not decode {path}: {exc}") from exc
        return {"path": payload.get("path", path), "sha": payload.get("sha"), "content": content}

    async def resolve_source(
        self, repo: str, file_path: str | None
    ) -> tuple[str | None, dict[str, Any] | None]:
        """Find the repo-relative path that actually exists, with its content."""

        for candidate in candidate_repo_paths(file_path):
            try:
                source = await self.file_content(repo, candidate)
                return source["path"], source
            except GitHubError as exc:
                if exc.status in {404, 422}:
                    continue
                raise
        return None, None

    async def commit_detail(
        self, repo: str, sha: str, *, path: str | None = None
    ) -> dict[str, Any]:
        payload = await self._request("GET", f"/repos/{repo}/commits/{sha}")
        files = payload.get("files") or []
        if path:
            matching = [item for item in files if item.get("filename") == path]
            files = matching or files[:3]
        normalized_files = []
        for item in files[:4]:
            patch = item.get("patch") or ""
            if len(patch) > self._max_diff_chars:
                patch = patch[: self._max_diff_chars] + "\n... [diff truncated]"
            normalized_files.append(
                {
                    "filename": item.get("filename"),
                    "status": item.get("status"),
                    "additions": item.get("additions", 0),
                    "deletions": item.get("deletions", 0),
                    "changes": item.get("changes", 0),
                    "patch": patch,
                }
            )
        commit = payload.get("commit") or {}
        full_message = commit.get("message") or ""
        return {
            "sha": payload.get("sha", sha),
            "message": full_message.splitlines()[0] if full_message else "",
            "html_url": payload.get("html_url"),
            "files": normalized_files,
        }

    # -- writes -----------------------------------------------------------
    async def create_issue(
        self, repo: str, *, title: str, body: str, labels: list[str] | None = None
    ) -> dict[str, Any]:
        if not self._token:
            raise GitHubError("GITHUB_TOKEN is required to open issues", 401)
        payload = await self._request(
            "POST",
            f"/repos/{repo}/issues",
            json_body={"title": title, "body": body, "labels": labels or []},
        )
        return {
            "number": payload.get("number"),
            "html_url": payload.get("html_url"),
            "title": payload.get("title"),
        }

    @staticmethod
    def _normalize_commit(item: dict[str, Any]) -> dict[str, Any]:
        commit = item.get("commit") or {}
        author = item.get("author") or {}
        committer = commit.get("author") or {}
        full_message = commit.get("message") or ""
        return {
            "sha": item.get("sha", ""),
            "message": full_message.splitlines()[0] if full_message else "",
            "author": author.get("login") or committer.get("name") or "unknown",
            "date": committer.get("date") or "",
            "html_url": item.get("html_url"),
        }
