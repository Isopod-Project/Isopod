<p align="center">
  <img src="assets/logo.png" alt="Isopod logo" width="140">
</p>

<h1 align="center">Isopod</h1>

<p align="center">
  <strong>Self-hosted Minecraft servers, managed like Prism instances.</strong><br>
  A Docker-powered dashboard for Java and Bedrock servers, mods, modpacks, and backups.
</p>

<p align="center">
  <a href="https://github.com/Isopod-Project/Isopod/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/Isopod-Project/Isopod?color=3E8ED0"></a>
  <a href="LICENSE"><img alt="MIT License" src="https://img.shields.io/github/license/Isopod-Project/Isopod?color=10b981"></a>
  <a href="https://github.com/Isopod-Project/Isopod/actions/workflows/security-audit.yml"><img alt="Security audit" src="https://github.com/Isopod-Project/Isopod/actions/workflows/security-audit.yml/badge.svg"></a>
  <a href="https://github.com/Isopod-Project/Isopod/labels/good%20first%20issue"><img alt="Good first issues" src="https://img.shields.io/github/issues/Isopod-Project/Isopod/good%20first%20issue?label=good%20first%20issues&color=7c3aed"></a>
</p>

<p align="center">
  <a href="https://isopod-project.github.io/Isopod-Website/">Website</a> ·
  <a href="https://isopod-project.github.io/Isopod-Website/#/wiki">Wiki</a> ·
  <a href="https://www.youtube.com/watch?v=6jrFq1MtpJE">Demo Video</a> ·
  <a href="#-quick-start">Quick Start</a> ·
  <a href="CONTRIBUTING.md">Contributing</a>
</p>

![The Isopod dashboard](docs/images/dashboard.png)

<p align="center">
  <a href="https://www.youtube.com/watch?v=6jrFq1MtpJE">
    <img src="https://img.youtube.com/vi/6jrFq1MtpJE/maxresdefault.jpg" alt="Isopod: Minecraft servers your friends can't break (YouTube)" width="400">
  </a>
  &nbsp;
  <a href="https://www.youtube.com/watch?v=nJHWHoxPup0">
    <img src="https://img.youtube.com/vi/nJHWHoxPup0/maxresdefault.jpg" alt="I built a dashboard for running Minecraft servers in Docker (YouTube)" width="400">
  </a>
  <br>
  <sub>▶️ Watch the demos on YouTube</sub>
</p>

## ✨ Features
- **Prism-Like Instance Management**: Easily create, configure, and manage separate Minecraft server instances.
- **Smart Mod Management**: 
  - Integrated Search for **Modrinth**.
  - **Auto-Dependency Resolution**: Automatically find and add required library mods.
  - **Mod Updates**: Check all installed mods for newer versions, read what changed, and update them in one go.
  - **Version/Loader Safety**: Warnings for mismatched mods (e.g., Forge mod on a Fabric server).
- **Modpacks**: Create an instance from a **Modrinth** or **CurseForge** modpack (CurseForge needs a free API key, see below). CurseForge server packs are used when the author publishes one.
- **Server Types**: Vanilla, Fabric, Forge, NeoForge, and Quilt for mods; Paper, Purpur, Spigot, and Folia for plugins; Mohist, Youer, and Ketting for both at once; and Pumpkin, a server written in Rust (experimental). Each but Spigot, Ketting, and Pumpkin has a pickable loader version or build.
- **Bedrock Edition**: Run a native Bedrock Dedicated Server, or switch on **Bedrock cross-play** for a Paper, Purpur, Fabric, or NeoForge server to install Geyser and Floodgate so phone, console, and Windows players can join Java worlds.
  - **Server-Only Filtering**: Results are filtered to hide client-only mods by default.
- **Live Console & RCON**: 
  - Auto-scrolling logs with real-time updates.
  - Integrated RCON command input to execute commands on the fly.
