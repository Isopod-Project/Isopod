# 🛠️ Isopod Development Guide

This guide will walk you through setting up the **Isopod Development Environment**. 

The goal of this setup is to allow you (or a friend!) to develop and test changes in real-time. This environment automatically syncs your code changes, rebuilds the frontend, and restarts the backend whenever you restart the container.

---

## 📋 Prerequisites

Before you start, make sure you have:
1. **Git** installed on your server or local machine.
2. **Docker** and **Docker Compose** installed.
3. **CasaOS** installed (if you prefer using the dashboard).

---

## 🏠 Method 1: Setup via CasaOS Dashboard (Recommended)

Follow these steps exactly to get a "100% working" setup.

### 1. Clone the Repository
SSH into your server and download the code to a known location:
```bash
cd /home/your-user  # Or wherever you store apps
git clone https://github.com/Isopod-Project/Isopod.git
cd Isopod
```

### 2. Build the Dev Image (One-Time)
Run this command to create the specialized development image:
```bash
docker build -t isopod:dev -f docker/Dockerfile.dev .
```

### 3. Install in CasaOS
1. Open your **CasaOS Dashboard**.
2. Click **App Store** -> **Custom Install** (top right).
3. Click the **Import** button (top right icon) and paste the contents of `docker/docker-compose.dev.yml` from your repo.
4. **Important UI Settings**: After importing, fill in these specific fields:
   - **App Name**: `Isopod Dev`
   - **Icon URL**: `https://raw.githubusercontent.com/Isopod-Project/Isopod/main/assets/dev_logo.png`
   - **Web UI Port**: `8001`
   - **Network**: `Bridge`
5. **Volume Mapping**: Scroll down to "Volumes" and ensure these are set:
   - **Host Path**: `/home/your-user/Isopod` (The absolute path to your repo)
   - **Container Path**: `/app`
   - **Host Path**: `/DATA/AppData/isopod/servers` (Or wherever you store server data)
   - **Container Path**: `/DATA/AppData/isopod/servers`
6. Click **Install**.

---

## 💻 Method 2: Setup via Terminal (Docker Compose)

If you prefer using the command line:

### 1. Configure your Environment
Create a file named `.env` in the root of the Isopod directory:
```env
PROJECT_ROOT=/home/your-user/Isopod
SERVERS_DIR=/DATA/AppData/isopod/servers
DEV_PORT=8001
# Optional: enables CurseForge modpacks (quote it, keys contain `$`)
CURSEFORGE_API_KEY='your-key-here'
```

### 2. Launch the Container
```bash
docker compose -f docker/docker-compose.dev.yml up -d
```

---

## 🔄 The "Pull & Restart" Workflow

Once set up, your development cycle becomes incredibly simple:

1. **Modify Code**: Edit files locally (if using VS Code Remote) or run `git pull` on the server.
2. **Restart**: 
   - **CasaOS**: Click the three dots on the "Isopod Dev" icon and select **Restart**.
   - **Terminal**: Run `docker restart isopod-dev`.
3. **Watch the Magic**: The container will automatically:
   - Install any new Python packages found in `requirements.txt`.
   - Re-build the React frontend with development flags.
   - Start the FastAPI backend with **Hot Reload** (backend changes sync instantly without needing another restart!).

---

## ❓ Troubleshooting

### "Port already in use"
If you get an error saying port 8001 is taken, change the **Web UI Port** to `8002` or any other free port in the CasaOS settings or your `.env` file.

### "Frontend not loading"
Wait a minute! The first time you start the container, it has to run `npm install`, which can take 1-2 minutes depending on your internet and CPU. You can check progress by clicking **Settings -> Terminal & Logs** in CasaOS.

### "Permission Denied"
Make sure the user running Docker has permissions to the `Isopod` folder. You can fix this with:
```bash
sudo chown -R $USER:$USER /home/your-user/Isopod
```

### "exec /app/docker/dev-entrypoint.sh: no such file or directory"
This is a common issue when cloning the repository on **Windows**. Windows uses different "line endings" (CRLF) than Linux (LF). 

**The Fix**:
1. Open the project in **VS Code**.
2. Open `docker/dev-entrypoint.sh`.
3. In the bottom-right corner of the window, you will see `CRLF`. Click it and change it to `LF`.
4. Save the file and restart the container.

### How the container stops
With its own Docker daemon, `docker/entrypoint.sh` stays the container's main process. When the container is stopped, it ends Isopod, wakes sleeping servers, and stops `dockerd`, which saves and stops the servers and starts them again next time (#437). That has to fit in `stop_grace_period` in `isopod-compose.yml`. On the host's Docker, Isopod itself is the main process and the servers aren't touched.

A server gets a minute to save (`STOP_GRACE_PERIOD` in `backend/server_hardening.py`), and 10 seconds while the image's setup scripts are still downloading it, because those ignore the stop signal (`stop_time_args`). `backend/tests/test_entrypoint.py` runs the image's entrypoint with stand-ins for Docker, so rebuild the image after changing it: `python scripts/test_backend.py --docker --build test_entrypoint`.

### RAM usage always shows 0
Isopod runs servers on its own Docker daemon inside the container (DinD). On cgroup v2 hosts, `docker/entrypoint.sh` and `docker/dev-entrypoint.sh` move the container's processes into a child cgroup and enable every controller before starting `dockerd`, the same as the official `docker:dind` image. Without that step `dockerd` falls back to a threaded cgroup that only supports CPU stats, so memory reads as 0 (`docker exec isopod docker stats` shows `0B / 0B`).

**The Fix**: Rebuild the image and recreate the container. The setting can't be changed on a container that's already running.

---

## 🔌 Resource Usage API
`GET /api/resources` returns live usage for every running instance plus totals, read from Docker container stats (`backend/resource_usage.py`):
```json
{
  "instances": { "my-server": { "cpu_percent": 3.1, "memory_used": 2368000000, "memory_allocated": 2147483648 } },
  "total": { "cpu_percent": 3.1, "memory_used": 2368000000, "memory_allocated": 2147483648, "host_memory": 16295006208, "host_cpus": 32 }
}
```
- `cpu_percent` is a share of the whole host (100 = every core busy), not per-core like `docker stats`.
- `memory_used` excludes reclaimable page cache, matching `docker stats`.
- `memory_allocated` is the instance's `MEMORY` setting (the Java heap) in bytes, or `null` if unset.
- Only running instances appear in `instances`. Each call takes about a second because Docker samples CPU twice.

Disk space is separate (`backend/disk_space.py`), so it also works when Docker doesn't:
- `GET /api/system/disk` returns `{disks: [{name: "servers"|"backups", total, free, low, message}], max_upload}`. `backups` is only there if the global backup folder is on another disk. `max_upload` is the largest file that can be imported; the dashboard checks it before uploading.
- `GET /api/instances/{id}/disk` returns `{server, backups}` in bytes. Measuring `server` reads the whole folder, so it's cached for 5 minutes and only asked for the selected server.
- Before writing something large, call `disk_space.require(folder, bytes, what)`. If the final size isn't certain, write inside `disk_space.guard(folder, what)` and call the check it gives you all the time. Measure what goes in before pausing a server's saving, because that can take a while. Both raise `NotEnoughSpace`, which the API answers with a 507.
- FastAPI saves an uploaded file in the temporary folder before the endpoint runs, so `disk_space.UploadSpaceMiddleware` checks imports and datapacks while they arrive. Add the path of another large upload in `backend/main.py`.

---

## 📱 Bedrock Support
`backend/bedrock.py` holds everything Bedrock-specific; `frontend/src/lib/bedrock.ts` and `frontend/src/components/Bedrock.tsx` mirror it in the dashboard.

**Bedrock servers.** `POST /api/instances` with `"template": "bedrock"` writes a compose service on `itzg/minecraft-bedrock-server` instead of `itzg/minecraft-server`:
- The port maps to `19132/udp` and `19132/tcp` on the same host port, and `TYPE=BEDROCK` stays in the environment so the rest of the backend can tell Bedrock instances apart (the image itself ignores it).
- World settings use the Bedrock image's names: `LEVEL_SEED`, `GAMEMODE`, `LEVEL_TYPE` (`DEFAULT`/`FLAT`/`LEGACY`), and `ALLOW_LIST`/`ALLOW_LIST_USERS` for the whitelist. `VERSION` is `LATEST`, `PREVIEW`, or an exact release.
- There's no RCON. `POST /api/instances/{id}/command` runs the image's `send-command` helper, which needs `stdin_open` and `tty` on the service. The reply only reaches the log, so `bedrock.run_command` notes the last log timestamp before sending and returns the lines written in the next moment or so, minus player joins/leaves and auto-compaction. `GET /players` rebuilds the online list from the container log instead (`bedrock.parse_online_players`): BDS logs `Player connected: <name>, xuid: <xuid>` and `Player disconnected: ...`, and the list starts over at each `Starting Server` line so players from an earlier run don't carry over. Docker drops the oldest lines of a long log (`server_hardening.log_limit`), so once that line is gone Isopod sends `list`. Its reply names everyone online, stays in the log, and is a starting point for later reads just like `Starting Server`. The response also has `xuids` (gamertag to XUID), and `max` comes from `max-players` in `data/server.properties`. The side panel shows the list without the kick/ban/message actions, since those are RCON commands.
- User Management uses the same `/users` endpoints, handled by `backend/bedrock_users.py`. `users.json` is the source of truth. A save mirrors it to `ALLOW_LIST`/`ALLOW_LIST_USERS`/`OPS` (the entrypoint rebuilds `allowlist.json` and `permissions.json` from them on every start), to those two files directly (the entrypoint leaves a file alone when its variable is empty), and to `allowlist add/remove`, `allowlist on/off`, and `op`/`deop` on a running server. `ALLOW_LIST_USERS` stays empty while the allowlist is off, because the entrypoint turns the allowlist on whenever it has names. Operators are stored by XUID, which is taken from `allowlist.json` (BDS fills it in when an allowlisted player joins) or looked up from mcprofile.io, falling back to the gamertag in `OPS`. Gamertags can't contain commas, colons, or quotes.
- The server is **Online** once the log prints `Server started.` (Java: `Done (`). Isopod reads only the last 200 lines, so it remembers that a run got there, and relies on the image's health check for runs that started before Isopod did.
- Worlds live in `data/worlds/<level name>/`, so `backups.find_world_dirs` reports `worlds`. While the server runs, backups send `save hold`, wait a few seconds, and `save resume` afterwards.

