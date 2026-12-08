#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
die() { printf 'ChordLab: %s\n' "$*" >&2; exit 1; }

compose() {
  local args=(-f "$ROOT/docker-compose.yml")
  if [[ "${CHORDLAB_POSTGRES:-0}" = 1 ]]; then
    args+=(-f "$ROOT/deployment/postgres.compose.yml")
  fi
  docker compose "${args[@]}" "$@"
}

ready() {
  command -v docker >/dev/null || die "Install Docker Engine and the Compose plugin on this host"
  docker compose version >/dev/null || die "Docker Compose v2 or newer is required"
  [[ -r .env ]] || die "Run scripts/setup.sh with the intended origin"
}
