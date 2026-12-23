#!/usr/bin/env bash
# Installs or updates Isopod on Ubuntu or Debian, with servers on the host's Docker.
#
#   curl -fsSLO https://raw.githubusercontent.com/Isopod-Project/Isopod/main/scripts/install-linux.sh
#   less install-linux.sh        # read it first
#   sudo bash install-linux.sh
#
# Safe to run again: it updates the dashboard, leaves running Minecraft servers and their
# data alone, and never reinstalls Docker. See documentation/everyone/getting-started.md.
#
# Options:
#   --yes                 answer yes to every question (installs Docker if it's missing)
#   --data-dir PATH       where server data lives (default /DATA/AppData/isopod/servers)
#   --port PORT           port of the dashboard (default 8000)
#   --bind ADDRESS        only listen on this address of the machine, such as 127.0.0.1 or its
#                         VPN address. "all" listens on every address (the default)
#   --install-dir PATH    where the Isopod code goes (default /opt/isopod)
#   --ref REF             Isopod git tag or branch to install (default below)
#   --docker-group USER   add USER to the docker group without asking
#   --no-docker-group     don't offer to add anyone to the docker group
set -euo pipefail

ISOPOD_REPO="https://github.com/Isopod-Project/Isopod.git"
# The release this script installs. Raise it with each release (.agent/skills/github-releases).
ISOPOD_REF="main"
INSTALL_DIR="/opt/isopod"
DEFAULT_DATA_DIR="/DATA/AppData/isopod/servers"
# Docker's apt signing key: https://docs.docker.com/engine/install/ubuntu/
DOCKER_KEY_FINGERPRINT="9DC858229FC7DD38854AE2D88D81803C0EBFCD88"

ASSUME_YES=false
DATA_DIR=""
PORT_OPTION=""
BIND_OPTION=""
GROUP_USER=""
OFFER_GROUP=true

say()  { printf '%s\n' "$*"; }
step() { printf '\n==> %s\n' "$*"; }
die()  { printf 'Error: %s\n' "$*" >&2; exit 1; }

usage() { sed -n '2,/^set -euo/p' "$0" | sed -e '$d' -e 's/^# \{0,1\}//'; }

while [ $# -gt 0 ]; do
    case "$1" in
        --yes|-y) ASSUME_YES=true ;;
        --data-dir) DATA_DIR="${2:?--data-dir needs a path}"; shift ;;
        --port) PORT_OPTION="${2:?--port needs a port}"; shift ;;
        --bind) BIND_OPTION="${2:?--bind needs an address}"; shift ;;
        --install-dir) INSTALL_DIR="${2:?--install-dir needs a path}"; shift ;;
        --ref) ISOPOD_REF="${2:?--ref needs a tag or branch}"; shift ;;
        --docker-group) GROUP_USER="${2:?--docker-group needs a user}"; shift ;;
        --no-docker-group) OFFER_GROUP=false ;;
        -h|--help) usage; exit 0 ;;
        *) die "Unknown option $1. Run with --help to see the options." ;;
    esac
    shift
done

# Questions read from the terminal, so they still work when stdin is redirected.
# Without a terminal, every question gets its default (or yes with --yes).
TTY=""
if [ -r /dev/tty ] && [ -w /dev/tty ] && { : < /dev/tty; } 2>/dev/null; then TTY=/dev/tty; fi

ask_yes_no() {  # ask_yes_no "question" default(y|n)
    local answer
    if $ASSUME_YES; then return 0; fi
    if [ -z "$TTY" ]; then [ "$2" = y ]; return; fi
    while true; do
        if [ "$2" = y ]; then printf '%s [Y/n] ' "$1" > "$TTY"; else printf '%s [y/N] ' "$1" > "$TTY"; fi
        IFS= read -r answer < "$TTY" || answer=""
        case "${answer:-$2}" in
            [Yy]|[Yy][Ee][Ss]) return 0 ;;
            [Nn]|[Nn][Oo]) return 1 ;;
        esac
    done
}

