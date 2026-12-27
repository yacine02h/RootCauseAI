"""Stack-trace / log parser.

Turns a raw blob of production logs into a structured incident record:
the failing frame (file, line, function), the root exception, a stable
fingerprint used for recurring-incident detection, plus a rule-based severity
and failure category that the heuristics in the graph rely on.

Supported shapes: Python tracebacks (including chained exceptions), Node/JS
stacks, JVM stacks (including ``Caused by:`` chains), Go panics, and a generic
"line with an Error in it" fallback.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

MAX_LOG_CHARS = 60_000

_LEVEL_RE = re.compile(r"\b(FATAL|CRITICAL|ERROR|SEVERE|PANIC|WARN|WARNING)\b")
_TS_RE = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}")
_SERVICE_RE = re.compile(
    r'(?i)\b(?:service|app|application|component|pod|container)[=:\s]+"?([a-z0-9][\w.-]{1,40})"?'
)
# Fallback: log shippers often prefix lines with `ERROR [payments-api] ...`.
_BRACKET_RE = re.compile(r"\[([a-zA-Z][\w.-]{1,40})\]")
_BRACKET_STOPWORDS = frozenset(
    {
        "running",
        "signal",
        "error",
        "warn",
        "warning",
        "info",
        "debug",
        "trace",
        "fatal",
        "critical",
        "panic",
    }
)
_UUID_RE = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE
)
_HEX_RE = re.compile(r"0x[0-9a-f]+", re.IGNORECASE)
_NUM_RE = re.compile(r"\b\d+(?:\.\d+)?\b")
_WS_RE = re.compile(r"\s+")

# --- language specific patterns ---------------------------------------------
_PY_FRAME_RE = re.compile(r'File "(?P<file>[^"]+)", line (?P<line>\d+), in (?P<func>[^\s]+)')
_PY_EXC_RE = re.compile(
    r"^(?P<exc>[A-Za-z_][\w.]*(?:Error|Exception|Interrupt|Exit|Warning|Failure|Iteration))\b:?\s*(?P<msg>.*)$"
)
_JS_FRAME_RE = re.compile(
    r"^\s*at\s+(?:(?P<func>[^(]+?)\s*\()?(?P<file>[^()\s]+):(?P<line>\d+):(?P<col>\d+)\)?\s*$"
)
_JS_EXC_RE = re.compile(r"^(?P<exc>[A-Za-z_$][\w.$]*(?:Error|Exception))\b:?\s*(?P<msg>.*)$")
_JAVA_FRAME_RE = re.compile(r"^\s*at\s+(?P<func>[\w.$<>]+)\((?P<file>[^():]+):(?P<line>\d+)\)")
_JAVA_EXC_RE = re.compile(
    r"^(?P<exc>[A-Za-z_$][\w.$]*(?:Exception|Error|Throwable))\b(?::\s*(?P<msg>.*))?$"
)
_JAVA_CAUSED_RE = re.compile(r"^Caused by:\s*(?P<exc>[\w.$]+)(?::\s*(?P<msg>.*))?$")
_GO_PANIC_RE = re.compile(r"^panic:\s*(?P<msg>.+)$")
_GO_FRAME_RE = re.compile(r"^(?P<file>/[^\s:]+\.go):(?P<line>\d+)")
_GENERIC_EXC_RE = re.compile(r"\b(?P<exc>[A-Z]\w*(?:Error|Exception))\b:?\s*(?P<msg>.*)$")

_SEVERITY_RULES: list[tuple[str, tuple[str, ...]]] = [
    (
        "critical",
        (
            "outofmemory",
            "oomkill",
            "memoryerror",
            "segmentation fault",
            "stack overflow",
            "cannot allocate memory",
            "data loss",
            "panic",
            "crashloop",
            "deadlock detected",
        ),
    ),
    (
        "high",
        (
            "connection refused",
            "connection reset",
            "econnrefused",
            "deadline exceeded",
            "timed out",
            "timeout",
            "too many connections",
            "pool exhausted",
            "service unavailable",
            "no route to host",
            "broken pipe",
            "503",
            "502",
            "500",
        ),
    ),
    ("low", ("deprecat", "warning", "retrying", "fallback")),
]

_CATEGORY_RULES: list[tuple[str, tuple[str, ...]]] = [
    (
        "database",
        (
            "database",
            "psycopg",
            "postgres",
            "mysql",
            "sqlalchemy",
            "sql",
            "jdbc",
            "hikari",
            "connection is not available",
            "deadlock",
            "too many connections",
            "connection pool",
            "pool exhausted",
            "relation does not exist",
            "operationalerror",
        ),
    ),
    ("memory", ("outofmemory", "memoryerror", "oomkill", "cannot allocate memory", "heap space")),
    (
        "dependency_timeout",
        (
            "timeout",
            "timed out",
            "deadline exceeded",
            "etimedout",
            "esockettimedout",
            "read timeout",
        ),
    ),
    (
        "connection",
        (
            "connection refused",
            "connection reset",
            "econnrefused",
            "econnreset",
            "unreachable",
            "no route to host",
            "broken pipe",
        ),
    ),
    (
        "null_reference",
        (
            "nonetype",
            "has no attribute",
            "nullpointer",
            "cannot read properties of null",
            "cannot read properties of undefined",
            "cannot read property",
            "undefined is not a function",
            "nil pointer dereference",
        ),
    ),
    (
        "auth",
        (
            "unauthorized",
            "forbidden",
            "invalid token",
            "permission denied",
            "authentication",
            "401",
            "403",
        ),
    ),
    ("rate_limit", ("rate limit", "too many requests", "429", "throttl")),
    ("serialization", ("jsondecodeerror", "deserializ", "unmarshal", "yaml", "unexpected token")),
    (
        "validation",
        (
            "validationerror",
            "valueerror",
            "keyerror",
            "typeerror",
            "invalid input",
            "422",
            "indexerror",
        ),
    ),
]


def _first_rule_match(text: str, rules: list[tuple[str, tuple[str, ...]]], default: str) -> str:
    lowered = text.lower()
    for label, needles in rules:
        if any(needle in lowered for needle in needles):
            return label
    return default


def normalize_message(message: str) -> str:
    """Strip volatile tokens so the same failure fingerprints identically."""

    normalized = _UUID_RE.sub("<uuid>", message.lower())
    normalized = _HEX_RE.sub("<hex>", normalized)
    normalized = _NUM_RE.sub("<n>", normalized)
    return _WS_RE.sub(" ", normalized).strip()[:200]


def _detect_language(lines: list[str]) -> str:
    for line in lines:
        if 'File "' in line and ", line " in line:
            return "python"
        if _JAVA_FRAME_RE.match(line) or ".java:" in line:
            return "java"
        if _GO_PANIC_RE.match(line) or ".go:" in line:
            return "go"
    for line in lines:
        if _JS_FRAME_RE.match(line) or (line.strip().startswith("at ") and ".js:" in line):
            return "javascript"
    return "unknown"


def _extract_python(lines: list[str]) -> dict[str, Any]:
    exc_type = exc_message = ""
    frames: list[dict[str, Any]] = []
    for index, line in enumerate(lines):
        frame = _PY_FRAME_RE.search(line)
        if frame:
            frames.append(
                {
                    "file": frame.group("file"),
                    "line": int(frame.group("line")),
                    "function": frame.group("func"),
                    "index": index,
                }
            )
            continue
        match = _PY_EXC_RE.match(line.strip())
        if match:
            # Chained exceptions: the *last* one is the root cause.
            exc_type = match.group("exc")
            exc_message = match.group("msg")
    frame_rec = frames[-1] if frames else None
    return {
        "exception_type": exc_type,
        "message": exc_message,
        "file": frame_rec["file"] if frame_rec else "",
        "line": frame_rec["line"] if frame_rec else None,
        "function": frame_rec["function"] if frame_rec else "",
    }


def _extract_javascript(lines: list[str]) -> dict[str, Any]:
    exc_type = exc_message = ""
    frames: list[dict[str, Any]] = []
    for index, line in enumerate(lines):
        stripped = line.strip()
        if not stripped.startswith("at "):
            match = _JS_EXC_RE.match(stripped)
            if match:
                exc_type = match.group("exc")
                exc_message = match.group("msg")
            continue
        frame = _JS_FRAME_RE.match(line)
        if frame:
            frames.append(
                {
                    "file": frame.group("file") or "",
                    "line": int(frame.group("line")),
                    "function": (frame.group("func") or "<anonymous>").strip(),
                    "index": index,
                }
            )
    # The top `at` frame (outside node_modules) is where the error originated.
    preferred = [f for f in frames if "node_modules" not in f["file"]] or frames
    frame_rec = preferred[0] if preferred else None
    return {
        "exception_type": exc_type,
        "message": exc_message,
        "file": frame_rec["file"] if frame_rec else "",
        "line": frame_rec["line"] if frame_rec else None,
        "function": frame_rec["function"] if frame_rec else "",
    }


def _extract_java(lines: list[str]) -> dict[str, Any]:
    exc_type = exc_message = ""
    root_seen = False
    frames: list[dict[str, Any]] = []
    for index, line in enumerate(lines):
        stripped = line.strip()
        caused = _JAVA_CAUSED_RE.match(stripped)
        if caused:
            exc_type = caused.group("exc").split(".")[-1]
            exc_message = caused.group("msg") or ""
            root_seen = True
            frames = []  # frames after "Caused by" belong to the root cause
            continue
        match = _JAVA_EXC_RE.match(stripped)
        if match and not stripped.startswith("at "):
            if not root_seen:
                exc_type = match.group("exc").split(".")[-1]
                exc_message = match.group("msg") or ""
                root_seen = True
            continue
        frame = _JAVA_FRAME_RE.match(line)
        if frame:
            frames.append(
                {
                    "file": frame.group("file"),
                    "line": int(frame.group("line")),
                    "function": frame.group("func"),
                    "index": index,
                }
            )
    preferred = [f for f in frames if not f["file"].startswith(("java.", "sun.", "jdk."))] or frames
    frame_rec = preferred[0] if preferred else None
    return {
        "exception_type": exc_type,
        "message": exc_message,
        "file": frame_rec["file"] if frame_rec else "",
        "line": frame_rec["line"] if frame_rec else None,
        "function": frame_rec["function"] if frame_rec else "",
    }


def _extract_go(lines: list[str]) -> dict[str, Any]:
    exc_message = ""
    frame_rec: dict[str, Any] | None = None
    panic_index = -1
    for index, line in enumerate(lines):
        stripped = line.strip()
        panic = _GO_PANIC_RE.match(stripped)
        if panic:
            exc_message = panic.group("msg")
            panic_index = index
            continue
        if panic_index != -1 and frame_rec is None:
            candidate = _GO_FRAME_RE.match(stripped.replace(" ", ""))
            if candidate:
                frame_rec = {
                    "file": candidate.group("file"),
                    "line": int(candidate.group("line")),
                    "function": "",
                    "index": index,
                }
    if frame_rec is None:
        for index, line in enumerate(lines):
            candidate = _GO_FRAME_RE.match(line.strip().replace(" ", ""))
            if candidate and "/go/pkg" not in candidate.group("file"):
                frame_rec = {
                    "file": candidate.group("file"),
                    "line": int(candidate.group("line")),
                    "function": "",
                    "index": index,
                }
                break
    return {
        "exception_type": "panic" if exc_message else "",
        "message": exc_message,
        "file": frame_rec["file"] if frame_rec else "",
        "line": frame_rec["line"] if frame_rec else None,
        "function": frame_rec["function"] if frame_rec else "",
    }


def _extract_generic(lines: list[str]) -> dict[str, Any]:
    exc_type = exc_message = ""
    for line in lines:
        match = _GENERIC_EXC_RE.search(line)
        if match:
            exc_type = match.group("exc")
            exc_message = match.group("msg").strip()
    if not exc_message:
        for line in reversed(lines):
            if _LEVEL_RE.search(line) and len(line.strip()) > 12:
                exc_message = line.strip()
                break
    return {
        "exception_type": exc_type,
        "message": exc_message,
        "file": "",
        "line": None,
        "function": "",
    }


def _error_lines(lines: list[str], limit: int = 8) -> list[str]:
    """The most telling lines of the log, used for prompts and the RCA report."""

    scored: list[tuple[int, int, str]] = []
    for index, line in enumerate(lines):
        stripped = line.strip()
        if not stripped:
            continue
        score = 0
        if _LEVEL_RE.search(stripped):
            score += 2
        if "Traceback" in stripped or "panic:" in stripped or "Caused by" in stripped:
            score += 3
        if re.search(r"(?:Error|Exception|FATAL|CRITICAL)\b", stripped):
            score += 2
        if (
            _PY_FRAME_RE.search(stripped)
            or _JS_FRAME_RE.match(stripped)
            or _JAVA_FRAME_RE.match(stripped)
        ):
            score += 1
        if score:
            scored.append((score, index, stripped))
    if not scored:
        return [line.strip() for line in lines[-limit:]]
    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    top = sorted(scored[:limit], key=lambda item: item[1])
    return [item[2][:400] for item in top]


def compute_fingerprint(
    exception_type: str, file_path: str | None, function: str | None, message: str | None
) -> str:
    """Stable 12-char signature for an incident (used for recurring detection)."""

    source = "|".join(
        [
            (exception_type or "").lower(),
            (file_path or "").replace("\\", "/").split("/")[-1].lower(),
            (function or "").lower(),
            normalize_message(message or ""),
        ]
    )
    return hashlib.sha1(source.encode("utf-8")).hexdigest()[:12]


def parse_incident_log(raw_log: str, *, service: str | None = None) -> dict[str, Any]:
    """Parse a raw log/stack trace into a structured incident record."""

    text = (raw_log or "").strip()
    truncated = len(text) > MAX_LOG_CHARS
    if truncated:
        half = MAX_LOG_CHARS // 2
        text = f"{text[:half]}\n... [truncated] ...\n{text[-half:]}"
    lines = [line.rstrip() for line in text.splitlines() if line.strip()]

    language = _detect_language(lines)
    extractors = {
        "python": _extract_python,
        "javascript": _extract_javascript,
        "java": _extract_java,
        "go": _extract_go,
    }
    extracted = extractors.get(language, _extract_generic)(lines)
    if not extracted.get("message") or not extracted.get("exception_type"):
        generic = _extract_generic(lines)
        extracted["exception_type"] = extracted.get("exception_type") or generic["exception_type"]
        extracted["message"] = extracted.get("message") or generic["message"]

    exception_type = extracted.get("exception_type") or ""
    message = (extracted.get("message") or "").strip()
    file_path = extracted.get("file") or ""
    function = extracted.get("function") or ""
    line_no = extracted.get("line")

    highlights = _error_lines(lines)
    haystack = f"{exception_type} {message} {' '.join(highlights)}"
    severity = _first_rule_match(haystack, _SEVERITY_RULES, "medium")
    level_match = _LEVEL_RE.search(text)
    log_level = level_match.group(1).upper() if level_match else "ERROR"
    if log_level in {"FATAL", "CRITICAL", "PANIC"} and severity != "critical":
        severity = "critical"
    elif log_level in {"WARN", "WARNING"} and severity == "medium":
        severity = "low"

    category = _first_rule_match(haystack, _CATEGORY_RULES, "unknown")

    fingerprint = compute_fingerprint(exception_type, file_path, function, message)

    timestamps = _TS_RE.findall(text)
    service_match = _SERVICE_RE.search(text)
    detected_service = service_match.group(1) if service_match else ""
    if not detected_service:
        for candidate in _BRACKET_RE.findall(text):
            if candidate.lower() not in _BRACKET_STOPWORDS:
                detected_service = candidate
                break

    return {
        "language": language,
        "exception_type": exception_type or "UnknownError",
        "message": message[:600] or "No explicit error message found in the payload",
        "file": file_path,
        "line": line_no,
        "function": function,
        "severity": severity,
        "category": category,
        "log_level": log_level,
        "fingerprint": fingerprint,
        "service": (service or "").strip() or detected_service,
        "error_lines": highlights,
        "first_timestamp": timestamps[0] if timestamps else None,
        "last_timestamp": timestamps[-1] if timestamps else None,
        "line_count": len(lines),
        "truncated": truncated,
    }
