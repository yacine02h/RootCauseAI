## What does this change?

<!-- One or two sentences. Link the issue: "Closes #12". -->

## Why?

<!-- The problem this solves. Screenshots / curl transcripts are welcome for UI or API changes. -->

## Type of change

- [ ] Bug fix
- [ ] New feature (new node, tool, parser, endpoint, UI)
- [ ] Refactor / internal improvement
- [ ] Documentation / tooling / CI

## How was it verified?

- [ ] `cd backend && ruff check . && ruff format --check .`
- [ ] `cd backend && python -m tests.test_log_parser && python -m tests.test_memory && python -m tests.test_graph && python -m tests.test_api_live`
- [ ] `cd frontend && npm run lint && npm run typecheck && npm run build`
- [ ] Ran the flow end-to-end locally (paste the trace or a screenshot below)

## Checklist

- [ ] Trace events follow the existing contract (`type`/`node`/`title`/`detail`/`payload`/`duration_ms`)
- [ ] API or event shape changes are mirrored in `frontend/src/types/incident.ts`
- [ ] `CHANGELOG.md` updated under `## [Unreleased]` for user-visible changes
- [ ] No secrets, tokens or customer data in code, tests or fixtures
