# Security Policy

## Reporting a vulnerability

Please report security problems privately through GitHub's **Report a vulnerability** button on the [Security tab](https://github.com/Isopod-Project/Isopod/security/advisories/new), not in a public issue. Include what you found, how to reproduce it, and which Isopod version you ran. You should hear back within a week.

If that button isn't available, open an issue that asks for a private contact. Leave the details of the problem out of the issue.

## What to know before exposing Isopod

Isopod is built to run on a trusted home network. Today:

- The dashboard and API on port 8000 need a login. Creating the admin account the first time needs a one-time setup code that Isopod prints in its container log and saves in `.isopod_setup_code` in the servers folder, so only someone with access to the host can do it.
- Isopod serves plain HTTP. Over an untrusted network, the password, session cookie and API tokens can be read in transit. To encrypt them, put a proxy in front of it, see [HTTPS](documentation/everyone/getting-started.md#https). That doesn't make the dashboard safe to open to the internet: an admin still controls the host.
- Admins can add users who only get at chosen servers. They can't reach the host, Isopod's settings or other servers. A user with the permission for files or for settings and mods can run code inside that server's container, by adding a mod. If one of these limits doesn't hold, that's a vulnerability: please report it.
- The container runs its own Docker daemon. It no longer needs privileged mode, but it still has enough permissions that control of Isopod amounts to control of the machine it runs on. See [docs/adr/0001-unprivileged-docker-in-docker.md](docs/adr/0001-unprivileged-docker-in-docker.md).

Don't forward the dashboard's port (8000, unless you changed it) to the internet. To reach Isopod remotely, use a VPN such as Tailscale or WireGuard. You can also make the dashboard listen only on the machine itself or on its VPN address, with `ISOPOD_BIND` (see [Change the port or address](documentation/everyone/getting-started.md#change-the-port-or-address)).

## How releases are checked

Every pull request to `main` and every release runs the [Security Audit workflow](.github/workflows/security-audit.yml):
- dependency audits for Python and npm
- Bandit and CodeQL static analysis
- a gitleaks secret scan
- a Trivy scan of the Docker image
- zizmor checks of the GitHub Actions workflows

Before a release, the changes since the previous release also get the manual review in [docs/security-audit.md](docs/security-audit.md).
