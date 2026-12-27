"""LangGraph nodes — one investigation responsibility per node.

Every node is an ``async`` function of :class:`TriageState` that returns a
partial state update. Nodes emit trace events through ``get_stream_writer()``
so the FastAPI layer can relay them over SSE in real time.

LLM usage is best-effort: ``invoke_json`` returns ``None`` when no API key is
configured (or the call fails), and each node then falls back to its
deterministic heuristic so the workflow always completes.
"""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime
from typing import Any

from langgraph.config import get_stream_writer
from langgraph.types import interrupt

from ..core.config import get_settings
from ..core.deps import get_github_client, get_memory
from ..core.events import new_event, utc_now_iso
from ..core.llm import invoke_json
from ..services.report import render_rca_report
from ..tools.github_tool import extract_line_excerpt
from ..tools.log_parser import parse_incident_log
from .heuristics import (
    PLAN_SYSTEM_PROMPT,
    RCA_SYSTEM_PROMPT,
    build_plan_heuristic,
    build_plan_user_prompt,
    build_rca_heuristic,
    build_rca_user_prompt,
    merge_plan,
    merge_rca,
)
from .state import TriageState

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# trace helpers
# ---------------------------------------------------------------------------
def _stream_writer() -> Any | None:
    """``get_stream_writer`` raises outside a graph run (e.g. in unit tests)."""

    try:
        return get_stream_writer()
    except Exception:  # noqa: BLE001
        return None


def _emit(
    event_type: str,
    *,
    node: str,
    title: str,
    detail: str | None = None,
    payload: dict[str, Any] | None = None,
    duration_ms: float | None = None,
    incident_id: str = "",
) -> dict[str, Any]:
    event = new_event(
        event_type,
        node=node,
        title=title,
        detail=detail,
        payload=payload,
        duration_ms=duration_ms,
        incident_id=incident_id or None,
    )
    writer = _stream_writer()
    if writer is not None:
        try:
            writer(event)
        except Exception:
            logger.debug("stream writer rejected an event", exc_info=True)
    return event


def _timed(moment: float) -> float:
    return (time.perf_counter() - moment) * 1000.0


def _days_before(date_iso: str | None) -> int | None:
    if not date_iso:
        return None
    try:
        moment = datetime.fromisoformat(date_iso.replace("Z", "+00:00"))
    except ValueError:
        return None
    return max(0, (datetime.now(UTC) - moment).days)


def _patch_touches_line(patch: str | None, line: int | None) -> bool:
    """True when ``line`` falls inside a hunk of the unified diff."""

    if not patch or not line:
        return False
    for raw in patch.splitlines():
        if not raw.startswith("@@"):
            continue
        try:
            plus = raw.split("+")[1].split("@@")[0].strip()
            start = int(plus.split(",")[0])
            length = int(plus.split(",")[1]) if "," in plus else 1
        except (IndexError, ValueError):
            continue
        if start <= line <= start + max(length, 1):
            return True
    return False


# ---------------------------------------------------------------------------
# 1. log parser
# ---------------------------------------------------------------------------
async def parse_logs_node(state: TriageState) -> dict[str, Any]:
    incident_id = state.get("incident_id", "")
    started = time.perf_counter()
    raw_log = state.get("raw_log", "")
    trace = [
        _emit(
            "node_started",
            node="parse_logs",
            title="Parsing the log payload",
            detail=f"{len(raw_log):,} characters received",
            incident_id=incident_id,
        )
    ]

    parsed = parse_incident_log(raw_log, service=state.get("service"))
    location = (
        f"{parsed['file']}:{parsed['line']}"
        if parsed.get("line")
        else (parsed.get("file") or "unknown location")
    )
    trace.append(
        _emit(
            "finding",
            node="parse_logs",
            title=f"{parsed['exception_type']} @ {location}",
            detail=parsed["message"][:400],
            payload=parsed,
            incident_id=incident_id,
        )
    )
    trace.append(
        _emit(
            "node_finished",
            node="parse_logs",
            title="Log parsed",
            detail=(
                f"language={parsed['language']} · severity={parsed['severity']} · "
                f"category={parsed['category']} · fingerprint={parsed['fingerprint']}"
            ),
            payload={"fingerprint": parsed["fingerprint"], "severity": parsed["severity"]},
            duration_ms=_timed(started),
            incident_id=incident_id,
        )
    )
    return {"parsed": parsed, "trace": trace, "status": "investigating"}


