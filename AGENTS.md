# Isopod Agent Guidelines

## Running locally

Run these from the repo root. [Getting started](documentation/everyone/getting-started.md) has the full details.
- **macOS (the maintainer's machine):** `docker compose -f isopod-compose.yml -f docker/isopod-compose.macos.yml up -d --build`. Plain `isopod-compose.yml` fails with `mounts denied`, because its `/DATA/AppData` paths only exist on CasaOS. The overlay also sets the storage driver Docker Desktop needs. Server data lands in `data/servers`.
- **Windows:** `scripts\start-isopod.ps1`. **Linux:** `docker compose up -d --build`, which uses `compose.yml` and the host's Docker.
- **Stop:** `down`, with the same `-f` files. Add `-v` only on a throwaway instance.
- **Backend tests, the way CI runs them:** `python scripts/test_backend.py --docker`, about 15 seconds. Add `--build` after changing the Dockerfile or `backend/requirements.txt`, and file names such as `test_exports` to run only those.
- **Browser tests:** `npm run test:e2e` in `frontend/`, under a minute. It builds the frontend first and doesn't need the backend.
- **A throwaway Isopod with running servers:** `python scripts/walkthrough.py up --name <issue>`. See [walkthrough.md](docs/agents/walkthrough.md) for checking a change in the real app.
- **Before working around a setup problem,** search closed issues and PRs (`gh issue list --state all --search "<error>"`). It may already be fixed.

## Agent skills

### Issue tracker

GitHub Issues via `gh` CLI. Linked with Isopod-Project GitHub Project #1. See [issue-tracker.md](docs/agents/issue-tracker.md).
- **Branch Strategy**: Always create and check out a dedicated branch named after the issue number (`git checkout -b <number>`) whenever an issue is created or requested for work. Never implement directly on `main`.
- **Branch Cleanup**: After a branch is merged into `main` and pushed, delete it locally and on GitHub using the `cleanup-merged-branches` skill.

### Pull requests

Every PR includes a manual test script in its description, so the user can check the feature or fix in the real running app themselves. Give it in the reply that reports the PR too. The script covers:
- How to run the branch's code, using the start command for the tester's platform from [Running locally](#running-locally). The maintainer tests on macOS.
- Exact steps: what to click or type, with the expected result after each one.
- The edge cases and failure cases from the issue's acceptance criteria.
- Helper commands or scripts when the scenario is hard to set up by hand (a crash, a slow network, an old version).
- Anything app behavior gets in the way of, such as snapshots being skipped when one was taken in the last 10 minutes.
- Cleanup afterwards.

### Wiki

Every issue that changes something users can see or configure updates the website wiki in the same piece of work. Small bug fixes and internal changes are exempt. See [wiki.md](docs/agents/wiki.md) for the rule, the article layout, and how help-button links work.

### Texts and translations

Every new or changed text on the dashboard goes through `t()` and gets a Spanish translation in `frontend/src/locales/es.json`. Check with `npm run i18n` in `frontend/`. See [Languages](documentation/developers/development_guide.md#languages).

### Domain docs

Single-context documentation layout. See [domain.md](docs/agents/domain.md).
- Domain Glossary: `GLOSSARY.md` (root)
- Architectural Decision Records: `docs/adr/`

### Skills

The maintainer's agent skills are installed on their machine, outside this repo, for both Claude Code and Codex. If you have them, these are the ones written for this project:

- `spec-review`: Strict pre-commit review along repo standards and spec fulfillment. (For bug-hunting reviews in Claude Code, use the built-in `/code-review`.)
- `diagnosing-bugs`: Hypothesis-driven bug reproduction and resolution.
- `domain-modeling`: Expand and maintain `GLOSSARY.md` and ADR records.
- `handoff`: Structured state handoff across agent turns or sessions.
- `to-spec`: Synthesize discussions into a concrete PRD / spec.
- `to-tickets`: Deconstruct specs into vertical issues with blocking dependencies.
- `github-projects`: Interact with Isopod GitHub Projects board.
- `github-releases`: Publish GitHub releases with verified notes.
- `cleanup-merged-branches`: Delete local and remote branches that are fully merged into `main`; report unmerged ones.
