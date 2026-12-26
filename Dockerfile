# Stage 1: Build the Vite frontend
FROM node:26-slim AS frontend-builder
WORKDIR /app
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
COPY assets/ ../assets/
RUN npm run build

# Compose v5.8.0 still embeds x/net v0.60.0 (CVE-2026-78661, CVE-2026-97044,
# CVE-2026-97047) and klauspost/compress v1.20.0 (CVE-2026-116591). Build that
# release with the fixed modules until upstream ships them. Pin the source
# commit so the dependency patches are the only change from v5.8.0.
FROM golang:1.27.5 AS compose-builder
WORKDIR /src
RUN git init && \
    git remote add origin https://github.com/docker/compose.git && \
    git fetch --depth=1 origin aee88dcde588d9dc7d8d2902f97b6b5502fdb771 && \
    git checkout --detach FETCH_HEAD && \
    go get golang.org/x/net@v0.64.0 && \
    go get github.com/klauspost/compress@v1.20.2 && \
    CGO_ENABLED=0 go build -trimpath -ldflags "-s -w -X github.com/docker/compose/v5/internal.Version=v5.8.0-isopod.1" -o /docker-compose ./cmd

# Runtime: Serve via Python FastAPI
FROM python:3.15-slim
WORKDIR /app

# Install Docker CLI, Docker Daemon (docker.io), iptables, and Docker Compose for DinD invocation.
# Downloads match the build arch (x86_64 or aarch64) so arm64 hosts like Apple Silicon don't need emulation, and
# have to match the digest here. Set a new version with `python scripts/pinned_downloads.py --update DOCKER_CLI <version>`.
# Keep DOCKER_CLI_VERSION current: older static CLIs are built with Go releases that have known CVEs.
# apt-get upgrade pulls Debian security fixes the python base image hasn't picked up yet.
ARG DOCKER_CLI_VERSION=29.10.2
ARG DOCKER_CLI_SHA256_X86_64=6813af07af22b513006ef8c5a06ce9de8e19342274fdd300999ebd11ef5501d9
ARG DOCKER_CLI_SHA256_AARCH64=99b00c61e432feedd1c723fb95c9d8b639e7d46948d527346764f467611d205f
RUN ARCH="$(uname -m)" && \
    case "$ARCH" in \
        x86_64) DOCKER_CLI_SHA256="$DOCKER_CLI_SHA256_X86_64" ;; \
        aarch64) DOCKER_CLI_SHA256="$DOCKER_CLI_SHA256_AARCH64" ;; \
        *) echo "Isopod has no Docker CLI for $ARCH" >&2; exit 1 ;; \
    esac && \
    apt-get update && \
    apt-get upgrade -y && \
    apt-get install -y --no-install-recommends \
        docker.io \
        fuse-overlayfs \
        iptables \
        kmod \
        ca-certificates \
        curl && \
    rm -rf /var/lib/apt/lists/* && \
    curl -fsSL -o /tmp/docker.tgz "https://download.docker.com/linux/static/stable/${ARCH}/docker-${DOCKER_CLI_VERSION}.tgz" && \
    echo "${DOCKER_CLI_SHA256}  /tmp/docker.tgz" | sha256sum -c - && \
    tar -xzf /tmp/docker.tgz -C /usr/local/bin --strip-components=1 --no-same-owner docker/docker && \
    rm /tmp/docker.tgz

COPY --from=compose-builder /docker-compose /usr/lib/docker/cli-plugins/docker-compose


COPY backend/requirements.txt ./
# requirements.txt lists every package with its hashes, and pip refuses anything else. Only wheels, because
# building a package from source would download build tools that aren't on the list.
# The app never runs pip; removing it and setuptools/wheel drops the outdated libraries
# they vendor from the image.
RUN pip install --no-cache-dir --require-hashes --only-binary=:all: -r requirements.txt && \
    pip uninstall -y pip setuptools wheel

# Copy backend application
COPY backend/ backend/

# Copy compiled frontend securely into place
COPY --from=frontend-builder /app/dist /app/frontend/dist

# Self-update bundles can't change this image. Raise docker/image-rev with any change to this
# file, the entrypoint, or the compose file (docs/adr/0002-in-place-self-update.md).
COPY docker/image-rev /etc/isopod-image-rev

# Entrypoint for Docker-in-Docker isolation
COPY docker/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

# Metadata for CasaOS
LABEL com.casaos.app.name="Isopod"
LABEL com.casaos.app.icon="https://raw.githubusercontent.com/Isopod-Project/Isopod/main/assets/logo.png"
LABEL icon="https://raw.githubusercontent.com/Isopod-Project/Isopod/main/assets/logo.png"
LABEL name="Isopod"
LABEL title="Isopod"

EXPOSE 8000

# Isopod can take minutes to start: the Docker inside it, or a new version's first start
HEALTHCHECK --interval=30s --timeout=10s --start-period=5m --retries=3 \
    CMD ["curl", "--noproxy", "*", "-fsS", "-o", "/dev/null", "http://127.0.0.1:8000/api/health"]

ENV SERVERS_DIR=/servers

ENTRYPOINT ["/entrypoint.sh"]
# Open consoles in browsers would otherwise keep it from ending when the container is stopped
CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000", "--timeout-graceful-shutdown", "2"]


