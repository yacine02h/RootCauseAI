"""Deterministic knowledge base + prompt builders for the analysis nodes.

This is the fallback brain of the agent: when no LLM is configured (or the
call fails) the RCA and the remediation plan are still produced from these
rules, so the workflow never dead-ends. When an LLM *is* available its output
is merged on top of the heuristic baseline, which guarantees the response
always has the full expected shape.
"""

from __future__ import annotations

import json
from typing import Any

CATEGORY_CAUSE: dict[str, str] = {
    "connection": (
        "An outbound dependency actively refused or dropped the connection, so the request failed "
        "before any application work happened. Typical triggers: the dependency is down, DNS/target "
        "rotation, or a client that stopped pooling connections."
    ),
    "dependency_timeout": (
        "A downstream dependency did not answer inside the client's timeout budget, so the caller "
        "gave up. Either the dependency got slower or the timeout budget is now too tight for it."
    ),
    "database": (
        "The database layer could not hand out or keep a usable connection — pool saturation, a "
        "leaked connection, or lock contention on the affected table."
    ),
    "memory": (
        "The process exhausted its memory budget and was killed or raised an allocation error. "
        "Usually an unbounded batch/list in memory or a leak that grows per request."
    ),
    "null_reference": (
        "Code dereferenced a value that is null/undefined for this input path — the data contract "
        "shifted or a guard was removed."
    ),
    "auth": (
        "The call was rejected by an authentication or authorisation check: expired credentials, a "
        "rotated secret that was not propagated, or a missing scope."
    ),
    "rate_limit": (
        "The upstream throttled the caller, so requests were rejected before being processed. "
        "Either traffic grew or the caller lost its backoff strategy."
    ),
    "serialization": (
        "A payload could not be parsed or serialised, so the contract between the two services "
        "broke (a field changed type or an optional field became required)."
    ),
    "validation": (
        "Invalid input reached a code path that assumed it had already been validated, so the "
        "failure surfaces deep inside business logic."
    ),
    "unknown": (
        "The log does not contain enough structure to pinpoint the failing component; the next step "
        "is to reproduce it with the captured request payload and full trace."
    ),
}

