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
# Downloads match the build arch (x86_64 or aarch64) so arm64 hosts like Apple Silicon don't need emulation.
# Keep DOCKER_CLI_VERSION current: older static CLIs are built with Go releases that have known CVEs.
# apt-get upgrade pulls Debian security fixes the python base image hasn't picked up yet.
ARG DOCKER_CLI_VERSION=29.10.2
RUN ARCH="$(uname -m)" && \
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
    curl -fsSL "https://download.docker.com/linux/static/stable/${ARCH}/docker-${DOCKER_CLI_VERSION}.tgz" | tar -xz -C /tmp && \
    mv /tmp/docker/docker /usr/local/bin/docker && \
    rm -rf /tmp/docker

COPY --from=compose-builder /docker-compose /usr/lib/docker/cli-plugins/docker-compose


COPY backend/requirements.txt ./
# The app never runs pip; removing it and setuptools/wheel drops the outdated libraries
# they vendor from the image.
RUN pip install --no-cache-dir -r requirements.txt && \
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
ENV SERVERS_DIR=/servers

ENTRYPOINT ["/entrypoint.sh"]
CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]


