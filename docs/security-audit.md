# Security audit

Every release gets three checks. The maintainer's `github-releases` agent skill won't publish a release until all three pass.

## 1. Security Audit workflow

[`.github/workflows/security-audit.yml`](../.github/workflows/security-audit.yml) runs on every PR to `main`, whenever a `v*` tag is pushed, and on demand. Each job fails on high or critical findings.

| Job | Tool | Fails on |
| --- | --- | --- |
| Python dependencies | pip-audit on `backend/requirements.txt`, which lists every package that gets installed | any known vulnerability |
| JavaScript dependencies | `npm audit` on runtime dependencies, then all dependencies through [`scripts/check-npm-audit.mjs`](../scripts/check-npm-audit.mjs) | high or critical; the all-dependencies step skips entries in `frontend/.npm-audit-ignore.json` |
| Static analysis | Bandit on `backend/` | high severity, high confidence; medium findings are listed in the job summary |
| CodeQL | Python and JavaScript/TypeScript, `security-extended` queries | new high alerts, through code scanning's PR check; all alerts are on the Security tab |
| Secrets | gitleaks: the PR's commits, the commits since the previous tag, or the full history on manual runs | any leak |
| Container image | Trivy on the image built from `Dockerfile`. Pull requests reuse the compiled Docker Compose; release tags build everything | fixable high or critical vulnerabilities |
| Workflow hygiene | zizmor on `.github/workflows` | any finding |

To run it on `main` before a release:

```bash
gh workflow run security-audit.yml --ref main
gh run watch "$(gh run list --workflow security-audit.yml --branch main --limit 1 --json databaseId -q '.[0].databaseId')" --exit-status
```

### When a job fails