# (title, detail) per category. ``owner``/``effort`` are assigned positionally from _STEP_META.
CATEGORY_PLAN: dict[str, list[tuple[str, str]]] = {
    "connection": [
        (
            "Confirm the dependency is reachable right now",
            "From the failing pod run curl -v $DEPENDENCY_HOST; check DNS resolution, security groups "
            "and the load-balancer target health at the timestamp in the log.",
        ),
        (
            "Guard or roll back the change that introduced it",
            "If the newest commit touching the failing file introduced a new client/session, revert it "
            "behind a feature flag first and re-check the error rate before writing any fix.",
        ),
        (
            "Add bounded retry + circuit breaker around the call",
            "Retry at most 3 times with exponential backoff and jitter, and open the circuit for 30s "
            "after consecutive failures so a dead dependency fails fast instead of queueing.",
        ),
    ],
    "dependency_timeout": [
        (
            "Locate the slow call and its budget",
            "Compare the client timeout with the dependency's p95 latency from traces/metrics for the "
            "incident window; confirm whether the latency grew or the budget shrank.",
        ),
        (
            "Make the budget explicit and enforced",
            "Set a per-call timeout + total request deadline, and propagate the deadline header "
            "downstream so the dependency can shed work early.",
        ),
        (
            "Absorb cold starts with caching",
            "Add a stale-while-revalidate cache for the slow lookup and warm it in the deploy "
            "pipeline so the first request after a rollout is not the slowest.",
        ),
    ],
    "database": [
        (
            "Measure connection pool saturation",
            "SELECT count(*), state FROM pg_stat_activity GROUP BY state; compare with the configured "
            "pool size and look for idle-in-transaction sessions.",
        ),
        (
            "Find the connection leak or the amplifying query",
            "Audit every path that acquires a connection in the failing file — ensure each returns it "
            "(context manager / try-finally) and that no loop opens one per row.",
        ),
        (
            "Right-size the pool and add pressure signals",
            "Raise pool size/timeouts conservatively, enable leakDetectionThreshold, and alert on "
            "active-connection saturation above 80% for 5 minutes.",
        ),
    ],
    "memory": [
        (
            "Confirm the OOM signal",
            "Check the pod's last termination reason (exit code 137) and container_memory_working_set "
            "against the configured limit to confirm a memory kill rather than a crash.",
        ),
        (
            "Capture a profile before it restarts",
            "Take a heap snapshot / py-spy dump on the running replica, or enable a profiler that "
            "writes to disk just before the limit is hit.",
        ),
        (
            "Bound the allocation or stream it",
            "Replace the unbounded collection with a streaming/chunked path, cap batch sizes, and "
            "explicitly release references between iterations.",
        ),
    ],
    "null_reference": [
        (
            "Reproduce with the exact failing input",
            "Replay the request payload from the log (or the captured event) against the failing "
            "function and confirm the null field on the way in.",
        ),
        (
            "Guard the dereference and fail loudly",
            "Add an explicit guard at the failing line that logs the offending key and returns a "
            "typed error instead of raising a generic attribute/type error.",
        ),
        (
            "Validate at the boundary and cover it with a test",
            "Add schema validation where the payload enters the service and a regression test for the "
            "null/missing-field case.",
        ),
    ],
    "auth": [
        (
            "Verify the credential in the failing environment",
            "Decode the token/secret actually loaded in the pod (not in the vault) and compare its "
            "expiry, audience and scopes with what the dependency expects.",
        ),
        (
            "Fix rotation propagation",
            "Make the secret refresh path restart-free (re-read on 401) and alert when a credential "
            "is within 24h of expiry.",
        ),
        (
            "Fail closed with a clear signal",
            "Return a 503 with an explicit auth-failure reason instead of an opaque 500 so the next "
            "incident is diagnosable from the log alone.",
        ),
    ],
    "rate_limit": [
        (
            "Confirm who is throttling whom",
            "Check the dependency's rate-limit headers (X-RateLimit-*, Retry-After) and compare the "
            "request rate at the incident timestamp with the configured quota.",
        ),
        (
            "Queue and back off instead of hammering",
            "Honour Retry-After, add jittered exponential backoff and a bounded internal queue so "
            "bursts are smoothed rather than dropped.",
        ),
        (
            "Request a quota change or shard the traffic",
            "If the legitimate rate now exceeds the quota, request an increase and/or partition the "
            "calls by tenant key.",
        ),
    ],
    "serialization": [
        (
            "Diff the payload against the expected schema",
            "Capture one failing payload (redacted) and validate it against the consumer schema to "
            "find the field that changed type or became required.",
        ),
        (
            "Version the contract",
            "Add a schema version to the message and reject unknown versions explicitly instead of "
            "failing during parse.",
        ),
        (
            "Add a dead-letter path",
            "Route unparseable messages to a DLQ with the raw body so a bad producer cannot wedge "
            "the consumer.",
        ),
    ],
    "validation": [
        (
            "Trace the invalid value back to its entry point",
            "Log the offending field and caller at the boundary; the goal is to reject it there "
            "rather than inside business logic.",
        ),
        (
            "Add boundary validation",
            "Validate the request/event at the edge (pydantic/zod schema) and return a 4xx with the "
            "field name.",
        ),
        (
            "Cover the case with a test",
            "Add the failing input as a regression test so the guard cannot silently disappear.",
        ),
    ],
    "unknown": [
        (
            "Enrich the log capture",
            "Enable structured logging with trace_id/request_id for the affected service so the next "
            "occurrence is diagnosable.",
        ),
        (
            "Reproduce with the captured request",
            "Replay the request against a staging replica with the same build and dependency versions.",
        ),
        (
            "Add a canary signal",
            "Emit a metric for this error path so it is visible before it becomes a page.",
        ),
    ],
}

_STEP_META: list[tuple[str, str]] = [("sre", "10m"), ("backend", "30m"), ("backend", "45m")]

VALID_SEVERITIES = ("critical", "high", "medium", "low")


def _top_hit(
    hits: list[dict[str, Any]] | None, threshold: float
) -> tuple[dict[str, Any] | None, bool]:
    if not hits:
        return None, False
    top = hits[0]
    recurring = bool(top.get("fingerprint_match")) or float(top.get("score") or 0) >= threshold
    return top, recurring