**Add-ons.** The Mods tab of a Bedrock server is the Add-ons tab (`frontend/src/components/BedrockAddons.tsx`), backed by `backend/bedrock_addons.py`. Java servers get a 400 from these endpoints.
- `GET /api/instances/{id}/addons` returns `{world, addons: [{uuid, name, description, version, type: "behavior"|"resource", folder, enabled, beta_apis, missing_dependencies, error}]}`. Packs are read from `data/behavior_packs/` and `data/resource_packs/`; `enabled` means the pack is in the world's `world_behavior_packs.json` or `world_resource_packs.json`. Folders BDS ships (`vanilla*`, `chemistry*`, `experimental*`, `editor*`, `server_*`) are hidden unless the world turns one on.
- `POST .../addons/upload` takes a `.mcpack` or `.mcaddon`. Every `manifest.json` marks a pack, and a `.mcaddon`'s nested `.mcpack`/`.zip` files are opened one level deep. Module type `data`/`script` is a behavior pack, `resources` a resource pack; skin packs and world templates are refused. Each pack goes to `<folder>/<name>_<uuid prefix>/`, replacing an installed pack with the same uuid, and is added to the world file with its manifest `uuid` and `version`. The world is `level-name` from `server.properties`, else `LEVEL_NAME`, else `Bedrock level`; its folder is created if the server hasn't made the world yet.
- Uploads are checked before anything is written: no absolute paths, `..`, drive letters, symlinks, or encrypted entries; at most 20,000 files and 1 GB unpacked. Any failure is a 400 whose `detail` says why.
- `POST .../addons/toggle` (`{uuid, enabled}`) adds or removes the world-file entry and keeps the files; `POST .../addons/delete` (`{uuid}`) removes the entry and the folder. All three take a pre-update snapshot first.
- The Add-ons tab lists the `behavior` packs. The Resource Packs tab of a Bedrock server uses the same panel and endpoints and lists the `resource` packs; its uploads send the form field `type=resource`, which accepts only a `.mcpack` whose packs are all resource packs (anything else is a 400 pointing at the Add-ons tab). Its **Require pack** switch sets `TEXTUREPACK_REQUIRED` in the compose environment, which the image writes to `texturepack-required`. Java's `RESOURCE_PACK*` settings aren't used on Bedrock.
- `beta_apis` lists `@minecraft/*` script dependencies with a beta version, which need the world's Beta APIs experiment. Experiments live in `level.dat`, which Isopod doesn't edit, so the tab only warns.

**Cross-play.** Java servers keep two settings in their environment: `ISOPOD_CROSSPLAY` (`true`/`false`) and `ISOPOD_BEDROCK_PORT`. On `PUT /api/instances/{id}/config`, `bedrock.apply_crossplay` turns them into real settings:
- Adds Geyser and Floodgate download URLs from `download.geysermc.org` to `PLUGINS` (Paper, Purpur) or `MODS` (Fabric, NeoForge), and `fabric-api` to `MODRINTH_PROJECTS` on Fabric.
- Publishes `<ISOPOD_BEDROCK_PORT>:19132/udp` and the same port over TCP.
- Turning it off removes those URLs, the port, and any `geyser*`/`floodgate*` jars in `plugins/` or `mods/`. Nothing happens unless cross-play is on or was on before the save, so a hand-installed Geyser is left alone.
- Other server types get a 400.

