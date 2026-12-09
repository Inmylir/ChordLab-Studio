#!/usr/bin/env bash
source "$(dirname -- "$0")/common.sh"
ready
[[ $# -eq 2 && "$1" = --replace-chordlab-data ]] || die "Usage: bash scripts/restore.sh --replace-chordlab-data BACKUP_DIRECTORY"
backup="$(realpath -e -- "$2")"
[[ -r "$backup/storage.tgz" && -r "$backup/SHA256SUMS" ]] || die "Incomplete backup"
(cd "$backup" && sha256sum -c SHA256SUMS)
if [[ "${CHORDLAB_POSTGRES:-0}" = 1 ]]; then [[ -s "$backup/postgres.dump" ]] || die "Missing PostgreSQL dump"; fi
# Take a pre-restore snapshot and abort if it fails.
bash scripts/backup.sh
compose stop web api worker
compose run --rm --no-deps -T worker python -c '
import pathlib, shutil, sys, tarfile, tempfile
root = pathlib.Path("/data")
with tempfile.TemporaryDirectory(prefix="restore-", dir=root) as temp:
    temp = pathlib.Path(temp)
    with tarfile.open(fileobj=sys.stdin.buffer, mode="r|gz") as archive:
        for member in archive:
            path = (temp / member.name).resolve()
            if not path.is_relative_to(temp) or not (member.isfile() or member.isdir()):
                raise ValueError("Suspicious archive member")
            if member.isdir():
                path.mkdir(parents=True, exist_ok=True)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                with archive.extractfile(member) as source, path.open("xb") as destination:
                    shutil.copyfileobj(source, destination)
    database = temp / "chordlab.db"
    if database.is_file():
        import sqlite3
        with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as db:
            if db.execute("PRAGMA quick_check").fetchone() != ("ok",) or db.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError("SQLite backup failed integrity checks")
    for item in root.iterdir():
        if item != temp:
            if item.is_dir(): shutil.rmtree(item)
            else: item.unlink()
    for item in temp.iterdir():
        item.replace(root / item.name)
' < "$backup/storage.tgz"
if [[ "${CHORDLAB_POSTGRES:-0}" = 1 ]]; then
  compose exec -T postgres pg_restore --clean --if-exists --exit-on-error -U chordlab -d chordlab < "$backup/postgres.dump"
fi
compose up -d --wait --wait-timeout 180
bash scripts/healthcheck.sh