def _location(parsed: dict[str, Any]) -> str:
    file_path = parsed.get("file") or "unknown file"
    line = parsed.get("line")
    return f"{file_path}:{line}" if line else file_path


def build_rca_heuristic(
    parsed: dict[str, Any],
    git: dict[str, Any] | None,
    hits: list[dict[str, Any]] | None,
    *,
    recurring_threshold: float = 0.82,
) -> dict[str, Any]:
    """Correlate commit history + incident memory into a structured RCA."""

    git = git or {}
    category = parsed.get("category") or "unknown"
    suspect = git.get("suspect")
    code = git.get("code") or {}
    top_hit, recurring = _top_hit(hits, recurring_threshold)

    evidence: list[dict[str, Any]] = []
    reasoning: list[str] = []
    confidence = 0.42

    if suspect:
        short_sha = (suspect.get("sha") or "")[:7]
        overlap = bool(suspect.get("touches_failing_line"))
        reasoning.append(
            f"Commit {short_sha} (“{(suspect.get('message') or '')[:90]}”, by "
            f"{suspect.get('author') or 'unknown'}, {suspect.get('days_before_incident', '?')} day(s) "
            f"before the incident) is the most recent change to {git.get('path') or parsed.get('file')}. "
            f"It touches {suspect.get('additions', 0)} added / {suspect.get('deletions', 0)} removed "
            "line(s) "
            + (
                "and its hunk overlaps the failing line in the stack trace."
                if overlap
                else "although its hunk does not overlap the failing line."
            )
        )
        confidence += 0.2 if overlap else 0.12
        evidence.append(
            {
                "source": "commit",
                "label": f"{short_sha} · {(suspect.get('message') or '')[:70]}",
                "detail": f"{suspect.get('author') or 'unknown'} · {suspect.get('date') or 'unknown date'}",
                "url": suspect.get("html_url"),
            }
        )

    if top_hit and recurring:
        reasoning.append(
            f"This signature matches incident {top_hit.get('id')} (“{top_hit.get('summary')}”, "
            f"similarity {top_hit.get('score')}). It was resolved before by: "
            f"{top_hit.get('resolution')}"
        )
        confidence += 0.2
        evidence.append(
            {
                "source": "memory",
                "label": f"{top_hit.get('id')} · {top_hit.get('summary')}",
                "detail": f"resolved in {top_hit.get('resolved_in') or 'unknown PR'} "
                f"(score {top_hit.get('score')})",
                "url": None,
            }
        )

    if code.get("excerpt"):
        evidence.append(
            {
                "source": "code",
                "label": f"{code.get('path')}:{code.get('target_line') or parsed.get('line')}",
                "detail": (code.get("text") or "")[:200],
                "url": None,
            }
        )

    reasoning.append(CATEGORY_CAUSE.get(category, CATEGORY_CAUSE["unknown"]))
    evidence.append(
        {
            "source": "log",
            "label": f"{parsed.get('exception_type')} in {parsed.get('function') or 'unknown frame'}",
            "detail": (parsed.get("message") or "")[:240],
            "url": None,
        }
    )
    contributing: list[str] = []
    if not suspect:
        contributing.append(
            "No recent commit touches the failing file — the regression may live in a dependency, a "
            "config value or an infrastructure change."
        )
    if parsed.get("truncated"):
        contributing.append("The log payload was truncated, so some frames may be missing.")
    if category in {"connection", "dependency_timeout", "database"}:
        contributing.append(
            "Correlate with the deploy timeline and the dependency's own incident history at the same "
            "timestamp."
        )
    if git.get("error"):
        contributing.append(f"GitHub inspection was incomplete: {git['error']}")

    severity = parsed.get("severity") or "medium"
    if recurring and severity in {"medium", "low"}:
        severity = "high"
    severity = severity if severity in VALID_SEVERITIES else "medium"

    return {
        "summary": f"{parsed.get('service') or 'service'} · "
        f"{parsed.get('exception_type')} at {_location(parsed)}",
        "root_cause": " ".join(reasoning),
        "category": category,
        "severity": severity,
        "confidence": round(min(0.95, confidence), 2),
        "evidence": evidence,
        "contributing_factors": contributing,
        "is_recurring": recurring,
        "previous_incident": (
            {
                "id": top_hit.get("id"),
                "summary": top_hit.get("summary"),
                "resolution": top_hit.get("resolution"),
                "resolved_in": top_hit.get("resolved_in"),
                "score": top_hit.get("score"),
                "fingerprint_match": bool(top_hit.get("fingerprint_match")),
            }
            if top_hit
            else None
        ),
        "suspect_commit": (
            {
                "sha": suspect.get("sha"),
                "message": suspect.get("message"),
                "author": suspect.get("author"),
                "date": suspect.get("date"),
                "url": suspect.get("html_url"),
                "additions": suspect.get("additions"),
                "deletions": suspect.get("deletions"),
                "touches_failing_line": bool(suspect.get("touches_failing_line")),
            }
            if suspect
            else None
        ),
        "generated_by": "heuristic",
    }


