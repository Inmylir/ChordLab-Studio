#!/usr/bin/env bash
source "$(dirname -- "$0")/common.sh"
origin="${1:-}"
[[ "$origin" =~ ^https://[a-zA-Z0-9.-]+$ || "$origin" =~ ^http://127\.0\.0\.1:[0-9]+$ ]] ||
  die "Usage: bash scripts/setup.sh https://chord.example.com"
umask 077
mkdir -p secrets backups
if [[ ! -f .env ]]; then
  sed "s!^CHORDLAB_ORIGIN=.*!CHORDLAB_ORIGIN=$origin!" .env.example > .env.new
  mv -- .env.new .env
else
  grep -Fxq "CHORDLAB_ORIGIN=$origin" .env || die "Existing .env uses a different origin"
fi
ready
compose config --quiet
printf 'ChordLab configuration ready in %s\n' "$ROOT"