# ---------------------------------------------------------------------------
# 2a. GitHub inspector
# ---------------------------------------------------------------------------
async def inspect_git_node(state: TriageState) -> dict[str, Any]:
    settings = get_settings()
    incident_id = state.get("incident_id", "")
    started = time.perf_counter()
    parsed = state.get("parsed") or {}
    repo = (state.get("repo") or settings.github_default_repo or "").strip()

    trace = [
        _emit(
            "node_started",
            node="inspect_git",
            title="Inspecting recent changes on GitHub",
            detail=f"repository: {repo}" if repo else "no repository configured",
            incident_id=incident_id,
        )
    ]
    git: dict[str, Any] = {
        "ok": False,
        "repo": repo,
        "path": None,
        "runtime_path": parsed.get("file"),
        "commits": [],
        "suspect": None,
        "code": None,
        "error": None,
    }

    if not repo:
        git["error"] = (
            "No repository configured — set GITHUB_DEFAULT_REPO or send `repo` with the request."
        )
        trace.append(
            _emit(
                "node_finished",
                node="inspect_git",
                title="Skipped GitHub inspection",
                detail=git["error"],
                duration_ms=_timed(started),
                incident_id=incident_id,
            )
        )
        return {"git": git, "trace": trace}

    client = get_github_client()
    try:
        trace.append(
            _emit(
                "tool_call",
                node="inspect_git",
                title=f"GitHub · resolve {parsed.get('file') or 'file'}",
                detail=f"GET /repos/{repo}/contents/{{candidate paths}}",
                payload={"runtime_path": parsed.get("file")},
                incident_id=incident_id,
            )
        )
        resolved_path, source = await client.resolve_source(repo, parsed.get("file"))
        git["path"] = resolved_path

        if source:
            excerpt = extract_line_excerpt(
                source["content"], parsed.get("line"), settings.code_context_lines
            )
            git["code"] = {"path": resolved_path, "sha": source.get("sha"), **excerpt}
            trace.append(
                _emit(
                    "tool_result",
                    node="inspect_git",
                    title=f"Found {resolved_path} in the repository",
                    detail=(excerpt.get("text") or "")[:300] or "file resolved, no line match",
                    payload={"resolved_path": resolved_path, "excerpt": excerpt["excerpt"][:1500]},
                    incident_id=incident_id,
                )
            )
        else:
            trace.append(
                _emit(
                    "tool_result",
                    node="inspect_git",
                    title="Falling back to repository-wide history",
                    detail=f"{parsed.get('file')} does not exist in {repo}; using the latest commits instead.",
                    incident_id=incident_id,
                )
            )

        trace.append(
            _emit(
                "tool_call",
                node="inspect_git",
                title=f"GitHub · recent commits for {resolved_path or repo}",
                detail=f"GET /repos/{repo}/commits?path={resolved_path or '*'}&per_page={settings.max_commits}",
                incident_id=incident_id,
            )
        )
        commits = await client.recent_commits(repo, path=resolved_path, limit=settings.max_commits)
        git["commits"] = commits
        git["ok"] = True
        suspect = commits[0] if commits else None
        if suspect:
            detail = await client.commit_detail(repo, suspect["sha"], path=resolved_path)
            files = detail.get("files") or []
            suspect = {
                **suspect,
                "full_message": detail.get("message") or suspect.get("message"),
                "files": files,
                "additions": sum(int(item.get("additions") or 0) for item in files),
                "deletions": sum(int(item.get("deletions") or 0) for item in files),
                "days_before_incident": _days_before(suspect.get("date")),
                "touches_failing_line": any(
                    _patch_touches_line(item.get("patch"), parsed.get("line")) for item in files
                ),
            }
            git["suspect"] = suspect

        summary = (
            f"{len(commits)} commit(s); most recent: {suspect['sha'][:7]} "
            f"“{suspect['message'][:70]}”"
            if suspect
            else "no commits found for this path"
        )
        trace.append(
            _emit(
                "tool_result",
                node="inspect_git",
                title="Commit history retrieved",
                detail=summary,
                payload={
                    "commits": [
                        {
                            "sha": item["sha"][:7],
                            "message": item["message"][:90],
                            "author": item["author"],
                        }
                        for item in commits
                    ],
                    "suspect_sha": suspect["sha"] if suspect else None,
                    "touches_failing_line": bool(suspect and suspect["touches_failing_line"]),
                },
                incident_id=incident_id,
            )
        )
    except Exception as exc:  # noqa: BLE001 - GitHub being down must not stop the triage
        git["error"] = str(exc)
        logger.warning("GitHub inspection failed for %s: %s", repo, exc)
        trace.append(
            _emit(
                "tool_result",
                node="inspect_git",
                title="GitHub inspection failed",
                detail=str(exc)[:300],
                incident_id=incident_id,
            )
        )

    trace.append(
        _emit(
            "node_finished",
            node="inspect_git",
            title="GitHub inspection complete",
            detail=git["error"] or f"{len(git['commits'])} commit(s) inspected",
            duration_ms=_timed(started),
            incident_id=incident_id,
        )
    )
    return {"git": git, "trace": trace}