# ---------------------------------------------------------------------------
# prompt building + LLM/heuristic merging
# ---------------------------------------------------------------------------
RCA_SYSTEM_PROMPT = (
    "You are a principal site-reliability engineer performing root cause analysis on a production "
    "incident. You are given the structured log analysis, the recent commits that touched the "
    "failing file (with their diffs), the source excerpt around the failing line, and similar past "
    "incidents retrieved from incident memory.\n"
    "Decide the most likely root cause, explicitly connecting the evidence (commit, diff, memory, "
    "log). Never invent facts that are not supported by the provided evidence; if the evidence is "
    "thin, say so and lower your confidence.\n"
    "Reply with ONLY a JSON object, no prose:\n"
    '{"summary": str, "root_cause": str, "severity": "critical|high|medium|low", '
    '"confidence": number_between_0_and_1, "contributing_factors": [str], '
    '"evidence": [{"source": "commit|memory|code|log", "label": str, "detail": str}]}'
)

PLAN_SYSTEM_PROMPT = (
    "You are a principal site-reliability engineer writing a remediation plan that a human will "
    "review before anything is executed in production.\n"
    "Produce concrete, ordered, verifiable steps (short imperative title + how to do it, mentioning "
    "the specific file, command or config). Prefer the smallest change that removes the failure "
    "mode. Include a rollback and how to verify the fix.\n"
    "Reply with ONLY a JSON object, no prose:\n"
    '{"summary": str, "steps": [{"title": str, "detail": str, "owner": "sre|backend|agent", '
    '"effort": str}], "verification": [str], "rollback": str, "risk": "low|medium|high"}'
)


def _evidence_digest(git: dict[str, Any]) -> dict[str, Any]:
    suspect = git.get("suspect") or {}
    return {
        "resolved_path": git.get("path"),
        "suspect_commit": {
            "sha": suspect.get("sha"),
            "message": suspect.get("full_message") or suspect.get("message"),
            "author": suspect.get("author"),
            "date": suspect.get("date"),
            "additions": suspect.get("additions"),
            "deletions": suspect.get("deletions"),
            "touches_failing_line": suspect.get("touches_failing_line"),
            "files": [
                {
                    "filename": item.get("filename"),
                    "status": item.get("status"),
                    "patch": (item.get("patch") or "")[:1200],
                }
                for item in (suspect.get("files") or [])[:2]
            ],
        }
        if suspect
        else None,
        "other_commits": [
            {
                "sha": item.get("sha", "")[:7],
                "message": item.get("message"),
                "author": item.get("author"),
            }
            for item in (git.get("commits") or [])[1:5]
        ],
        "code_excerpt": (git.get("code") or {}).get("excerpt"),
        "github_error": git.get("error"),
    }


def build_rca_user_prompt(
    parsed: dict[str, Any], git: dict[str, Any] | None, hits: list[dict[str, Any]] | None
) -> str:
    return json.dumps(
        {
            "log_analysis": parsed,
            "github": _evidence_digest(git or {}),
            "similar_incidents": [
                {
                    "id": item.get("id"),
                    "summary": item.get("summary"),
                    "root_cause": item.get("root_cause"),
                    "resolution": item.get("resolution"),
                    "score": item.get("score"),
                }
                for item in (hits or [])[:3]
            ],
        },
        indent=2,
        ensure_ascii=False,
    )[:12000]


