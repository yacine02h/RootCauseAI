# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.0.0] — 2026-12-27

First public release.

### Added

- **Agent workflow** — a 7-node LangGraph `StateGraph`: `parse_logs`, `inspect_git`,
  `search_memory`, `analyze_root_cause`, `plan_remediation`, `human_approval`,
  `execute_action`. `inspect_git` and `search_memory` fan out from the parser and are
  joined before the analyzer.
- **Log parser** — Python tracebacks (incl. chained exceptions), Node/JS stacks, JVM
  stacks (`Caused by:` chains), Go panics, plus a generic fallback. Produces the failing
  frame, a stable fingerprint, a rule-based severity and a failure category.
- **GitHub integration** — container-path → repo-path resolution through the contents API,
  commits that touched the failing file, unified diffs, source excerpt around the failing
  line, and issue creation after approval.
- **Incident memory (RAG)** — fingerprint matching plus hashed-embedding cosine search over
  a JSON store (default) or ChromaDB (optional). Five seeded historical incidents.
- **Human-in-the-loop** — real LangGraph `interrupt()` + `Command(resume=...)` with a
  revision loop (`reject`/`edit` re-plans, `approve` executes) and full decision history.
- **Live trace streaming** — `TraceHub` (replay buffer, monotonic `seq`) exposed over SSE.
- **REST API** — `POST /api/triage`, `GET /api/triage/{id}`, `GET /api/triage/{id}/stream`,
  `POST /api/triage/{id}/approve`, `GET /api/triage/{id}/report`, `GET /api/incidents`,
  `GET /api/memory`, `GET /api/health`.
- **Web UI** — React 19 + TypeScript + Tailwind v4 console with live node pipeline, RCA
  card, evidence, plan, approval controls and the action result.
- **Graceful degradation** — with no `OPENAI_API_KEY` the agent still completes using
  deterministic heuristics; model output is merged on top of the heuristic baseline.
  With no `GITHUB_TOKEN` the action node dry-runs instead of failing.
- **Tooling** — `ruff` (lint + format), ESLint + `tsc --strict`, GitHub Actions CI,
  Dockerfiles for both services and a compose file with an optional ChromaDB profile,
  and five test suites (parser, memory, graph, live HTTP+SSE, live GitHub).

[1.0.0]: https://github.com/OWNER/triagegraph/releases/tag/v1.0.0
