#!/usr/bin/env bash
source "$(dirname -- "$0")/common.sh"
ready
port="$(sed -n 's/^CHORDLAB_HOST_PORT=//p' .env)"
port="${port:-8766}"
[[ "$port" =~ ^[0-9]+$ ]] || die "Invalid local port"
result="$(curl --fail --silent --show-error --max-time 12 "http://127.0.0.1:$port/api/v1/system/health")"
printf '%s\n' "$result"
grep -Eq '"worker"[[:space:]]*:[[:space:]]*"ready"' <<< "$result" || die "Worker is offline"
compose ps
