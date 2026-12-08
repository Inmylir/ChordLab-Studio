#!/usr/bin/env bash
source "$(dirname -- "$0")/common.sh"
ready
umask 077
mkdir -p backups
tag="$(date -u '+%Y%m%dT%H%M%SZ')"
destination="$ROOT/backups/$tag"
[[ ! -e "$destination" ]] || die "Backup directory for this instant exists"
mkdir "$destination"
# Quiesce only this Compose project's writers for an atomic DB/files snapshot.
resume() { compose up -d api worker web >/dev/null; }
trap resume EXIT
compose stop web api worker >/dev/null
if [[ "${CHORDLAB_POSTGRES:-0}" = 1 ]]; then
  compose exec -T postgres pg_dump -Fc -U chordlab chordlab > "$destination/postgres.dump"
fi
compose run --rm --no-deps -T worker tar -C /data --exclude=./inference --exclude=./models/numba -czf - . > "$destination/storage.tgz"
(cd "$destination" && sha256sum -- * > SHA256SUMS)
printf 'Backup saved to %s\n' "$destination"