def merge_rca(llm_rca: dict[str, Any] | None, heuristic: dict[str, Any]) -> dict[str, Any]:
    """Keep deterministic facts, take the model's judgement where it is valid."""

    if not llm_rca:
        return heuristic
    merged = dict(heuristic)
    if isinstance(llm_rca.get("summary"), str) and llm_rca["summary"].strip():
        merged["summary"] = llm_rca["summary"].strip()[:300]
    if isinstance(llm_rca.get("root_cause"), str) and len(llm_rca["root_cause"].strip()) > 20:
        merged["root_cause"] = llm_rca["root_cause"].strip()[:4000]
    severity = str(llm_rca.get("severity", "")).lower()
    if severity in VALID_SEVERITIES:
        merged["severity"] = severity
    try:
        confidence = float(llm_rca.get("confidence"))
    except (TypeError, ValueError):
        confidence = None
    if confidence is not None:
        merged["confidence"] = round(min(0.99, max(0.05, confidence)), 2)
    factors = llm_rca.get("contributing_factors")
    if isinstance(factors, list):
        cleaned = [str(item).strip()[:300] for item in factors if str(item).strip()]
        if cleaned:
            merged["contributing_factors"] = cleaned[:6]
    evidence = llm_rca.get("evidence")
    if isinstance(evidence, list):
        cleaned_evidence = [
            {
                "source": str(item.get("source") or "llm")[:20],
                "label": str(item.get("label") or "")[:200],
                "detail": str(item.get("detail") or "")[:400],
                "url": item.get("url") if isinstance(item.get("url"), str) else None,
            }
            for item in evidence
            if isinstance(item, dict) and item.get("label")
        ]
        if cleaned_evidence:
            merged["evidence"] = cleaned_evidence[:6]
    merged["generated_by"] = "llm"
    return merged


# ---------------------------------------------------------------------------
# remediation planning
# ---------------------------------------------------------------------------
DEFAULT_VERIFICATION = [
    "Replay the failing request/payload against staging and confirm this exact exception no longer occurs.",
    "Watch the error rate for this signature (fingerprint) for 15 minutes after the change ships.",
    "Check that the new regression test fails on the old code and passes on the fix.",
]

DEFAULT_ROLLBACK = (
    "Revert the commit (or flip the feature flag back) and confirm the signature's error rate returns "
    "to its pre-change baseline within one scrape interval."
)


def build_patch_draft(
    parsed: dict[str, Any], git: dict[str, Any] | None, category: str
) -> dict[str, Any] | None:
    """A human-reviewable draft diff for the cases where a one-line skeleton is honest."""

    git = git or {}
    code = git.get("code") or {}
    path = code.get("path") or git.get("path") or parsed.get("file")
    line = parsed.get("line")
    target = (code.get("text") or "").strip()
    if not path or not line:
        return None

    if category == "null_reference" and target:
        diff = "\n".join(
            [
                f"--- a/{path}",
                f"+++ b/{path}",
                f"@@ -{line},1 +{line},5 @@",
                f"-{target}",
                "+    if value is None:  # DRAFT: replace `value` with the nullable expression",
                f'+        logger.warning("null value at {path}:{line}")',
                "+        return None",
                f"+{target}",
            ]
        )
        return {
            "file": path,
            "summary": "Guard the null/undefined dereference before it is used",
            "diff": diff,
            "applies_to_line": line,
        }

    if category in {"connection", "dependency_timeout", "rate_limit"}:
        return {
            "file": path,
            "summary": "Wrap the outbound call in a bounded retry + circuit breaker",
            "diff": None,
            "note": (
                "This fix changes client wiring rather than a single line, so no automatic diff is "
                "proposed — see steps 2 and 3 of the plan."
            ),
            "applies_to_line": line,
        }

    return {
        "file": path,
        "summary": "Add focused logging + a regression test around the failing branch",
        "diff": None,
        "note": "No safe automatic patch for this failure class; implement the plan steps by hand.",
        "applies_to_line": line,
    }


def build_plan_user_prompt(
    parsed: dict[str, Any],
    git: dict[str, Any] | None,
    rca: dict[str, Any] | None,
    *,
    feedback: str | None = None,
) -> str:
    return json.dumps(
        {
            "log_analysis": parsed,
            "root_cause_analysis": {
                "summary": (rca or {}).get("summary"),
                "root_cause": (rca or {}).get("root_cause"),
                "severity": (rca or {}).get("severity"),
                "category": (rca or {}).get("category"),
                "confidence": (rca or {}).get("confidence"),
                "previous_incident": (rca or {}).get("previous_incident"),
            },
            "github": _evidence_digest(git or {}),
            "reviewer_feedback": feedback,
        },
        indent=2,
        ensure_ascii=False,
    )[:12000]


