# 🚀 Getting Started with Isopod

Welcome to **Isopod**! This guide will help you get your Minecraft Instance Manager up and running.

## 📋 Prerequisites
- **Docker**: [Install Docker](https://docs.docker.com/get-docker/)
- **Docker Compose**: [Install Docker Compose](https://docs.docker.com/compose/install/)

## 🛠 Installation

### Linux one-command install (Ubuntu/Debian)

Download and read the installer, then run it with sudo.

```bash
curl -fsSLO https://raw.githubusercontent.com/Isopod-Project/Isopod/main/scripts/install-linux.sh
less install-linux.sh
sudo bash install-linux.sh
```

The installer offers to install missing Docker components from Docker’s official apt repository. Press Enter to decline. It installs Isopod in `/opt/isopod` and asks where to keep server data. Run it again to update the dashboard using the saved directory. Running game servers stay up. Keep the dashboard on your LAN or VPN and forward only game ports.

| Option | Effect |
| --- | --- |
| `--yes`, `-y` | Install missing Docker components and use defaults without prompts. |
| `--data-dir PATH` | Choose an absolute server data path on first install (default `/DATA/AppData/isopod/servers`). |
| `--port PORT` | Port of the dashboard (default `8000`). |
| `--bind ADDRESS` | Only listen on this address of the machine, such as `127.0.0.1`. `all` listens on every address (default). |
| `--install-dir PATH` | Choose the checkout directory (default `/opt/isopod`). |
| `--ref REF` | Install a branch or tag (default `main`). |
| `--docker-group USER` | Grant this user root-equivalent Docker access. Only choose an account you trust with root. |
| `--no-docker-group` | Skip the optional group membership prompt. |
| `--help`, `-h` | Show usage. |

### Manual installation

1. **Clone the project:**
   ```bash
   git clone https://github.com/Isopod-Project/Isopod.git
   ```
2. **Launch the service:**
   ```bash
   cd Isopod
   docker compose up -d --build
   ```
   These steps use the host Docker daemon on Linux. On CasaOS, follow the [CasaOS guide](../CASAOS_INSTALL.md). On macOS, do the one-time setup in [Running on macOS](#-running-on-macos) first.
3. **Open the Dashboard:**
   Navigate to [http://localhost:8000](http://localhost:8000) in your web browser. To use another port, see [Change the port or address](#change-the-port-or-address).

Isopod prints its logo and version to the logs when it starts. If your log viewer shows codes like `[38;5;137m` around the logo, set the environment variable `NO_COLOR=1` to print it without color. The logo also stays pinned to the top of each server's console, in both Simplified and Verbose.

On Linux, host `docker ps` lists each running server and `docker logs <container>` shows its logs. Each server publishes its own ports. Use any free TCP port for Java or UDP port for Bedrock and Java cross-play. Stopping, updating, or recreating the dashboard leaves those servers running. Keep the same servers directory so the dashboard can find their configuration when it starts again.

The dashboard has root-equivalent access to the host through `/var/run/docker.sock`. Keep dashboard access private. Only forward your servers' game ports. Each server container runs unprivileged, with no Linux capabilities, a read-only root filesystem, its own RCON password and its own network, so the game port is the one part meant to face the internet. See the wiki's *How Server Containers Are Locked Down*. Server data defaults to `/DATA/AppData/isopod/servers`. To use another directory, set `ISOPOD_SERVERS_DIR` to its absolute host path in the repo's `.env` file. Use the real path if the directory is a symlink. Compose mounts it at the same path inside Isopod so the host daemon can mount each instance's data.

Docker keeps the newest 20 to 30 MB of each server's log and of Isopod's own log, and drops anything older, so a noisy mod or a crash loop can't fill your disk. Older console output of a Java server is in its `logs` folder.

### Change the port or address

By default, the dashboard listens on port 8000 on every address of the machine. To change that, add either line to the `.env` file next to the Compose file. Updates keep this file.

```
ISOPOD_PORT=8080
ISOPOD_BIND=127.0.0.1
```

Then run the start command again, for example `docker compose up -d`. With the Linux installer, run it with `--port` or `--bind` once; it checks that the port is free, saves both in `.env`, and keeps them on later runs. CasaOS doesn't read `.env`; change the port in the app's settings there.

`ISOPOD_BIND` is one IP address of the machine (put an IPv6 address in square brackets, as in `[::1]`):

- `127.0.0.1`: only programs on the machine itself can open the dashboard, such as a reverse proxy, `tailscale serve` or an SSH tunnel (`ssh -L 8000:127.0.0.1:8000 you@server`).
- The machine's VPN address, such as `100.64.0.5` for Tailscale: the dashboard is only at the address your VPN gives the machine. The VPN has to be connected before Docker starts Isopod. If it often isn't after a reboot, use `127.0.0.1` with `tailscale serve` instead.
- Its LAN address: the dashboard is only at that address. Give the machine a fixed address in your router first.

With a VPN or LAN address, any device that can send traffic to that address can still open the login page, also from another network that is routed to it. Use a firewall or your VPN's access rules to choose which devices may.

This only changes the dashboard. The ports of Minecraft servers stay reachable.

### HTTPS

By default, Isopod serves plain HTTP. On your home network that's usually fine. Anywhere else, someone on the way can read your password and session. HTTPS encrypts the connection.

HTTPS doesn't make it safe to open the dashboard to the internet. Whoever logs in controls the machine through Docker, and a weak password or a bug in Isopod would be enough. Keep the dashboard on your network or a VPN, with or without HTTPS.

**With Tailscale.** Your devices reach the dashboard from anywhere, and Tailscale takes care of the certificate. Turn on HTTPS certificates in Tailscale's admin console, put these lines in `.env` with your machine's name, and start Isopod again:

```
ISOPOD_BIND=127.0.0.1
ISOPOD_PUBLIC_URL=https://my-server.my-tailnet.ts.net
```

Then run `sudo tailscale serve --bg 8000`. Don't use `tailscale funnel`, which opens it to the internet.

**With Caddy.** `docker/isopod-compose.https.yml` starts [Caddy](https://caddyserver.com) next to Isopod. It needs Docker Compose 2.24 or newer, free ports 80 and 443, and a name that your devices find the machine under, for example from your router's DNS.

1. Add to `.env`:

   ```
   ISOPOD_BIND=127.0.0.1
   ISOPOD_PUBLIC_URL=https://isopod.home.arpa
   ```

2. Start both:

   ```bash
   docker compose -f compose.yml -f docker/isopod-compose.https.yml up -d --build
   ```

   With Docker-in-Docker, use `-f isopod-compose.yml` as the first file, and on an [older Mac install](#older-mac-installs) add `-f docker/isopod-compose.macos.yml` after it. To leave out the `-f` options, put all of these files in `COMPOSE_FILE` in `.env`, with a `:` between them. Don't do that if you used the Linux installer; it updates Isopod by itself and leaves Caddy running.

3. Caddy makes its own certificate, so your devices have to trust it once. Get its root certificate, and add it to the trusted authorities of each device:

   ```bash
   docker cp isopod-https:/data/caddy/pki/authorities/local/root.crt isopod-root.crt
   ```

   Only install it on your own devices. Anyone who gets the private key in the `caddy-data` volume could pretend to be any website for them.

4. Open the address in `ISOPOD_PUBLIC_URL`.

Caddy renews certificates by itself. To use another certificate, set `ISOPOD_TLS` in `.env`:

| `ISOPOD_TLS` | Certificate |
| --- | --- |
| `internal` | Caddy's own (default). |
| `/certs/cert.pem /certs/key.pem` | Your files, in a `certs` folder in the checkout. Restart Caddy after replacing them: `docker restart isopod-https`. |
| `you@example.com` | Let's Encrypt. It has to reach ports 80 and 443 of a public domain name from the internet, so only use it for a machine that is public anyway, and limit who gets to the dashboard with a firewall. |

If port 443 or 80 is taken, set `ISOPOD_HTTPS_PORT` and `ISOPOD_HTTP_PORT`, and put the HTTPS port in the address too: `ISOPOD_PUBLIC_URL=https://isopod.home.arpa:8443`.

**With your own reverse proxy.** Set `ISOPOD_PUBLIC_URL` to the address you open, and `ISOPOD_BIND=127.0.0.1` so nobody can go around the proxy over plain HTTP. If the proxy runs on another machine, bind Isopod to an address only the proxy can reach, or let only the proxy through your firewall. Isopod needs it to mark its cookies as HTTPS-only and to refuse requests from other websites. It ignores `X-Forwarded-*` headers, so there's no list of trusted proxies to keep. The proxy has to serve Isopod at the root of a host name, let large uploads through, and pass the console on without buffering. For nginx:

```nginx
location / {
    proxy_pass http://127.0.0.1:8000;
    proxy_http_version 1.1;
    proxy_set_header Host $http_host;
    proxy_buffering off;
    proxy_request_buffering off;
    proxy_read_timeout 1h;
    client_max_body_size 0;
}
```

If you log in and are sent back to the login screen, the address in your browser and `ISOPOD_PUBLIC_URL` differ, or you opened an `http://` address after logging in over HTTPS.

## Migrate from Docker-in-Docker on Linux

Existing installs can keep using `docker compose -f isopod-compose.yml`. To switch to host Docker, schedule downtime and follow these steps from the repository directory:

1. Note which servers are running, then stop them in the dashboard so Minecraft saves its worlds. Back up the entire servers directory, including hidden files. It contains your worlds, server definitions, settings, and dashboard login.
2. If you want to reuse cached or custom server images, list the image tags in the instance Compose files and export them while the old dashboard still runs. For example, if one server uses `itzg/minecraft-server:latest`, run these commands in a Linux shell. Add the exact image tags you need to the end of the first command. You can skip this step for publicly available images that Docker can pull again.

   ```bash
   docker exec isopod docker image save itzg/minecraft-server:latest > isopod-server-images.tar
   docker image load -i isopod-server-images.tar
   ```

3. If the old dashboard uses a custom servers directory, set `ISOPOD_SERVERS_DIR` in `.env` to the absolute host path of the existing mount. Clear any `COMPOSE_FILE` setting that selects the old file, and keep any CurseForge API key.
4. Remove the old dashboard container and start the Linux setup:

   ```bash
   docker compose -f isopod-compose.yml down
   docker compose -f compose.yml up -d --build
   ```

5. Start the servers you noted in step 1 from the dashboard. Isopod recreates the containers from their Compose definitions using the existing worlds. Resolve any host port conflicts by choosing a free port in the server settings. Confirm the servers appear in host `docker ps`.

To switch back, stop the servers from the new dashboard first, run `docker compose -f compose.yml down`, and bring up `isopod-compose.yml` again. Use ports published by the legacy dashboard and start the servers from that dashboard.

## 🍎 Running on macOS
Install [Docker Desktop](https://www.docker.com/products/docker-desktop/) and start it. Docker Desktop can only use folders it shares with containers, which is your home folder by default, so put the clone there. Isopod's own default folder, `/DATA/AppData/isopod/servers`, doesn't exist on a Mac.

**One-time setup:** in the cloned folder, make a folder for the servers and save where it is:

```bash
mkdir -p data/servers
echo "ISOPOD_SERVERS_DIR=$PWD/data/servers" >> .env
```

From then on, use plain `docker compose` commands in that folder:

```bash
docker compose up -d --build   # start or update
docker compose down            # stop the dashboard
docker compose logs -f         # watch logs
```

Your servers run next to the dashboard in Docker Desktop, each in a container of its own that you also see in its **Containers** list and in `docker ps`:

- **Stopping, updating or recreating the dashboard** leaves them running. Players stay connected.
- **Quitting Docker Desktop**, or shutting down or restarting the Mac, stops everything, because the containers run in Docker Desktop's virtual machine. Stop your servers in the dashboard first, so Minecraft saves the worlds. To have servers come back by themselves, turn on **Start Docker Desktop when you sign in to your computer** in Docker Desktop's settings, and leave **Restart automatically** of a server on **Always**. Stopped servers stay stopped.
- A Mac that sleeps pauses its servers.

Each server can use any free port of your Mac.

**If it doesn't start:**

- `mounts denied`: the folder in `ISOPOD_SERVERS_DIR` isn't shared, or the line is missing from `.env`. Add its location in Docker Desktop under **Settings → Resources → File sharing**.
- `Host Docker is unavailable`: Isopod couldn't use Docker's socket, `/var/run/docker.sock`. Docker Desktop allows that by default. On a Mac managed by a company, **Enhanced Container Isolation** can block it. Then use the older setup below.
- If you move the clone, stop the servers first, and change `ISOPOD_SERVERS_DIR` to the new place.

Like on Linux, the dashboard controls all of Docker through that socket, so keep it private.

### Older Mac installs
Before this setup, Isopod ran a second Docker inside its own container, and stopping the dashboard stopped the servers too. If your `.env` has `COMPOSE_FILE=isopod-compose.yml:docker/isopod-compose.macos.yml`, you have that one. It keeps working and still gets updates; you don't have to change anything. Don't add `-f isopod-compose.yml` to its commands: any `-f` makes Docker Compose ignore the `.env` setting, and the start fails with `mounts denied`.

**To switch to the new setup:**

1. Note which servers are running, and stop them all in the dashboard so Minecraft saves the worlds.
2. In the cloned folder, stop Isopod and copy your servers:

   ```bash
   docker compose down
   cp -a data/servers ~/isopod-servers-backup
   ```

3. Open `.env` in a text editor. Replace the `COMPOSE_FILE=...` line with this one, with the real path of your clone, and keep the other lines:

   ```
   ISOPOD_SERVERS_DIR=/Users/you/Isopod/data/servers
   ```

   If `COMPOSE_FILE` also lists `docker/isopod-compose.https.yml`, keep it as `COMPOSE_FILE=compose.yml:docker/isopod-compose.https.yml`.
4. Start Isopod and then your servers:

   ```bash
   docker compose up -d --build
   ```

Your login, worlds and settings are the same, because it's the same folder. The first start of each server downloads its image again. If a port is taken by another program, give the server a free one.

**To go back:** stop all servers in the dashboard, run `docker compose down`, put the old `COMPOSE_FILE` line back in place of `ISOPOD_SERVERS_DIR`, and run `docker compose up -d --build`. Servers need a port from 25565 to 25585 again, so change other ones before you go back.

Once the new setup works for you, `docker volume rm isopod_isopod-docker` frees the space of the old one's images. It has no worlds in it.

## 🔐 Logging In
The first time you open the dashboard, Isopod asks for a one-time setup code and then for the admin account. Isopod prints the code when it starts and saves it in a file named `.isopod_setup_code` in your servers folder (`/DATA/AppData/isopod/servers` on CasaOS and Linux, `data/servers` on macOS). To see it, run `docker logs isopod 2>&1 | grep "setup code"` on the machine running Isopod, or open that file. Only someone who can read the code on that machine can create the account, and the code stops working once the account exists. After that, every visit and every API call needs a login. Sessions last 30 days.

To change the password or log out, open **Settings → Account**. Passwords must be 8 to 1,024 characters. Changing the password logs out every other browser. **Active logins** on the same page lists the browsers that are logged in, with when each was last used. Sign out one of them, or use **Sign out everywhere else** if you left Isopod open on another computer. Repeated failed logins or bursts of simultaneous login attempts are temporarily rate-limited with a retry message while existing sessions stay active.

After you first log in, a card in the bottom-left corner offers a short walkthrough of the dashboard. It highlights the main controls one at a time. Click **Skip** if you don't want it; you can run it any time from **Settings → General → Replay Walkthrough**. After an update that adds new dashboard controls, the same card offers a short **What's new** tour of them.

**Forgot the password?** If you were invited, ask an admin for a new link. If you set Isopod up yourself, delete `.isopod_auth.json` from your servers folder and reload the dashboard. Isopod makes a new setup code; get it the same way as above and set up the account again. Your servers aren't affected. All other users and API tokens are gone too, so invite and make them again.

## 👥 Users
Others can get their own login, with only what you allow them.
1. Open **Settings → Users** and click **Invite User**. Enter a username and choose a role:
   - **Viewer**: sees servers, but can't change anything. That's whether they run, who's playing, their addresses and how much memory and disk they use.
   - **Operator**: does what you choose, on the servers you choose.
   - **Admin**: does everything you can, including inviting and deleting others.
2. For a Viewer or Operator, choose **All servers** or **Only these servers**. An Operator can have other permissions on each server:
   - **Start and stop**: start, stop, restart and force kill.
   - **Console and players**: read the console, run any command, and manage Minecraft operators, the whitelist and bans.
   - **Files**: view, download, edit, upload and delete everything in the server's `data` folder. Isopod's own files next to it stay out of reach.
   - **Backups**: make, restore and delete them. Downloading one also needs **Files**, because it can have the server's passwords in it. Restoring one while the server runs also needs **Start and stop**.
   - **Settings and mods**: the version, loader, settings, worlds, datapacks, mods, icon, notes and notifications. Exporting a world also needs **Files**. Restarting the server to apply them also needs **Start and stop**.

   Schedules need both **Start and stop** and **Console and players**, because they can do both.
3. Click **Create Invite Link** and send the link privately. Whoever opens it first chooses the password. It works once, for 7 days, and Isopod shows it only this once. It starts with the address you're using yourself, so replace that part if they reach Isopod at another one, for example over a VPN.

**Only admins** create, import, rename, duplicate, export and delete servers, change groups, use **All Files**, and open the rest of **Settings**.

> Only give **Files** and **Settings and mods** to people you trust. With them, someone can add a mod or plugin and so run their own code inside that server. They can also read what the server knows, such as its RCON password, and get your CurseForge API key, because servers download CurseForge mods with it. It doesn't get them out of the server's container.

**Edit** changes a user's role, servers and permissions, which counts right away. **Reset password** logs them out everywhere and gives you a new link. **Delete** ends their logins. API tokens belong to Isopod and not to a user, so if you delete an admin, also check **Settings → API Tokens**. Nobody can change or delete the login that set Isopod up, or their own access.

A renamed server keeps its users. If you delete one and restore it later, only admins and users with **All servers** can open it until you give the others access again.

If you go back to an older version of Isopod, only the login that set it up works there. The others work again after the next update.

## 🔑 API Tokens
Scripts, bots and home automation can use Isopod with an API token instead of your password.
1. Open **Settings → API Tokens**, enter a name and choose what the token can do.
2. Click **Create Token** and copy it. Isopod never shows it again.
3. Send it with each request as `Authorization: Bearer <token>`:

```bash
curl -H "Authorization: Bearer isopod_..." http://<host>:8000/api/instances
curl -X POST -H "Authorization: Bearer isopod_..." http://<host>:8000/api/instances/<id>/restart
curl -H "Authorization: Bearer isopod_..." -H "Content-Type: application/json" -d '{"command":"say Hello"}' http://<host>:8000/api/instances/<id>/command
```

| Permission | Requests |
| --- | --- |
| **Read status** | `GET /api/instances` (each server's `id` is in here), `GET /api/instances/<id>/status`, `/players` and `/disk`, `GET /api/resources`, `GET /api/system/disk`, `GET /api/system/info` |
| **Start and stop** | `POST /api/instances/<id>/start`, `/stop` and `/restart` |
| **Run commands** | `POST /api/instances/<id>/command`, `GET /api/instances/<id>/console/stream` (server-sent events) |

- A token works for all servers. It can't open files, settings, backups or anything else, and it can't make other tokens.
- **Run commands** is powerful: it can make anyone an operator, or stop a server with `stop`. The status includes your public IP address.
- **Revoke** in the same place stops a token right away. Changing your password doesn't revoke tokens.
- `401` means the token isn't valid, for example because it was revoked. `403` means it isn't allowed to do that.
- Without HTTPS, others on your network could read the token on its way. See [HTTPS](#https).

## 🔄 Updating Isopod
**Settings → Updates** tells you when a new release is out and shows its release notes. Click **Update Now** to install it. Servers running on host Docker stay online. On Docker-in-Docker installs, running servers save and stop first, and servers set to restart come back afterwards. If the new version fails to start, Isopod goes back to the one you had and tells you.

Before it installs an update, Isopod checks that the project's own release workflow on GitHub built it for exactly that version. It asks [Sigstore](https://www.sigstore.dev), a public signing service, for the keys. If the check fails, nothing changes, and the message says why:

| Message | What to do |
| --- | --- |
| **This release has no signature** | A new release gets it a few minutes after it's published. Try again later. |
| **Isopod couldn't reach Sigstore** | The machine needs to reach `tuf-repo-cdn.sigstore.dev`. Try again, or use the commands below. |
| **This update wasn't signed by Isopod's release workflow** | If the release is only a few minutes old, try again later. Otherwise the files may have been changed: don't install it, and [report it](https://github.com/Isopod-Project/Isopod/security). |

Versions up to v0.5.0 don't have this check. They need the commands below for the next release, and check the updates after it.

Some releases change the container itself, and installs from before v0.5.0 don't have this updater yet. In those cases the tab shows these commands instead, to run on the machine hosting Isopod, in the folder you cloned it into:

```bash
git pull
docker compose up -d --build
```

> **Updating from v0.5.0 or older with Docker-in-Docker** (CasaOS, and [older Mac installs](#older-mac-installs)): stop all servers in the dashboard before you run the commands, and start them again afterwards. Those versions don't save running servers when Isopod's container is replaced, so you'd lose what happened since the last autosave. Newer versions save and stop them first, and servers set to restart come back by themselves. Servers on the computer's own Docker keep running either way.

These commands also apply changes to the Compose file, such as the log size limit on Isopod's own container. **Update Now** doesn't. Servers made by older versions get their log limit the next time you start them.

Use the Compose file from your install. On Linux with the original Docker-in-Docker setup, add `-f isopod-compose.yml` or follow the migration steps above. On macOS, keep your `.env` file. If you use the [Caddy setup](#https), use the same `-f` files as when you started it, including `-f docker/isopod-compose.https.yml`, or Caddy can lose its connection to Isopod. Versions before v0.4.1 show **Update Now** on every install, but there it only restarts the old version, so use the commands.

## 🦀 Features at a Glance
- **Instance Creation**: Quickly spin up new Minecraft servers. Pick a **Group** in the Add Instance window (or **+ New Group...**) to file the new server under it; use **⋮ → Change Group...** on a server to change it later. Click a group's name on the dashboard to collapse it. It then says how many of its servers are running or crashed, and this browser remembers it. Custom server icons accept valid PNG, JPEG, WebP, GIF, BMP, or ICO images up to 5 MB (up to 4096×4096 pixels) and are converted to a 64×64 PNG for both the dashboard and Minecraft; invalid uploads are rejected while keeping the previous icon.
- **Content Size & Processing Limits**: To keep the dashboard responsive and prevent runaway archives, Isopod enforces configurable transfer, archive expansion, metadata, and image limits (defaults: instance imports up to 10 GB upload / 250,000 files / 20 GB unpacked; resource pack bundles up to 512 MB per download / 2 GB combined unpacked; mod JARs up to 512 MB and 50,000 entries; `.mrpack` archives up to 256 MB; Bedrock add-ons up to 512 MB / 2 GB unpacked; icons up to 5 MB and 4096×4096 pixels; 5-minute download and 10-minute extraction deadlines, all tunable with `ISOPOD_*` environment variables) and runs long extractions in a separate bounded worker pool from fast metadata/icon jobs. Over-budget or timed-out files are rejected with an error and cleaned up automatically without leaving partial files; if an archive hits a limit, raise the corresponding limit or remove unnecessary files (such as old backups or caches) and retry.
- **Minecraft EULA**: Every new server, import, and modpack asks you to tick **I accept the Minecraft EULA** ([read it](https://aka.ms/MinecraftEULA)) before **Create Instance** works. Bedrock servers also ask you to accept the Microsoft Privacy Policy. Servers you created before this checkbox existed count as accepted.
- **Modpacks**: Create a server from a **Modrinth**, **CurseForge** or **Technic** modpack. CurseForge needs a free API key, see [CurseForge Modpacks](#-curseforge-modpacks). For Tekkit, Hexxit and others, see [Technic Modpacks](#-technic-modpacks). Modrinth packs can be updated from the dashboard, see [Updating a Modrinth Modpack](#-updating-a-modrinth-modpack).
- **Mod Management**: Search and install mods from Modrinth or CurseForge. Mods install as soon as you click **Add**, and **Add with Deps** also installs the mods they need. CurseForge needs a free API key, see [CurseForge Mods](#-curseforge-mods). To get newer versions, see [Updating Mods](#-updating-mods).
- **Desktop-Grade File Explorer**: Right-click context menus, drag-and-drop file moves & direct OS uploads, breadcrumb navigation, inline renaming/creation, multi-select, and conflict resolution.
- **First start**: The first server of each kind downloads its server image, and the status says **Downloading server image...** until it's here. You can keep using the rest of the dashboard meanwhile. **Stop** or **Force Kill** calls the start off. If Docker gets stuck, Isopod gives up after 5 minutes, or an hour while downloading, and tells you.
- **Addresses**: The side panel and the Edit window's status bar show where players connect to; click an address to copy it. **LAN** is for players on the server's own network: the address you open the dashboard with, or the one in **Settings → General → LAN Address**. If you open the dashboard as `localhost` or through a public domain, Isopod can't tell the LAN address, and **Set address** takes you to that setting. **Internet** is your public address, for everyone else once the port is forwarded. It says **Unavailable** when the lookup failed, for example offline, and Isopod tries again after 5 minutes. Bedrock servers show one address only, see [Connecting](#-bedrock-edition).
- **MOTD and icon**: In **Edit → Server Settings** on a Java server, select part of the MOTD and pick a color or style. The preview shows the server as Minecraft's server list does, apart from the game's own font. The MOTD has at most two lines. Custom colors only work on Paper, Purpur, Spigot and Folia from 1.16 on, so other servers don't offer them. **Change Icon** takes a picture, lets you crop it if it isn't square, and saves it as the server's 64×64 `server-icon.png`. **Remove Icon** goes back to Minecraft's default. A new MOTD or icon shows after the server's next start.
- **Last Activity**: The side panel shows when a server last ran: **Now** while it runs, **Never** for a new, copied or imported server that hasn't been started here. Changing settings doesn't change it.
- **Uptime and players**: Under it are **Running For** (since the last start), **Total Uptime** (every run added up, also across restarts and updates of Isopod) and **Most Players** (the most online at once). Isopod counts from the version that added this, so a server from before starts at its current run. Time spent asleep counts as running. Players are checked about every 30 seconds, so someone who leaves sooner can be missed. A copied or imported server starts from zero.
- **Names**: A server is called exactly what you type, up to 100 characters. Its folder and ID are made from the letters and numbers in it: `McDonald's SMP (1.21)` is in `mcdonald-s-smp-1-21`. Servers from before Isopod kept the typed name show one made from the folder, such as `Smp`, until you rename them. When you import, leave the name empty to keep the one in the export or launcher instance, or the file's name for a world.
- **Several servers at once**: `Ctrl + Click` servers on the dashboard (`Cmd` on a Mac), `Shift + Click` for everything in between, or `Ctrl + A` for all of them. **⋮ → Select** does the same without a mouse. With two or more selected, a bar below them has **Start**, **Stop**, **Restart**, **Move to Group...** and **Delete...**, and so has the right-click menu of a selected server. Servers an action doesn't apply to are skipped, and one that fails doesn't stop the rest; a message says which. `Esc` or a click next to the servers clears the selection. Servers in a collapsed group are never included.
- **Rename**: Click **⋮** on a server, or right-click it, and choose **Rename**. Stop the server first, because its name decides which container belongs to it. The message in the server list changes along, unless you wrote your own.
- **Live Console**: Watch a server's output live from the moment it starts, including setup, mod downloads and world loading. Scroll up to read and the console stops following; **Jump to latest** takes you back. The command box opens as soon as the server accepts commands and shows **Server starting** until then.
- **RCON Support**: Send commands to your server without leaving the dashboard. If a command fails, it stays in the input box so you can retry it, and the console shows why.
- **Layout**: **Settings → General → Layout** picks how servers open. **Instance view** (the default) works like Prism Launcher: open a server's console and settings from **Edit**. **Console view** works like Pterodactyl or Crafty: selecting a server shows its live console, CPU/RAM and players on the main page, with **Mods**, **Files**, **Server Settings** and **Backups** as tabs.
- **Language**: English or Spanish, under **Settings → Language**. It's saved right away, for your account only, and applies wherever you log in. **Same as the browser**, the default, uses your browser's language if Isopod has it, and English otherwise. The login page uses the language last chosen in that browser. Some error messages, release notes, and what Minecraft and its mods write stay in English.
- **Theme**: Dark, light, or the same as your device, under **Settings → Appearance**. The last one follows your device when it switches during the day.
- **Keyboard**: Everything works without a mouse. `Tab` moves to the next button or field and an outline shows where you are; `Enter` or `Space` presses it. The arrow keys move through menus, version lists and files. `Esc` closes the window or menu on top and takes you back to the button that opened it. The **⋮** button on a server has everything the right-click menu has.
- **Notes**: Keep a checklist, a changelog or anything else worth remembering with each server, see [Notes](#-notes).
- **Resource Usage**: See live CPU and RAM use for each running server and for all of them combined.

## 📂 File Explorer Shortcuts & Actions
- **Right-Click** or the **⋮** button on a row: Access context menus for quick actions (New File, New Folder, Rename, Delete, Cut, Copy, Paste, Download).
- **Drag & Drop**: Drag files and folders into directories or breadcrumbs to move them; drag files directly from your computer to upload.
- **Keyboard Shortcuts**:
  - `↑` / `↓`: Move between files. `Enter` opens one and `Space` selects it.
  - `Delete`: Delete selected files.
  - `F2`: Inline rename selected item.
  - `Ctrl + C` / `Ctrl + X` / `Ctrl + V`: Copy, cut, and paste files.
  - `Ctrl + A`: Select all items.
  - `Esc`: Cancel inline editing or dismiss context menu.

## 🧱 Server Types
Pick a server type when you add an instance, or change it later in the Edit window's **Loaders** tab. (For Bedrock servers, see [Bedrock Edition](#-bedrock-edition).) Each type lets you pin a loader version or build, or use **Latest Recommended**.

A server on the **latest** Minecraft version runs the newest version its server type has a build for. Right after a Minecraft release that can be an older version: Paper, for example, stays on the version before until it has a stable build. Isopod searches for mods and plugins that fit the version the server really runs, and doesn't add one that has no file for it, since the server couldn't start. Isopod picks the Java for the Minecraft version, also when you change it later.
- **Mod servers**: Fabric, Forge, NeoForge, and Quilt load mods from the `mods` folder.
- **Plugin servers**: Paper, Purpur, Spigot, and Folia load plugins from the `plugins` folder. On these servers the **Mods** tab is called **Plugins**, and **Download Plugins** searches Modrinth or CurseForge for plugins that run on that server type.
  - **Paper** runs Paper, Spigot, and Bukkit plugins.
  - **Purpur** is a Paper fork with extra gameplay and config options. It runs the same plugins as Paper, plus Purpur-only ones.
  - **Spigot** is the server Paper was made from. It runs Spigot and Bukkit plugins, but not those made only for Paper. It can't be downloaded, so your server builds it at its first start and after each Minecraft version change. That takes a few minutes, longer on a slow computer, and about 3 GB of free memory. The status says **Building Spigot** meanwhile. Isopod can build it for Minecraft 1.16.5 and older, and for 1.20 and newer. If you don't need Spigot itself, pick Paper.
  - **Folia** runs each region of the world on its own thread, for large servers on machines with many CPU cores. Most Paper plugins don't work on Folia, so the plugin search only shows plugins marked Folia-compatible. Folia only exists for some Minecraft versions (1.19.4 and newer), and all its builds are experimental; Isopod warns you if the version you picked has no Folia build.
- **Hybrid servers**: Mohist, Youer, and Ketting run mods and plugins together. **This is best-effort**: some mods and plugins don't work on them or break each other, and their authors usually don't help with problems on a hybrid. Make backups, and use a mod loader or Paper if you only need one kind.
  - **Mohist** runs Forge mods. Its best supported Minecraft version is 1.20.1, and it has older ones too. On 1.16.5 a new server can crash once at its first start and then start normally.
  - **Youer** runs NeoForge mods. Its best supported Minecraft version is 1.21.1.
  - **Ketting** runs Forge mods on Minecraft 1.20.1, 1.20.2, and 1.20.4. It always uses its newest build.
  - Hybrids are behind Minecraft, so **latest** means the best supported version here, and Isopod writes that version in the server's settings. It refuses a version that has no build.
  - The **Mods** tab has a **Mods | Plugins** switch. Mods work as on any mod server. Under **Plugins**, **Download Plugins** searches Modrinth and also installs the plugins that one requires. **Add File** takes any plugin `.jar`, such as one from CurseForge. Plugins aren't updated by themselves: remove one and install it again to get its newest version. Removing a plugin keeps the folder with its settings.
  - If you change a plugin server such as Paper to a hybrid, its plugins stay and are listed under **Plugins**. If you change a hybrid to a plugin server, its plugins stay too, but its mods don't run there. Their files stay in the `mods` folder, and Isopod lists them again if you change it back on the same Minecraft version.
- **Pumpkin (experimental)**: a new Minecraft server written in Rust instead of Java. It starts in about a second and uses little memory. **It's unfinished**: parts of the game are missing or work differently, and an update can break a world. Keep backups, and don't use it for a world you can't lose.
  - The console, players, bans, whitelist, backups, schedules, datapacks and **Server Settings** work as on other servers. Its settings file is `pumpkin.toml`. Isopod writes its own settings there at every start and leaves the rest as it is.
  - Pumpkin only loads datapacks that are folders, so Isopod unpacks the ones you add. A zipped one that came with an imported world has to be added again.
  - There are no mods, plugins, modpacks, resource packs, Java options or **Sleep when empty**, and new worlds can't have another level type or go without structures.
  - Isopod runs one tested Pumpkin per Minecraft version, now 0.3.0 for Minecraft 26.4. **Latest** gets the next one with an Isopod update.
  - Choose it when you create the server. A server can't be changed to Pumpkin later, or from Pumpkin to something else.
  - When more than 12 players are online, the player list shows 12 names. The number is right.

## 📦 What a Modpack Installs
A modpack is made for players, so some of its mods only work on a client and can crash a server. Isopod installs the same pack and version your players use, without those. Players still install the whole pack on their own computers.

| | Modrinth | CurseForge |
|---|---|---|
| **Installed from** | The pack file (`.mrpack`) your players use | The server pack, if the author publishes one that Isopod can use. Otherwise the client pack your players use, see [Server Packs](#-server-packs) |
| **Mods left out** | Mods the pack marks as not for servers, and well-known client-only mods, recognized by their file names. If the pack marks none, also the mods that Modrinth lists as not for servers. A mod that another mod in the pack needs is kept, unless the pack itself marks it, or both its name and Modrinth say it's client-only | With a server pack, whatever the author left out or turned off. With the client pack, well-known client-only mods from a fixed list |
| **Configs** | The pack's shared files (`overrides`), then its files for servers (`server-overrides`), which win. Both are applied again on an update | The configs in the pack |

For Modrinth packs and client packs, the server image has a list of client-only mods of its own, so it can leave out a few more. In the **Mods** tab, a mod that's left out is either missing or shown as turned off.

**If a client-only mod slips through**, the server usually crashes while starting:
1. Open **Edit → Logs → Crash Report** and look for suspected mods. If it names none, or there is no report, look for the error in the **Console**.
2. Open the **Mods** tab and turn that mod off, or remove it. For a Modrinth pack that lasts through later starts and updates of the pack.
3. Start the server again.

**If a mod is missing that the server needs**, turn it on in the **Mods** tab. If it isn't in the list, search for it and add it like any other mod.

## 📦 Updating a Modrinth Modpack
Servers created from a Modrinth modpack get a **Modpack** tab in the Edit window. It shows the pack, the version the server is on, and every version with its changelog.

Isopod checks Modrinth about once an hour. When a newer version is out, the server's tile shows **Update Available**, and the side panel shows a **View Update** button that opens the tab. **Check Now** in the tab checks right away.

To update:
1. Click **Update to Latest**, or **Switch** next to any version in the list. You can go to an older version the same way.
2. Read the confirmation. It warns you if the Minecraft version changes.
3. Keep **Create backup before updating** ticked. It saves the worlds, the `mods`, `config`, and `plugins` folders, `server.properties`, and the Docker settings, so you can roll back with **Restore previous state** in the side panel or from the **Backups** tab.
4. If the server is running, keep **Restart the server now** ticked to install the new version straight away. Otherwise it installs the next time the server starts.

Isopod sets the pack version, the Minecraft version, and the Java version for you. Client-only mods in the new version are excluded, and mods you removed or disabled stay that way. A mod that's already installed isn't left out just because Modrinth lists it as not for servers.

- A pack on a release version is only offered newer releases, and a pack on a beta isn't offered alphas. You can still pick those versions from the list.
- Worlds can't be moved to an older Minecraft version safely. To undo an update that changed the Minecraft version, restore the backup.
- CurseForge modpacks don't have this tab yet.
- If `MODRINTH_MODPACK` holds a URL or a file path instead of a project ID, the tab says it can't check that pack.

## 🔥 CurseForge Modpacks
Isopod can create a server from any CurseForge modpack. CurseForge only serves its API to apps with a key, so you set one up once.

**1. Get a key.** Sign in at [console.curseforge.com](https://console.curseforge.com) and create an API key. It's free.

**2. Give it to Isopod.** Open **Settings** (the gear icon), go to the **CurseForge** tab, paste the key and click **Save**. Isopod checks the key with CurseForge first and tells you if it was rejected. It works straight away, without restarting Isopod.

You can set the key as an environment variable instead, for example for a scripted install. Add it to the `.env` file in the root of your clone, in single quotes because keys contain `$` characters, and restart Isopod:
```env
CURSEFORGE_API_KEY='your-key-here'
```
On macOS, add it to the `.env` file from the [setup](#-running-on-macos). On CasaOS, add `CURSEFORGE_API_KEY` under **Environment Variables**. If you paste it into the compose YAML, write every `$` as `$$`. A key saved in Settings is used instead of this variable, and removing it there goes back to the variable.

**Create a server.**
1. Click **Add Instance** and open the **CurseForge** tab.
2. Search for a pack and click it. The newest release is selected for you, or pick another version from the list.
3. Read the note under the version. It says whether Isopod installs the pack's server pack, or the client pack and why. Pick another version or pack if you don't want that.
4. Check the **RAM** field. Isopod fills in a suggestion from the pack: the RAM the pack recommends, or an amount based on how many mods it has. It never suggests more than Docker has; if the pack wants more, a yellow note says so. Big packs like All the Mods want 8G, so on Docker Desktop raise its memory under **Settings → Resources**.
5. Name the server and continue, then start it. The first start downloads the pack and all of its mods, so it can take several minutes. Follow it in the **Logs** tab. While a server pack downloads, the server's status shows how far it is.

The Minecraft version, loader, and Java version all come from the pack. [What a Modpack Installs](#-what-a-modpack-installs) has the details.

**Feed The Beast (FTB) packs** are on CurseForge too, published by FTB itself: StoneBlock 4, OceanBlock 2, FTB Evolution, FTB Skies 2, the Direwolf20 packs and older ones like Infinity Evolved. Type `FTB` in the search to list them. Isopod doesn't download from FTB's own service, because FTB asked another launcher to stop doing that. The few packs that are only in the FTB App can't be installed.

**Good to know**
- If the CurseForge tab shows **Couldn't load modpacks**, read the message under it. **Add your CurseForge API key in Settings → CurseForge** means Isopod has no key yet. **CurseForge rejected the API key** means the key is wrong or was deleted; paste it again, or make a new one in the CurseForge console. **CurseForge is blocking requests from your network for now** means its firewall stopped answering, which can happen after installing several big modpacks in a row. Your key is fine; wait, for example half an hour, and try again. The **Open CurseForge settings** button under the first two takes you there.
- Some pack authors block downloads outside the CurseForge app. Isopod can't install those packs. If only the server pack is blocked, Isopod uses the client pack. If it's only some of the pack's mods, you can [download those yourself](#-mods-you-have-to-download-yourself).
- Keep the key private. Isopod only sends it to `api.curseforge.com` and passes it to your server's container as an environment variable. Settings never shows it again after you save it, and it isn't written to the instance's `docker-compose.yml`.

### 📥 Mods You Have to Download Yourself
Some mod authors don't allow automated downloads. A pack with such a mod, for example **FTB Presents Direwolf20 1.21**, stops while it installs, and the side panel says how many mods must be downloaded by hand.

1. Click **View Crash Report**. The list at the top has each mod, the file it needs, and a link to its download page.
2. Open each link in your browser and download the file. Don't rename it, and don't pick another version.
3. Click **Add downloaded files** and choose them. Each one then says **Added**. This needs the **Files** permission.
4. Start the server. The install goes on with your files.

The files go into the server's `downloads` folder. You can also put them there yourself in the **Files** tab. Leave them there, since the server can need them again. A new version of the pack can need other files, and then the list comes back.

### 🧳 Server Packs
Many authors publish a server pack next to the pack players install, the client pack. It has no client-only mods, and its settings are made for a server. Isopod uses it when there is one.

Isopod uses the client pack instead, without the client-only mods it knows, when
- the pack has no server pack,
- the author only allows downloading it with the CurseForge app,
- the server pack has only a script that downloads the mods, or just some of them,
- or it can't be downloaded or read.

The note under the version says so before you create the server. The **Mods** tab shows which of the two a server was installed from, and why if it's the client pack.

**What's taken from a server pack**: its mods, configs and other files, but not its start scripts, installers, and player lists, because Isopod has its own. From its `server.properties` it takes the game settings, and leaves the ports, passwords, and whitelist settings alone. If the server already has a `server.properties`, an icon, or a world, that stays.

**Changing the pack's version**: open the version's page under **Files** on the pack's CurseForge page, and copy the number at the end of its address. Set `CF_FILE_ID` to it in **Edit → Configuration → Advanced: environment variables**, save, and start the server. Isopod takes a [snapshot](#-pre-update-snapshots) before that, unless you turned those off. The old version's files are replaced with the new one's. Mods you added stay, and so does what you turned off or on. If the new version has no server pack, the server changes to the client pack. Servers on the client pack stay on it.

**If the server stops because a mod "requires konkrete"**: Isopod used to leave that library out of client packs. New servers get it. On an older server, add **Konkrete** from the **Mods** tab, or create the server again.

Servers created before Isopod used server packs also stay on the client pack. Create a new server to use the server pack.

## 🔧 Technic Modpacks
Isopod can create a server from Technic packs like Tekkit, Hexxit, Attack of the B-Team and Blightfall. It needs no key or account.

1. Click **Add Instance** and open the **Technic** tab. It starts with Technic's own packs and the popular ones. Type a name and press Enter to search for others.
2. Click a pack. Isopod looks into its server pack and shows the Minecraft version and loader it's really for.
3. Check the **RAM** field, which has a suggestion from the number of mods. Then name the server, continue, accept the EULA, and create and start it. The first start downloads the server pack, and the server's status shows how far it is.

**Good to know**
- Only packs with a server pack are listed, the version that the pack's author made for servers. If yours is missing, it has none.
- If a pack says **has no server jar that Isopod can start**, its server pack needs the author's own installer or start script. If it says **can't be downloaded or read**, the author's link is broken or leads to a web page.
- Players need the same pack in the Technic Launcher.
- A Technic pack is code from its author, like any mod. Technic has no checksums for server packs, so Isopod can only check that they come over an encrypted connection.
- **Changing the pack's version**: Technic only has the newest version of each pack, and Isopod never changes yours by itself. To update, set `ISOPOD_TECHNIC_VERSION` to the version on the pack's Technic page in **Edit → Configuration → Advanced: environment variables**, save, and start the server. Isopod takes a [snapshot](#-pre-update-snapshots) first, unless you turned those off. Mods and settings from the old version are replaced. Your world, the mods you added, and what you turned off stay.
- These packs are for old Minecraft versions, and hardly any mod on Modrinth or CurseForge still has files for those. **Add File** in the **Mods** tab always works, with `.jar`, `.zip` and `.litemod` files. All three are listed there, and you can turn them off or remove them like any other mod.

## 🔥 CurseForge Mods
With the API key from [CurseForge Modpacks](#-curseforge-modpacks) set up, you can also add single CurseForge mods to any mod or plugin server.

1. Open the server's Edit window, go to **Mods**, and click **Download Mods** (**Plugins** and **Download Plugins** on Paper, Purpur, Spigot, and Folia).
2. Switch the source at the top right from **Modrinth** to **CurseForge**. The search starts out filtered to the server's Minecraft version and loader.
3. Click **Add** to install just that mod, or **Add with Deps** to also install every mod it requires, such as Cloth Config or Architectury, and the mods those need.

Isopod downloads the newest file that fits the server's version and loader straight away. On Quilt it falls back to Fabric files, and on NeoForge to Forge files. The server keeps CurseForge mods up to date each time it starts. Enable, disable, and remove them in the Mods tab like any other mod.

**Good to know**
- Client-only mods are hidden when CurseForge tags them that way, but not every author tags their files. If the server crashes after you add a mod, check that it runs on servers.
- A mod marked **CurseForge app only** can't be installed: its author blocks downloads outside the CurseForge app. Download it yourself and use **Add File** instead.
- If a mod has no file for the server's Minecraft version and loader, Isopod says it couldn't download it.
- Changing the server's Minecraft version checks CurseForge mods along with Modrinth ones, and removes the ones with no matching file if you choose to update mods.

## 🔄 Updating Mods
Isopod can look for newer versions of all mods or plugins on a server and install them in one go.

1. Open the server's Edit window, go to **Mods** (**Plugins** on Paper, Purpur, Spigot, and Folia), and click **Check for Updates**. This also downloads mods from your list that are missing.
2. The window lists every mod with a newer version for the server's Minecraft version and loader, such as `1.2.0 → 1.3.1`. **What's New** shows what changed. It also says which other mods an update brings along, what's turned off that it needs, and which of your mods it doesn't work with.
3. Untick what you don't want and click **Update All** or **Update Selected**.
4. If the server is running, restart it to load the new versions.

Isopod takes a [snapshot](#-pre-update-snapshots) first, unless you turned those off. It downloads and checks the new files before it touches the old ones. If a download fails, that mod stays as it is and the others are still updated.

**Good to know**
- After a check, the list shows the newer version under the installed one until you update.
- Mods you added with **Add File** are found too, if they're on Modrinth. CurseForge mods are only checked if you installed them through Isopod, and that needs the API key.
- **Not checked** lists the mods Isopod can't look up, and why. Mods that belong to a modpack are left alone: update the pack instead.
- Mods you added through **Download Mods** also update themselves each time the server starts. Checking lets you see what changes first. Mods you added as a file, mods that are turned off, and mods held at a version by a crash rollback only change when you update them here.
- A mod you added as a file is only updated to a beta if it's a beta now.
- On hybrid servers this covers the mods. To update a plugin, install it again under **Plugins**.

## 📱 Bedrock Edition
Isopod can host players on Minecraft for Windows, phones, tablets, and consoles in two ways.

**A Bedrock server.** Pick **BEDROCK** as the server type in the Add Instance window. Isopod runs Mojang's Bedrock Dedicated Server, so only Bedrock players can join.
- The form suggests the next free Bedrock port, starting at `19132`. Java suggestions start at the configured default, usually `25565`. Stopped instances keep their ports. Change the server port in the instance’s Advanced configuration. Forward the port on your router as both **TCP and UDP**: current Bedrock clients connect over NetherNet, which uses TCP to set up the connection and UDP for gameplay.
- Choose **Latest release** or **Preview** (for players on Minecraft Preview). To stay on one release, type its exact number, like `1.21.50.07`, in the **Versions** tab.
- World types are Default, Flat, and Legacy. Bedrock has no Spectator game mode or structures switch.
- The whitelist (Bedrock calls it the allowlist) takes Xbox gamertags, spaces included. Manage it later in the **User Management** tab: add or remove players, turn the allowlist on or off, and make players operators. Changes reach a running server straight away, except that a new operator who isn't online gets operator powers at the next start.
- Bedrock has no ban command, so there's no Banned Players list. To keep someone out, turn the allowlist on and remove them from it.
- Bedrock servers can't run Java mods or plugins, so the Edit window has no **Loaders** tab, the **Mods** tab is called **Add-ons**, and **Resource Packs** installs `.mcpack` files instead of downloading from Modrinth. The online player list and player count work as they do on Java, but the side panel only lists names: kick, message, and teleport need RCON, which Bedrock doesn't have.
- **Add-ons**: click **Add File** and pick a `.mcpack` or `.mcaddon`. Isopod installs its behavior packs (and the resource packs a `.mcaddon` brings with them, which show up in **Resource Packs**) and turns them on for the world. Each add-on shows its name and version; switch one off to keep it installed but unused, or remove it to delete it. Changes apply the next time the server starts.
- **Resource Packs**: click **Add File** and pick a resource pack `.mcpack`. Isopod installs it and turns it on for the world, and players download it when they join after the next restart. Switch a pack off or remove it the same way as an add-on. Behavior packs and `.mcaddon` files are refused here; install them from **Add-ons**.
  - **Require pack** makes players accept the server's resource packs to join (`texturepack-required`). When it's off, players are asked and can decline. It's saved with **Save Changes**.
  - Add-ons marked **Uses experimental Beta APIs** only work in a world that has the Beta APIs experiment on. Experiments are set when a world is created in the game, so turn it on there and upload that world.
  - Files that aren't valid add-ons, or that try to write outside their folder, are rejected with the reason. Marketplace content is encrypted and can't be installed.
- Backups and snapshots include the `worlds` folder. While the server is running, Isopod pauses saving for a few seconds so the copy is consistent.

**Cross-play on a Java server.** Open a Paper, Purpur, Fabric, or NeoForge server's **Loaders** tab and switch on **Bedrock cross-play**, then **Save Changes** and restart the server.
- Isopod installs [Geyser](https://geysermc.org) (which translates between Bedrock and Java) and Floodgate (which lets Bedrock players join without a Java account). On Fabric it also adds Fabric API, which both need.
- Bedrock players join on the **Bedrock port** (TCP and UDP, `19132` by default). The sidebar and the Edit window's status bar show it as **Bedrock** below the Java addresses.
- Bedrock players' names start with a `.` so they can't clash with Java names.
- Geyser supports the newest Java releases. On an older Minecraft version, Bedrock players may not be able to join.
- Switching cross-play off removes the Geyser and Floodgate jars and the Bedrock port. Their config folders stay, in case you turn it back on.

**Connecting.** Bedrock 26.60 and later only connect over NetherNet, so Isopod runs Bedrock servers and Geyser on it. Servers made before this switch over the next time they start. A server pinned to a release older than `1.26.50` stays on the old RakNet transport, and current clients can't join it.
- A NetherNet server tells players one IP address to connect to. By default that's your public IP, looked up when the server starts. Players on your own network can use it only if your router supports NAT loopback (hairpinning). To use another address, like the server's LAN IP for home-only play, set **Settings → General → Bedrock Address** and restart the Bedrock servers. It takes an IP address, not a host name. The sidebar shows this address.
- Servers don't show up under **LAN Games** through Docker. Add them by address in the **Servers** tab.
- The log line *Your current connection type is not set to NetherNet* means the server is still on RakNet: it's pinned to an old release, or hasn't restarted since you updated Isopod.

Host Docker can publish any free port for Bedrock. With Docker-in-Docker, keep Bedrock ports within the range published by the dashboard, `19132`–`19152` by default, for both TCP and UDP. If your Compose file only has `19132-19152:19132-19152/udp`, add `19132-19152:19132-19152/tcp` to the dashboard's ports and recreate it (see [the CasaOS guide](../CASAOS_INSTALL.md)).

## 💾 Saving in the Edit Window
- **Mods tab** (**Plugins** on Paper, Purpur, Spigot, and Folia, **Add-ons** on Bedrock): Every change applies right away. **Add** downloads the mod (it shows **Installing...** until it's done), and enabling, disabling, or removing a mod changes its file immediately. There is nothing to save. A running server keeps the mods it started with, so the tab then says **Restart to apply mod changes**, with a **Restart** button. **Dismiss** hides that until the next change.
- **User Management**: Player changes and the **Whitelist** switch are saved with **Save User Configuration**, and **Discard Changes** undoes them. While a server is running, Isopod reports whether permission changes were applied live or only saved to disk. If live synchronization fails or times out (for example, while RCON or the Bedrock console is busy), your saved configuration is preserved and User Management shows a warning with **Retry Live Sync**; restarting the server also reconciles on-disk operator and whitelist/allowlist files from your saved list so removed operators stay removed.
- **Notes** save by themselves while you type.
- **Everything else** (version, loader, configuration) waits for **Save Changes**. On a running server that restarts it; on a stopped one the changes apply on the next launch. The sidebar shows **Unsaved Changes** while something is waiting.
- Closing the Edit window with anything unsaved asks **Discard N unsaved changes?** Choose **Keep editing** to go back and save.

## 📝 Notes
The **Notes** tab in a server's Edit window is for whoever looks after the server: what's planned, how it's set up, what changed. Players can't see it.

- Type under **Write**. Notes save by themselves about a second after you stop typing, and when you close the window. `Ctrl + S` (`Cmd + S` on a Mac) saves right away. Empty notes offer a setup checklist, a mod changelog and rules to start with.
- **Preview** shows [Markdown](https://www.markdownguide.org/cheat-sheet/) formatted: headings, lists, checkboxes (`- [ ]`), tables, code and links. HTML is shown as text, and pictures as links.
- If the same notes were changed in another window, Isopod asks which ones to keep. If saving fails, the tab says why, and your text stays there until you close the page.
- Notes are the file `notes.md` in the server's folder, up to 100,000 characters. Duplicates of the server have a copy. So do exports, unless you turn off **Configurations & Settings**: check your notes before you share one.

## 🧩 Selecting Multiple Mods
In a server's **Mods** tab you can select several mods and enable, disable, or remove them together.
- **Click** a mod to select only that mod. **Double-click** it to turn it on or off.
- **Ctrl + Click** (`Cmd + Click` on Mac) adds or removes one mod from the selection.
- **Shift + Click** selects every mod between the last one you clicked and this one.
- **Ctrl + A** (`Cmd + A`) selects every mod that matches the search box.
- **Esc**, or a click on the empty space below the list, clears the selection. `Delete` removes the selected mods.
- With more than one mod selected, the header shows how many are selected, and **Enable**, **Disable**, and **Remove** show how many mods they will change. For example, if you select 3 enabled mods and 1 disabled mod, the buttons read **Disable (3)** and **Enable (1)**. **Remove** asks you to confirm once for all of them.
- Mods hidden by the search box are left out of the selection, so a batch action never changes a mod you can't see.

## 📊 Resource Usage
Live usage updates every few seconds while **Automatic Refresh** is on in Settings, and whenever you press **Refresh**.
- **All servers**: The top bar shows total CPU and RAM for every running server, with RAM shown against your machine's total memory (e.g. `3.1/16 GB`). In a narrow window the buttons in the top bar lose their labels, and on phones the totals get their own row.
- **One server**: Select a running server to see its CPU and RAM in the side panel. Every tile shows the server's status, type and version, and running servers also their players and RAM.
- **Disk space**: The side panel shows how much space the selected server and its backups take up, and how much is free. If your backups are on another disk, both are listed. Screens at least 1500px wide show the free space in the top bar too, and the **Backups** tab shows it for the disk your backups are on. A server's size can be up to 5 minutes old.
- **Low disk space**: Isopod warns you above your servers when a disk has less than 5 GB and less than 10% free. A backup, copy or import that clearly doesn't fit doesn't start, and a backup or copy stops before it fills the disk. Delete old backups, or servers under **Settings → Deleted Servers**, to free up space.
- **CPU** is a share of your whole machine: 100% means every core is busy. Minecraft mostly runs on one core, so a busy server on an 8-core machine shows around 12%.
- **RAM** is shown as `2.2 GB used · 2.0 GB heap`. The heap is the memory set aside for Minecraft's world data: the **RAM** chosen when the server was created, changed later under **Edit → Configuration → RAM**. Isopod limits each Java container to its maximum heap plus 25%, with at least 512 MiB of extra room. A 4G heap gives the container a 5 GiB limit. Existing servers get the limit on their next start. Native Bedrock has no heap setting or automatic limit.
- The RAM field warns before you save if the proposed limit plus other running servers’ limits would leave less than 1 GiB for the OS and Isopod. You can still save. The dashboard also warns when the running servers exceed this budget.

## ☕ Java Launch Options
**Java launch options** in the Edit window's **Configuration** tab change how Java runs a server. They take effect the next time the server starts. Bedrock servers don't have them.
- **Preset**:
  - **Default**: Java's own settings. Fine for most servers.
  - **Aikar's Flags (high performance)**: [well-known settings](https://docs.papermc.io/paper/aikars-flags) for fewer and shorter lag spikes on busy or modded servers. The server takes all of its initial RAM as soon as it starts.
  - **Low RAM**: starts with 512M unless you chose an **Initial RAM**, uses Java's simplest memory cleanup, and can give some memory back later. Lag spikes can get longer, so it suits small servers.
- **Initial RAM**: what the server starts with. It grows up to the **RAM** above it when needed. Leave it empty to start with all of it.
- **Custom Java arguments**: added after the preset's, separated by spaces, such as `-XX:+UseZGC`. Quotes don't work, so an argument can't contain a space. A wrong argument can keep the server from starting; the **Console** tab then says which one.

Isopod doesn't save arguments that are sure to stop the server from starting, such as a second garbage collector next to a preset's (the Default preset has none). It also refuses `-Xmx` and `-Xms`: set **RAM** and **Initial RAM** instead, because Docker's limit for the server follows those.

## ⏪ Pre-update Snapshots
Before you change a server's Minecraft version, server type, loader version, modpack, or mods (adding, removing, enabling, or disabling them), Isopod takes a snapshot of its worlds, `mods`, `config`, and `plugins` folders, `server.properties`, and its Docker settings. Several changes within 10 minutes share one snapshot, taken before the first change.
- **Roll back**: After an update, the server's side panel shows **Restore previous state**. It stops the server if it's running and puts everything back as it was before the update. Anything that changed since, including world progress, is lost. **Dismiss** hides the offer; the snapshot stays in the **Backups** tab.
- The offer goes away on its own once the server has started successfully after the change.
- **Manage snapshots**: The **Backups** tab lists every snapshot with the change it was taken before, and you can download, restore, or delete them like backups. **Snapshots to keep** sets how many are kept (3 by default); the oldest are removed first. Set it to **0** to turn snapshots off.
- If a snapshot can't be taken (for example, the disk is full), the change is not made and Isopod tells you why.

## 💾 Backing Up on Start
Turn on **Back up on start** in a server's **Backups** tab to save its world each time you start it, right before it loads.
- It's off by default, works with or without the schedule, and counts toward **Backups to keep**. The list marks these backups with **Before a start**.
- It's skipped if the newest backup is less than 10 minutes old, so restarting a few times doesn't fill the disk, or if the world hasn't changed since.
- Starting takes longer, depending on the size of the world. **Stop** calls it off.
- If the backup fails, the server starts anyway and Isopod tells you why.
- Only starts from Isopod count. When a server restarts by itself after a crash, no backup is made.

## ⏰ Schedules
Open a server's **Edit** window and choose **Schedules** to restart, stop or start it, or run a console command, at set times. Click **New Schedule**, then choose:
- **Action**: restart, stop, start, or **Run a console command**, such as `say Server restarting in 5 minutes` or `save-all`.
- **For**: this server, or **All servers**. Restarts, stops and starts of all servers go one after another; a server whose turn doesn't come within an hour is skipped.
- **When**: at a time of day on the days you pick, every so many minutes, hours or days, or a [cron expression](https://en.wikipedia.org/wiki/Cron) such as `0 */6 * * *`. The form shows the next times it would run. Times are in your browser's time zone unless you choose another.

Good to know:
- Each schedule shows when it runs next and how it went last time. For a command, that includes the server's answer.
- To warn players before a restart, add a second schedule with a `say` command a few minutes earlier.
- A restart, stop or command is skipped if the server isn't running, and a start if it already is. Commands are also skipped while auto-pause has put the server to sleep.
- If the server is busy, for example with an export, a schedule waits up to 5 minutes for it. It never interrupts a backup, an export or a start.
- Schedules only work while Isopod is running. One that is more than 5 minutes late is skipped until its next time, so a nightly restart never comes in the middle of the day.
- Duplicated and imported servers keep their schedules, but turned off.

## 📥 Importing
**Add Instance → Import** makes a server from a `.zip`:
- **An Isopod server export** keeps its settings, worlds, mods and configs.
- **A Prism Launcher or MultiMC instance.** In the launcher, right-click the instance, choose **Export**, and as a zip, not as a modpack for Modrinth or CurseForge. Keep its `mods` and `config` folders ticked, and `saves` for its worlds.
  - The server gets the instance's name, icon, Minecraft version and mod loader, its mods and configs, and folders such as `kubejs` and `defaultconfigs`. Resource packs, shaders, screenshots, logs and the game's own settings aren't imported.
  - Mods that only work in the game, such as Sodium, Iris and OptiFine, are turned off, unless another mod needs them. Isopod can miss one. If the server crashes because of a mod, turn it off in the **Mods** tab.
  - The server uses the world played last, under the name `world`. If there are several, the **World** tab has the others.
  - The RAM is chosen by the number of mods. Change it under **Edit → Configuration**.
  - Players need the same mods in their game, so they can keep using the instance.
- **A singleplayer world**: the folder with its `level.dat`.

## 🌐 Hostnames
Players can join each Java server by a name of its own, like `smp.example.com`, without a port. All servers then share one port, so you only forward that one on your router. You need a domain.

1. At your domain's DNS provider, add an **A** record for each name that points to your public IP address. A single `*.example.com` record covers them all.
2. In Isopod, open **Settings → Hostnames**, turn on **Use hostnames** and save. The port should be 25565, the one Minecraft uses when players enter none. If a server has it, give that server another port first under **Edit → Configuration**, and restart it.
3. Under **Edit → Configuration**, turn on **Hostname** for each server, enter its name and click **Save Hostname**. It works right away.
4. Forward TCP port 25565 on your router to this computer.

- **Server for any other address** is where players go who enter your IP address or a name that no server has. Choose the server that had port 25565, and its players can keep the address they know. With **None**, they can't connect.
- Every server keeps its own port, which works as before.
- The side panel shows the hostname among the server's addresses once it works.
- To the server, everyone who joins by hostname has the same IP address. Ban players by name: an IP ban would lock out all of them.
- Bedrock players, also on servers with cross-play, need the address and port.
- A copied or imported server starts without a hostname.

## 🌍 Worlds and Datapacks
The **World** tab in a server's **Edit** window lists the worlds in its folder, with their size, Minecraft version and when they were last saved. **In use** marks the one the server plays.
- **Export** downloads a world as a `.zip` you can open in Minecraft or import in Isopod (a `.mcworld` on Bedrock). It works while the server runs.
- **Duplicate** copies a world under a new name in the same server, for example to try something out.
- **Switch worlds, or start a new one**: enter its name in **World Name** under World Settings, save, and restart the server. If there's no world with that name, the server makes one with the seed and level type set there. The other worlds stay. An empty **World Name** keeps the current world.
- **Reset** next to The Nether or The End deletes that dimension, and the server makes it anew with the same seed at its next start. Stop the server first. Everything built or stored there is gone, and resetting The End brings the dragon back. Isopod takes a snapshot first, so **Restore previous state** undoes it, unless snapshots are turned off for the server. Ask players to leave the dimension before: someone who logged out there comes back at the same spot, which can be inside a wall. Bedrock keeps all dimensions together, so they can't be reset one by one.

**Datapacks** belong to a world. They need a Java server with Minecraft 1.13 or newer.
- **Add**: drop a `.zip` file or a folder on the list, use **Add File** or **Add Folder**, or choose **Browse Modrinth**, which finds datapacks for the server's Minecraft version and also installs the ones they require.
- **Turn on and off** with the switch, also while the server is online. A sleeping or starting server can't be asked, so wait until it's online or stop it.
- Datapacks that add enchantments, biomes, structures or dimensions can't always be turned on while the server runs. Isopod says so; then stop the server, turn the datapack on, and start it again. New biomes and structures only appear in land nobody has visited yet. For a whole world made with them, enter a new **World Name**, save, add the datapack to the new world in the list, and then start the server.
- Deleting a datapack, or turning it off, can remove the blocks and items it added. Isopod takes a snapshot before changing datapacks, and changes within 10 minutes share one.

## 🔔 Discord Notifications
Isopod can post in a Discord channel when a server starts, comes online, stops or crashes.
1. In Discord, open **Edit Channel → Integrations → Webhooks**, make a webhook and copy its URL.
2. In Isopod, paste it under **Settings → Notifications** and click **Send Test Notification**, then **Save Notifications**. This counts for all servers.
3. For a server that needs another channel, or none, open its **Edit** window and choose **Notifications**.

- **Events**: choose which of **Starting**, **Online**, **Offline** and **Crashed** to send. A restart is posted as "is restarting".
- **Address**: messages show your public IP address and the server's port to everyone in the channel. Turn off **Show the server's address** if you don't want that.
- **Crashes**: the message says why, whether the server is being restarted, and shows the last log lines. Isopod takes out passwords and public IP addresses, but player names and chat can be in them. Turn off **Show the last log lines after a crash** to leave them out.
- **The webhook URL is like a password.** **Notifications** never shows it again, and exports, duplicates and the diagnostics download leave it out. It's stored in `discord.json` in the server's folder, or `.isopod_discord.json` next to the servers, so don't share those files.
- If Discord can't be reached, Isopod tries again for a short while. **Notifications** says when the last message wasn't delivered.
- Messages are only sent while Isopod is running.

## 🗑️ Deleting a Server
**Delete** stops a server and removes it from the dashboard. The confirmation says how many backups go with it, and **Export first** opens the export window instead.
- **Changed your mind?** A deleted server is kept for 7 days with its worlds and backups. Click **Restore** under **Settings → Deleted Servers**. If another server uses its name or port by then, the restored one gets a new one.
- **Need the space?** Deleted servers still take up disk space. Click **Remove** in the same place, or tick **Delete permanently now** when you delete a server.
- If some files can't be removed, Isopod says which ones and why, and you can try again from the same list.
- If you set a global backup folder and it can't be found, for example because its drive isn't connected, Isopod doesn't delete servers until it's back.

## 💥 Crashes and Auto-Restart
Isopod watches for servers that stop on their own. Stopping or killing a server from the dashboard never counts as a crash, and neither does a clean `/stop` from inside the game.
- **Failed to start** means the server stopped by itself before it had finished starting, without an error code. Forge does that when a mod is missing or doesn't fit. The last log lines in the crash report usually say which one.
- **Crashed servers** show a red **Crashed (Code: X)** badge on their tile (or **Out of memory** when the server ran out of RAM, either killed by Docker or with `java.lang.OutOfMemoryError` in its log; give it more RAM under **Edit → Configuration**), and the side panel explains what happened.
- **Restart automatically** (Edit window → **Configuration**) controls what happens next. It's saved with **Save Changes** and takes effect the next time the server starts:
  - **Always** (default): restarts after a crash, after a clean stop from inside the game, and when your computer or Docker restarts.
  - **Only after a crash**: restarts only when the server crashes.
  - **Never**: the server stays stopped until you start it.
- **Crash loops**: Docker waits a little longer before each quick restart. If a server still crashes 3 times within 2 minutes, or fails to start 3 times in a row, Isopod stops it so a broken mod or world can't restart it forever, and the side panel says **Crash loop stopped**. **Out of memory · Crash loop stopped** means the server ran out of memory repeatedly and Isopod stopped restarting it—give it more RAM under **Edit → Configuration** if the host has room, or run fewer servers at once. A final `RCON Client shutting down` line in a server log is normal after a player poll and does not indicate what stopped the server. Fix the problem, then press **Start** to start it again.
- **Stopped with Isopod** on a tile means the server stopped because Isopod itself was restarted or updated, and **Restart automatically** isn't set to **Always**. That isn't a crash. It only happens with the Docker inside Isopod's container; servers on your computer's own Docker keep running.
- **Settings → Diagnostics** says for every server why it isn't running, see [below](#-diagnostics).
- A server that crashed and came back on its own shows a note in the side panel until you **Dismiss** it or start it yourself.
- **View Crash Report** (or **Crash Report** in the Edit window's **Logs** tab) opens the newest file from `crash-reports/`. It shows what crashed, the root cause (the last `Caused by:` line), and any mods the report names as suspects, with the full report below it. Crashes that write no report, such as running out of memory or a port already in use, show the last log lines instead. **Copy logs** copies the report and the last log lines, to paste when you ask for help.
- **Rollback suggestions**: when the report names suspect mods, Isopod compares each one with the mod files recorded in the snapshots taken before the crash. A suspect that changed shows its current and previous versions, which snapshot the evidence comes from, and a **Roll back** button. Without a snapshot, or when the mod was added or hasn't changed since, it says so instead of guessing a version.
  - **Roll back** puts back only that mod's jar (plus any library or dependent mod that changed with it). The world and other mods stay as they are, and Isopod takes a snapshot first so you can undo it. Mods from Modrinth are pinned to the restored version until you remove and re-add them.
  - **Restore whole snapshot** rolls back the world, mods, config, and server settings, so world progress since then is lost.
  - Roll back isn't offered when the snapshot ran a different Minecraft version or server type, or for CurseForge and modpack mods, which the server re-downloads on every start. The server must be stopped, and nothing changes until you confirm.

## 🩺 Diagnostics
**Settings → Diagnostics** shows what you'd otherwise need a terminal for:
- For each server, why it isn't running: stopped or killed from Isopod, shut down from inside the game, crashed, out of memory, or stopped together with Isopod. Also its exit code, how often Docker restarted it, and when it last started and stopped.
- How long Isopod has been running and how often it restarted, whether Docker answers, and the system, RAM and free space of the computer.

**Download diagnostics** makes a zip for a bug report. It has all of that, the logs of Isopod and of the Docker inside it, and the end of each server's log with its newest crash report. Passwords, API keys, login data and public IP addresses are taken out. Player names and chat messages stay in, so look through it before you post it.

## 💤 Sleep When Empty
A Java server can pause itself when nobody is playing, so it stops using CPU.
- Turn on **Sleep when empty** in the Edit window's **Configuration** tab and pick how many minutes it waits (10 by default). The timer starts when the last player leaves, or at startup if nobody joins. It takes effect the next time the server starts.
- Before pausing, the server saves the world. While it's paused, its tile and the side panel say **Sleeping**.
- To wake it, connect to it in Minecraft, or just refresh your server list. It resumes within a few seconds and the join goes through as normal. A wake from a server-list refresh that nobody follows up on lets it go back to sleep after about 2 minutes.
- Stopping a sleeping server from the dashboard wakes it first, so it shuts down cleanly.
- A paused server still holds its RAM, though your computer can move it out to disk. Stop the server if you need the memory back.
- Not available for Bedrock servers.

## 🔌 Lost Connection
The dashboard checks every few seconds that it can still reach the Isopod backend, even with **Automatic Refresh** off. If two checks in a row fail, a **Lost connection to Isopod** banner appears and every server shows **Unknown**, because its last known status can't be trusted. Once the backend is reachable again, the banner clears and statuses reload on their own; **Retry** checks right away. If the dashboard can't reach the backend when it first loads, it shows **Can't reach Isopod** instead of an empty server list.

## ❓ Need Help?
Check the [wiki](https://isopod-project.github.io/Isopod-Website/#/wiki) or [open an issue](https://github.com/Isopod-Project/Isopod/issues) on GitHub.