ask_value() {  # ask_value "question" default -> prints the answer
    local answer=""
    if ! $ASSUME_YES && [ -n "$TTY" ]; then
        printf '%s [%s] ' "$1" "$2" > "$TTY"
        IFS= read -r answer < "$TTY" || answer=""
    fi
    printf '%s' "${answer:-$2}"
}

# --- Checks -------------------------------------------------------------------------

[ "$(uname -s)" = Linux ] || die "This script is for Linux. On macOS or Windows, follow the Quick Start in README.md."

if [ "$(id -u)" -ne 0 ]; then
    die "Run this script with sudo: sudo bash $0 $*
It needs root to install packages, create the data directory, and talk to Docker."
fi
# The person who ran sudo, for the docker group offer.
INVOKING_USER="${SUDO_USER:-}"
[ "$INVOKING_USER" = root ] && INVOKING_USER=""

[ -r /etc/os-release ] || die "Can't tell which Linux this is (/etc/os-release is missing)."
# shellcheck disable=SC1091
. /etc/os-release
case "${ID:-}" in
    ubuntu) DOCKER_DISTRO=ubuntu; DOCKER_CODENAME="${UBUNTU_CODENAME:-${VERSION_CODENAME:-}}" ;;
    debian) DOCKER_DISTRO=debian; DOCKER_CODENAME="${VERSION_CODENAME:-}" ;;
    *) die "This script supports Ubuntu and Debian. On ${PRETTY_NAME:-this system}, follow the manual installation steps." ;;
esac
[ -n "$DOCKER_CODENAME" ] || die "Can't tell which ${DOCKER_DISTRO} release this is."
say "Installing Isopod on ${PRETTY_NAME:-$ID}."

apt_install() {
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "$@"
}

# --- Docker -------------------------------------------------------------------------

have_docker() { command -v docker >/dev/null 2>&1; }
have_compose() { docker compose version >/dev/null 2>&1; }

add_docker_apt_repo() {
    apt-get update
    apt_install ca-certificates curl gnupg
    install -m 0755 -d /etc/apt/keyrings
    local key
    key="$(mktemp)"
    curl -fsSL "https://download.docker.com/linux/${DOCKER_DISTRO}/gpg" -o "$key"
    # Only trust the key if it's the one Docker publishes.
    if [ "$(gpg --show-keys --with-colons "$key" 2>/dev/null | awk -F: '$1 == "pub" { primary=1 } $1 == "fpr" && primary { print $10; primary=0 }')" != "$DOCKER_KEY_FINGERPRINT" ]; then
        rm -f "$key"
        die "Docker's signing key didn't match the expected fingerprint ${DOCKER_KEY_FINGERPRINT}. Nothing was installed."
    fi
    install -m 0644 "$key" /etc/apt/keyrings/docker.asc
    rm -f "$key"
    printf 'deb [arch=%s signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/%s %s stable\n' \
        "$(dpkg --print-architecture)" "$DOCKER_DISTRO" "$DOCKER_CODENAME" > /etc/apt/sources.list.d/docker.list
    apt-get update
}

# --- Existing installs --------------------------------------------------------------

step "Checking for an existing Isopod"
existing_dir=""
if have_docker && docker container inspect isopod >/dev/null 2>&1; then
    existing_dir="$(docker container inspect -f '{{ index .Config.Labels "com.docker.compose.project.working_dir" }}' isopod 2>/dev/null || true)"
    config_files="$(docker container inspect -f '{{ index .Config.Labels "com.docker.compose.project.config_files" }}' isopod 2>/dev/null || true)"
    mode="$(docker container inspect -f '{{ range .Config.Env }}{{ println . }}{{ end }}' isopod 2>/dev/null | sed -n 's/^ISOPOD_DOCKER_MODE=//p')"
    if [ "$mode" != host ]; then
        die "A Docker-in-Docker Isopod (from ${config_files:-isopod-compose.yml}) is already running here. This script won't touch it.
