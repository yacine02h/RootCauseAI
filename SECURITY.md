# Security policy

## Supported versions

| Version | Supported |
| --- | --- |
| `1.x` (main) | ✅ |

## Reporting a vulnerability

Please **do not** open a public issue for security problems. Use GitHub's
[private vulnerability reporting](https://docs.github.com/code-security/security-advisories/guidance-on-reporting-and-writing/privately-reporting-a-security-vulnerability)
("Security" → "Report a vulnerability") on this repository, or contact the maintainers
directly. Include: affected version/commit, reproduction steps, and the impact you believe
it has. You can expect an initial response within a few days.

## Threat model notes for operators

TriageGraph is designed to be run **inside** your network; a few things are worth knowing
before you expose it:

- **No authentication is built in.** Anyone who can reach `POST /api/triage` or
  `POST /api/triage/{id}/approve` can start investigations and approve actions. Put it behind
  your SSO / an authenticating reverse proxy, and do not expose it to the public internet.
- **The approval step is the safety boundary.** Nothing is written to GitHub until a human
  sends `decision: "approve"`. Keep `GITHUB_TOKEN` scoped to `contents:read` plus
  `issues:write` on the repositories you actually triage, and leave it unset if you only
  want dry runs.
- **Log payloads leave the machine only when you configure an LLM.** With no
  `OPENAI_API_KEY` everything stays local. When an LLM is configured, the structured log
  analysis, commit diffs and source excerpt around the failing line are sent to the provider.
  Redact secrets from logs before pasting them, or point `OPENAI_BASE_URL` at an
  OpenAI-compatible endpoint you host yourself.
- **Prompt injection via logs.** A stack trace is attacker-controlled input. The prompts treat
  log content as data, the plan always requires human approval, and the action node only ever
  creates an issue (never executes code), but treat a suspicious log payload the same way you
  would treat a suspicious email attachment.
- **Generated content.** Reports and issue bodies are produced by an LLM/heuristic pipeline —
  review them before sharing. They are written under `backend/reports/`.

## Dependencies

Dependabot is enabled for pip, npm and GitHub Actions. Run `pip-audit` / `npm audit` in your
own pipeline if you need continuous CVE scanning; CI runs `pip install -r requirements.txt`
and `npm ci` from the lockfile for reproducibility.
