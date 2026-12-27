# Architecture deep dive

This document describes the internals that the README only summarises: the state schema, the
trace-event contract, what each node is allowed to do, and how the paused approval loop works.

## Request lifecycle

```mermaid
sequenceDiagram
    autonumber
    participant UI as Browser (React)
    participant API as FastAPI
    participant R as TriageRunner
    participant G as LangGraph (thread = incident id)
    participant H as TraceHub
    participant GH as GitHub API
    participant M as Incident memory

    UI->>API: POST /api/triage {log_text, repo}
    API->>R: start()
    R-->>API: incident_id
    API-->>UI: 202 {incident_id, stream_url}
    UI->>API: GET /triage/{id}/stream (EventSource)
    API->>H: subscribe(id)
    par parallel superstep
        R->>G: astream(initial_state)
        G->>G: parse_logs
        G->>GH: inspect_git (commits, diffs, contents)
        G->>M: search_memory (RAG)
    end
    G->>G: analyze_root_cause → plan_remediation
    G-->>H: approval_required {request_id, rca, plan}
    H-->>UI: SSE event: trace
    G--xR: interrupt() — thread checkpointed, graph paused
    UI->>API: POST /triage/{id}/approve {decision, feedback}
    API->>R: approve() → Command(resume=…)
    alt reject / edit
        G->>G: plan_remediation (revision + 1, feedback applied)
        G--xR: interrupt() again
    else approve
        G->>G: execute_action (report + GitHub issue + memory write)
        G-->>H: incident_completed
    end
```

## State schema

`backend/app/graph/state.py`. LangGraph merges each node's return value into the state;
`trace` and `errors` use additive reducers, everything else is last-write-wins.

| Field | Written by | Contents |
| --- | --- | --- |
| `incident_id`, `raw_log`, `repo`, `service` | API / `initial_state` | Investigation inputs |
| `parsed` | `parse_logs` | Language, exception type/message, failing `file`/`line`/`function`, `severity`, `category`, `fingerprint`, service, `error_lines` |
| `git` | `inspect_git` | `ok`, resolved `path`, `commits[]`, `suspect` (commit + files + `touches_failing_line`), `code` (excerpt window), `error` |
| `memory` | `search_memory` | Ranked hits with `score` and `fingerprint_match` |
| `rca` | `analyze_root_cause` | `summary`, `root_cause`, `severity`, `confidence`, `evidence[]`, `contributing_factors[]`, `is_recurring`, `previous_incident`, `suspect_commit`, `generated_by` |
| `plan` | `plan_remediation` | `steps[]`, `patch`, `verification[]`, `rollback`, `risk`, `issue {title, labels}`, `revision`, `adjustments[]` |
| `approval` | `human_approval` | Last decision + `history[]` (one entry per decision) |
| `revision` | `plan_remediation` | 0 for the first plan, +1 per re-plan |
| `action` | `execute_action` | `dry_run`, `issue {number, html_url, labels}`, `report_path`, `memory_id`, `error` |
| `status` | several | `queued → investigating → awaiting_approval → revising → completed/failed` |
| `trace` | every node | Trace records (same shape as the SSE payload) |

## Node contract

Every node is `async def node(state: TriageState) -> dict[str, Any]` and must:

1. emit `node_started` and a closing `node_finished` with `duration_ms`;
2. emit at least one meaningful event in between (`finding`, `tool_call`, `tool_result`);
3. **never raise** — catch integration failures (`GitHubError`, missing keys, decode errors),
   describe them in an event, and let the investigation continue with degraded data;
4. return only the keys it changed, including `"trace": trace`.

`_emit()` in `nodes.py` writes the same record to the LangGraph custom stream (so it reaches the
SSE hub immediately) and to the returned `trace` list (so the snapshot keeps the history even when
no client is connected).

## Trace event contract

Produced by `core/events.py::new_event`, enriched by `TraceHub.publish` with `incident_id`, `seq`
and `ts`.

| Field | Type | Notes |
| --- | --- | --- |
| `type` | string | `incident_created`, `node_started`, `node_finished`, `tool_call`, `tool_result`, `finding`, `approval_required`, `approval_received`, `incident_completed`, `incident_failed` |
| `seq` | int | Monotonic per incident — the UI de-duplicates on it when the stream replays |
| `node` | string \| null | Node id, used by the pipeline indicator and the `NODE_LABELS` map |
| `title` | string | Human-readable one-liner |
| `detail` | string \| null | Secondary line (payload digest, error text, path…) |
| `payload` | object | Structured data for the event type |
| `duration_ms` | number \| null | Only on `node_finished` |
| `ts` | ISO-8601 | UTC, millisecond precision |