- **Dependencies:** update the package. For Python, change `backend/requirements.in` or, for a package that only another one needs, the lock; see [Python packages](../documentation/developers/development_guide.md#python-packages). Dependabot proposes updates weekly. For npm, `npm audit fix` usually works; check that `npm run build` and the e2e suite still pass.
- **npm with no fix available:** if no release of the package has the fix and `npm audit fix --force` would only downgrade something major, add the advisory to [`frontend/.npm-audit-ignore.json`](../frontend/.npm-audit-ignore.json) with its GHSA `id`, the vulnerable `package`, a `reason`, and an `expires` date (`YYYY-MM-DD`). An entry matches only that advisory in that package, applies through its expiry day, and then fails again so it gets re-checked. Malformed entries fail the job. The runtime-only step never skips anything, so this is only for dev and build tooling. The gate has tests: `node --test scripts/check-npm-audit.test.mjs`.
- **Python with no fix available:** if no release of the package has the fix and Isopod doesn't use the affected code, add an `--ignore-vuln` exception to the `pip-audit` step in the workflow, with the reason and a last day. It applies through that day, and then the job fails again so it gets re-checked. Remove it as soon as a fixed release is out.
- **Trivy:** most fixes are a newer base image, a newer Docker CLI (`python scripts/pinned_downloads.py --update DOCKER_CLI <version>`), or a dependency bump. If nothing upstream has the fix yet, add the finding to [`.trivyignore.yaml`](../.trivyignore.yaml). Each entry needs a reason (`statement`) and an `expired_at` date, so it fails again later and gets re-checked.
- **CodeQL:** fix the code. If the alert is a false positive, dismiss it on the Security tab with the reason. For example, the offline-mode player UUID has to use MD5 to match Minecraft's `UUID.nameUUIDFromBytes`.
- **Bandit:** fix the code. If it's a false positive, add `# nosec BXXX` with a comment explaining why.
- **gitleaks:** treat the secret as leaked. Revoke it first, then remove it from the code.
- **zizmor:** pin actions to a full commit SHA with the tag in a comment, give jobs only the `permissions:` they need, and don't put `${{ }}` expressions directly in `run:` scripts. Pass them through `env:` instead.

### Container build patches

The runtime explicitly upgrades `zlib1g` from Debian security repositories; installing
other packages does not upgrade libraries already supplied by the Python base image.

Compose v5.8.0 still vendors vulnerable `golang.org/x/net` v0.60.0. The Dockerfile
builds its pinned release commit with v0.64.0 (and the required `x/crypto` and `x/text`
updates) in a separate Go stage. Only the static CLI is copied into the runtime.
The plugin reports `v5.8.0-isopod.1` to distinguish this build from upstream.
Remove this build override once an upstream Compose release includes the fix,
and verify both the Compose configuration smoke test and Trivy scan. Do not
replace the dependency fix with a scan exclusion.

## 2. Release diff review

Review everything since the previous release, `git diff <last-tag>..main`, with a security focus. In Claude Code, `/security-review` covers this. Check:

- [ ] **New or changed API endpoints:** input is validated. File and upload handlers reject `..`, absolute paths, and symlinks that point outside the instance folder.
- [ ] **Subprocess and Docker SDK calls:** user input never reaches shell commands, container arguments, or mount paths without being checked. Commands are argument lists, never `shell=True`.
- [ ] **Third-party downloads** (Modrinth, CurseForge, Mojang, PaperMC, Purpur):
  - URLs come from the expected hosts.
  - Hashes are checked where the API provides them.
  - Archives are extracted with path checks, not with a bare `extractall` (zip slip).
  - The CurseForge API key (`CURSEFORGE_API_KEY`) is only sent to `api.curseforge.com`, per request, and never written to an instance's `docker-compose.yml`. IDs placed in CurseForge URLs are checked to be numeric.
- [ ] **`isopod-compose*.yml`, `Dockerfile`, `docker/`:** no new ports, mounts, capabilities, or privileges without a reason in the PR, and no `privileged: true`. New capabilities go in the table in [ADR 0001](adr/0001-unprivileged-docker-in-docker.md).
- [ ] **Network exposure:** no new routes in `auth.PUBLIC_PATHS` or outside `/api` that skip the login, and no CORS or bind-address changes.
- [ ] **Self-update:** bundles only come from this repo's release assets, pass their checksum, and are signed by the release workflow for that tag ([ADR 0004](adr/0004-signed-update-bundles.md)). Nothing skips that check. The workflow's `publish` job is the only one with signing rights and runs no project code. Changes to the `Dockerfile`, `docker/entrypoint.sh`, or the compose file raise `docker/image-rev`.
- [ ] **New dependencies:** maintained, widely used, and spelled correctly (no typosquats).
- [ ] **No secrets,** tokens, or personal paths committed.

Add the result to the release notes, for example: `Security audit: passed (0 high/critical; release diff reviewed).`

## 3. BugHunter hunt

The scanners and the diff review look at code. This check attacks a running release candidate the way an outside bug hunter would, using the [Claude-BugHunter](https://github.com/elementalsouls/Claude-BugHunter) plugin for Claude Code (#257).

### Setup

[`.claude/settings.json`](../.claude/settings.json) registers the `elementalsouls` marketplace, pinned to the `v2.1` tag, and enables `claude-bughunter@elementalsouls`. Claude Code asks to install it the first time you trust this folder. If it doesn't, run:

```text
/plugin marketplace add elementalsouls/Claude-BugHunter
/plugin install claude-bughunter@elementalsouls
```

Leave the HackerOne username and token blank; the hunt doesn't use them. Burp is optional. To move to a newer plugin release, read its changelog, then change `ref` in `.claude/settings.json` in its own PR.

### Scope

Only hunt your own local instance: `http://localhost:8000`, started from the release commit the way [Getting started](../documentation/everyone/getting-started.md) describes for your platform: `scripts/start-isopod.ps1` on Windows, or on macOS `docker compose -f isopod-compose.yml -f docker/isopod-compose.macos.yml up -d --build` (the base file's `/DATA/AppData` paths only exist on CasaOS). Never point it at someone else's server, a user's instance, or the third-party APIs Isopod calls (Mojang, Modrinth, CurseForge, PaperMC, Purpur, GitHub). Those are out of scope: when a finding involves them, test only how Isopod handles a response, using a mock.

Use a throwaway instance with no real worlds or passwords. Some tests create servers, upload files and try to break out of the container. Tear it down afterwards with `down -v`, using the same `-f` files you started it with.

### Run it

From the release commit's checkout, in Claude Code:

```text
/hunt localhost:8000 --source-code .
```

Pick **WAPT / BugHunting** when it asks for the engagement type, so it covers the whole OWASP list rather than only chains. Make sure these classes get tested, since they match Isopod's surface:

| Skill | Isopod surface |
| --- | --- |
| `hunt-auth-bypass`, `hunt-session`, `hunt-brute-force` | dashboard login, first-run setup, `auth.PUBLIC_PATHS` |
| `hunt-csrf`, `hunt-cors`, `hunt-host-header` | the `Origin` check in `backend/security.py`, `ISOPOD_CORS_ORIGINS` |
| `hunt-websocket` | console and log streams |
| `hunt-lfi`, `hunt-file-upload` | file manager, world/resource pack/addon uploads, backups, archive extraction |
| `hunt-rce` | Docker SDK calls, server start options, console commands, compose generation |
| `hunt-ssrf` | modpack, plugin and server jar downloads |
| `hunt-api-misconfig`, `hunt-idor`, `hunt-business-logic` | `/api` routes, instance IDs, self-update |
| `supply-chain-attack-recon` | self-update bundles, checksums and signatures |

For a release, also aim it at what changed: give it `git diff <last-tag>..main --stat` and ask it to start there.

### Triage

Run each candidate through `/triage` (the 7-Question Gate), then `/validate`. Isopod isn't a bounty program, so read the gate's "is it in scope / accepted by the program" questions as "can it hurt an Isopod user", and don't kill a finding just because it needs the admin login: say so in its severity instead. The [known risks](#known-risks) below don't count as new findings.

- **Critical or high, confirmed:** blocks the release. Fix it first.
- **Medium or low, confirmed:** fix it, or open an issue labelled `security` and link it from the release notes.
- **Not reproducible:** drop it, and note what was tried.

Write up confirmed findings with a reproduction against the local instance. Report anything that could hurt existing users privately, as `SECURITY.md` describes, rather than in a public issue.

Add the result to the release notes, for example: `BugHunter hunt: passed (0 high/critical; 2 low tracked in #301, #302).`

### Hunt log

| Date | Commit | Result |
| --- | --- | --- |
| 2026-12-01 | `d94f4ac` (first hunt, source review plus local reproduction; Docker wasn't available, so nothing was run against a live instance) | **High, fixed in #257:** resource pack merging could write outside its temp folder (zip slip), so a malicious pack on Modrinth could overwrite Isopod's files when a server started. Pack IDs used as cache file names are now checked too. **High, open:** importing a server export runs the export's own `docker-compose.yml` (image, mounts, privileges); tracked privately as a draft security advisory. Auth, origin checks, file manager paths, backup restore, add-on and import extraction, and self-update held up. |
| 2026-12-02 | `d204f82` (live hunt against a local throwaway instance) | **High, open:** imported exports keep their own compose image, mounts and command (#259). **Medium, open:** list/read file routes follow symlinks out of a server folder (#221); failed logins lock the admin out for every client, since all requests arrive from Docker's gateway address (#260). **Low, open:** no browser security headers (#261). Shared RCON password already tracked in #237. Held up: auth on every `/api` path variant, first-run setup after setup, origin guard (`null`, look-alike hosts), CORS, file writes/uploads/downloads through symlinks and `..`, backup names, icon handling. |
| 2026-12-05 | `9ee15d7`, re-checked on `2772a97` (live hunt against a local throwaway instance in host Docker mode; the BugHunter plugin wasn't installed, so its skill list was covered by hand) | **Medium, fixed:** uploading, renaming, moving or copying a `docker-compose.yml` into a server folder got around #259's image and mount checks, and Start ran it with `/` mounted (#288, PR #293); `${...}` in a server's name, seed or Config tab values was filled in from Isopod's environment, putting it in the public MOTD (#289, PR #292). **Low, fixed:** `/docs`, `/redoc` and `/openapi.json` answered without a login (#290, PR #291). Held up: setup code (missing, wrong, cross-origin, repeated), login on `/api` path variants, origin guard, session cookies, file routes against `..`, absolute paths and planted symlinks, malicious export imports (image, volumes, privileged, `cap_add`, `network_mode`, `.env`, override file, zip slip), icon handling. Long passwords are still hashed in full (#227). |

## Known risks

These are by design for now and are tracked separately:

- First-run setup only needs the one-time setup code, which everyone who can read the container's log or the servers folder can see (#228).
- Isopod serves plain HTTP, so logins and session cookies aren't encrypted in transit unless a proxy adds HTTPS (`docker/isopod-compose.https.yml`, #229).
- The container runs its own Docker daemon. Since #145 it isn't privileged, but `SYS_ADMIN` with seccomp and AppArmor off is still enough to reach the host. See [ADR 0001](adr/0001-unprivileged-docker-in-docker.md).

`SECURITY.md` tells users not to expose port 8000 for these reasons.

Cross-origin access is off by default: there are no CORS headers unless `ISOPOD_CORS_ORIGINS` lists extra origins, and state-changing requests and WebSocket upgrades from a foreign `Origin` get `403` (`backend/security.py`, #144). This doesn't stop DNS rebinding, where the attacker's page and the API share an origin; the login covers that, since the attacker's origin never gets the session cookie.

Every `/api` route and WebSocket needs a session from the dashboard login (`backend/auth.py`, #143). Passwords are stored as argon2 hashes. Users who aren't admins only reach what `MEMBER_ROUTES` in `backend/access.py` lists, with the permission it names, and only the `data` folder of a server's files (#64).

### CurseForge alert investigation (#149)

Alerts 214, 215 and 216 were verified open on main on 2026-11-17. Their
last analysis was commit `f3344bec255ca632cff9fc344f2f8d8626173d38`; the
investigated main head was `7130c3a718443622f5694bb795c29efd0ce8835c`.
PR #149 is merged; this follow-up starts from current main.

All three sinks build URLs under a fixed `https://api.curseforge.com/v1`
origin. Project IDs already had a digit check and the HTTP client did not
follow redirects. No arbitrary-host SSRF or key exfiltration was reproduced.
However, the selected file ID was unchecked: path traversal and query/fragment
injection could change the request within that origin. Python's `isdigit()`
also accepted non-ASCII project IDs.

Instance creation now validates project and selected file IDs before disk or
network activity, accepts only 1–20 ASCII decimal digits, and constructs the
three request paths from integers. Upstream latest-file IDs receive the same
validation. Redirect following is explicitly disabled for these keyed requests.
The regression suite uses a mock HTTP transport at the actual instance-creation
boundary and covers injection, invalid upstream IDs, ordinary selected/latest
installs, and redirect handling. This is an internal security bug fix; wiki
instructions are unchanged. A fresh hosted CodeQL run is still needed to
confirm alert disposition; local tests do not close GitHub alerts.