- **Status Awareness**: Distinguishes between `Offline`, `Starting`, and `Online` states using log-based heartbeat detection.
- **Update World**: Offers a one-click Minecraft version upgrade when a newer release is available for an instance.
- **Self-Updating Dashboard**: Install new releases with **Update Now**, which checks who built them first. Servers save and stop first, and Isopod goes back to the previous version if the new one fails to start.
- **Desktop-Grade File Explorer**: Built-in file manager with right-click context menu (delete, rename, download, cut, copy, paste), drag-and-drop file moves & direct OS uploads, breadcrumb drop targets, multi-select batch actions, and collision resolution.
- **Import**: Make a server from an Isopod export, a Prism Launcher or MultiMC instance, or a singleplayer world.
- **Hostnames**: Let Java players join each server by a name like `smp.example.com`, all on one port.
- **Worlds and datapacks**: See each world's size, export or duplicate it, reset The Nether or The End, and add datapacks from a file or Modrinth.
- **Notes**: Keep a checklist, changelog or rules with each server, written in Markdown and saved as you type.
- **Automatic World Backups**: Schedule per-instance world backups with retention limits, or back up on demand; unchanged worlds are skipped and failures show on the dashboard; download, restore, or delete backups from the instance's Backups tab.
- **Schedules**: Restart, stop or start servers, or run console commands, at a time of day, at an interval, or by a cron expression, for one server or all of them.
- **Users and Roles**: Invite others with a link. Choose per server whether they can only look, start and stop it, use the console, or also manage files, backups and settings.
- **API Tokens**: Let scripts, bots and home automation read status, start and stop servers, or run commands, each with only the permissions you give it.
- **Discord Notifications**: Post in a Discord channel when a server starts, comes online, stops or crashes, for all servers or with a webhook per server.
- **Pre-update Snapshots**: Isopod snapshots the world, mods, config, and server settings before you change the Minecraft version, loader, or mods, so you can roll a bad update back in one click.
- **Crash Watchdog**: Crashed servers are flagged with the exit code, restart on their own (Always, Only after a crash, or Never), and stop restarting after 3 crashes in 2 minutes or 3 failed starts in a row. A Crash Report view shows the root cause and suspected mods, and suggests rolling a suspect back to the version recorded in a pre-update snapshot.
- **Modern UI**: Dark-mode, glassmorphic design built with React, Tailwind, and Lucide icons.

## 🚀 Quick Start

### Linux one-command install (Ubuntu/Debian)

Download and read the installer, then run it with sudo.

```bash
curl -fsSLO https://raw.githubusercontent.com/Isopod-Project/Isopod/main/scripts/install-linux.sh
less install-linux.sh
sudo bash install-linux.sh
```

Open the dashboard at `http://localhost:8000`. Run the installer again to update. Use `--port` or `--bind` to [change its port or address](documentation/everyone/getting-started.md#change-the-port-or-address). See the [installation guide](documentation/everyone/getting-started.md#-installation) for options.

### Manual installation

1. Ensure you have **Docker** and **Docker Compose** installed.
2. Clone this repository: `git clone https://github.com/Isopod-Project/Isopod.git`
3. From the cloned directory on Linux, start the application with `docker compose up -d --build`. Minecraft servers run on the host Docker daemon and stay up when the dashboard stops. If you already run Isopod with Docker-in-Docker, follow the [migration guide](documentation/everyone/getting-started.md#migrate-from-docker-in-docker-on-linux) first.
   - On macOS, first run `mkdir -p data/servers && echo "ISOPOD_SERVERS_DIR=$PWD/data/servers" >> .env` once in that directory. Servers then also run next to the dashboard, in Docker Desktop. See [Running on macOS](documentation/everyone/getting-started.md#-running-on-macos).
   - On Windows, `scripts\start-isopod.ps1` starts the Docker-in-Docker setup and opens the dashboard in your default browser.
4. Access the dashboard at `http://localhost:8000`. To use another port, or only listen on one address, set `ISOPOD_PORT` and `ISOPOD_BIND` in `.env`. See [Change the port or address](documentation/everyone/getting-started.md#change-the-port-or-address).

### CurseForge (optional)
CurseForge modpack search and installs use the official CurseForge API, which needs a key from [console.curseforge.com](https://console.curseforge.com). Put it in a `.env` file next to the compose file, in single quotes because keys contain `$`:

```
CURSEFORGE_API_KEY='your-key-here'
```

Then restart Isopod. Without a key, CurseForge search returns an error and Modrinth keeps working.

## 🔒 Security
The first time you open the dashboard, it asks for the one-time setup code from `docker logs isopod` (also in `.isopod_setup_code` in the servers folder) and then for the admin login. Isopod manages Docker on its host and serves plain HTTP, so keep port 8000 on your local network or behind a VPN and never forward it to the internet. You can [add HTTPS](documentation/everyone/getting-started.md#https) with Tailscale or the included Caddy setup. To report a vulnerability, see [SECURITY.md](SECURITY.md). Every pull request and release goes through an automated [security audit](docs/security-audit.md).

## 🛠 Tech Stack
- **Frontend**: React, TypeScript, Vite, TailwindCSS, Lucide Icons.
- **Backend**: Python, FastAPI, Docker SDK.
- **Orchestration**: Docker Compose.
- **Base Image**: [itzg/minecraft-server](https://github.com/itzg/docker-minecraft-server).

## 📖 Documentation
- **[User Guides](documentation/everyone/getting-started.md)**: Getting started, features, and troubleshooting for all users.
- **[Developer Guide](documentation/developers/organization_guide.md)**: Project architecture, coding standards, and organization rules.
- **[Development Environment](documentation/developers/development_guide.md)**: Setting up the "Pull & Restart" dev workflow.

## 🤝 Contributing
Bug reports, feature ideas, and pull requests are all welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) to get set up, and look for issues labeled [`good first issue`](https://github.com/Isopod-Project/Isopod/labels/good%20first%20issue) if you want somewhere to start.

## 📄 License
Isopod is released under the [MIT License](LICENSE).

---
*Made by the [Isopod Project](https://github.com/Isopod-Project)*