Payload highlights:

* `approval_required` → `{request_id, question, revision, allowed_decisions, rca, plan}`
* `approval_received` → `{request_id, decision, feedback, revision}`
* `incident_completed` → the full `summarize_state` view (parsed, git, memory, rca, plan,
  approval, action) — enough for the UI to render the final report without another request.
* `incident_failed` → `{error}`

### Why `approval_required` is not emitted by the approval node

LangGraph re-executes a node from the top when the thread is resumed after `interrupt()`. Any
event emitted before the interrupt would be duplicated on every resume. The approval request is
instead emitted by `plan_remediation`, which runs exactly once per plan revision, and
`request_id` is `<incident_id>-rev<N>` — one request per revision, by construction.

## Streaming internals

`TraceHub` (`core/events.py`) is an in-process pub/sub:

* `publish(incident_id, event)` appends to a bounded per-incident buffer (600 events), stamps
  `seq`, and fans out to subscriber queues. A stalled consumer is dropped from the fan-out — the
  buffer still holds the data and `subscribe` replays from it.
* `subscribe(incident_id)` registers the queue **before** snapshotting the buffer, with no
  `await` in between, so a client never misses or duplicates an event at that boundary.
* Idle streams receive `: keep-alive` comments every `SSE_HEARTBEAT_SECONDS` instead of data, so
  proxies do not time the connection out.
* The SSE endpoint ends the stream after a terminal event (`incident_completed` /
  `incident_failed`) or when the client disconnects, and sets `X-Accel-Buffering: no` for nginx.

## Approval semantics

* `interrupt(payload)` pauses the thread; `graph.aget_state(config)` then reports
  `snapshot.interrupts` and `snapshot.next == ("human_approval",)`.
* `POST /approve` validates the incident is actually paused (waiting for the run to finish
  winding down if necessary) and returns `409` otherwise, then resumes with
  `Command(resume={decision, feedback, edited_plan, actor})`.
* `route_after_approval`: `approve → execute_action`, `reject | edit → plan_remediation`.
* `plan_remediation` treats a previous `reject`/`edit` decision as a revision request:
  `revision += 1`, the reviewer's `feedback` becomes the first plan step, and an `edited_plan`
  from the UI replaces the generated steps verbatim (`generated_by: "human-edit"`).
* `approval.history` accumulates one entry per decision, so the final report shows the full
  approve/reject trail.

## Incident memory

`memory/store.py` exposes `search(query, k, fingerprint)`, `add(record)` and `all()`.

* `local` — JSON file (`data/incident_memory.json`), seeded from `data/seed_incidents.json` on
  first load. Seed records carry a `signature` block that is converted into a `fingerprint` with
  the same `compute_fingerprint()` the parser uses, so a historical incident and a live stack
  trace can match *exactly* rather than approximately.
* `chroma` — `chromadb.PersistentClient` (or `HttpClient` when `CHROMA_HOST` is set). Falls back
  to `local` with a warning if the package or server is unavailable, so memory never blocks
  startup.
* `HashingEmbedder` — 384-dim vector from word tokens (weight 1.0), token bigrams (0.7) and char
  trigrams (0.35), signed-hashed and L2-normalised. Deterministic across processes.

## LLM integration

* `core/llm.py::get_chat_model()` returns `None` without `OPENAI_API_KEY`.
* `invoke_json(system, user)` never raises: on transport errors, timeouts or non-JSON output it
  logs and returns `None`.
* `heuristics.py` builds a complete baseline first. `merge_rca` / `merge_plan` then overlay the
  model's answer field-by-field with validation (severity must be one of four values, confidence
  is clamped to `[0.05, 0.99]`, evidence entries must have a label, steps are re-numbered and
  capped). Facts the tools derive — suspect commit, `touches_failing_line`, memory match, patch
  draft, evidence URLs — are never overwritten by the model.

## Extension points

| Goal | Where |
| --- | --- |
| New investigation step | `graph/nodes.py` + `workflow.py` + `state.py` (+ `NODE_ORDER` in the UI) |
| New tool (Sentry, PagerDuty, Slack) | `tools/`, exposed as a singleton in `core/deps.py`, called from a node |
| Different vector store (pgvector) | Implement `search`/`add`/`all` in `memory/store.py`, extend `build_memory` |
| Horizontal scaling | Shared checkpointer (`langgraph-checkpoint-postgres`) + a Redis-backed `TraceHub` |
| Different model/provider | `OPENAI_BASE_URL` + `LLM_MODEL`, or swap `get_chat_model()` for another LangChain chat model |

