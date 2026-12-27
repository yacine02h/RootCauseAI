<div align="center">

# TriageGraph

**Paste a production stack trace → get a root cause, the commit that probably broke it, a remediation plan, and a pause button before anything touches your repo.**

[![CI](https://github.com/OWNER/triagegraph/actions/workflows/ci.yml/badge.svg)](https://github.com/OWNER/triagegraph/actions/workflows/ci.yml)<!-- replace OWNER/triagegraph with your repo path -->
[![License: MIT](https://img.shields.io/badge/License-MIT-3DA639.svg)](LICENSE)
![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.167-009688?logo=fastapi&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-1.3-1C3C3C)
![React](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black)
![TypeScript](https://img.shields.io/badge/TypeScript-5.9-3178C6?logo=typescript&logoColor=white)

A multi-step AI agent built with **LangGraph** + **FastAPI**, with a live trace console in
**React/TypeScript**. It reads the failing frame out of your logs, checks the recent commits that
touched that file through the **GitHub API**, matches the failure against **past incidents (RAG)**,
writes a **Root Cause Analysis** with a remediation plan — and then **stops** and waits for a human
before opening an issue.

<sub>English · [العربية](README.ar.md)</sub>

</div>

---

## Table of contents

- [The problem](#the-problem)
- [How it works](#how-it-works)
- [What's inside](#whats-inside)
- [Quick start](#quick-start)
- [Try it in 20 seconds](#try-it-in-20-seconds)
- [API](#api)
- [Configuration](#configuration)
- [Under the hood](#under-the-hood)
- [Testing & CI](#testing--ci)
- [Project structure](#project-structure)
- [Design decisions & trade-offs](#design-decisions--trade-offs)
- [Limitations & roadmap](#limitations--roadmap)
- [Contributing](#contributing)
- [Security](#security)
- [License](#license)

---

## The problem

When a service falls over in production, someone has to:

1. read thousands of log lines to find the one that actually failed,
2. guess which of the last twenty deploys broke it,
3. remember whether this exact failure happened three months ago and how it was fixed,
4. write it up for the incident channel — usually at 3am.

TriageGraph automates the reading, the correlating and the drafting, and keeps the *decision*
with a human.

## How it works

```mermaid
flowchart TD
    A[Log / stack trace<br/>POST /api/triage] --> B[1 · parse_logs<br/>failing frame + fingerprint]
    B --> C1[2a · inspect_git<br/>commits · diffs · code excerpt]
    B --> C2[2b · search_memory<br/>RAG over past incidents]
    C1 --> D[3 · analyze_root_cause<br/>cause · severity · evidence]
    C2 --> D
    D --> E[4 · plan_remediation<br/>steps · draft patch · rollback]
    E --> F{5 · human_approval<br/>interrupt&#40;&#41;}
    F -- reject / edit --> E
    F -- approve --> G[6 · execute_action<br/>GitHub issue · RCA report]
    G --> H[(incident memory<br/>updated for next time)]
```

| Node | Responsibility | Degrades to |
| --- | --- | --- |
| `parse_logs` | Extracts exception, failing file/line/function, severity, category, fingerprint | generic extractor for unknown formats |
| `inspect_git` | Resolves a container path to a repo path, fetches commits, unified diffs, source excerpt | repository-wide history, or a skipped step + note |
| `search_memory` | Fingerprint match + cosine similarity over past incidents | empty hit list |
| `analyze_root_cause` | Correlates the evidence into a cause, severity and confidence | deterministic playbook |
| `plan_remediation` | Ordered steps, draft patch, verification, rollback, risk | playbook template per failure category |
| `human_approval` | `interrupt()` — checkpoints the thread and pauses the graph | — |
| `execute_action` | Writes the RCA markdown, opens the GitHub issue, stores the incident | dry run when `GITHUB_TOKEN` is absent |

`inspect_git` and `search_memory` run in the **same superstep** (fan-out from the parser) and are
joined before the analyzer, so GitHub latency overlaps with the memory lookup.

---

## What's inside

| Capability | Where | What it actually does |
| --- | --- | --- |
| **Multi-node agentic workflow** | `backend/app/graph/` | 7 nodes in a `StateGraph` with a real fan-out/fan-in join and a conditional revision loop. |
| **GitHub tool integration** | `backend/app/tools/github_tool.py` | Turns `/srv/app/clients/gateway.py:63` into `app/clients/gateway.py`, then returns the commits that touched it, their unified diffs, and a window of source around the failing line. Flags when a diff hunk overlaps the failing line. |
| **Incident memory (RAG)** | `backend/app/memory/` | Stable failure fingerprint + hashed-embedding cosine search. JSON store by default, ChromaDB (embedded or server) optionally. |
| **Human-in-the-loop approval** | `graph/nodes.py`, `services/runner.py` | LangGraph `interrupt()` + `Command(resume=…)`: the graph is checkpointed and paused; `reject`/`edit` re-plans, `approve` executes. Full decision history is kept. |
| **Live trace streaming (SSE)** | `core/events.py`, `api/routes.py` | Every node publishes structured events to an in-process hub with a replay buffer and monotonic `seq`; the browser reconnects without losing steps. |
| **Graceful degradation** | `core/llm.py`, `graph/heuristics.py` | No `OPENAI_API_KEY`? The agent still finishes a complete RCA using its deterministic playbook. Model output is merged *on top of* the heuristic baseline, so the shape is always complete. |
| **Zero-dependency embeddings** | `memory/embeddings.py` | Word + bigram + char-trigram hashing, L2-normalised. Deterministic across processes, no model download. |
| **Production plumbing** | `Dockerfile`s, `docker-compose.yml`, `.github/workflows/ci.yml` | Non-root container, healthcheck, SSE-safe nginx proxy, optional ChromaDB profile, CI for lint + tests + both builds + image smoke test. |

---

## Quick start

### Docker (whole stack on :8080)

```bash
cp backend/.env.example backend/.env     # keys are optional
docker compose up --build
# UI  → http://localhost:8080
# API → http://localhost:8000/docs
```

### Local

```bash
# Terminal 1 — backend (Python 3.11+)
cd backend
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000

# Terminal 2 — frontend (Node 20+)
cd frontend && npm install && npm run dev            # http://localhost:5173
```

### With `make`

```bash
make install         # pip + npm dependencies
make dev-backend     # :8000
make dev-frontend    # :5173
make check           # what CI runs: lint + all backend tests
```

**No API key is required.** Out of the box the agent runs in heuristic mode and dry-runs the GitHub
write; both are visible in the UI header and in `GET /api/health`.

## Try it in 20 seconds

1. Open the UI (it ships four realistic stack traces — Python, Node, Java, Go).
2. Keep **Python · ConnectionError** and press **Run triage →**.
3. Watch the pipeline light up node by node and the trace stream in:
   the failing frame, the GitHub lookup, the memory hit, the root cause.
4. The graph **pauses**. The RCA card shows the cause, the evidence, the suspect commit and the plan.
5. Press **✎ Request changes**, type `add a rollback drill`, send it — the planner revises and pauses
   again at revision 1. Or press **✓ Approve & execute**.
6. On approval: `backend/reports/<incident-id>.md` is written, the incident is stored in memory
   (the *next* identical trace is flagged `recurring`), and a GitHub issue is opened if
   `GITHUB_TOKEN` is set.

<details>
<summary>What the SSE stream looks like (abridged, from the test suite)</summary>

```jsonc
{"type":"node_started",   "node":"parse_logs",   "title":"Parsing the log payload",                "seq":2}
{"type":"finding",        "node":"parse_logs",   "title":"ConnectionError @ /srv/app/clients/gateway.py:63",
 "detail":"Connection refused: gateway.internal:443", "payload":{"severity":"high","category":"connection"}}
{"type":"node_finished",  "node":"parse_logs",   "title":"Log parsed",                             "seq":5}
{"type":"tool_call",      "node":"inspect_git",  "title":"GitHub · recent commits for app/clients/gateway.py", "seq":6}
{"type":"tool_result",    "node":"search_memory","title":"2 similar incident(s) found",
 "detail":"top match INC-1042 · score 0.99 · exact signature match", "seq":9}
{"type":"finding",        "node":"analyze_root_cause","title":"Root cause identified · high · confidence 0.94", "seq":16}
{"type":"approval_required","node":"human_approval",
 "payload":{"request_id":"29c9db5f6ef5-rev0","revision":0,"allowed_decisions":["approve","reject","edit"]}, "seq":21}
{"type":"approval_received","node":"human_approval","payload":{"decision":"approve","revision":1}, "seq":27}
{"type":"incident_completed","title":"Investigation complete",
 "payload":{"status":"completed","action":{"dry_run":true,"memory_id":"INC-A1B2C3"}}, "seq":31}
```

</details>

---

## API

Base path `/api`; OpenAPI console at `/docs`.

| Method | Path | Purpose |
| --- | --- | --- |
| `POST` | `/triage` | Start an investigation → `202 {incident_id, stream_url, status_url}` |
| `GET` | `/triage/{id}/stream` | **SSE** live trace (`event: trace`, one JSON event per frame) |
| `GET` | `/triage/{id}` | Snapshot: status, pending approval, full state, trace |
| `POST` | `/triage/{id}/approve` | Resume the paused graph: `{decision, feedback?, edited_plan?}` → `202` |
| `GET` | `/triage/{id}/report` | Rendered markdown RCA (available after approval) |
| `GET` | `/incidents` | Investigations handled by this process |
| `GET` | `/memory` | Incident memory contents |
| `GET` | `/health` | Capability probe: LLM on/off, GitHub write on/off, memory backend, seeded incidents |

```bash
# 1. start an investigation
curl -s -X POST http://127.0.0.1:8000/api/triage \
  -H 'content-type: application/json' \
  -d '{"log_text":"ConnectionError: Connection refused: gateway.internal:443","repo":"acme/payments-api","service":"payments-api"}'
# → {"incident_id":"29c9db5f6ef5","status":"queued","stream_url":"/api/triage/29c9db5f6ef5/stream", ...}

# 2. watch it think
curl -N http://127.0.0.1:8000/api/triage/29c9db5f6ef5/stream

# 3a. ask for changes (graph re-plans, revision 1, pauses again)
curl -s -X POST http://127.0.0.1:8000/api/triage/29c9db5f6ef5/approve \
  -H 'content-type: application/json' \
  -d '{"decision":"edit","feedback":"add a rollback drill before the retry step"}'

# 3b. or approve (action node runs once, graph finishes)
curl -s -X POST http://127.0.0.1:8000/api/triage/29c9db5f6ef5/approve \
  -H 'content-type: application/json' -d '{"decision":"approve"}'
```

Approving an incident that is not paused returns `409`; an unknown id returns `404`.
`approval_required.payload` carries `request_id` (`<incident>-rev<N>`), the `rca`, the `plan` and
the allowed decisions — **one plan revision produces exactly one approval request**.

A ready-to-run request collection lives in [`docs/api.http`](docs/api.http) (VS Code REST Client /
JetBrains HTTP client).

### Event contract

`type` is one of `incident_created`, `node_started`, `node_finished`, `tool_call`, `tool_result`,
`finding`, `approval_required`, `approval_received`, `incident_completed`, `incident_failed`; every
frame also carries `seq`, `ts`, `node`, `title`, `detail`, `payload` and (on `node_finished`)
`duration_ms`. The full table lives in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md#trace-event-contract).

## Configuration

All settings come from environment variables (see [`backend/.env.example`](backend/.env.example)).

| Variable | Default | What it does |
| --- | --- | --- |
| `OPENAI_API_KEY` | — | Enables model reasoning. Without it the deterministic playbook is used. |
| `OPENAI_BASE_URL` | — | Any OpenAI-compatible endpoint (Azure, Groq, vLLM, Ollama, OpenRouter…). |
| `LLM_MODEL` | `gpt-4o-mini` | Model for the analyzer/planner. |
| `GITHUB_TOKEN` | — | Fine-grained PAT: `contents:read` to inspect, `issues:write` to open issues. Without it the action node dry-runs. |
| `GITHUB_DEFAULT_REPO` | — | Default `owner/name` when the request does not send one. |
| `MAX_COMMITS` | `5` | How many commits touching the failing file are inspected. |
| `MEMORY_BACKEND` | `local` | `local` (JSON vector store) or `chroma`. |
| `CHROMA_HOST` / `CHROMA_PORT` | — / `8000` | Empty host → embedded persistent Chroma client in `data/chroma`. |
| `MEMORY_HITS` | `3` | Similar incidents returned by the RAG step. |
| `RECURRING_THRESHOLD` | `0.82` | Similarity at which an incident is flagged as recurring. |
| `CORS_ORIGINS` | `localhost:5173,8080` | Allowed browser origins. |
| `SSE_HEARTBEAT_SECONDS` | `15` | Keep-alive interval for idle trace streams. |
| `TRIAGE_DATA_DIR` / `TRIAGE_REPORTS_DIR` | `backend/data`, `backend/reports` | Where memory and RCA reports are written. |

Unset keys are not an error. They are advertised in `GET /api/health` and in the UI header as
`heuristic mode` / `dry-run`, so you always know which path produced a report
(`rca.generated_by`: `llm` · `heuristic` · `human-edit`).

---

## Under the hood

### The pause is a real LangGraph interrupt

```python
# backend/app/graph/nodes.py
async def human_approval_node(state: TriageState) -> dict[str, Any]:
    decision = interrupt(payload)      # ← graph stops here, checkpoint saved for this thread
    return {"approval": _normalize_decision(decision, ...), ...}
```

```python
# backend/app/services/runner.py
await graph.astream(Command(resume={"decision": "approve"}), config)   # ← resumes the same thread
```

* Thread id = incident id, so many investigations can be paused at once (`InMemorySaver`).
* `route_after_approval`: `approve → execute_action`, `reject | edit → plan_remediation`, which
  bumps `revision`, turns the reviewer's feedback into the first plan step and re-enters the pause.
* A node that called `interrupt()` is re-executed from the top on resume — which is why the
  `approval_required` event is emitted by `plan_remediation` (once per revision) instead.
* Failures never take the server down: `runner._drive` catches, records and publishes
  `incident_failed`.

### Incident memory

* **Fingerprint** — `sha1(exception_type | file basename | function | normalised message)`, where
  UUIDs, hex and numbers are replaced by placeholders, so the same failure fingerprints identically
  across deploys.
* **Scoring** — cosine similarity, forced to `0.99` on an exact fingerprint match. Above
  `RECURRING_THRESHOLD` the RCA is marked **recurring** and the previous resolution is pulled into
  both the root cause and the plan.
* **Seeded** — [`backend/data/seed_incidents.json`](backend/data/seed_incidents.json) ships five
  historical incidents, so recurring detection works on the very first run.
* **Grows with use** — every approved incident is appended by the action node.

### LLM usage

`core/llm.py` only builds a client when `OPENAI_API_KEY` is set. `heuristics.py` always produces a
complete baseline first, then `merge_rca` / `merge_plan` overlay the model's answer field by field
with validation and clamping. Facts derived from tools — suspect commit, `touches_failing_line`,
memory match, patch draft, evidence URLs — are never overwritten. The prompts forbid inventing
evidence and ask for strict JSON, parsed with a fence-tolerant extractor.

> Deeper dive: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — state schema, node contract, event
> contract, streaming internals, approval semantics, extension points.

---

## Testing & CI

```bash
cd backend
python -m tests.test_log_parser    # 6 tests  — python/node/java/go parsing, fingerprint stability
python -m tests.test_memory        # 3 tests  — RAG search, persistence, embeddings
python -m tests.test_graph         # 2 tests  — full graph: pause → revise → approve → act
python -m tests.test_api_live      # 1 test   — real uvicorn: HTTP + SSE + approvals + report + 409/404
python -m tests.test_github_live   # 3 tests  — real GitHub API (prints SKIP when offline)

cd frontend
npm run lint && npm run typecheck && npm run build
```

`test_api_live` boots a real uvicorn process in a temporary data directory and drives the whole
contract: `POST /api/triage` → SSE until `approval_required` → `POST /approve` with feedback → SSE
until the next revision → `POST /approve` → SSE until `incident_completed` → report + memory
assertions → `409` on a duplicate approval → `404` on an unknown id. It is the reason the SSE and
approval behaviour can be changed with confidence.

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs, on every push and PR:

* **backend** — `ruff check`, `ruff format --check`, the four offline/live suites;
* **frontend** — ESLint (incl. `react-hooks`), `tsc --noEmit`, production build;
* **docker** — `docker compose build`, then boots the backend image and waits for `/api/health`.

---

## Project structure

```
.
├── backend/
│   ├── app/
│   │   ├── api/            routes.py (triage, SSE, approve, report) · schemas.py
│   │   ├── core/           config.py · deps.py · events.py (TraceHub) · llm.py
│   │   ├── graph/          state.py · nodes.py · heuristics.py · workflow.py
│   │   ├── memory/         embeddings.py · store.py (LocalJsonMemory | ChromaMemory)
│   │   ├── services/       runner.py (drives the graph, bridges events) · report.py
│   │   ├── tools/          github_tool.py · log_parser.py
│   │   └── main.py
│   ├── data/seed_incidents.json     5 historical incidents for the RAG step
│   ├── reports/                     generated RCA markdown (gitignored)
│   ├── tests/                       parser · memory · graph · live API/SSE · live GitHub
│   ├── pyproject.toml               ruff config (lint + format)
│   ├── requirements.txt             runtime deps · requirements-optional.txt (chromadb)
│   ├── Dockerfile · .env.example
├── frontend/
│   ├── src/
│   │   ├── components/     IncidentInput · LiveTrace · RcaReportCard · ui
│   │   ├── lib/            api.ts (fetch + EventSource with seq de-duplication) · samples.ts
│   │   ├── types/incident.ts        contracts mirrored from the backend
│   │   ├── App.tsx         state machine: idle → running → pending → done
│   │   └── index.css                Tailwind v4 entry + console theme
│   ├── Dockerfile · nginx.conf      vite build → nginx with an SSE-safe proxy
│   └── package.json · eslint.config.js · tsconfig.json · vite.config.ts
├── docs/                   ARCHITECTURE.md · api.http · PUBLISHING.md
├── .github/                workflows/ci.yml · ISSUE_TEMPLATE/ · pull_request_template.md · dependabot.yml
├── docker-compose.yml      backend + frontend (+ chroma under the `memory` profile)
├── Makefile · CHANGELOG.md · CONTRIBUTING.md · SECURITY.md · CODE_OF_CONDUCT.md
└── LICENSE (MIT)
```

---

## Design decisions & trade-offs

**Heuristics first, model second.** A triage agent must not dead-end because a token quota ran out,
and the deterministic path is what makes the whole pipeline testable in CI with no secrets. The model
adds judgement (prose, severity, confidence, steps); the tools keep the facts.

**Path resolution instead of fuzzy search.** Stack traces contain container paths (`/srv/app/…`),
repositories do not. `candidate_repo_paths()` produces ordered suffixes and the contents API confirms
which one is real — a wrong guess degrades to repository-wide history instead of a wrong diff.

**One approval request per plan revision.** Guaranteed by emitting the request from the planner
rather than from the interrupted node, so the UI never sees duplicate prompts.

**Trace events are plain JSON with a monotonic `seq`.** Replay + de-duplication gives a reliable
timeline even when the browser reconnects mid-investigation, with no client-side state machine.

**Degrade, never fail.** Missing token, GitHub 403/rate-limit, unreachable model, unreadable memory
file — each one is caught, described in a trace event, and the investigation continues with the
evidence it does have.

## Limitations & roadmap

Known limits (by design or by scope):

* **Single-process state** — the incident registry, the `TraceHub` buffers and the in-memory
  checkpointer live in one worker. Scaling out needs a shared checkpointer
  (`langgraph-checkpoint-postgres`), a Redis pub/sub behind `TraceHub` and a shared incident table;
  the interfaces (`publish`/`subscribe`, `start`/`approve`/`snapshot`) are the seams to swap.
* **One worker per incident** — a paused investigation is only resumable on the process that holds
  its checkpoint thread.
* **No authentication** — put it behind your SSO/reverse proxy (see [`SECURITY.md`](SECURITY.md)).
* **The draft patch is a skeleton** for the `null_reference` family and an explicit "no automatic
  diff" note for the others; it is written for a human to review, never applied automatically.
* **Parser coverage** — Python/JS/Java/Go plus a generic fallback; exotic formats land in the
  fallback.
* **ChromaDB backend** is implemented and covered by the fallback path, but the default JSON store
  is the one exercised by the test suite.

Roadmap:

- [ ] Open a **draft PR** (not just an issue) with the patch draft on a branch
- [ ] `langgraph-checkpoint-postgres` + Redis pub/sub for horizontal scaling
- [ ] Slack / Teams approval card that resumes the graph from a button
- [ ] Human feedback loop: mark an RCA as wrong to tune the playbook per service
- [ ] Alertmanager / Sentry webhook receiver that starts a triage automatically
- [ ] pgvector backend alongside the JSON and Chroma ones

---

## Contributing

Issues and pull requests are welcome — see [`CONTRIBUTING.md`](CONTRIBUTING.md) for the local setup,
the exact commands CI runs, how to add a node or a test, and the conventions for mirrored API types.
By participating you agree to the [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md).

First time publishing this repository? [`docs/PUBLISHING.md`](docs/PUBLISHING.md) is a one-page
checklist (placeholder replacement, repo description, topics, first release).

## Security

No authentication is built in and logs are attacker-controlled input — read
[`SECURITY.md`](SECURITY.md) before exposing the service. Report vulnerabilities privately via
GitHub's advisory flow rather than a public issue.

## License

[MIT](LICENSE) © TriageGraph contributors.

<sub>Built with LangGraph, FastAPI, React, TypeScript and Tailwind CSS. No affiliation with GitHub,
OpenAI or Chroma.</sub>




