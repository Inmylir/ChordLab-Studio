import pytest
import retire_storage as task


def test_allowlist(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for folder in [*task.STALE[:3], task.KEEP, "other-project", "20261223T000000Z"]:
        item = task.BACKUPS / folder
        item.mkdir(parents=True)
        (item / "storage.tgz").write_text("fixture")
        (item / "SHA256SUMS").write_text("bad archive")
    (task.BACKUPS / task.STALE[0] / "more").touch()
    for name in task.ARCHIVES:
        task.Path(name).write_text("different content")
    files = task.stale_files()
    assert [folder.name for folder, _ in files] == task.STALE[1:3]
    with pytest.raises(RuntimeError, match="Checksum"):
        task.check_store(task.BACKUPS / task.KEEP)
    assert task.OLD_TAG.fullmatch("chordlab-web:v0.2.14")
    assert not any(task.OLD_TAG.fullmatch("chordlab-backend:" + name)
                   for name in ("v0.2.15", "v0.2.16", "v0.2.17", "v0.2.11-alias"))


def test_cache_guards(monkeypatch):
    def row(**fields):
        return dict(dict(Description="[api 7/8] COPY backend/app /srv/backend/app",
                         Reclaimable=True, Size="1000", Type="regular", Mutable=False, Shared=False), **fields)
    rows = {str(i) * 25: record for i, record in enumerate([
        row(), row(Shared=True), row(Mutable=True), row(Type="internal"),
        row(Reclaimable=False), row(Description="[worker 4/5] RUN npm run build")])}
    assert task.project_records(rows) == {"0" * 25}
    monkeypatch.setattr(task, "cache_rows", lambda *args: rows)
    monkeypatch.setattr(task, "run", lambda *args: pytest.fail("prune must not run"))
    with pytest.raises(RuntimeError, match="ignored"):
        task.clean_cache(True)


def test_images(monkeypatch):
    removed = []
    def docker(*args):
        if args[1:3] == ("image", "ls"):
            return "\n".join(["chordlab-web:v0.2.14", "chordlab-web:v0.2.15", "unrelated:local",
                              "chordlab-backend:v0.2.9", "chordlab-backend:local"])
        if args[1:3] == ("image", "inspect"):
            return args[-1].replace(":local", ":v0.2.15")
        if args[1] == "ps":
            return "stopped"
        if args[1] == "inspect":
            return "chordlab-backend:v0.2.9"
        assert args[1:4] == ("image", "rm", "--no-prune")
        removed.append(args[-1])
    monkeypatch.setattr(task, "run", docker)
    task.images(False)
    assert removed == []
    task.images(True)
    assert removed == ["chordlab-web:v0.2.14"]


def test_verified_release_required(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from test_live_snapshot import fixture
    from live_snapshot import stream_backup
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(task, "preflight", lambda: {"api": "healthy"})
    monkeypatch.setattr(task, "images", lambda apply: None)
    monkeypatch.setattr(task, "clean_cache", lambda apply: None)
    monkeypatch.setattr(task, "run", lambda *args: "")
    root = tmp_path / "data"
    fixture(root)
    stamp = "20261222T131554Z"
    for name in [task.KEEP, stamp, task.STALE[0]]:
        folder = task.BACKUPS / name
        folder.mkdir(parents=True)
        with (folder / "storage.tgz").open("wb") as out:
            stream_backup(root, out)
        sha = task.digest(folder / "storage.tgz")
        (folder / "SHA256SUMS").write_text(sha + "  storage.tgz\n")
    current = task.BACKUPS / stamp
    cms = current / "chordlab-recovery.cms"
    cms.write_bytes(b"encrypted")
    args = SimpleNamespace(stamp=stamp, verified_sha="0"*64, cms_sha=task.digest(cms), apply=True)
    with pytest.raises(RuntimeError, match="Cloud backup differs"):
        task.retire(args)
    args.verified_sha = task.digest(current / "storage.tgz")
    args.apply = False
    task.retire(args)
    assert current.exists() and (task.BACKUPS / task.STALE[0]).exists()
    args.apply = True
    task.retire(args)
    assert not current.exists() and not (task.BACKUPS / task.STALE[0]).exists()
    assert (task.BACKUPS / task.KEEP / "storage.tgz").is_file()
    assert (root / "audio/a").read_bytes() == b"abc"


def test_cache_targeting(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    task.Path("checks").mkdir()
    task.Path("checks/guitar-180.flac").write_text("different recording")
    assert task.test_media_files() == []
    key = "x" * 25
    records = {key: dict(Description="mount / from exec pip install /tmp/requirements-runtime-model.txt",
                         Reclaimable=True, Size="1.023GB", Type="regular", Mutable=False, Shared=False),
               "z" * 25: dict(Description="other", Reclaimable=True, Size="32.5kB",
                             Type="regular", Mutable=False, Shared=False)}
    def docker(*args):
        assert args[:2] == ("docker", "buildx")
        if args[-1] == "id=chordlabnosuchcacheentry":
            return ""
        if args[-1].startswith("id~="):
            assert args[-1] == "id~=^(" + key + ")$"
            if args[2] == "prune":
                del records[key]
                return "Total: 1.023GB"
            return task.json.dumps(dict(records[key], ID=key))
        assert args[2] == "du"
        return "\n".join(task.json.dumps(dict(row, ID=k)) for k, row in records.items())
    monkeypatch.setattr(task, "run", docker)
    task.clean_cache(True)
    assert list(records) == ["z" * 25]


def test_only_known_npm_ancestry(monkeypatch):
    stages = ("COPY frontend/package.json frontend/package-lock.json ./", "npm ci --no-audit --no-fund",
              "COPY frontend/index.html frontend/vite.config.js ./", "COPY frontend/src ./src",
              "mount / from exec /bin/sh -c npm run build")
    rows = {str(i)*25: dict(Description=stage, Mutable=i == 4, Shared=False,
                            Parents=[str(i-1)*25] if i else [], Type="regular", Reclaimable=True)
            for i, stage in enumerate(stages)}
    keys = set(rows)
    rows["x"*25] = dict(rows["4"*25], Parents=[])
    assert task.project_records(rows) == keys
    rows["4"*25]["Reclaimable"] = False
    assert "4"*25 not in task.project_records(rows)
    monkeypatch.setattr(task, "cache_rows", lambda *args: {} if args else rows)
    monkeypatch.setattr(task, "run", lambda *args: pytest.fail("in-use descendant"))
    task.clean_cache(True)