Follow 'Migrate from Docker-in-Docker on Linux' in documentation/everyone/getting-started.md, or keep updating it with
  cd ${existing_dir:-<its folder>} && git pull && docker compose -f isopod-compose.yml up -d --build"
    fi
    if [ -n "$existing_dir" ] && [ "$(realpath -m "$existing_dir")" != "$(realpath -m "$INSTALL_DIR")" ]; then
        die "Isopod is already installed from $existing_dir. Run this script with --install-dir $existing_dir to update that install."
    fi
    say "Found Isopod in $INSTALL_DIR. Updating it; your servers keep running."
else
    say "No Isopod container yet."
fi

step "Checking Docker"
if have_docker; then
    say "Docker is installed ($(docker --version 2>/dev/null)). Leaving it as it is."
    if ! have_compose; then
        say "The Docker Compose plugin is missing. Isopod needs it."
        say "This adds Docker's official apt repository and installs only the docker-compose-plugin package."
        ask_yes_no "Install the Docker Compose plugin?" n || die "Isopod needs Docker Compose. Install it, then run this script again."
        add_docker_apt_repo
        apt_install docker-compose-plugin
    fi
else
    say "Docker isn't installed. Isopod runs each Minecraft server in a Docker container."
    say "This installs Docker Engine and the Compose plugin from Docker's official apt repository"
    say "(https://download.docker.com/linux/${DOCKER_DISTRO}), as in https://docs.docker.com/engine/install/${DOCKER_DISTRO}/."
    ask_yes_no "Install Docker now?" n || die "Isopod needs Docker. Install it, then run this script again."
    add_docker_apt_repo
    apt_install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
fi

if ! docker info >/dev/null 2>&1; then
    if command -v systemctl >/dev/null 2>&1; then
        say "Starting the Docker service."
        systemctl start docker || true
    fi
    for _ in $(seq 1 30); do docker info >/dev/null 2>&1 && break; sleep 1; done
    docker info >/dev/null 2>&1 || die "Docker is installed but isn't running. Check 'systemctl status docker'."
fi
have_compose || die "Docker Compose isn't working ('docker compose version' failed)."


if ! command -v git >/dev/null || ! command -v curl >/dev/null; then
    say "Installing prerequisites for downloading Isopod and checking dashboard health."
    apt-get update
    apt_install git curl ca-certificates
fi

# --- Code -------------------------------------------------------------------------

step "Getting Isopod ($ISOPOD_REF)"
if [ -d "$INSTALL_DIR/.git" ]; then
    git -C "$INSTALL_DIR" fetch origin "$ISOPOD_REF"
    if ! git -C "$INSTALL_DIR" diff --quiet || ! git -C "$INSTALL_DIR" diff --cached --quiet; then
        die "$INSTALL_DIR has local changes. Commit or stash them (git -C $INSTALL_DIR stash), then run this script again."
    fi
    git -C "$INSTALL_DIR" merge --ff-only FETCH_HEAD
elif [ -e "$INSTALL_DIR" ] && [ -n "$(ls -A "$INSTALL_DIR" 2>/dev/null)" ]; then
    die "$INSTALL_DIR exists and isn't an Isopod checkout. Move it away or pick another --install-dir."
else
    git clone -q --single-branch --branch "$ISOPOD_REF" "$ISOPOD_REPO" "$INSTALL_DIR"
fi
say "Isopod code: $INSTALL_DIR at $(git -C "$INSTALL_DIR" rev-parse --short HEAD)"
[ -f "$INSTALL_DIR/compose.yml" ] || die "$ISOPOD_REF has no compose.yml (host Docker mode). Use --ref with a newer release."

# --- Data directory -----------------------------------------------------------------

ENV_FILE="$INSTALL_DIR/.env"
env_value() { [ -f "$ENV_FILE" ] && sed -n "s/^$1=//p" "$ENV_FILE" | tail -n 1 | sed -e "s/^['\"]//" -e "s/['\"]\$//"; }

