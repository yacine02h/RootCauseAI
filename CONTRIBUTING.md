# Contributing to TriageGraph

Thanks for taking the time to contribute! This document covers everything you need to run,
change and validate the project locally.

## TL;DR — the commands CI runs

| What | Command |
| --- | --- |
| Backend lint | `cd backend && ruff check . && ruff format --check .` |
| Backend tests | `cd backend && python -m tests.test_log_parser && python -m tests.test_memory && python -m tests.test_graph && python -m tests.test_api_live` |
| Frontend lint / types / build | `cd frontend && npm run lint && npm run typecheck && npm run build` |
| Everything in Docker | `docker compose up --build` |

## Local setup

**Backend** (Python 3.11+; CI uses 3.12)

```bash
cd backend
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
pip install ruff                                      # lint + format (not a runtime dependency)
cp .env.example .env                                  # keys are optional
uvicorn app.main:app --reload --port 8000
```

**Frontend** (Node 20+)

```bash
cd frontend
npm install
npm run dev        # http://localhost:5173, proxies /api to 127.0.0.1:8000
```

No API key is required to develop: the agent falls back to its deterministic heuristics and
the GitHub write is dry-run. That is the configuration the tests run in.

## Where things live

| If you want to change… | Start here |
| --- | --- |
| what a step of the investigation does | `backend/app/graph/nodes.py` |
| the structure of the workflow | `backend/app/graph/workflow.py` |
| the playbook / prompts used without and with an LLM | `backend/app/graph/heuristics.py` |
| how a stack trace is parsed | `backend/app/tools/log_parser.py` |
| GitHub API behaviour | `backend/app/tools/github_tool.py` |
| incident memory / embeddings | `backend/app/memory/` |
| HTTP contract | `backend/app/api/routes.py`, `backend/app/api/schemas.py` |
| trace event shape | `backend/app/core/events.py` (+ `frontend/src/types/incident.ts`) |
| the report / issue body | `backend/app/services/report.py` |
| the UI | `frontend/src/components/` |

`docs/ARCHITECTURE.md` walks through the state schema, the event contract and the approval
loop in more detail.

## Adding a node

1. Write `async def my_node(state: TriageState) -> dict[str, Any]` in `graph/nodes.py`.
2. Emit trace events with `_emit(...)` — `node_started`, `finding`/`tool_call`/`tool_result`
   as appropriate, and always a closing `node_finished` with `duration_ms`. Never raise: catch,
   record the reason in the event, and let the graph continue.
3. Return only the keys you changed (`{"my_field": value, "trace": trace}`).
4. Add the field to `TriageState` in `graph/state.py`.
5. Wire it in `graph/workflow.py` and add its label to `NODE_LABELS` / `NODE_ORDER`
   (`frontend/src/components/LiveTrace.tsx`).
6. Extend `tests/test_graph.py` so the new node is covered by the end-to-end run.

## Adding a test

Tests are plain modules with `test_*` functions and a `main()` runner, so they work with
`python -m tests.<module>` and with `pytest` alike. Keep network-dependent assertions
tolerant: `tests/test_github_live.py` prints `SKIP` and passes when the network or the
anonymous rate limit is unavailable.

## Pull requests

- Keep the change focused; one concern per PR.
- Update `CHANGELOG.md` under `## [Unreleased]` for user-visible changes.
- If you change the API or an event shape, update both `backend/app/api/schemas.py` (or
  `core/events.py`) **and** `frontend/src/types/incident.ts` — they are mirrored by hand.
- CI must be green (`ruff`, both test suites, ESLint, `tsc`, `vite build`, Docker build).
- Screenshots or a curl transcript are appreciated for UI/behaviour changes.

By contributing you agree that your contributions are licensed under the MIT License.
