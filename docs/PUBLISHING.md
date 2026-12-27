# Publishing this repository

A one-page checklist for pushing TriageGraph to GitHub for the first time.

## 1. Replace the placeholder

Everything that needs your GitHub path uses the exact string `OWNER/triagegraph`, so one search and
replace is enough:

```bash
grep -rn "OWNER/triagegraph" . --exclude-dir=node_modules --exclude-dir=.git
```

Files that contain it:

| File | What it is |
| --- | --- |
| `README.md` | the CI badge URL |
| `CHANGELOG.md` | the `1.0.0` release link |
| `.github/ISSUE_TEMPLATE/config.yml` | security advisory + discussions links |

```bash
# macOS / Linux
grep -rl "OWNER/triagegraph" . --exclude-dir=node_modules --exclude-dir=.git \
  | xargs sed -i '' 's|OWNER/triagegraph|your-user/your-repo|g'   # GNU sed: drop the ''
```

## 2. Create the repository and push

```bash
git init -b main
git add -A
git commit -m "feat: TriageGraph 1.0.0 — LangGraph incident RCA agent"
git remote add origin git@github.com:your-user/triagegraph.git
git push -u origin main
```

CI (`.github/workflows/ci.yml`) starts automatically on the first push. It runs the backend lint +
tests, the frontend lint/typecheck/build, and a Docker image smoke test.

## 3. Repository settings

**About** (gear icon next to "About"):

- **Description:** `Multi-node LangGraph agent that turns a production stack trace into a reviewed Root Cause Analysis — GitHub commit inspection, incident memory (RAG), human-in-the-loop approval, live SSE trace.`
- **Website:** leave empty (or your deployed demo).
- **Topics** (copy-paste, comma separated):
  `langgraph, ai-agents, llm, root-cause-analysis, incident-response, sre, fastapi, python, react, typescript, sse, rag, chromadb, devops, observability, human-in-the-loop`

**Security** → enable *Private vulnerability reporting* (referenced by `SECURITY.md` and the issue
template config).

**Code security** → enable *Dependabot alerts* and *Dependabot security updates* (the version-update
config is already in `.github/dependabot.yml`).

**Branches** → protect `main`, require the CI checks to pass and a pull request to merge (even for
solo projects: it keeps `main` green).

**Features** → enable *Discussions* if you want the link in the issue template to work.

## 4. First release

```bash
git tag -a v1.0.0 -m "TriageGraph 1.0.0"
git push origin v1.0.0
```

Then **Releases → Draft a new release**, pick the tag, paste the `[1.0.0]` section of
[`CHANGELOG.md`](../CHANGELOG.md), and publish.

## 5. Optional polish

- **Screenshot.** The README intentionally has no image yet — add a real one rather than a mock.
  Capture the UI right after an investigation pauses (`docs/screenshots/ui.png`) and insert it under
  the badge row:
  ```markdown
  <img src="docs/screenshots/ui.png" alt="TriageGraph live trace and RCA report" width="900" />
  ```
- **Deployment.** If you deploy it somewhere public, add the link to the **About** website field.
  Remember there is no auth built in — put it behind SSO.
- **Live demo badge.** Only after it is actually reachable.

## 6. Post-publish sanity check

```bash
git clone git@github.com:your-user/triagegraph.git /tmp/triagegraph-check
cd /tmp/triagegraph-check
cp backend/.env.example backend/.env && docker compose up --build -d
curl -fsS http://127.0.0.1:8000/api/health
```

If that works from a clean clone, so will anyone else's first run.