step "Choosing where server data lives"
saved_dir="$(env_value ISOPOD_SERVERS_DIR || true)"
if [ -n "$saved_dir" ]; then
    if [ -n "$DATA_DIR" ] && [ "$(realpath -m "$DATA_DIR")" != "$(realpath -m "$saved_dir")" ]; then
        die "This install keeps its servers in $saved_dir. Moving them isn't something this script does; leave out --data-dir, or edit ISOPOD_SERVERS_DIR in $ENV_FILE after moving the folder yourself."
    fi
    DATA_DIR="$saved_dir"
    say "Keeping the existing data directory: $DATA_DIR"
else
    [ -n "$DATA_DIR" ] || DATA_DIR="$(ask_value "Data directory for servers and worlds?" "$DEFAULT_DATA_DIR")"
fi
case "$DATA_DIR" in /*) ;; *) die "The data directory has to be an absolute path (starting with /)." ;; esac
case "$DATA_DIR" in *[[:space:]\'\"\$\`\\]*) die "Pick a data directory without spaces, quotes, \$, \` or backslashes." ;; esac
mkdir -p "$DATA_DIR"
# Compose mounts it at the same path inside Isopod, so it has to be the real path, not a symlink.
DATA_DIR="$(realpath "$DATA_DIR")"
say "Server data: $DATA_DIR"

if [ -z "$saved_dir" ]; then
    touch "$ENV_FILE"
    # Its last line may not end with a newline
    [ -z "$(tail -c 1 "$ENV_FILE")" ] || printf '\n' >> "$ENV_FILE"
    printf 'ISOPOD_SERVERS_DIR=%s\n' "$DATA_DIR" >> "$ENV_FILE"
fi
chmod 600 "$ENV_FILE"
# A COMPOSE_FILE left in .env would start the Docker-in-Docker setup instead.
if grep -q '^COMPOSE_FILE=' "$ENV_FILE" 2>/dev/null; then
    die "$ENV_FILE sets COMPOSE_FILE, which picks another setup. Remove that line to use host Docker, then run this script again."
fi

# --- Port and address ---------------------------------------------------------------

step "Checking the dashboard's port"
# Compose reads and checks the settings in .env. The options win over them, and variables of
# the same names in this shell don't count.
settings=(env -u ISOPOD_PORT -u ISOPOD_BIND)
case "$PORT_OPTION" in *[!0-9]*) die "--port needs a number from 1 to 65535, not '$PORT_OPTION'." ;; esac
[ -z "$PORT_OPTION" ] || settings+=("ISOPOD_PORT=$PORT_OPTION")
case "$BIND_OPTION" in
    "") ;;
    all) settings+=("ISOPOD_BIND=") ;;
    # Compose needs IPv6 addresses in brackets
    \[*\]) settings+=("ISOPOD_BIND=$BIND_OPTION") ;;
    *:*) settings+=("ISOPOD_BIND=[$BIND_OPTION]") ;;
    *) settings+=("ISOPOD_BIND=$BIND_OPTION") ;;
esac
compose() { (cd "$INSTALL_DIR" && "${settings[@]}" docker compose -f compose.yml "$@"); }

bad_port="The dashboard's port has to be a number from 1 to 65535, and its address an IP address of this machine, such as 127.0.0.1. Check --port and --bind, or ISOPOD_PORT and ISOPOD_BIND in $ENV_FILE."
config="$(compose config 2>&1)" || die "$bad_port
Docker Compose says: $config"
config_value() { printf '%s\n' "$config" | awk -v key="$1:" '$1 == key { gsub(/["'\'']/, "", $2); print $2; exit }'; }
DASHBOARD_PORT="$(config_value published)"
DASHBOARD_BIND="$(config_value host_ip)"
case "$DASHBOARD_PORT" in ""|0*|*[!0-9]*) die "$bad_port" ;; esac

wildcard() { case "$1" in ""|"*"|0.0.0.0|::) return 0 ;; *) return 1 ;; esac; }
if ! wildcard "$DASHBOARD_BIND"; then
    case "$DASHBOARD_BIND" in
        127.*|::1) ;;
        *) ip -o addr show 2>/dev/null | awk -v want="$DASHBOARD_BIND" '{ sub("/.*", "", $4); if ($4 == want) found = 1 } END { exit !found }' ||
            die "This machine doesn't have the address $DASHBOARD_BIND now, so the dashboard can't listen on it. If it's a VPN address, connect the VPN first. 'ip addr' lists the addresses." ;;
    esac
fi

# What a browser or curl on this machine uses to reach it
case "$DASHBOARD_BIND" in
    ""|0.0.0.0) LOCAL_HOST=127.0.0.1 ;;
    ::) LOCAL_HOST="[::1]" ;;
    *:*) LOCAL_HOST="[$DASHBOARD_BIND]" ;;
    *) LOCAL_HOST="$DASHBOARD_BIND" ;;
esac

# Who listens on the port already, as "address name" lines
published='{{ $name := .Name }}{{ range $port, $hosts := .NetworkSettings.Ports }}{{ range $hosts }}{{ $port }} {{ .HostPort }} {{ .HostIp }} {{ $name }}{{ println }}{{ end }}{{ end }}'
containers_on_port() {
    docker ps -q | xargs -r docker container inspect -f "$published" 2>/dev/null |
        awk -v port="$DASHBOARD_PORT" '$1 ~ /\/tcp$/ && $2 == port { sub("^/", "", $4); print $3, $4 }' || true
}
programs_on_port() {
    command -v ss >/dev/null 2>&1 || return 0
    ss -Hltn "sport = :$DASHBOARD_PORT" 2>/dev/null |
        awk '{ sub(/:[0-9]+$/, "", $4); gsub(/[][]/, "", $4); sub(/%.*/, "", $4); print $4, "-" }' || true
}
own=" "
in_use="$(containers_on_port)"
while read -r address name; do
    [ "$name" = isopod ] && own="$own$address "