# ---------------------------------------------------------------------------
# 2b. incident memory (RAG)
# ---------------------------------------------------------------------------
async def search_memory_node(state: TriageState) -> dict[str, Any]:
    settings = get_settings()
    incident_id = state.get("incident_id", "")
    started = time.perf_counter()
    parsed = state.get("parsed") or {}

    query = " ".join(
        str(part)
        for part in (
            parsed.get("exception_type"),
            parsed.get("category"),
            parsed.get("message"),
            parsed.get("file"),
            parsed.get("function"),
            parsed.get("service"),
        )
        if part
    )
    trace = [
        _emit(
            "node_started",
            node="search_memory",
            title="Searching incident memory for a recurring signature",
            detail=f"fingerprint {parsed.get('fingerprint', 'n/a')} · backend={settings.memory_backend}",
            incident_id=incident_id,
        )
    ]

    try:
        hits = get_memory().search(
            query, k=settings.memory_hits, fingerprint=parsed.get("fingerprint")
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("Incident memory search failed: %s", exc)
        hits = []
        trace.append(
            _emit(
                "tool_result",
                node="search_memory",
                title="Incident memory unavailable",
                detail=str(exc)[:300],
                incident_id=incident_id,
            )
        )

    recurring = bool(hits) and (
        bool(hits[0].get("fingerprint_match"))
        or float(hits[0].get("score") or 0) >= settings.recurring_threshold
    )

    if hits:
        top = hits[0]
        trace.append(
            _emit(
                "tool_result",
                node="search_memory",
                title=f"{len(hits)} similar incident(s) found",
                detail=(
                    f"top match {top.get('id')} · score {top.get('score')}"
                    f"{' · exact signature match' if top.get('fingerprint_match') else ''}"
                ),
                payload={
                    "hits": [
                        {
                            "id": item.get("id"),
                            "summary": item.get("summary"),
                            "score": item.get("score"),
                            "resolved_in": item.get("resolved_in"),
                            "resolution": item.get("resolution"),
                        }
                        for item in hits[:3]
                    ],
                    "recurring": recurring,
                },
                incident_id=incident_id,
            )
        )
        if recurring:
            trace.append(
                _emit(
                    "finding",
                    node="search_memory",
                    title=f"Recurring incident: {top.get('id')}",
                    detail=(top.get("resolution") or "")[:400],
                    payload={"memory_id": top.get("id"), "resolved_in": top.get("resolved_in")},
                    incident_id=incident_id,
                )
            )
    else:
        trace.append(
            _emit(
                "tool_result",
                node="search_memory",
                title="No similar incident found",
                detail="This signature has not been seen before in incident memory.",
                incident_id=incident_id,
            )
        )

    trace.append(
        _emit(
            "node_finished",
            node="search_memory",
            title="Incident memory search complete",
            detail=f"{len(hits)} hit(s) · recurring={recurring}",
            duration_ms=_timed(started),
            incident_id=incident_id,
        )
    )
    return {"memory": hits, "trace": trace}


# ---------------------------------------------------------------------------
# 3. root cause analyzer
# ---------------------------------------------------------------------------
async def analyze_root_cause_node(state: TriageState) -> dict[str, Any]:
    settings = get_settings()
    incident_id = state.get("incident_id", "")
    started = time.perf_counter()
    parsed = state.get("parsed") or {}
    git = state.get("git") or {}
    hits = state.get("memory") or []

    trace = [
        _emit(
            "node_started",
            node="analyze_root_cause",
            title="Correlating evidence into a root cause",
            detail=f"{len(git.get('commits') or [])} commit(s) · {len(hits)} memory hit(s) · "
            f"llm={'on' if settings.llm_enabled else 'off'}",
            incident_id=incident_id,
        )
    ]

    baseline = build_rca_heuristic(
        parsed, git, hits, recurring_threshold=settings.recurring_threshold
    )
    rca = baseline
    if settings.llm_enabled:
        trace.append(
            _emit(
                "tool_call",
                node="analyze_root_cause",
                title=f"LLM · {settings.llm_model}",
                detail="reasoning over the log analysis, commit diffs and incident memory",
                incident_id=incident_id,
            )
        )
        llm_rca = await invoke_json(RCA_SYSTEM_PROMPT, build_rca_user_prompt(parsed, git, hits))
        rca = merge_rca(llm_rca, baseline)
        trace.append(
            _emit(
                "tool_result",
                node="analyze_root_cause",
                title="Model reasoning applied"
                if llm_rca
                else "Model call failed — kept heuristics",
                detail=f"generated_by={rca['generated_by']}",
                incident_id=incident_id,
            )
        )
    else:
        trace.append(
            _emit(
                "tool_result",
                node="analyze_root_cause",
                title="No LLM configured — using deterministic heuristics",
                detail="set OPENAI_API_KEY to enable model-generated reasoning",
                incident_id=incident_id,
            )
        )

    trace.append(
        _emit(
            "finding",
            node="analyze_root_cause",
            title=f"Root cause identified · {rca['severity']} · confidence {rca['confidence']}",
            detail=(rca["root_cause"] or "")[:600],
            payload={
                "severity": rca["severity"],
                "confidence": rca["confidence"],
                "category": rca["category"],
                "is_recurring": rca["is_recurring"],
                "generated_by": rca["generated_by"],
            },
            incident_id=incident_id,
        )
    )
    trace.append(
        _emit(
            "node_finished",
            node="analyze_root_cause",
            title="Root cause analysis complete",
            detail=f"{len(rca.get('evidence') or [])} evidence item(s) · {rca['generated_by']}",
            duration_ms=_timed(started),
            incident_id=incident_id,
        )
    )
    return {"rca": rca, "trace": trace}


# ---------------------------------------------------------------------------
# 4. remediation planner
# ---------------------------------------------------------------------------
async def plan_remediation_node(state: TriageState) -> dict[str, Any]:
    settings = get_settings()
    incident_id = state.get("incident_id", "")
    started = time.perf_counter()
    parsed = state.get("parsed") or {}
    git = state.get("git") or {}
    rca = state.get("rca") or {}

    previous_approval = state.get("approval") or {}
    revising = previous_approval.get("decision") in {"reject", "edit"}
    revision = int(state.get("revision") or 0) + (1 if revising else 0)
    feedback = previous_approval.get("feedback") if revising else None
    edited_plan = previous_approval.get("edited_plan") if revising else None

    trace = [
        _emit(
            "node_started",
            node="plan_remediation",
            title=(
                f"Revising the remediation plan (revision {revision})"
                if revising
                else "Drafting the remediation plan"
            ),
            detail=f"feedback: {str(feedback)[:160]}" if feedback else "no reviewer feedback yet",
            incident_id=incident_id,
        )
    ]

    baseline = build_plan_heuristic(parsed, git, rca, feedback=feedback, revision=revision)
    plan = baseline

    if isinstance(edited_plan, dict) and edited_plan:
        plan = _apply_edited_plan(baseline, edited_plan, revision)
        trace.append(
            _emit(
                "tool_result",
                node="plan_remediation",
                title="Reviewer's edited plan accepted",
                detail=f"{len(plan['steps'])} step(s) carried over from the human edit",
                incident_id=incident_id,
            )
        )
    elif settings.llm_enabled:
        trace.append(
            _emit(
                "tool_call",
                node="plan_remediation",
                title=f"LLM · {settings.llm_model}",
                detail="drafting an ordered remediation plan",
                incident_id=incident_id,
            )
        )
        llm_plan = await invoke_json(
            PLAN_SYSTEM_PROMPT, build_plan_user_prompt(parsed, git, rca, feedback=feedback)
        )
        plan = merge_plan(llm_plan, baseline)
        trace.append(
            _emit(
                "tool_result",
                node="plan_remediation",
                title="Plan drafted by the model"
                if llm_plan
                else "Model call failed — kept heuristics",
                detail=f"{len(plan['steps'])} step(s) · risk={plan['risk']}",
                incident_id=incident_id,
            )
        )
    else:
        trace.append(
            _emit(
                "tool_result",
                node="plan_remediation",
                title="Plan drafted from the remediation playbook",
                detail=f"{len(plan['steps'])} step(s) · risk={plan['risk']}",
                incident_id=incident_id,
            )
        )

    trace.append(
        _emit(
            "finding",
            node="plan_remediation",
            title=plan["summary"],
            detail=(
                f"patch draft: {plan['patch']['summary']}"
                if plan.get("patch")
                else "no automatic patch draft for this failure class"
            ),
            payload={"steps": [step["title"] for step in plan["steps"]], "risk": plan["risk"]},
            incident_id=incident_id,
        )
    )
    trace.append(
        _emit(
            "node_finished",
            node="plan_remediation",
            title=f"Remediation plan ready (revision {revision})",
            detail=f"{len(plan['steps'])} step(s) · risk={plan['risk']} · by {plan['generated_by']}",
            duration_ms=_timed(started),
            incident_id=incident_id,
        )
    )
    # Emitted here (not in human_approval) because a node that called interrupt()
    # is re-executed from the top on resume, which would duplicate the event.
    # One plan revision == exactly one approval request.
    trace.append(
        _emit(
            "approval_required",
            node="human_approval",
            title=f"Approval required for revision {revision}",
            detail=(plan.get("summary") or "")[:300],
            payload={
                "request_id": approval_request_id(incident_id, revision),
                "question": "Review the RCA and the remediation plan, then approve, reject or edit it.",
                "revision": revision,
                "allowed_decisions": ["approve", "reject", "edit"],
                "rca": rca,
                "plan": plan,
            },
            incident_id=incident_id,
        )
    )
    return {"plan": plan, "revision": revision, "trace": trace}


def _apply_edited_plan(
    baseline: dict[str, Any], edited: dict[str, Any], revision: int
) -> dict[str, Any]:
    """Honour a human edit instead of regenerating the plan."""

    plan = dict(baseline)
    raw_steps = edited.get("steps")
    if isinstance(raw_steps, list):
        steps: list[dict[str, Any]] = []
        for index, item in enumerate(raw_steps[:10], start=1):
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
            plan["steps"] = steps
    for field in ("summary", "rollback"):
        value = edited.get(field)
        if isinstance(value, str) and value.strip():
            plan[field] = value.strip()[:800]
    if isinstance(edited.get("verification"), list):
        cleaned = [str(item)[:400] for item in edited["verification"] if str(item).strip()]
        if cleaned:
            plan["verification"] = cleaned[:6]
    risk = str(edited.get("risk", "")).lower()
    if risk in {"low", "medium", "high"}:
        plan["risk"] = risk
    plan["generated_by"] = "human-edit"
    plan["revision"] = revision
    return plan


def approval_request_id(incident_id: str, revision: int) -> str:
    """Stable id for one approval request (one plan revision)."""

    return f"{incident_id}-rev{revision}"


_DECISION_VERB = {
    "approve": "approved",
    "reject": "rejected",
    "edit": "requested changes to",
}


def _normalize_decision(
    raw: Any, *, revision: int, previous_history: list[dict[str, Any]] | None
) -> dict[str, Any]:
    if isinstance(raw, dict):
        decision = str(raw.get("decision") or "reject").lower()
        feedback = raw.get("feedback")
        edited_plan = raw.get("edited_plan")
    else:
        decision = str(raw or "reject").lower()
        feedback = None
        edited_plan = None
    if decision not in {"approve", "reject", "edit"}:
        decision = "reject"
    entry = {
        "decision": decision,
        "revision": revision,
        "feedback": str(feedback)[:1000] if feedback else None,
        "actor": "reviewer",
        "decided_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    history = [*(previous_history or []), entry]
    return {
        **entry,
        "edited_plan": edited_plan if isinstance(edited_plan, dict) else None,
        "history": history,
    }


# ---------------------------------------------------------------------------
# 5. human-in-the-loop approval (pauses the graph)
# ---------------------------------------------------------------------------
async def human_approval_node(state: TriageState) -> dict[str, Any]:
    incident_id = state.get("incident_id", "")
    revision = int(state.get("revision") or 0)
    rca = state.get("rca") or {}
    plan = state.get("plan") or {}
    request_id = approval_request_id(incident_id, revision)

    payload = {
        "request_id": request_id,
        "question": "Review the RCA and the remediation plan, then approve, reject or edit it.",
        "revision": revision,
        "allowed_decisions": ["approve", "reject", "edit"],
        "rca": rca,
        "plan": plan,
    }

    # Nothing is emitted before the interrupt: this node is re-executed from the
    # top on every resume, so any event emitted here would be duplicated. The
    # matching `approval_required` event is published once per plan revision by
    # `plan_remediation_node`.
    decision = interrupt(payload)

    trace: list[dict[str, Any]] = []
    previous_approval = state.get("approval") or {}
    approval = _normalize_decision(
        decision, revision=revision, previous_history=previous_approval.get("history")
    )
    trace.append(
        _emit(
            "approval_received",
            node="human_approval",
            title=f"Reviewer {_DECISION_VERB.get(approval['decision'], approval['decision'])} "
            f"revision {revision}",
            detail=(approval.get("feedback") or "")[:300] or None,
            payload={
                "request_id": request_id,
                "decision": approval["decision"],
                "feedback": approval.get("feedback"),
                "revision": revision,
            },
            incident_id=incident_id,
        )
    )
    trace.append(
        _emit(
            "node_finished",
            node="human_approval",
            title=f"Human decision recorded: {approval['decision']}",
            detail=f"revision {revision} · {approval['decided_at']}",
            incident_id=incident_id,
        )
    )
    return {
        "approval": approval,
        "status": "approved" if approval["decision"] == "approve" else "revising",
        "trace": trace,
    }


def route_after_approval(state: TriageState) -> str:
    """Conditional edge: approve -> execute, reject/edit -> re-plan."""

    decision = (state.get("approval") or {}).get("decision")
    return "execute_action" if decision == "approve" else "plan_remediation"


# ---------------------------------------------------------------------------
# 6. action node (only reachable after human approval)
# ---------------------------------------------------------------------------
async def execute_action_node(state: TriageState) -> dict[str, Any]:
    settings = get_settings()
    incident_id = state.get("incident_id", "")
    started = time.perf_counter()
    parsed = state.get("parsed") or {}
    git = state.get("git") or {}
    hits = state.get("memory") or []
    rca = state.get("rca") or {}
    plan = state.get("plan") or {}
    approval = state.get("approval") or {}

    trace = [
        _emit(
            "node_started",
            node="execute_action",
            title="Executing the approved action",
            detail=f"decision={approval.get('decision')} · revision={approval.get('revision')}",
            incident_id=incident_id,
        )
    ]

    report_markdown = render_rca_report(
        incident_id=incident_id,
        parsed=parsed,
        git=git,
        memory=hits,
        rca=rca,
        plan=plan,
        approval=approval,
        generated_at=utc_now_iso(),
    )
    report_path = settings.reports_dir / f"{incident_id}.md"
    try:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(report_markdown, encoding="utf-8")
        trace.append(
            _emit(
                "tool_result",
                node="execute_action",
                title="RCA report written to disk",
                detail=str(report_path),
                payload={"report_path": str(report_path), "bytes": len(report_markdown)},
                incident_id=incident_id,
            )
        )
    except OSError as exc:
        logger.warning("Could not write the RCA report: %s", exc)

    issue_spec = plan.get("issue") or {}
    issue_title = (
        issue_spec.get("title") or f"[RCA] {parsed.get('exception_type')} in {incident_id}"
    )
    issue_labels = issue_spec.get("labels") or ["root-cause-analysis"]

    action: dict[str, Any] = {
        "dry_run": True,
        "issue": {"title": issue_title, "labels": issue_labels, "html_url": None, "number": None},
        "report_path": str(report_path),
        "memory_id": None,
        "error": None,
    }

    repo = (git.get("repo") or state.get("repo") or "").strip()
    if settings.github_write_enabled and repo:
        trace.append(
            _emit(
                "tool_call",
                node="execute_action",
                title=f"GitHub · POST /repos/{repo}/issues",
                detail=issue_title[:160],
                payload={"labels": issue_labels},
                incident_id=incident_id,
            )
        )
        try:
            created = await get_github_client().create_issue(
                repo, title=issue_title, body=report_markdown, labels=issue_labels
            )
            action.update(
                {"dry_run": False, "issue": {**action["issue"], **created, "labels": issue_labels}}
            )
            trace.append(
                _emit(
                    "tool_result",
                    node="execute_action",
                    title=f"GitHub issue #{created.get('number')} opened",
                    detail=created.get("html_url") or "",
                    payload=created,
                    incident_id=incident_id,
                )
            )
        except Exception as exc:  # noqa: BLE001
            action["error"] = str(exc)
            logger.warning("Could not open a GitHub issue: %s", exc)
            trace.append(
                _emit(
                    "tool_result",
                    node="execute_action",
                    title="GitHub issue was not created",
                    detail=str(exc)[:300],
                    incident_id=incident_id,
                )
            )
    else:
        trace.append(
            _emit(
                "tool_result",
                node="execute_action",
                title="Dry run — no GitHub write",
                detail=(
                    "GITHUB_TOKEN is not configured (or no repo was given), so the RCA was written "
                    "locally and would be posted as an issue."
                ),
                incident_id=incident_id,
            )
        )
    try:
        memory_record = {
            "fingerprint": parsed.get("fingerprint"),
            "summary": rca.get("summary") or parsed.get("exception_type"),
            "service": parsed.get("service") or state.get("service") or "unknown",
            "exception_type": parsed.get("exception_type"),
            "file": git.get("path") or parsed.get("file"),
            "category": rca.get("category") or parsed.get("category"),
            "severity": rca.get("severity") or parsed.get("severity"),
            "root_cause": rca.get("root_cause"),
            "resolution": "; ".join(
                f"{step.get('order')}. {step.get('title')}" for step in (plan.get("steps") or [])
            )[:800],
            "resolved_in": (action.get("issue") or {}).get("html_url"),
            "incident_id": incident_id,
            "source": "agent",
        }
        action["memory_id"] = get_memory().add(memory_record)
        trace.append(
            _emit(
                "tool_result",
                node="execute_action",
                title="Incident stored in memory",
                detail=f"future occurrences will match {action['memory_id']}",
                incident_id=incident_id,
            )
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("Could not store the incident in memory: %s", exc)

    trace.append(
        _emit(
            "node_finished",
            node="execute_action",
            title="Action complete",
            detail="dry run"
            if action["dry_run"]
            else f"issue {(action['issue'] or {}).get('html_url')}",
            duration_ms=_timed(started),
            incident_id=incident_id,
        )
    )
    return {"action": action, "status": "completed", "trace": trace}
