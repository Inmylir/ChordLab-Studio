"""Online SQLite snapshot and offline consistency checks. Does not delete prior backups."""
import argparse
import gzip
import hashlib
import os
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def sha(stream):
    h = hashlib.sha256()
    for block in iter(lambda: stream.read(1024 * 1024), b""):
        h.update(block)
    return h.hexdigest()


def digest(path):
    with path.open("rb") as stream:
        return sha(stream)


def readonly(path):
    return closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True))


def stream_backup(root, out):
    def select(item):
        if item.name == "models/numba":
            return None
        require(item.isfile() or item.isdir(), "Unexpected special file")
        return item

    db = root / "chordlab.db"
    excluded = {db.name, "chordlab.db-wal", "chordlab.db-shm", "chordlab.db-journal", "inference"}
    with tempfile.TemporaryDirectory(dir=root / "inference") as temp:
        snapshot = Path(temp) / db.name
        with readonly(db) as source, closing(sqlite3.connect(snapshot)) as target:
            for table in ("analysis_jobs", "video_imports"):
                require(not source.execute(
                    "SELECT 1 FROM " + table + " WHERE state IN ('running','queued') LIMIT 1"
                ).fetchone(), "Active jobs. Retry later.")
            source.backup(target)
        with gzip.GzipFile(fileobj=out, mode="wb", compresslevel=3) as gz, tarfile.open(fileobj=gz, mode="w|") as archive:
            for item in root.iterdir():
                if item.name not in excluded:
                    archive.add(item, arcname=item.name, filter=select)
            archive.add(snapshot, arcname=db.name)


def verify(path):
    with gzip.open(path) as stream:
        while stream.read(1024 * 1024):
            pass
    with tempfile.TemporaryDirectory(dir=path.parent) as temp:
        db = Path(temp) / "chordlab.db"
        entries = {}
        with tarfile.open(path, mode="r|gz") as archive:
            for item in archive:
                name = PurePosixPath(item.name)
                require((item.isfile() or item.isdir()) and not name.is_absolute()
                        and ".." not in name.parts and str(name) == item.name
                        and item.name not in entries, "Unsafe archive")
                if item.isfile():
                    with archive.extractfile(item) as src:
                        if item.name == db.name:
                            with db.open("xb") as out:
                                shutil.copyfileobj(src, out)
                        else:
                            entries[item.name] = (item.size, sha(src))
        with readonly(db) as conn:
            require(conn.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "SQLite integrity")
            require(not conn.execute("PRAGMA foreign_key_check").fetchone(), "Foreign key failure")
            rows = conn.execute("""
                SELECT a.id,a.size,a.sha256,v.id,v.expired FROM audio_files a
                LEFT JOIN video_imports v ON a.id=v.audio_id
            """).fetchall()
            for key, size, expected, video, expired in rows:
                if expired:
                    continue
                length, actual = entries.get("audio/" + key, (-1, None))
                if video and actual:
                    actual = hashlib.sha256(f"video:{video}:{actual}".encode()).hexdigest()
                require((length, actual) == (size, expected), "Audio integrity failure")
            print("SQLite, references and audio OK. Audio records", len(rows))


def locked():
    import fcntl
    require(Path.cwd() == Path("/opt/chordlab") and Path("backups").is_dir()
            and not Path("backups").is_symlink(), "Unexpected directory")
    fd = os.open("backups/release.lock", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    return os.fdopen(fd, "w")


def create(cert):
    with locked(), tempfile.TemporaryDirectory(dir="backups", prefix=".pending-") as temp:
        require(shutil.disk_usage(".").free > 1024**3, "Insufficient free space")
        archive = Path(temp) / "storage.tgz"
        with archive.open("xb") as dest:
            subprocess.run(["docker", "compose", "exec", "-T", "api", "python", "-", "--stream"],
                           input=Path(__file__).read_bytes(), stdout=dest, check=True, timeout=600)
        verify(archive)
        (archive.parent / "SHA256SUMS").write_text(digest(archive) + "  storage.tgz\n")
        encrypted = archive.parent / "chordlab-recovery.cms"
        subprocess.run(["openssl", "cms", "-encrypt", "-binary", "-stream", "-aes-256-cbc",
                        "-in", archive, "-outform", "DER", "-out", encrypted, cert], check=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        final = Path("backups") / stamp
        require(not os.path.lexists(final), "Snapshot collision")
        final.mkdir(mode=0o700)
        for item in (archive, archive.parent / "SHA256SUMS", encrypted):
            item.rename(final / item.name)
        print("SNAPSHOT", final, "SHA256", digest(final / archive.name))
        print("DOWNLOAD", (final / encrypted.name).resolve(), "SHA256", digest(final / encrypted.name))


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--stream", action="store_true")
    group.add_argument("--verify", type=Path)
    group.add_argument("--encrypt-for", type=Path)
    args = parser.parse_args()
    if args.stream:
        require(os.getenv("DATABASE_URL", "") in ("", "sqlite:////data/chordlab.db")
                and os.getenv("CHORDLAB_DATA") == "/data", "Unexpected database")
        stream_backup(Path("/data"), sys.stdout.buffer)
    elif args.verify:
        verify(args.verify)
    else:
        create(args.encrypt_for)