done <<< "$in_use"
in_use="$in_use
$(programs_on_port)"
while read -r address name; do
    [ -n "$address" ] && [ "$name" != isopod ] || continue
    # Docker's own listener for the dashboard that runs now
    [ "$name" = - ] && case "$own" in *" $address "*) continue ;; esac
    wildcard "$DASHBOARD_BIND" || wildcard "$address" || [ "$address" = "$DASHBOARD_BIND" ] || continue
    [ "$name" = - ] && who="Another program ('sudo ss -ltnp' shows which)" || who="The Docker container '$name'"
    die "$who already uses port $DASHBOARD_PORT. Pick another one, for example: sudo bash $0 --port $((DASHBOARD_PORT < 65000 ? DASHBOARD_PORT + 1 : 8001))"
done <<< "$in_use"
if wildcard "$DASHBOARD_BIND"; then say "Port $DASHBOARD_PORT on every address of this machine."; else say "Port $DASHBOARD_PORT on $DASHBOARD_BIND only."; fi

save_port_settings() {
    local file tmp bind="$DASHBOARD_BIND"
    file="$(realpath "$ENV_FILE")"
    case "$bind" in *:*) bind="[$bind]" ;; esac
    tmp="$(mktemp "$file.XXXXXX")"
    awk -v port="$PORT_OPTION" -v bind="$BIND_OPTION" '
        port != "" && /^[ \t]*(export[ \t]+)?ISOPOD_PORT[ \t]*[=:]/ { next }
        bind != "" && /^[ \t]*(export[ \t]+)?ISOPOD_BIND[ \t]*[=:]/ { next }
        { print }' "$file" > "$tmp"
    if [ -n "$PORT_OPTION" ]; then printf 'ISOPOD_PORT=%s\n' "$DASHBOARD_PORT" >> "$tmp"; fi
    if [ -n "$BIND_OPTION" ]; then printf 'ISOPOD_BIND=%s\n' "$bind" >> "$tmp"; fi
    chown --reference="$file" "$tmp"
    chmod --reference="$file" "$tmp"
    mv "$tmp" "$file"
}

