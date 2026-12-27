"""Assembles the triage StateGraph.

    START -> parse_logs ─┬─> inspect_git   ─┐
                         └─> search_memory ─┴─> analyze_root_cause -> plan_remediation
                                                                              │
                                                                     human_approval  ◀──┐
                                                                       │   │             │
                                                        reject/edit ───┘   └── approve ──┼─> execute_action -> END
                                                                                          (loops back to plan_remediation)

``inspect_git`` and ``search_memory`` run in the same superstep (fan-out from
``parse_logs``) and are joined before the analyzer, so GitHub latency overlaps
with the memory lookup. ``human_approval`` calls ``interrupt()``, which pauses
the graph and checkpoints the thread; ``Command(resume=...)`` continues it.
"""

from __future__ import annotations

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from .nodes import (
    analyze_root_cause_node,
    execute_action_node,
    human_approval_node,
    inspect_git_node,
    parse_logs_node,
    plan_remediation_node,
    route_after_approval,
    search_memory_node,
)
from .state import TriageState

NODE_LABELS: dict[str, str] = {
    "parse_logs": "Log Parser",
    "inspect_git": "GitHub Inspector",
    "search_memory": "Incident Memory",
    "analyze_root_cause": "Root Cause Analyzer",
    "plan_remediation": "Remediation Planner",
    "human_approval": "Human Approval",
    "execute_action": "Action Executor",
}

INVESTIGATION_NODES = (
    "parse_logs",
    "inspect_git",
    "search_memory",
    "analyze_root_cause",
    "plan_remediation",
    "human_approval",
    "execute_action",
)


def build_triage_graph(
    checkpointer: BaseCheckpointSaver | None = None,
) -> CompiledStateGraph:
    """Compile the graph. Pass a checkpointer to persist paused threads."""

    builder = StateGraph(TriageState)

    builder.add_node("parse_logs", parse_logs_node)
    builder.add_node("inspect_git", inspect_git_node)
    builder.add_node("search_memory", search_memory_node)
    builder.add_node("analyze_root_cause", analyze_root_cause_node)
    builder.add_node("plan_remediation", plan_remediation_node)
    builder.add_node("human_approval", human_approval_node)
    builder.add_node("execute_action", execute_action_node)

    builder.add_edge(START, "parse_logs")
    # Fan-out: both investigation branches start once the log is parsed.
    builder.add_edge("parse_logs", "inspect_git")
    builder.add_edge("parse_logs", "search_memory")
    # Fan-in: wait for both before analysing.
    builder.add_edge(["inspect_git", "search_memory"], "analyze_root_cause")
    builder.add_edge("analyze_root_cause", "plan_remediation")
    builder.add_edge("plan_remediation", "human_approval")
    builder.add_conditional_edges(
        "human_approval",
        route_after_approval,
        {"plan_remediation": "plan_remediation", "execute_action": "execute_action"},
    )
    builder.add_edge("execute_action", END)

    return builder.compile(checkpointer=checkpointer or InMemorySaver())
