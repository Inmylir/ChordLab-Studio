from contextlib import closing
import hashlib
import sqlite3
import pytest

from live_snapshot import stream_backup, verify


def fixture(root):
    for name in ("audio", "inference", "models/numba"):
        (root / name).mkdir(parents=True)
    (root / "audio/a").write_bytes(b"abc")
    (root / "audio/b").write_bytes(b"abc")
    h = hashlib.sha256(b"abc").hexdigest()
    with closing(sqlite3.connect(root / "chordlab.db")) as db:
        db.executescript("""
        create table audio_files(id, size, sha256);
        create table analysis_jobs(state);
        create table video_imports(id, state, audio_id, expired);
        insert into video_imports values('v','ready','b',0),('v2','ready','c',1);
        """)
        db.executemany("insert into audio_files values(?,?,?)", [
            ('a', 3, h), ('b', 3, hashlib.sha256(('video:v:' + h).encode()).hexdigest()),
            ('c', 3, h)])
        db.commit()


def test_live(tmp_path):
    root, output = tmp_path / "data", tmp_path / "storage.tgz"
    fixture(root)
    with output.open("wb") as file:
        stream_backup(root, file)
    verify(output)
    output.write_bytes(output.read_bytes()[:-12])
    with pytest.raises(EOFError):
        verify(output)
    (root / "audio/a").write_bytes(b"bad")
    with output.open("wb") as file:
        stream_backup(root, file)
    with pytest.raises(RuntimeError, match="Audio integrity"):
        verify(output)
    with closing(sqlite3.connect(root / "chordlab.db")) as db:
        db.execute("insert into analysis_jobs values ('running')")
        db.commit()
    with output.open("wb") as file, pytest.raises(RuntimeError, match="Active jobs"):
        stream_backup(root, file)
