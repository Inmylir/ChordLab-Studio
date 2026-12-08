#!/usr/bin/env bash
set -euo pipefail
. /etc/os-release
printf '%s (%s)\n' "$PRETTY_NAME" "$(uname -m)"
nproc
free -m
swapon --show
df -h /opt
if command -v lspci >/dev/null; then lspci | grep -Ei 'VGA|3D controller' || true; fi
command -v docker git curl cloudflared || true
docker version --format '{{.Server.Version}}'
docker compose version
ss -lntup
docker ps --format '{{.Names}} {{.Status}} {{.Ports}}'
curl -fIsS --max-time 8 https://github.com/ >/dev/null
