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
compose run --rm --no-deps -T worker python -c '
from pathlib import Path
import sqlite3
import sys
import tarfile
import tempfile

root = Path("/data")
database = root / "chordlab.db"
excluded = {"chordlab.db", "chordlab.db-shm", "chordlab.db-wal", "inference"}
def select(entry):
    if entry.name == "models/numba":
        return None
    if not (entry.isfile() or entry.isdir()):
        raise ValueError("Unsupported item in ChordLab storage: " + entry.name)
    return entry
with tempfile.TemporaryDirectory(prefix="backup-", dir=root / "inference") as work:
    snapshot = Path(work) / database.name
    if database.is_file():
        source = sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)
        target = sqlite3.connect(snapshot)
        try:
            source.backup(target)
        finally:
            target.close()
            source.close()
    with tarfile.open(fileobj=sys.stdout.buffer, mode="w|gz") as output:
        for item in root.iterdir():
            if item.name not in excluded:
                output.add(item, arcname=item.name, filter=select)
        if snapshot.is_file():
            output.add(snapshot, arcname=database.name, filter=select)
' > "$destination/storage.tgz.part"
mv -- "$destination/storage.tgz.part" "$destination/storage.tgz"
(cd "$destination" && sha256sum -- * > SHA256SUMS)
printf 'Backup saved to %s\n' "$destination"