def merge_plan(llm_plan: dict[str, Any] | None, heuristic: dict[str, Any]) -> dict[str, Any]:
    if not llm_plan:
        return heuristic
    merged = dict(heuristic)
    if isinstance(llm_plan.get("summary"), str) and llm_plan["summary"].strip():
        merged["summary"] = llm_plan["summary"].strip()[:400]
    raw_steps = llm_plan.get("steps")
    if isinstance(raw_steps, list):
        steps: list[dict[str, Any]] = []
        for index, item in enumerate(raw_steps[:8], start=1):
            if not isinstance(item, dict) or not item.get("title"):
                continue
            steps.append(
                {
                    "order": index,
                    "title": str(item.get("title"))[:200],
                    "detail": str(item.get("detail") or "")[:1200],
                    "owner": str(item.get("owner") or "backend")[:20],
                    "effort": str(item.get("effort") or "")[:20],
                }
            )
        if steps:
            merged["steps"] = steps
    verification = llm_plan.get("verification")
    if isinstance(verification, list):
        cleaned = [str(item)[:400] for item in verification if str(item).strip()]
        if cleaned:
            merged["verification"] = cleaned[:6]
    if isinstance(llm_plan.get("rollback"), str) and llm_plan["rollback"].strip():
        merged["rollback"] = llm_plan["rollback"].strip()[:800]
    risk = str(llm_plan.get("risk", "")).lower()
    if risk in {"low", "medium", "high"}:
        merged["risk"] = risk
    merged["generated_by"] = "llm"
    return merged


def build_plan_heuristic(
    parsed: dict[str, Any],
    git: dict[str, Any] | None,
    rca: dict[str, Any] | None,
    *,
    feedback: str | None = None,
    revision: int = 0,
) -> dict[str, Any]:
    git = git or {}
    rca = rca or {}
    category = rca.get("category") or parsed.get("category") or "unknown"
    template = CATEGORY_PLAN.get(category) or CATEGORY_PLAN["unknown"]

    steps: list[dict[str, Any]] = []
    previous = rca.get("previous_incident")
    if previous and previous.get("resolution"):
        steps.append(
            {
                "title": f"Re-apply the known fix from {previous.get('id')}",
                "detail": str(previous["resolution"])[:600],
                "owner": "backend",
                "effort": "20m",
            }
        )
    for index, (title, detail) in enumerate(template):
        owner, effort = _STEP_META[min(index, len(_STEP_META) - 1)]
        steps.append({"title": title, "detail": detail, "owner": owner, "effort": effort})

    if feedback:
        steps.insert(
            0,
            {
                "title": "Address the reviewer's feedback",
                "detail": str(feedback)[:600],
                "owner": "agent",
                "effort": "5m",
            },
        )
    for order, step in enumerate(steps, start=1):
        step["order"] = order

    severity = rca.get("severity") or parsed.get("severity") or "medium"
    risk = {"critical": "high", "high": "medium"}.get(str(severity), "low")
    location = _location(parsed)
    confidence = float(rca.get("confidence") or 0)
    summary = f"{len(steps)}-step remediation for {parsed.get('exception_type')} at {location}"
    if revision:
        summary += f" (revision {revision})"

    return {
        "summary": summary,
        "steps": steps,
        "patch": build_patch_draft(parsed, git, category),
        "verification": list(DEFAULT_VERIFICATION),
        "rollback": DEFAULT_ROLLBACK,
        "risk": risk,
        "issue": {
            "title": f"[RCA] {parsed.get('exception_type')}: {(parsed.get('message') or '')[:80]} "
            f"@ {location}",
            "labels": ["root-cause-analysis", f"severity:{severity}", f"category:{category}"],
        },
        "generated_by": "heuristic",
        "revision": revision,
        "adjustments": [str(feedback)] if feedback else [],
        "confidence_note": (
            "High-confidence RCA — safe to act on the first step."
            if confidence >= 0.7
            else "Medium-confidence RCA — validate the hypothesis before applying a fix."
        ),
    }