**NetherNet (#176).** Bedrock 26.60 clients only connect over NetherNet: HTTP signaling over TCP on the server port, then WebRTC over UDP. `bedrock.with_signaling_ports` keeps a `<port>:19132/tcp` mapping right after every `<port>:19132/udp` one; creating, repairing, importing, duplicating and changing ports all go through it. Before every start, `bedrock.apply_transport` brings the compose file up to date, so servers made earlier move over on their own:
- Bedrock servers get `TRANSPORT=nethernet` and `SERVER_UDP_PORTS=<address>:<host port>:19132`. That is one UDP port shared by every player, and BDS tells clients to connect to `<address>:<host port>`. BDS accepts a single IP there, and without one it offers its container address, which nobody outside Docker can reach. A `VERSION` pinned below `1.26.50` keeps `TRANSPORT=raknet` and no `SERVER_UDP_PORTS`.
- Java servers with cross-play get `geyserTransport:nethernet` and `geyserAdvertiseAddresses:<address>:<bedrock port>` in `JVM_DD_OPTS`, which itzg turns into `-D` options. With cross-play off, those two entries are removed and anything else in `JVM_DD_OPTS` stays.
- `<address>` is the **Bedrock Address** setting (`bedrockAddress` in `isopod_settings.json`, an IP literal that `PUT /api/settings` checks), or else the public IPv4 from `public_address.py`. If neither is known, BDS gets no IP and Geyser falls back to its own STUN lookup.

Duplicating or importing an instance moves every published port, the Bedrock ones included, to a free host port. TCP and UDP stay on the same port.

`GET /api/instances/{id}/status` also returns `type` (the `TYPE` setting), `bedrock_port` (the port Bedrock players join on, or `null` if they can't), and with a Bedrock port also `bedrock_address`, the address they join on. That one and `public_ip` are left out until the first lookup is done, and `null` if it failed (#333). With the Bedrock Address setting, `bedrock_address` is always there. The status never waits for a lookup: `public_address.known()` returns what the last one found and starts another when it's time, after an hour or 5 minutes after a failure. The LAN address comes from the browser's address or the `lanAddress` setting, see `frontend/src/lib/addresses.ts`. It's only shown, never written to a server.

On host Docker, each server publishes its TCP and UDP ports directly. With Docker-in-Docker, the Isopod container publishes TCP and UDP `19132-19152` next to TCP `25565-25585`.

---

## 💤 Auto-pause

**Sleep when empty** uses `itzg/minecraft-server`'s built-in autopause; `backend/autopause.py` has the Isopod side. Java servers only.
- The frontend writes `ENABLE_AUTOPAUSE` and `AUTOPAUSE_TIMEOUT_EST` (seconds). On `PUT /api/instances/{id}/config`, `autopause.apply_settings` copies the timeout to `AUTOPAUSE_TIMEOUT_INIT` and sets `MAX_TICK_TIME=-1`, because the vanilla watchdog would otherwise kill a server that was just resumed. Turning it off removes `MAX_TICK_TIME` if it is `-1`.
- Inside the container, the image saves the world and sends `SIGSTOP` to Java once the timeout passes with no players, and touches `data/.paused`. knockd watches the game port and resumes Java on the first incoming SYN, so a join or a server-list ping wakes it. Any running `rcon-cli` also wakes it within about 5 seconds. That's why the frontend stops polling `/players` while a server sleeps.
- `GET /status` returns `is_paused` (with `startup_status: "Sleeping"`) when the container is running, the log says it's ready, and `data/.paused` was written after the container's `StartedAt`. The marker stays behind when a paused container is stopped, so an older one doesn't count.
- `POST /stop` runs the image's `/image/scripts/auto/resume.sh` first. A frozen Java can't handle `SIGTERM`, so Docker would kill it after the timeout, and that exit looks like a crash.
- Waking still happens through the container's own port. The idle server keeps its RAM; freeing it means stopping the container, which needs something outside it to accept the connection and start it again (#61).

---

## ☕ Java Launch Options

`itzg/minecraft-server` starts Java as `java $JVM_XX_OPTS <Aikar's flags> -Xmx -Xms $JVM_OPTS`, unquoted. `frontend/src/lib/javaOptions.ts` maps the form to these variables, and `backend/jvm_options.py` checks them on `PUT /api/instances/{id}/config`. Java servers only.
- **Aikar's Flags** is `USE_AIKAR_FLAGS`. The image picks other values from 12G up. **Low RAM** is `LOW_RAM_FLAGS` inside `JVM_XX_OPTS`, next to Isopod's own `-XX:+ExitOnOutOfMemoryError`. No variable stores the preset's name; the form reads it from these.
- **Initial RAM** is `INIT_MEMORY`. The maximum stays `MEMORY`, or `MAX_MEMORY` on servers that have it.
- **Custom Java arguments** is `JVM_OPTS` without the `--add-opens` option Isopod gives modded servers (`ADD_OPENS`), which the form hides and keeps.
- Only changed values are checked, so a server with an unusual setup can still have its other settings changed. Sizes such as `1.5G`, which Java can't read, are saved as `1536M`.

---

## 📦 Modrinth Modpack Updates
`backend/modpacks.py` checks Modrinth for newer versions of a pack; the endpoints are in `backend/main.py`.

**Checking.** `modpacks.get_project()` caches each project's versions in memory for an hour. `modpack_update_loop` refreshes them every 30 minutes, and the instance status endpoint reads only the cache (`modpacks.cached_update()`), so status polling never calls Modrinth. Comparing against the compose file on each poll means the badge clears as soon as an update is applied. The cache starts empty, so badges appear shortly after Isopod starts.

**Endpoints:**
- `GET /api/instances/{id}/modpack/status?force=` returns the project, the `current` and `latest` versions, `update_available`, and all `versions` with changelogs. `404` if the instance has no `MODRINTH_MODPACK`, `400` if it isn't a project ID or slug, `502` if Modrinth can't be reached and nothing is cached.
- `POST /api/instances/{id}/modpack/update` takes `version_id`, `backup`, and `restart`. It downloads the target `.mrpack` first, so a failed download changes nothing. Then it takes the snapshot, writes `MODRINTH_VERSION`, `VERSION`, `MODRINTH_EXCLUDE_FILES`, `MODRINTH_FORCE_SYNCHRONIZE`, `ISOPOD_MODPACK_LOADER`, and the image's Java tag, saves the new mod list, and restarts if the server was up. A failed restart is returned as `restart_error` with a `200`, because the update itself was applied.

**Decisions worth knowing:**
- `latest` is the newest version at least as stable as the current one. A version counts as newer by `date_published`, so a pack on an older branch isn't offered a version number that only looks higher.
- The backup is a snapshot, not a world backup, because it has to cover mods and config. It's always taken fresh and survives `snapshot_keep: 0`, since the user asked for it.
- `merge_excludes()` follows user-excluded mods by Modrinth project, because filenames change between versions. `.jar` entries the new version doesn't have are dropped so the list doesn't grow; anything else is a partial match the user typed, and stays.
- The response carries the changed `image` and `environment` so the Edit window can update its loaded config. Otherwise a later **Save Changes** would write the old version back.

**Not covered yet:** CurseForge modpacks.

---

## Live mod installation checks

From the repository root, install the backend requirements in a Python 3.11+ environment and run the opt-in suite:

```bash
python -m pip install -r backend/requirements.txt
python -m unittest -v backend.tests.live_mod_installs
```

The suite sends authenticated requests to the real FastAPI app in-process and uses a fresh temporary server directory per test. It downloads Lithium for Fabric on Minecraft 1.21.1 from Modrinth, checks the installed JAR, and verifies that the sync response identifies an unknown project on both save and retry. It also checks the CurseForge search and sync behavior when the key is missing.

Set `ISOPOD_TEST_DOCKER=1` to add the Modrinth modpack first-boot test. It needs a local Linux-container Docker engine with Compose v2, permission to bind-mount the temporary directory, at least 2 GiB of free memory for Minecraft, and internet access for Docker, Modrinth, Fabric, and Minecraft downloads. The test accepts the Minecraft EULA through Isopod's normal creation flow. It creates Fabric Server Optimization (release `vtGmZsbn`, Minecraft 1.19.3) through the backend, checks the pre-start mod list, starts the generated service, waits for Docker's Minecraft health check, and verifies installed JARs against the pack index. The service publishes no host port and the suite tears down its Compose project before deleting its temporary data.

Set `ISOPOD_TEST_CURSEFORGE=1` and provide a valid `CURSEFORGE_API_KEY` from the CurseForge developer console to add live CurseForge checks. They exercise Fabric API search and download and verify the generated configuration for an All the Mods 9 release. CurseForge modpack boot remains out of scope while [#182](https://github.com/Isopod-Project/Isopod/issues/182) is open. It tracks invalid exclusion slugs, a broken retry after a truncated installer cache, and JVM options that prevent Java 8 packs from starting.

`backend.tests.live_pack_overrides` also needs `ISOPOD_TEST_DOCKER=1`. It installs and then updates a small made-up pack with the installer in the server image, and checks that `server-overrides/` wins over `overrides/` both times (#241). Isopod relies on the image for that, so run it when the image's pinned version changes.

Use `ISOPOD_TEST_DOCKER=1 python -m unittest -v backend.tests.live_mod_installs` on POSIX shells, or set `$env:ISOPOD_TEST_DOCKER = '1'` before the Python command in PowerShell. Set the CurseForge opt-in flag the same way and provide the key in your environment.

The live cases depend on external providers and run separately from normal test discovery. They cover a single Fabric mod and pack, with no player joins or dependency-heavy installations. The dashboard's visible sync error is checked in `frontend/e2e/action-errors.spec.ts` using a mocked API response. That browser check verifies the dialog text and the live suite verifies the backend response and disk state.

---

## 🔧 Spigot

`backend/spigot.py` sets up Spigot servers. Spigot can't be downloaded from its makers, so `BUILD_FROM_SOURCE=true` has the server image build it with BuildTools at the first start, and again for each other version.
- The build needs a Java compiler, so these servers use the image's `-jdk` variants. There are only ones for Java 8, 21 and 25, and BuildTools only takes a Java it lists for the Minecraft version. That rules out 1.17 to 1.19.4.
- It takes about 3 GB however much RAM the server has, so the container's memory limit is at least `SPIGOT_BUILD_MEMORY`. The server itself still keeps to its own RAM setting.
- `GET /api/meta/loaders/spigot` gives an empty list for a Minecraft version that can't be built or that Spigot doesn't have.

---

## 🧬 Hybrid Servers
`backend/hybrids.py` has the servers that run mods and plugins together: `MOHIST`, `YOUER` and `KETTING` (the server image's `TYPE` values). To the rest of the backend they're mod servers. `MODRINTH_MOD_LOADERS` and `CF_MOD_LOADER_TYPES` say whose mods they run, which is the one loader the image installs them for.

- They have no builds for Minecraft's newest version, and the image takes `latest` for that. So `VERSION` is never `latest` for them: creating and saving write `default_version` instead. The `corrected` field in the answer to `PUT /config` says so.
- `GET /api/meta/loaders/{type}` gives an empty list for a version without builds, and creating or saving such a server is refused. If MohistMC doesn't answer, it's allowed.
- `MOHIST_BUILD` belongs to one type and version, so it's dropped when either changes and it doesn't.
- The image looks for mods only when it installs `MODRINTH_PROJECTS` on a hybrid. A plugin in there would stop the server from starting. So plugins are files in `data/plugins`, with `plugin_files` in the instance's metadata saying which Modrinth project each came from. Changing between a plugin server and a hybrid empties `MODRINTH_PROJECTS` and `CURSEFORGE_FILES` for the same reason. `part_mods_and_plugins` keeps what's known about the files, and the hybrid's lists in `parked_mods` for when it changes back. It also deletes the image's own lists of files, or the image would delete those files:
  - `GET /api/instances/{id}/plugins` lists them like the mods list.
  - `POST …/plugins/install` with `project_id` also installs what the plugin requires, or nothing if any of them can't be. It never replaces a file of another plugin.
  - `POST …/plugins/toggle`, `…/plugins/delete` and `…/plugins/upload` change files. All changes go through `hybrids.plugin_folder`, which holds the folder open so a running server can't swap it for a link.
  - `GET /api/mods/search/modrinth?class_type=plugin&loader=MOHIST` searches plugins for one.
- `frontend/src/components/Hybrids.tsx` has the warning, the switch between the two lists, and the list of plugins. `frontend/src/lib/hybrids.ts` has to match `HYBRIDS`.

## 🎃 Pumpkin
`backend/pumpkin.py` has the servers that run [Pumpkin](https://github.com/Pumpkin-MC/Pumpkin) (`TYPE=PUMPKIN`), in its own image instead of itzg's. `frontend/src/lib/pumpkin.ts` and `components/Pumpkin.tsx` mirror it in the dashboard.

- **Versions**: `server_hardening.PUMPKIN_RELEASES` maps a Minecraft version to the Pumpkin release Isopod was tested with. The image always follows from `VERSION`. To add a release, start it and check the commands, their replies and the files again, because they change between releases. 0.2.2, for example, answers `datapack enable` differently. `GET /api/meta/loaders/pumpkin` lists the table.
- **Settings**: Pumpkin reads `pumpkin.toml` and no environment variables. The Compose file keeps the settings under itzg's names, and `write_config` puts them in the file before every start, one line each, so comments and other settings stay. `FIXED` has what Isopod sets whatever the file says: the log's format, no Bedrock port, no telemetry, no update check. If the file is written in a way that can't be changed line by line, Start says so.
- **Commands**: there's no RCON. `run_command` writes to the server's input through `/proc/1/fd/0` in the container and reads the reply from the log. Lines that begin with a time are the server's own; replies don't. `players.rcon`, `backups._rcon`, `datapacks._run` and the console endpoint use it.
- **Who is online**: from the answer to a status request, made in the container. `list` would write to the log every few seconds.
- **Access files**: `ops.json`, `whitelist.json` and the ban lists are in `data/data` (`pumpkin.access_dir`). One entry with an empty `uuid` makes Pumpkin ignore the whole file, so each one gets an ID first.
- **Datapacks**: Pumpkin ignores zipped packs, so `datapacks.World.add` unpacks them (`added_name`, `_unpacked`). That happens in a folder next to `data`, which the server can't reach, and the finished folder is then moved in.

## 💬 MOTD

`frontend/src/lib/motd.ts` reads and writes Minecraft's formatting codes, and `components/MotdEditor.tsx` has the buttons and the preview.
- The `MOTD` variable holds one line. A typed-out `\n` starts the second line; the server image turns it into a line break. The buttons change codes only in the selection and where it ends. Other codes stay as they are written, also ones the game ignores.
- `§x§R§R§G§G§B§B` is a hex colour on Paper, its forks and Spigot. Vanilla and the mod loaders send it to players as it is, and the game then reads six colour codes and shows the last. The preview does the same (`hasHexColours`).
- Icons that aren't square are cropped in the browser (`lib/iconCrop.ts`) and made 64×64 by the backend. `DELETE /api/instances/{id}/icon` removes them.

---

## ⏱️ Uptime

`backend/uptime.py` keeps `uptime: {seconds, runs}` and `peak_players` in a server's `isopod-meta.json`. `runs` has the latest five runs as `[began, counted until]`, so counting a run twice adds nothing, and a stop that's reported after the next start still completes its own run.
- A loop counts running servers every minute, from Docker's `StartedAt`. A stop event adds the rest, if the watchdog saw the run start. When Isopod missed the stop, the status request takes it from `FinishedAt`, except with exit code 255: that is a container Docker lost, such as in a power cut, and its `FinishedAt` is when Docker noticed.
- The player count comes from the image's health check (`mc-monitor`), which Docker keeps with the container. Asking the server itself would write to its log and wake it from sleep.
- `GET /status` returns `uptime: {session_seconds, total_seconds, peak_players}`.

---

## 💥 Failed Starts

`backend/crashes.py` follows Docker's container events. A container that ends without a stop from Isopod has crashed if its exit code isn't 0, it ran out of memory, or the server hadn't finished starting (#67). Forge exits with 0 when a mod is missing, so the exit code alone isn't enough.

- For the last one, the watchdog notes each `start` event and, when that run ends, `main._got_ready` looks for the ready line (`JAVA_READY`, or `bedrock.READY_MARKER`) in the output of just that run, with `docker logs`. A healthy health check counts as ready too.
- When it can't tell, the exit code decides, as before: Isopod didn't see the start, the log can't be read within `START_LOG_TIMEOUT`, or log rotation removed its beginning. After the event stream reconnects, the watchdog forgets the runs and failed starts it saw before, because it can have missed some.
- Failed starts are saved with `failed_start` in `last_crash`. `CRASH_LOOP_LIMIT` of them in a row stop the server, however long each took, and `crash_loop_halted` then has `failed_starts`. A run that got ready, a stop from Isopod, or more than `CRASH_LOOP_WINDOW` between two runs starts the count again.

## 🩹 Crash Rollback Suggestions

A server only loads its mods when it starts. Every endpoint that changes files in the mods folder calls `mark_mods_changed`, and the status then has `mods_changed: true` while the container that was running at that time still is. `DELETE /api/instances/{id}/mods/changed` dismisses it.

`backend/rollback.py` turns a crash report's suspect mods into rollback suggestions. `GET /api/instances/{id}/crash-report` returns them as `rollback` (`suggestions`, the newest `snapshot`, and `changes` since it).

- Evidence comes only from snapshots taken before the crash, newest first, skipping the `Before rolling back …` snapshots a rollback takes of the crashing setup. For each suspect, the first snapshot whose jar differs from the installed one is used.
- Jars are matched by mod ID read from `fabric.mod.json`, `quilt.mod.json`, `(neoforge.)mods.toml`, `plugin.yml`, or `mcmod.info` (falling back to the file name). Required dependencies skip the game and loader IDs, and libraries bundled in `META-INF/jars` or `META-INF/jarjar` count as provided.
- A rollback group is the suspect plus each required dependency that changed or went missing since the snapshot, plus each installed mod that requires a group member and was itself updated.
- Rollback is blocked when the snapshot's `VERSION` or `TYPE` differs from today's, or when a group member comes from CurseForge or a modpack (the server re-resolves those on every start).
- `POST /api/instances/{id}/crash-report/rollback` (`{mod_id, snapshot}`) recomputes the suggestion, returns 409 if the server is running or the suggestion no longer matches, reads the old jars, looks up Modrinth-managed ones by SHA-1 (`/v2/version_files`), takes a fresh snapshot, swaps the jars, and pins their `MODRINTH_PROJECTS` entries as `slug:versionId`.
- Anything that reads `MODRINTH_PROJECTS` must compare `rollback.modrinth_entry_id(entry)` (frontend: `envModId`), not the raw entry.

## 🩺 Diagnostics

`backend/diagnostics.py` (#212) is behind **Settings → Diagnostics**: `GET /api/system/diagnostics` and `GET /api/system/diagnostics/download`.

- **Isopod's log**: a container can't read its own `docker logs`, so `keep_own_log` copies what's printed, and Uvicorn's errors, to `/var/log/isopod.log` (2 files of 1 MB). Use `print` as everywhere else.
- **When Isopod ran** is in `.isopod_runs.json` in the servers folder, with a sign of life every minute. A server whose container ended between the last one and the next start "stopped with Isopod" (crash state `isopod`), if servers run on the Docker inside the container. Code that is about to stop Isopod calls `isopod_runs.stopping()` first, since the servers can take a minute to stop.
- **Secrets**: `redact` goes over every file in the zip. It takes out the known values (the CurseForge key, and everything in Isopod's environment, the Compose files and `server.properties` whose name sounds secret) wherever they are, then whatever looks like `password=...`. Give a new secret setting a name that `SECRET_NAME` matches. Servers write these logs, so a pattern must stay fast on a line made to slow it down; there's a test for that.

## 🔧 Technic Modpacks
`backend/technic.py` (#44) makes servers from the server packs of Technic modpacks. ATLauncher (#43) isn't supported, because it [forbids](https://github.com/ATLauncher/ATLauncher#readme) other launchers its packs.

- **API**: `https://api.technicpack.net` has `/search?q=`, `/trending` and `/modpack/<slug>`. All need a `build` parameter. A pack's `serverPackUrl` is the server pack of its newest version; there are no older ones. Its `minecraft` is wrong for many old packs, so it's only used if the server pack itself doesn't say. Answers are kept for 10 minutes, as a search needs one more request for each pack.
- **Endpoints**: `GET /api/mods/search/technic?q=` lists packs with a server pack. `GET /api/mods/technic/{slug}/versions` looks into the server pack and gives one version, or a `422` that says why it can't be used. `GET /api/modpacks/memory?source=technic` counts its mods.
- **Strangers' addresses**: a pack's author chooses where its server pack is. Everything that asks for one goes through `backend/public_http.py`. It only allows HTTPS, refuses names that lead to an address that isn't public, and connects to the address it checked, for each redirect too. Use it for every address that isn't Isopod's own choice.
- **What runs**: the server jar in the zip, with `TYPE=CUSTOM` and `CUSTOM_SERVER=/data/<jar>`. `layout()` finds it through the pack's start script, and reads the Minecraft version and loader from the jar. Of the script's Java options only `java.security.properties` and `fml.queryResult` are taken. The right `VERSION` matters: the image goes by it to protect old versions from Log4Shell, and Isopod picks Java with it.
- **Settings**: `ISOPOD_TECHNIC` is the slug, `ISOPOD_TECHNIC_VERSION` the version, and `ISOPOD_MODPACK_LOADER` the loader for mod searches. `MODRINTH_LOADER` and `HYBRIDTYPE` tell the image the loader for mods that are added. `technic.is_pack(env)` tells these servers from other `CUSTOM` ones.
- **Installing**: `_install_technic_pack` in `main.py` runs before Compose at each start. It unpacks with the code for CurseForge server packs (`server_packs.place`), if `data/.isopod-server-pack.json` isn't about this version or the mods are gone. The author can replace the zip at any time, so the settings come from the file that was downloaded. After the files are in place, the start sets the jar, Minecraft version, loader, Java image and the start script's Java options, and only then notes the version as installed (`server_packs.mark_done`). A start that's cancelled in between installs it again. The address it was at is in `isopod-meta.json` under `technic_pack`, so lost mods come back from the same version when Technic has a newer one. If the setting names a version that's in neither place, the start fails with a `409` that says which one there is.
- **Old Forge**: for Minecraft 1.3.2 to 1.5.2, Forge downloads libraries from an address that's gone. Isopod adds them from Technic's mirror, checked against the hashes in `technic.LIBRARIES`.

## 🔥 CurseForge Support
CurseForge modpacks go through the official API at `https://api.curseforge.com/v1`, which needs a key from [console.curseforge.com](https://console.curseforge.com). Without a key the CurseForge endpoints return `503` with `CF_KEY_MISSING`, and a `401`/`403` from CurseForge becomes `CF_KEY_REJECTED`. The exception is CloudFront's "Request blocked" page, which its firewall sends with a `403` for a while after many downloads: `cf_status_error` and `server_packs` turn that into `curseforge_key.BLOCKED` (#417). A rejected key gets a `403` without any text. The first two messages end in `Settings → CurseForge`, which the dashboard matches (`frontend/src/lib/curseforge.ts`) to offer a button that opens that tab.

**Where the key comes from** (#178, `backend/curseforge_key.py`). Users paste it in **Settings → CurseForge**. `PUT /api/settings/curseforge` strips whitespace and surrounding quotes, checks the key against `GET /v1/games/432`, and saves it to `.isopod_curseforge_key.json` (mode `0600`) in `SERVERS_DIR`, never `isopod_settings.json`. `DELETE` removes it, and `GET` reports only `configured`, `source` (`saved`, `environment` or `null`) and `environment_key`; no route returns the key. A saved key wins over `CURSEFORGE_API_KEY` (or `CF_API_KEY`), read once at startup. Call `cf_api_key()` for the current key; there's no module constant. Every change also sets or clears `CF_API_KEY` in the backend's own environment, so `docker compose` runs after it pass the new key to servers without a restart.

**Endpoints** (`backend/main.py`):
- `GET /api/mods/search/curseforge?q=&class_type=modpack&mc_version=&loader=` searches Minecraft (`gameId` 432). `class_type` maps to `classId`: `mod` 6, `modpack` 4471, `resourcepack` 12, `plugin` 5. A `mod` search on a plugin server (Paper, Purpur, Folia) becomes a `plugin` search. Results are sorted by popularity, and `pageSize` is 50 because the API rejects anything larger. The loader filter (`modLoaderType`) is skipped for resource packs and plugins, and for modpack server types. Each hit has `downloadable: false` when the author set `allowModDistribution` to false; the API gives no download URL for those files. Any non-200 reply from CurseForge becomes a `502` carrying the status, so the dashboard can show it instead of an empty list.
- `GET /api/mods/curseforge/{project_id}/versions` lists a pack's files in the same shape as the Modrinth endpoint. `project_id` must be numeric.
- `GET /api/modpacks/server-pack?project=&version=` says what a new server would be installed from: `source` (`server` or `client`), `reason` for the client pack, and the server pack's `size`. The dashboard waits for it before **Create Instance**, up to 30 seconds. `GET /api/instances/{id}/modpack-source` says the same about an existing server, with `null` for one that isn't a CurseForge modpack.

**Creating an instance.** `POST /api/instances` with `cf_id` (the numeric project ID) and `modpack_version` (the file ID):
- The backend looks up the project to get its **slug**, because itzg's `CF_SLUG` wants the slug and not the ID. A failed lookup is a `502` and the half-created instance folder is removed.
- The service gets `TYPE=AUTO_CURSEFORGE`, `CF_SLUG`, `CF_FILE_ID`, `CF_EXCLUDE_MODS`, and `VERSION` set to the pack's Minecraft version, which also picks the Java image tag. `CF_EXCLUDE_MODS` lists common client-only mods by **project ID** (`CLIENT_ONLY_MOD_IDS` in `backend/curseforge_installs.py`), because itzg's installer stops at the first slug it can't find (#182). Only list mods that nothing on a server needs: Konkrete was on it until #50, and FTB StoneBlock 4 couldn't start because `modernworldcreation` requires it. Servers on a `java8` image don't get the `--add-opens` `JVM_OPTS` other servers get, since Java 8 refuses to start with it.
- **Java**: `get_java_tag_for_mc_version` maps a Minecraft version to an image tag. New servers get it, and a server whose version or type is changed in Edit gets the one for that (#426), unless `picks_java` says that something else decides, such as a pack or Spigot's build. "Latest" has the newest Java. `repair_java` moves an older server from the default image to the right one, but only if its last start failed.
- Starting a server puts older settings right (`repair_install_settings` in `backend/main.py`): slugs from the old exclude list become project IDs, Konkrete is dropped where Isopod had put it in the list (the image applies that at the next version of the pack), `--add-opens` is removed on Java 8 images, and a cut-off `data/.cache/curseforge/cache-index.json` from an interrupted install is deleted along with its cache folder.
- `AUTO_CURSEFORGE` needs the key inside the container as `CF_API_KEY`. The compose file contains the literal `CF_API_KEY=${CF_API_KEY}`, so the secret is never written to an instance folder. At startup the backend exports the key as `CF_API_KEY` into its own environment, and every `docker compose` subprocess inherits it for the interpolation.

**Mods someone has to download by hand** (#421, `backend/manual_downloads.py`). When authors don't allow automated downloads, the image's installer exits and writes a table of those mods to `data/MODS_NEED_DOWNLOAD.txt`. Don't fetch them some other way. `needed()` reads the table if it was written within a minute of the last crash, because it stays there after an install that worked. `GET /api/instances/{id}/crash-report` returns it as `manual_downloads` (`name`, `file`, `url`, `added`), and the status has the number still missing in `crash.manual_downloads`. The crash report uploads the files to `data/downloads` through the normal file upload. At the start, `set_downloads_folder` points the installer there with `CF_DOWNLOADS_REPO=/data/downloads`, only while that folder exists, and leaves any other value alone.

**FTB packs** (#50) come from CurseForge, where FTB publishes them. Don't add FTB's API (`api.feed-the-beast.com`) or `TYPE=FTBA` without FTB's permission: in 2023 it asked Prism Launcher to [stop downloading its packs](https://prismlauncher.org/news/ftb-removal/) through its API, then at `modpacks.ch`. Only the legacy packs on `api.feed-the-beast.com` were exempt, and today's API has moved to that address, so nobody knows what the exemption covers now.

**Server packs** (#240, `backend/server_packs.py`). A client file's `serverPackFileId` names the server pack. `find()` reads the archive's directory with range requests (`memory_advice.RangeFile`), so looking doesn't download it, and sorts it into one of two kinds, kept in the server's `ISOPOD_SERVER_PACK`:
- `files`: there are jars in `mods/`, at the root or up to two folders down. The image can't install this kind over a loader it picks from the client pack: `TYPE=CURSEFORGE` needs a start script it knows, and `GENERIC_PACK` overwrites the scripts of the image. So `CF_FILE_ID` stays the client file, and `CF_EXCLUDE_ALL_MODS=true` with `CF_OVERRIDES_EXCLUSIONS=**` makes the image install the pack's loader and nothing else. `_install_server_pack` in `main.py` downloads and unpacks the rest at the start, before Compose runs, when `data/.isopod-server-pack.json` isn't about this `CF_FILE_ID`. That file also lists what was unpacked, for the next version to replace. If moving the files fails or is called off, the old ones are put back. When only the mods are gone, as after an export without them, the pack is unpacked again without touching files that are there.
- `list:<file ID>`: a CurseForge `manifest.json` with overrides. The image installs it like a client pack when `CF_FILE_ID` is the server pack's. Its filters for client-only mods are off, because the author picked these mods for servers, and other mods can need one that looks client-only (DarkRPG doesn't start without one): no `CF_EXCLUDE_MODS`, an empty `CF_EXCLUDE_INCLUDE_FILE`, and `CF_FORCE_INCLUDE_MODS` with the projects whose file is only tagged `Client`, which the image leaves out by itself. If `CF_FILE_ID` no longer matches the flag, someone picked another version, and the next start looks up what that one has.

Everything else is `Unusable`: the variables go back to those of a client pack, the unpacked mods are removed, and the reason goes into `isopod-meta.json` as `server_pack_problem` with the version it's about. That's for good, so a download is tried twice, and an API that doesn't answer or refuses the key (`Unavailable`) fails the start instead, since the image couldn't install the client pack either. A full disk also fails the start. A pack going from `list` to `files` falls back too: the image would delete the mods it installed earlier, along with new ones of the same name.

**Keep the key off other hosts.** `cf_api_headers()` builds the `x-api-key` header per request. Don't put it on a shared `httpx.AsyncClient`: several handlers reuse one client for Modrinth and CurseForge calls.

**Single mods** (#52). The Mods tab's search has a Modrinth/CurseForge switch.
- CurseForge mods are listed by numeric project ID in `CURSEFORGE_FILES`, which itzg resolves and upgrades on every start. Disabled ones move to `CURSEFORGE_DISABLED`, which only Isopod reads (like `MODRINTH_DISABLED`). When `CURSEFORGE_FILES` is set and the host has a key, saving the config adds the literal `CF_API_KEY=${CF_API_KEY}`.
- CurseForge search has no server-side filter, so files tagged `Client` without `Server` in `gameVersions` count as client-only. Many older files have neither tag, which says nothing. Search hides a mod when its `latestFiles` have a client-only file and none tagged `Server`.
- `cf_newest_file()` picks the newest file (by `fileDate`, skipping server packs and client-only files) for the server's `VERSION` and loader. `CF_MOD_LOADER_TYPES` maps each server TYPE to the `modLoaderType` values it runs, in order: Quilt falls back to Fabric, NeoForge to Forge.
- Saving the config downloads missing CurseForge mods into `mods/` (or `plugins/`) right away, like Modrinth ones. Each download is recorded in `isopod-meta.json` under `curseforge_files` (project ID -> `slug`, `name`, `file`, `mod_id`). The mods list uses it to show a jar under its project ID, so enable, disable, and remove find the right `CURSEFORGE_FILES` entry. It matches by the jar's mod ID too, so the link survives itzg swapping in a newer file.
- `GET /api/mods/dependencies?provider=curseforge&project_id=&mc_version=&loader=` walks the `relationType` 3 (required) dependencies of each chosen file, breadth first, up to 50 projects. itzg only warns about missing CurseForge dependencies, so Isopod adds them to `CURSEFORGE_FILES` itself.
- **What `latest` means** (#371) depends on the server software, because the image picks the newest version that software has: `backend/server_versions.py` looks it up and `real_mc_version(version, server_type)` uses it for searches, dependencies and downloads. `GET /api/meta/latest?loader=` gives it to the dashboard. Pass the server type wherever a server's version is resolved, or mods for a version the server doesn't run get in.
- Adding a mod first asks `check-compatibility`. One without a file for the server isn't added: the image stops at every start when `MODRINTH_PROJECTS` or `CURSEFORGE_FILES` has an entry it finds no file for. A check that fails or can't tell doesn't stop it.
- `POST /api/mods/check-compatibility` also takes `curseforge_ids`. Entries that aren't numeric IDs (hand-written slugs or URLs) count as compatible and are left alone. Mods that nobody could check, for example because Modrinth or CurseForge didn't answer, come back in `unchecked`. Never treat those as incompatible: the dashboard removes incompatible mods.

**Checking downloads** (`backend/published_files.py`): mods and resource packs are downloaded to a temporary file next to their place, and moved there only if the size and the strongest published hash match. Pass `published=PublishedFile.modrinth(file)` or `.curseforge(file)` to `content_limits.stream_download_to_file` for any new kind of download.
- Modrinth publishes a SHA-512 for every file, so a file without a hash is refused. CurseForge has SHA-1 or MD5, and none at all for some files; then the size has to match. With neither, the file is refused.
- This covers what Isopod downloads. The server image also downloads the mods in `MODRINTH_PROJECTS` and `CURSEFORGE_FILES` that are missing when the server starts, and does its own checks.
- `POST /api/instances/{id}/mods/sync` and saving the config return `{downloaded, failed, reasons}`, where `reasons` maps each failed name to a sentence for the user.
- If a server's resource pack can't be downloaded, the server still starts, with the bundle from before. The start answers with a `warning`, and the next start tries again.

**Not covered yet:** CurseForge resource packs. Resource pack search uses Modrinth only.

---

## 🔄 Mod Updates
`backend/mod_updates.py` finds newer versions of installed mods (#49), and `main.py` installs them. Frontend: `useModUpdates.ts`, `ModUpdatesDialog.tsx`.

- `POST /api/instances/{id}/mods/updates/check` hashes every jar and asks Modrinth which versions they are (`version_files`) and what's newest (`version_files/update`), in one request per combination of loaders and allowed version types. Nothing is guessed from file names, except whether a dependency is already there.
- CurseForge mods are the ones with a record in `curseforge_files`. They go through `cf_matching_files()` and `cf_required_dependencies()`. The installed file is looked up in the project's files by hash, then by name, and else by the `date` in its record, so an older file isn't offered after the newest one was taken down.
- **Which version is offered**: a mod the server image updates itself (in `MODRINTH_PROJECTS` and not pinned) gets what the image would install, by `MODRINTH_PROJECTS_DEFAULT_VERSION_TYPE` or `MODRINTH_ALLOWED_VERSION_TYPE`. Others never get a less stable version than they have. It has to be published later, and for one of the server's loaders the installed file is for: a NeoForge server also runs Forge files, but shouldn't switch between them.
- **Dependencies**: only those the new version requires and the installed one didn't. One that was missing before is left missing. Projects that aren't for servers are skipped. A version that authors name isn't enforced, because they often name the one they happened to have: if the installed one is older, the dashboard says so (`newer`).
- **Modpack mods** are left out, because the image puts the pack's versions back: for Modrinth packs by the saved list and the image's manifest, for CurseForge packs everything that isn't in the server's own lists.
- The plan of a check stays in memory (`_update_plans`), with the download URLs and hashes. `POST .../updates/apply` (`{check_id, filenames}`) only takes files from it, so what's installed is what was shown. It's void once the settings that decide what fits change (`_update_basis`).
- `apply` answers right away, and `GET .../mods/updates` gives the check and the progress. Everything is downloaded to a temporary folder first. Then comes the snapshot, and `_put_updates` claims the server (`server_operations`, kind `mods`) and swaps the files with `PluginFolder.swap()`. That renames the old files, places the new ones, saves the settings and records, and only then deletes the old ones. If anything fails, it's all put back. Uploads, toggles and saving the settings don't wait for the claim, so the hashes of the files that were moved away and the settings are looked at again in between.
- The answer's `settings` says what changed in the lists of mods. `withModUpdates()` applies that to the open settings, so unsaved changes stay.
- An updated mod's record has its SHA-1, so `image_mods.hand_over()` can hand the file to the image. A pinned entry (`slug:versionId`) is pinned to the new version.

## 🔐 Authentication

`backend/auth.py` adds the login, `backend/access.py` what each user may do:

- **Storage:** `SERVERS_DIR/.isopod_auth.json` holds the owner's username, argon2 password hash, and the SHA-256 hashes of live session and device tokens at its top level, API tokens under `api_tokens`, and everyone else under `users`. If the file exists but can't be read, the API answers `503` instead of reopening first-run setup.
- **Setup code (#228):** while `.isopod_auth.json` doesn't exist, `SERVERS_DIR/.isopod_setup_code` (mode `0600`) holds a random 12-character one-time code. Isopod makes it on startup or on the first `/api/auth/status` call, prints `Isopod setup code: XXXX-XXXX-XXXX` to stdout once per process, and keeps it across restarts. No API route returns it. `POST /api/auth/setup` needs it as `setup_code` (case, spaces and dashes ignored) and answers `403` to a wrong one. Wrong codes have no lockout, because every client shares one address behind Docker (#260). Creating the admin deletes the file; deleting `.isopod_auth.json` later makes a new code.
- **Sessions:** `POST /api/auth/setup` (only while no account exists, with the setup code) and `POST /api/auth/login` set the `isopod_session` cookie: random, `HttpOnly`, `SameSite=Strict`, `Secure` over HTTPS (see [HTTPS](#-https)), 30 days. `POST /api/auth/logout` revokes it on the server. `POST /api/auth/password` changes the password and ends every other session. Setup, login and password change also set an `isopod_device` cookie (random, `HttpOnly`, `SameSite=Strict`, one year; logout keeps it), stored hashed in `.isopod_auth.json`. After 10 failed logins in 15 minutes a counter gets `429` with `Retry-After`, even for the right password. A browser with a valid device cookie has its own counter; every other login shares its client address's counter, which in a standard install is every browser because they all arrive through Docker's port mapping (#260). A correct login resets only its own counter. A password change forgets every device except the caller's.
- **List of logins (#327):** `session_info` in `.isopod_auth.json` holds, by the same hashes as `sessions`, a random public `id`, the browser and system (known names only, taken from `User-Agent`), when the login started, and its last use (saved at most every 5 minutes). `GET /api/auth/sessions` lists the active logins with these ids, never tokens or hashes. `DELETE /api/auth/sessions/{id}` signs one out and `POST /api/auth/sessions/end-others` all but the caller's. Logins from before the list have no `session_info`; they get one when the list is opened or on their next use. An open console stream checks its login every 2 seconds (`console_stream.while_allowed`) and ends with it.
- **Enforcement:** `AuthMiddleware` answers `401` to every `/api` request without a valid session or API token, and to every WebSocket upgrade without a valid session. `403` means the user or API token isn't allowed to do that. Only `/api/health`, `/api/auth/{status,login,setup,logout}` and `/api/auth/invite{,/accept}` are open. The frontend files themselves are public.
- **Frontend:** `AuthGate` (`frontend/src/components/AuthGate.tsx`) wraps `App`. It shows setup or login until `/api/auth/status` says the user is logged in, and goes back to the login screen whenever an `/api` call returns `401`. The e2e fixtures answer `/api/auth/status` as logged in, so other specs don't need to log in.

- **Users (#64):** `users` in `.isopod_auth.json` has, by random ID, accounts with the same keys as the top level (`username`, `password_hash`, `password_version`, `sessions`, `devices`, `session_info`) plus `role`, `access`, `created` and `invite`. `AuthStore` methods work on whichever account a session token belongs to. The sessions have to stay in there: an older Isopod takes every session at the top level for the admin's.
  - `access` is `{"<server ID>": [permissions]}`, or `{"*": [permissions]}` for all servers. The permissions are `control`, `console`, `files`, `backups` and `configure`. The role `viewer` never has any, and `admin` has all of them on everything.
  - **A new endpoint is only for admins** until it's in `MEMBER_ROUTES` in `backend/access.py`, with the permissions it needs. `test_access.py` fails until it's either there or in the test's `ADMIN_ONLY`. Before adding one, check that it says nothing about other servers, the host or Isopod's settings, and takes no path or server ID outside the URL's. One that does more if the body or query asks for it, such as restarting after a modpack update, checks `current_user().permissions(id)` itself.
  - Endpoints that answer differently per user call `access.current_user()`: the lists of servers, groups and resources, `GET /api/settings`, and a server's files, which go through `files_in` to keep everyone but admins in `data`. Outside of a request it's an admin, so background work isn't limited.
  - Permissions are read from the file on every request, so changes count at once. `request.state.still_allowed()` checks them again for the console stream.
  - `forget_server_access` runs before a server gets an ID, so it's never open to whoever had access to an earlier one. A rename calls `rename_server`.
  - An invite code is 256 random bits, stored as a hash, for 7 days and one use. The link has it after the `#`, which browsers don't send, and the dashboard posts it to `/api/auth/invite` and `/api/auth/invite/accept`.
  - Failed logins: a device cookie only counts for the account it's from, and a login by someone who isn't an admin doesn't reset the shared counter. Otherwise a user could go on guessing an admin's password.
  - In the frontend, `useAuth()` has `isAdmin` and `can(serverId, ...permissions)`. Use them to leave out what the user can't do, and don't ask Isopod for it: the backend answers `403`, and each of those makes `AuthGate` load the user's access again.

- **API tokens (#68):** `Authorization: Bearer isopod_…` instead of the cookie, for scripts. `api_tokens` in `.isopod_auth.json` holds, by the SHA-256 hash of each token, its public `id`, name, scopes, and when it was made and last used. Deleting the file for recovery also ends the tokens; a password change doesn't.
  - `TOKEN_ROUTES` lists every endpoint a token can reach, by scope (`read`, `control`, `command`). `AuthMiddleware` answers `403` to anything else, so a new endpoint is closed to tokens until it's added there. Don't add one that returns settings, files or secrets.
  - A request with an Isopod token is judged by the token alone, even with a valid cookie. Other `Authorization` headers are ignored, because a proxy may add its own.
  - `GET`/`POST /api/auth/tokens` and `DELETE /api/auth/tokens/{id}` manage them and need an admin's login. Only the answer to `POST` has the token itself.
  - A long answer checks `request.state.still_allowed()` now and then, which covers both logins and tokens. The console stream ends within about 2 seconds after a token is revoked.

---

## 🔒 Cross-origin requests

The backend serves the frontend, so the browser only talks to the API from the same origin and the backend allows no cross-origin access by default (`backend/security.py`):

- No CORS headers are sent unless `ISOPOD_CORS_ORIGINS` is set.
- `POST`/`PUT`/`PATCH`/`DELETE` requests and WebSocket upgrades are rejected with `403` when their `Origin` header doesn't match the `Host` they were sent to. CORS alone doesn't stop a foreign page from sending a simple form `POST` or opening a WebSocket. Requests without an `Origin` header (curl, scripts) aren't affected.

For the Vite dev server, `npm run dev` proxies `/api` to `http://localhost:8000` (change it with `VITE_API_PROXY`), so the frontend stays same-origin and needs no extra setting. To call the API from another origin, such as a reverse proxy that rewrites the `Host` header or a separately hosted frontend, list the origins comma-separated:

```env
ISOPOD_CORS_ORIGINS=http://localhost:5173,https://isopod.example.com
```

---

## 🎨 Colours

Every colour has a name and a value for each theme in `frontend/src/index.css` (#329). Components use the names, such as `bg-surface`, `text-muted`, `border-line` and `hover:bg-hover`, and look right in both themes without extra classes.

- **No hex values or Tailwind palette colours** such as `text-neutral-400` in components. They stay the same in the light theme. `npm test` fails on them.
- **Text:** `text-strong`, `text-body`, `text-soft`, `text-muted` and `text-faint`, from most to least prominent. Don't fade text with `opacity`.
- **Filled buttons and badges:** `bg-accent`, `bg-ok-solid`, `bg-warn-solid` or `bg-danger-solid` with `text-on-solid`, which is white in both themes.
- **Status:** `text-ok`, `text-warn`, `text-danger` and `text-info` for text and icons, the same names with `/10` for tinted boxes (`bg-ok/10`), and `bg-ok-mark` and so on for dots and bars.
- **The setting** is `Dark`, `Light` or `System` (the device's, live). `lib/theme.ts` applies it, and remembers the last one in the browser for the login page.
- **Checks:** `tests/colours.test.mjs` checks each colour against the backgrounds. `e2e/contrast.spec.ts` checks the text on the main screens in both themes. Add new screens there.

---

## 🔐 HTTPS

Isopod itself serves plain HTTP. A proxy adds HTTPS, for example Caddy with `docker/isopod-compose.https.yml` (#229).

- **No forwarded headers.** `X-Forwarded-Proto`, `X-Forwarded-Host` and `X-Forwarded-For` could come from any client that reaches port 8000, and behind Docker's port mapping every client has the same address, so a list of trusted proxies can't tell them apart. The admin sets the address in `ISOPOD_PUBLIC_URL` instead, and `backend/security.py` compares with it. (Uvicorn itself only believes these headers from 127.0.0.1, which nobody outside the container has.)
- **Cookies** are `Secure` when the request's `Origin`, or its `Host` if there's no `Origin`, is that address (`came_over_https`). Someone who fakes these headers only changes their own cookie.
- **Origin check:** the public address is always allowed as an origin. For requests sent to it, `http://` pages of the same name are refused.
- **What it doesn't do:** HTTPS hides passwords and sessions from the network. It doesn't limit who can reach the login page or what a logged-in user can do to the host.

`python scripts/test_https.py` (Docker Compose 2.24.4 or newer) starts Isopod and Caddy in throwaway containers with both Compose files, and checks the certificate, setup, login, logout, cookies, origin check and faked headers. CI runs it too.

---

## ⏳ Docker Commands and the Event Loop

All of Isopod's requests share one event loop, so a blocking call inside an `async def` handler freezes the whole dashboard until it ends. Put such work in `asyncio.to_thread`, or make the handler a plain `def`.

`backend/server_operations.py` runs the Docker commands that change a server (#317):

- `with operation(path, "start")` claims a server. Each server has one operation at a time, and a second one gets a 409. Stop, Force Kill and Delete name the operations they may interrupt instead, so a long image download can be called off. The interrupted request gets a 409 with an `X-Isopod-Interrupted` header, which the dashboard doesn't show as an error.
- `run(...)` runs the command with a timeout and ends its child processes too, because `docker compose` does its work in a separate process. A start gets 5 minutes, or 60 when the image has to be downloaded.
- `POST /api/instances/{id}/restart` stops and starts the server in a task of its own, so it goes on when the browser that asked is closed (#383). `with restarting(path)` marks the server from before the stop until after the start. Another restart or start gets a 409 meanwhile, while Stop and Force Kill still call off the step that's going on.
- Starts have their own threads, so downloads can't use up the ones other requests need.

Compose finds a server's containers by a project name made from its folder's name. Anything that renames the folder must check that the server is stopped and remove its container first, as `remove_stopped_containers` does (#318).

Status and resource checks go through `shared_docker_check`, which has its own threads. Requests that arrive during the same check share its answer and its deadline: 10 seconds, then a 504. A stuck Docker can't tie up all of the browser's connections that way.

## 🔗 Files in a server's data folder

A server's mods and plugins can put anything in its `data/` folder, including links to Isopod's own files or to other servers. Isopod runs as root, so it must not follow them. Use `backend/safe_files.py` instead of plain `open`, `shutil` or `zipf.write` for anything in `data/`:
- `open_file`, `open_text` and `read_json` read a file directly in `data/`. `open_inside` reads deeper ones.
- `write_text` and `write_json` replace a file and keep its owner. Pass `root` for files in subfolders.
- `zip_tree` and `copy_tree` archive or copy a folder. `open_folder` and `walk` hold folders open, so swapping one for a link can't redirect what follows.

`backend/tests/test_planted_links.py` covers this. It needs Linux, or Windows with permission to create symbolic links.

---

## 💾 Isopod's own JSON files

Server metadata (`isopod-meta.json`) and settings (`isopod_settings.json`) go through `backend/state_files.py` (#320). Don't open them for writing yourself.

A server's name is in its metadata under `name`, as it was typed (#332). Get it with `server_name(path)`, which makes one from the folder's name for servers without it. The folder's name is the ID, from `generate_slug`. Names in an import come from someone else: `clean_server_name` removes control characters, and the dashboard shows names as plain text.

`last_active` in the metadata is when the server last ran (#334), and 0 if it never did. The crash watchdog saves it whenever Docker says a container stopped. `last_active()` also takes the finish time of a container that's still there, for stops Isopod missed. A server from before has no `last_active` until it runs again, so its log's modified time is used. Code that makes a server from another one's metadata must set it to 0.

- **Saving** writes a temporary file and swaps it in with `os.replace`, so a save that is cut off leaves the previous file. Saves to one file wait for each other.
- **Metadata**: `save_instance_meta(path, {...})` merges the keys you pass, so pass only the ones you change. If the new value depends on the saved one, use `change_instance_meta(path, change)`, which hands you the current metadata and saves what you return.
- **Clearing a value you looked at earlier**: pass `only_if` with that value, so one saved meanwhile stays. Player changes also run console commands in between, so their handlers use `@one_player_change_at_a_time`.
- **Damaged files**: reading one logs a warning and gives the defaults. The next save first copies it to `<name>.damaged-<date>-<time>` next to the original. A file that can't be opened at all is left alone and the save fails.

---

## 🗄️ Scheduled backups

`backups.run_due_backups` runs once a minute (#321).

- **Unchanged worlds** are skipped. `create_backup(skip_unchanged=True)` compares the world with the newest backup by file name, size and contents, so a restored world counts as unchanged too. A running server first saves everything and has to confirm it (`Saved the game`, or `Data saved` on Bedrock); if it doesn't, a backup is made anyway. A stopped or sleeping server is compared as it is, without waking it.
- **Overlaps**: `backups.archive_lock` lets one archive or restore at a time touch a server's worlds. The schedule doesn't wait for it, or for a busy server: that server gets its turn in the next run.
- **The result** goes in `isopod-meta.json` under `backup_status`: `time`, `result` (`created`, `unchanged`, `failed` or `no_world`) and `error`. `GET /api/instances/{id}/backups` returns it as `last_scheduled`.
- **Failures** show as `backup_failure` in the server's status, which draws the Backup Failed badge, until a scheduled or manual backup works or the schedule is turned off.

---

## ⏰ Schedules

`schedules.Scheduler.loop` starts what's due just after each whole minute (#63). `main.run_schedule` does the action on one server.

- **Storage**: a server's schedules are in `isopod-meta.json` under `schedules`, those for all servers in `isopod_schedules.json` in the servers folder. `schedules.load` drops anything invalid, as an imported server's metadata could hold anything. `schedules.turned_off` turns off those of a duplicated or imported server.
- **When**: either `cron` with a `timezone`, or `every` and `unit`. `schedules.parse_cron` reads the usual five fields with names, ranges, steps and `@daily`-like aliases. When the clocks change, a set time runs once that night and an expression for every hour goes on without a gap. The `tzdata` package has the older zone names that browsers still send and the image lacks.
- **At most once**: `next_at` is saved before the action starts. If that fails, the action doesn't run. A schedule that's over `GRACE` (5 minutes) late is recorded as skipped.
- **Overlaps**: actions on one server go one after another, commands first. `run_schedule` waits up to `SCHEDULE_PATIENCE` while `server_operations.is_busy` or an archive is made, and its stops, starts and restarts are `polite`: refused rather than calling off an export or a start. Right before acting it checks that the schedule is still there and unchanged. For all servers, a server whose turn comes more than `GRACE_IN_LINE` (an hour) late is skipped. A schedule that hasn't ended yet isn't started again.
- **The result** is in `last`: `time`, `result` (`done`, `skipped` or `failed`) and `text`.
- `GET`/`POST /api/instances/{id}/schedules` and `PUT`/`DELETE …/schedules/{schedule_id}` manage a server's; the `GET` returns `{server, all}`. `/api/schedules` does the same for all servers. `POST /api/schedules/preview` returns the next three times for `cron`/`timezone` or `every`/`unit`.

---

## 🔔 Discord notifications

`notifications.py` has the settings, the message texts and the sending (#55). `main.notify_discord` ties them to servers.

- **Events** come from the crash watchdog, which follows Docker's events: `starting`, `offline` and `crashed`. `online` comes from the log line that says the server is ready (`_wait_until_ready` follows the log of each run that starts), or from the image's first successful health check, whichever is first.
- **Settings**: `.isopod_discord.json` in the servers folder counts for all servers. `discord.json` in a server's folder has its `mode` (`inherit`, `own` or `off`) and its own settings, and follows a rename, the trash and a restore. Exports and duplicates leave it out.
- **The webhook URL is a secret**: it's only accepted for Discord's own hosts, stored in a file only its owner can read, and never sent back by these requests, which give the webhook's number instead. Like Isopod's other secrets, the file itself can be opened by the signed-in admin under **All Files**. An empty `url` in a request keeps the saved one.
- **Sending** happens in one thread per server with messages waiting, so they stay in order and never hold up the watchdog. It tries again after 2, 10 and 30 seconds, or when Discord says so. A waiting message is dropped if its server's webhook, name or folder changes. A damaged settings file counts as `off`. The last result is in `last`, until Isopod restarts.
- **Texts** can hold anything a server prints or is called, so `allowed_mentions` is empty, names are escaped, and log lines go through `diagnostics.redact`.
- `GET`/`PUT`/`DELETE /api/settings/discord` and `GET`/`PUT /api/instances/{id}/discord` manage them. `POST …/test` sends a test message with the settings in the request.

---

## 📤 Exports and copies of a running server

- Copy a server's files inside `with server_operations.copying(path, cancelled), backups.saving_paused(path, cancelled) as is_saved:` and call `backups.require_saved` first (#322).
  - `copying` keeps the files from changing. Start, rename, restore and rollback are refused meanwhile, Stop and Delete set `cancelled`, and Force Kill goes ahead. Several copies can go on at once.
  - `saving_paused` pauses a running server's saving, turns it back on afterwards, and waits for other backups and restores of that server. If saving can't be turned back on, or Isopod stops in between, the marker file `.isopod-saving-paused` stays in the server's folder, and the backup schedule tries again every minute until the server confirms or is stopped.
  - A duplicate is made in `<servers>/.isopod-copy-<random>/server` and moved to its own folder once it has its own container name, ports and password, so nobody sees or starts half a server. What a restart leaves there is removed when Isopod starts.
  - `require_saved` refuses to copy the worlds of a running server that doesn't confirm that they're saved.
- `POST /api/instances/{id}/export` prepares an export and returns a `download` path that works once, for 5 minutes. `GET /api/instances/{id}/export` does both in one request, for scripts. Both take `world`, `mods`, `configs`, `plugins` and `logs`.
- The export is a temporary file without a name (`backend/exports.py`), so the system removes it when the download ends or Isopod stops. Closing the connection while it's being prepared calls it off.
- Don't add a `BaseHTTPMiddleware`: `Request.is_disconnected()` never returns true behind one. Write a plain ASGI middleware, like those in `backend/security.py`.

## 📥 Launcher instances

- `backend/launcher_instances.py` reads Prism Launcher and MultiMC exports (#54): `mmc-pack.json` for the versions, `instance.cfg` for the name and icon, and the `minecraft` or `.minecraft` folder.
- An import is what's furthest out in the `.zip`: a pack can have a `docker-compose.yml` or `mmc-pack.json` somewhere in its own files.
- A mod is only for the game if its jar says so. Otherwise it's a guess, from Prism's notes in `mods/.index` or from `modpacks.is_client_only_mod`, and a mod that another one needs stays on.
- Everything in it comes from someone else: versions go into the environment, so they have to match `VERSION_RE`, and only folders are taken, never files next to them.

## 🌐 Hostnames

- `backend/hostname_proxy.py` runs mc-router in the container `isopod-hostname-proxy` (#61). [ADR 0005](../../docs/adr/0005-hostname-proxy.md) says why it's built like this.
- `HostnameProxy.sync()` makes the container and its routes match the files: the settings in `.isopod_hostname_proxy.json`, and `hostname_proxy` in each server's metadata. It runs every 15 seconds and right after `hostnames_changed()`, so nothing else that moves or deletes servers has to know about it.
- Changed routes are loaded with SIGHUP, which keeps players connected. Only another port or image makes a new container.
- Routes go to the port a running server really has. After a port change, that's the old one until it restarts.
- `used_host_ports()` includes the proxy's port, so no server gets it.
- To try it without DNS, send a status request with any hostname to the port, as a client does. mc-router's log names each hostname it has no server for: `docker logs isopod-hostname-proxy`.

## 📝 Notes

- A server's notes are `notes.md` in its folder, next to `docker-compose.yml`, where the server can't reach them (#53). `GET /api/instances/{id}/notes` returns `text` and `revision`, a hash of the text. `PUT` needs the revision the change is based on, and answers 409 if the notes have changed since.
- `frontend/src/lib/notes.ts` saves them one request at a time, also after the tab is closed. Notes that can't be saved stay in memory.
- `frontend/src/components/Markdown.tsx` uses `marked` only to read the Markdown, and makes React elements from that. Never pass its HTML output to the page: notes can come from someone else's export.
- A new file in a server's main folder is only kept by an import if it's in `ROOT_ENTRIES` in `backend/exported_compose.py`.

---

## 🌍 Worlds and datapacks

- `backend/worlds.py` finds, copies, exports and resets worlds, and `backend/datapacks.py` handles their datapacks (#51). `main.world_env` decides which world is in use: a running server's is in `server.properties`, a stopped one's is `LEVEL` (`LEVEL_NAME` on Bedrock).
- Where the dimensions are depends on the version and the server type:

  | | The Nether | The End |
  | --- | --- | --- |
  | 26 and newer | `world/dimensions/minecraft/the_nether` | `world/dimensions/minecraft/the_end` |
  | Older | `world/DIM-1` | `world/DIM1` |
  | Older, Paper and its forks | `world_nether/DIM-1` | `world_the_end/DIM1` |

- Before 26, `level.dat` remembers that the dragon was killed (`Data/DragonFight`), so a reset of The End removes that too. Paper's `paper-world.yml` in the dimension's folder stays. A folder like `world_nether` only counts as part of `world` if it has no Overworld of its own.
- A reset moves the dimension aside in one step and puts it back if anything fails. An export puts Paper's older folders where every other server and the game have them, so the `.zip` opens anywhere.
- `backend/level_dat.py` changes only the bytes of the values it's asked to, so everything mods keep in `level.dat` stays as it was. Don't write the file from a parsed copy.
- A running server switches datapacks with the `datapack` command, and only knows a new file after `datapack list`. Don't read which packs are on from that list: Paper 26.3 cuts it off after a few. `datapacks._ask` asks for each pack instead, with a command that changes nothing. On a stopped server, `level.dat` is changed. Packs that are in neither of its lists are turned on at the next start. Isopod renames a `.zip` to `.zip.disabled` when there's no `level.dat` with such a list yet; a folder renamed like that would still be loaded.
- Which file came from which Modrinth project is in `datapack_files` in `.isopod_meta.json`.

## 🗑️ Deleted servers

- `DELETE /api/instances/{id}` moves the server to `<servers>/.isopod-trash/<token>/` (`backend/trash.py`, #323), where it stays for 7 days. With `?permanent=true` it's removed from there right away. If Docker can't confirm that the server is stopped, nothing is deleted.
- Backups in the server's folder move along. From a global backup folder, only the archives Isopod made are moved, to `.isopod-trash-<token>` next to the server's backup folder. So a new server with the same name doesn't get them, and other files stay.
- Moving the server's folder is one rename, and it decides whether the server is deleted. Backups go before it when deleting and after it when restoring. If Isopod is stopped in between, `trash.settle` gives them back to the server, which a marker file in its folder identifies even if it was renamed. It runs at startup and every minute, and also removes servers whose time is up.
- `GET /api/trash` lists deleted servers, `POST /api/trash/{token}/restore` brings one back and `DELETE /api/trash/{token}` removes it. A restored server gets another id or port if its old one is taken.
- What can't be removed stays listed with the reason, and isn't tried again on its own.
- Hold `main._publishing` while a new, copied, imported, renamed or restored server takes its name or ports.

---

## ✅ Tests

| Command | What it does |
|---|---|
| `python scripts/test_backend.py --docker` | The whole backend suite in the production image, several files at once |
| `npm test` in `frontend/` | The small frontend tests, including the translations |
| `npm run test:e2e` in `frontend/` | The whole browser suite against a production build |
| `E2E_BUILD=development npm run test:e2e` | The same against a development build, where React's warnings fail a test |
| `python scripts/walkthrough.py up` | A throwaway Isopod with a running Java and Bedrock server |
| `python scripts/walkthrough.py check` | Exports, backups, restores, duplicates and restarts on those servers |
| `python scripts/walkthrough.py down` | Removes it with all its data |

- Add `--build` to `test_backend.py --docker` after changing the Dockerfile or `backend/requirements.txt`.
- In PowerShell, set a variable first: `$env:E2E_BUILD = "development"; npm run test:e2e`.
- Set `E2E_PORT` to run the browser tests from two checkouts at once.
- CI splits the browser tests for each build into parts that run at the same time. The `e2e` check passes only if all parts do.
- CI keeps the compiled Docker Compose between runs (`.github/actions/build-image`) until its stage in the Dockerfile changes. The rest of the image is always built fresh, and releases are built from scratch.

---

## Pinned Dependencies

Python packages and the downloaded Docker programs have to match a SHA-256 in the repository, or the build fails. CI checks both architectures (amd64 and arm64). Debian's packages aren't pinned: `apt` checks their signatures, and each build takes the newest security fixes.

### Python packages

`backend/requirements.in` lists the packages Isopod uses. `backend/requirements.txt` is made from it, and has the exact version and hashes of these and of every package they need. Don't edit it by hand. You need [uv](https://docs.astral.sh/uv/).

| After or for | Run |
| --- | --- |
| Changing `requirements.in` | `python scripts/lock_python.py` |
| Updating everything the packages need | `python scripts/lock_python.py --upgrade` |
| Updating one of those, such as `starlette` | `uv pip compile --universal --python-version 3.11 --generate-hashes requirements.in -o requirements.txt -P starlette` in `backend/` |

Look at which versions changed, then run `python scripts/test_backend.py --docker --build`. Dependabot changes both files. CI fails if they don't belong together.

### Docker CLI and Compose

The Dockerfile has the version of the Docker CLI and a digest for each architecture. Docker Compose is compiled from a pinned commit, whose modules Go checks against `go.sum` and its checksum database. The development image downloads Compose with pinned digests.

```bash
python scripts/pinned_downloads.py --update DOCKER_CLI 29.10.2   # new version and digests
python scripts/pinned_downloads.py                               # check all of them
```

Docker publishes no digests for the CLI archives, so the script writes down what it downloads. Compare the digest with a download from another network before committing it. For Compose it also compares with the published one. Raise `docker/image-rev` if the last release has the same number, because **Update Now** can't change these programs.

---

## 🛠️ Tech Stack
- **Backend**: FastAPI (Python 3.15)
- **Frontend**: React + Vite (TypeScript)
- **Dev Tooling**: Uvicorn (Auto-reload), Node.js 26

The Docker runtime, release-bundle dependency target, and CI use Python 3.15. Before raising the runtime again, verify bundle wheels for both amd64 and arm64 and run the backend compatibility workflow. Runtime changes also require raising `docker/image-rev` so existing images cannot load bundles for an incompatible Python ABI.

## Messages and questions in the dashboard

`App.tsx` has one dialog and one short message, and passes them to the panels (types in `frontend/src/lib/dialogs.ts`):

- `showToast(message)` for what worked, such as a save. It never needs a click. Don't use a dialog for that.
- `showAlert(message, title, kind)` for a failure (`"error"`, the default), something that only partly worked (`"warning"`), or a note (`"info"`). A second alert replaces the first.
- `showConfirm(message, title, { confirmLabel, destructive })`: always name the action on the button. `destructive` is for what loses something: the button is red, and **Cancel** has the focus.

## Languages

Every text on the dashboard goes through `frontend/src/lib/i18n.ts` (#189). The English text in the code is also the key of its translation, and a text without a translation shows in English. The translations are in `frontend/src/locales`, one file per language, and only the chosen one is loaded.

| In the code | For |
|---|---|
| `t("Save")`, `t("Delete {name}?", { name })` | A text |
| `tn(count, "{n} backup", "{n} backups")` | A text with a number. The second text is the key. |
| `rich("Open <0>Settings</0>", [<b />])` | A text with elements in it. `<0/>` is a whole element. |
| `msg("Offline")` | A text that's defined before it's shown, such as in a list at the top of a file. Show it with `t()`; TypeScript complains if you forget. |

- **Write whole sentences.** Other languages order words differently, so never build a sentence from pieces, and don't put a word such as "server" into a placeholder.
- **The text has to be in the code as it is**, not in a variable, or the tools can't find it.
- **Dates and numbers:** pass `locale()` to `toLocaleString()` and the like.
- **Compare values, not shown texts.** `status === t("Offline")` breaks with the next language.
- **Texts from the backend** are in English. Those that are part of the dashboard, such as statuses and the reasons for snapshots, are listed in `frontend/src/lib/backendTexts.ts` and shown with `fromBackend()`. Error messages stay in English.

`npm run i18n` in `frontend/` lists the texts without a translation and the translations nothing uses any more. After changing an English text, change its key in each language file too. `npm test` fails for unused translations, for texts that don't go through `t()`, and for translations that lose a placeholder. It doesn't fail for missing ones.

To add a language, make `frontend/src/locales/<code>.json` and add it to `LANGUAGES` and `FILES` in `i18n.ts`. For numbers, give the forms that the language has (`one`, `few`, `many`, `other`).

## Narrow windows and phones

The dashboard works from 360px wide (#98, #99). `frontend/e2e/responsive.spec.ts` checks the main screens at phone, tablet and portrait sizes.

- **Below `lg` (1024px)** the side panel gets narrower, and it's only there when a server is selected.
- **The phone layout** has its own variant, `phone:`, for less than 768px wide or 480px high (a phone held sideways). `not-phone:` is the opposite. In it, the side panel and the main windows fill the screen. Give the column of tabs in a window the class `modal-nav`, and it becomes a row that scrolls sideways.
- **The top bar** is a container (`@container`), so its labels depend on the room it has and not on the window.
- **Rows with a label and a control** need `flex-wrap` or `phone:flex-col`. Nothing but tables, logs and rows of tabs may scroll sideways.
- **No hover on touch:** anything that appears on hover also needs `pointer-coarse:opacity-100`.

## Keyboard and screen readers

Everything has to work with only a keyboard (#330). `frontend/e2e/keyboard.spec.ts` checks it, and also that every control has a name.

- **Windows:** use `DialogPanel` for the box on the dimmed backdrop. It keeps Tab inside, starts there, and gives the focus back when it closes. `App.tsx` closes windows on Escape; a window that it doesn't know about passes `onEscape`. The stack of open windows is in `frontend/src/lib/layers.ts`.
- **Menus:** use `Menu` with `role="menuitem"` on its buttons, and give every right-click menu a visible button too.
- **On/off:** use `Switch`, with the setting's name as `label`.
- **Picking one from a list:** put `Choices` around the list and spread `choice(picked, onPick)` on each item. The list is one stop for Tab and the arrow keys move through it.
- **Anything else you can click** is a `<button>`, not a `div` with `onClick`. One with only an icon needs an `aria-label` or `title`.
- **Shown on hover** also needs `focus-visible:` or `group-focus-within:`, and `pointer-coarse:` for touch screens.
- The outline comes from `:focus-visible` in `index.css`. Don't turn it off.