# --- Start --------------------------------------------------------------------------

step "Starting Isopod"
say "Building the dashboard image. The first build takes a few minutes."
start_failed() {
    # .env still has the settings from before, so go back to those
    if [ -n "$PORT_OPTION$BIND_OPTION" ] && [ -n "$existing_dir" ]; then
        say "Going back to the port and address from before."
        settings=(env -u ISOPOD_PORT -u ISOPOD_BIND)
        compose up -d isopod || true
    fi
    die "$1"
}
# Only the dashboard container is (re)created. Servers are separate Compose projects and keep running.
compose up -d --build isopod || start_failed "Docker couldn't start the dashboard. The reason is above."

say "Waiting for the dashboard to answer..."
ready=false
for _ in $(seq 1 90); do
    if curl --noproxy '*' -fsS -o /dev/null "http://${LOCAL_HOST}:${DASHBOARD_PORT}/api/health" 2>/dev/null; then ready=true; break; fi
    sleep 2
done
$ready || start_failed "The dashboard didn't answer within 3 minutes. Check 'docker logs isopod'."
if [ -n "$PORT_OPTION$BIND_OPTION" ]; then save_port_settings; fi

# --- docker group -------------------------------------------------------------------

offer_group() {
    local user="$1"
    id -nG "$user" 2>/dev/null | tr ' ' '\n' | grep -qx docker && return 0
    if [ -z "$GROUP_USER" ]; then
        say ""
        say "You can add $user to the 'docker' group so they can run docker commands (like 'docker ps' or"
        say "'docker logs') without sudo. Be aware: anyone in that group can take full control of this"
        say "machine, the same as having root, because Docker can start a container with the whole disk"
        say "mounted. Only do this for an account you'd trust with root. You don't need it to use Isopod."
        ask_yes_no "Add $user to the docker group?" n || return 0
    fi
    getent group docker >/dev/null || groupadd docker
    usermod -aG docker "$user"
    say "Added $user to the docker group. It applies the next time they log in."
}
if [ -n "$GROUP_USER" ]; then
    id "$GROUP_USER" >/dev/null 2>&1 || die "There's no user called $GROUP_USER."
    offer_group "$GROUP_USER"
elif $OFFER_GROUP && [ -n "$INVOKING_USER" ] && ! $ASSUME_YES; then
    offer_group "$INVOKING_USER"
fi

# --- Done ---------------------------------------------------------------------------

lan_ip="$(ip -4 route get 1.1.1.1 2>/dev/null | sed -n 's/.* src \([0-9.]*\).*/\1/p' | head -n 1 || true)"
step "Isopod is running"
case "$DASHBOARD_BIND" in
    ""|0.0.0.0)
        say "Dashboard:  http://localhost:${DASHBOARD_PORT}"
        [ -z "$lan_ip" ] || say "From another device on your network:  http://${lan_ip}:${DASHBOARD_PORT}" ;;
    127.*|::1)
        say "Dashboard:  http://${LOCAL_HOST}:${DASHBOARD_PORT}"
        say "Only this machine can open it. Other devices need a reverse proxy, a VPN service or an SSH tunnel on it." ;;
    *) say "Dashboard:  http://${LOCAL_HOST}:${DASHBOARD_PORT}" ;;
esac
if [ -f "$DATA_DIR/.isopod_setup_code" ]; then
    say ""
    say "First visit: the dashboard asks for a one-time setup code. Show it with:"
    say "  sudo cat $DATA_DIR/.isopod_setup_code"
fi
say ""
say "Keep the dashboard on your home network or behind a VPN. Don't port-forward port ${DASHBOARD_PORT}:"
say "whoever reaches the dashboard can control this machine. To let friends join from the internet,"
say "port-forward only each server's game port (25565/TCP for the first Java server, 19132/UDP for Bedrock)."
say ""
say "Code: $INSTALL_DIR   Data: $DATA_DIR"
say "To update later, run this script again. Your servers keep running while it does."
