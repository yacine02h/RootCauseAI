"""Markdown rendering of the Root Cause Analysis report.

The same document is written to ``reports/<incident_id>.md``, used as the body
of the GitHub issue, and served by ``GET /api/triage/<id>/report``.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any


def _bullets(items: list[str], empty: str = "_none_") -> str:
    if not items:
        return empty
    return "\n".join(f"- {item}" for item in items)


def render_rca_report(
    *,
    incident_id: str,
    parsed: dict[str, Any] | None,
    git: dict[str, Any] | None,
    memory: list[dict[str, Any]] | None,
    rca: dict[str, Any] | None,
    plan: dict[str, Any] | None,
    approval: dict[str, Any] | None = None,
    action: dict[str, Any] | None = None,
    generated_at: str | None = None,
) -> str:
    parsed = parsed or {}
    git = git or {}
    rca = rca or {}
    plan = plan or {}
    approval = approval or {}
    action = action or {}
    generated_at = generated_at or datetime.now(UTC).isoformat(timespec="seconds")

    location = parsed.get("file") or "unknown file"
    if parsed.get("line"):
        location = f"{location}:{parsed['line']}"

    lines: list[str] = [
        f"# Root Cause Analysis — {incident_id}",
        "",
        f"**Summary:** {rca.get('summary') or parsed.get('exception_type', 'n/a')}",
        "",
        "| Field | Value |",
        "| --- | --- |",
        f"| Service | `{parsed.get('service') or 'unknown'}` |",
        f"| Exception | `{parsed.get('exception_type') or 'unknown'}` |",
        f"| Location | `{location}` |",
        f"| Category | {parsed.get('category') or 'unknown'} |",
        f"| Severity | **{rca.get('severity') or parsed.get('severity') or 'medium'}** |",
        f"| Confidence | {rca.get('confidence', 'n/a')} |",
        f"| Recurring | {'yes' if rca.get('is_recurring') else 'no'} |",
        f"| Fingerprint | `{parsed.get('fingerprint') or 'n/a'}` |",
        f"| Repository | `{git.get('repo') or 'n/a'}` |",
        f"| Generated at | {generated_at} |",
        f"| Analysis by | {rca.get('generated_by') or 'heuristic'} |",
        "",
        "## Root cause",
        "",
        rca.get("root_cause") or "_No root cause determined._",
        "",
        "## Evidence",
        "",
    ]

    evidence = rca.get("evidence") or []
    if evidence:
        for item in evidence:
            label = item.get("label") or "evidence"
            detail = item.get("detail") or ""
            url = item.get("url")
            head = f"[{label}]({url})" if url else label
            lines.append(
                f"- **{item.get('source', 'note')}** — {head}" + (f": {detail}" if detail else "")
            )
    else:
        lines.append("_No evidence recorded._")

    lines += [
        "",
        "## Contributing factors",
        "",
        _bullets(rca.get("contributing_factors") or []),
        "",
    ]

    suspect = git.get("suspect")
    if suspect:
        lines += [
            "## Suspect commit",
            "",
            f"- **SHA:** `{suspect.get('sha')}`",
            f"- **Message:** {suspect.get('message')}",
            f"- **Author:** {suspect.get('author')}",
            f"- **Date:** {suspect.get('date')}",
            f"- **Touches failing line:** {'yes' if suspect.get('touches_failing_line') else 'no'}",
        ]
        if suspect.get("html_url"):
            lines.append(f"- **Link:** {suspect['html_url']}")
        for item in (suspect.get("files") or [])[:2]:
            patch = (item.get("patch") or "").strip()
            if not patch:
                continue
            lines += [
                "",
                f"<details><summary>Diff — <code>{item.get('filename')}</code></summary>",
                "",
                "```diff",
                patch[:2500],
                "```",
                "</details>",
            ]
        lines.append("")

    previous = rca.get("previous_incident")
    if previous:
        lines += [
            "## Recurring incident",
            "",
            f"- **Previous incident:** {previous.get('id')} — {previous.get('summary')}",
            f"- **Similarity:** {previous.get('score')}",
            f"- **Resolved in:** {previous.get('resolved_in') or 'unknown'}",
            f"- **Previous resolution:** {previous.get('resolution')}",
            "",
        ]

    hits = memory or []
    lines += ["## Similar incidents in memory", ""]
    if hits:
        for item in hits[:3]:
            lines.append(
                f"- **{item.get('id')}** ({item.get('score')}) — {item.get('summary')}"
                + (f" · resolved in {item.get('resolved_in')}" if item.get("resolved_in") else "")
            )
    else:
        lines.append("_No similar incident found._")
    lines.append("")
    lines += ["## Remediation plan", "", plan.get("summary") or "_No plan generated._", ""]
    for step in plan.get("steps") or []:
        lines.append(
            f"{step.get('order', '-')}. **{step.get('title')}** "
            f"(`{step.get('owner', 'n/a')}`, {step.get('effort', 'n/a')})  \n   {step.get('detail', '')}"
        )

    patch_draft = plan.get("patch")
    if patch_draft:
        lines += [
            "",
            "### Draft patch",
            "",
            f"**{patch_draft.get('summary')}** — `{patch_draft.get('file')}`",
            "",
        ]
        if patch_draft.get("diff"):
            lines += ["```diff", patch_draft["diff"], "```"]
        if patch_draft.get("note"):
            lines.append(patch_draft["note"])

    lines += ["", "### Verification", "", _bullets(plan.get("verification") or []), ""]
    lines += ["### Rollback", "", plan.get("rollback") or "_not specified_", ""]
    lines += [f"**Risk:** {plan.get('risk', 'unknown')}", ""]

    lines += ["## Human approval", ""]
    if approval:
        lines += [
            f"- **Decision:** {approval.get('decision')}",
            f"- **Actor:** {approval.get('actor') or 'reviewer'}",
            f"- **At:** {approval.get('decided_at') or 'n/a'}",
            f"- **Revision approved:** {approval.get('revision', 'n/a')}",
        ]
        if approval.get("feedback"):
            lines.append(f"- **Feedback:** {approval['feedback']}")
        history = approval.get("history") or []
        if history:
            lines.append(
                "- **Decision history:** "
                + " → ".join(
                    f"{item.get('decision')} (rev {item.get('revision')})" for item in history
                )
            )
    else:
        lines.append("_Pending human approval._")
    lines.append("")

    if action:
        lines += ["## Executed action", ""]
        if action.get("dry_run"):
            lines += [
                "- **Mode:** dry run (no GitHub write — set `GITHUB_TOKEN` to open real issues)",
                f"- **Would open issue:** {(action.get('issue') or {}).get('title')}",
            ]
        else:
            issue = action.get("issue") or {}
            lines += [
                f"- **GitHub issue:** {issue.get('html_url') or 'not created'}",
                f"- **Labels:** {', '.join(issue.get('labels') or []) or 'none'}",
            ]
        lines.append(f"- **Report file:** `{action.get('report_path') or 'n/a'}`")
        lines.append(f"- **Stored in incident memory as:** `{action.get('memory_id') or 'n/a'}`")
        if action.get("error"):
            lines.append(f"- **Error:** {action['error']}")
        lines.append("")

    error_lines = parsed.get("error_lines") or []
    lines += ["## Log signature", "", "```log", *error_lines[:8], "```", ""]

    return "\n".join(lines)
