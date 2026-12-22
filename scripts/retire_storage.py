"""One-off v0.2.16 maintenance. Requires a separately downloaded and verified recovery release."""
import argparse
from collections import Counter
import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from live_snapshot import digest, locked, require, verify

BACKUPS = Path("backups")
KEEP = "20261210T142730Z"
STALE = """20261208T111946Z 20261208T112320Z 20261208T153531Z
20261209T033435Z 20261209T050254Z 20261209T110810Z 20261209T115525Z
20261210T041742Z 20261210T104021Z 20261210T130647Z 20261210T132045Z""".split()
ARCHIVES = {
    "chordlab-smoke.tar.gz": "71d228b2d21005629607733b8da973d9fedefaaa9ceec948ceb3218bb4c72a10",
    "chordlab-deploy.tar.gz": "2a78507ee399fa5bf92845543f8b20303589a57878fbbd4e9c40c19afa72a6b1",
    "chordlab-v0.1.3-patch.tar.gz": "99630ac7c20fad116f8774ae57cd11e96ed9ea5df7a948217d9c850a0a6bf001",
}
RETIRED_PACKAGES = {
    "0c5dd5aff8734c6c4854d1dfda95096f601b3b3e1a77cf84686cab2f059fde57",
    "0d90c6f0f118d3d262d9edffe6c5407f805ffe178036f29d9e1ef745fe2b1135",
    "23e9d3fc353e752bcc52c8412bc73be77e235e3ded3e7c5e5250cd1a70d938d1",
    "2a78507ee399fa5bf92845543f8b20303589a57878fbbd4e9c40c19afa72a6b1",
    "394c9969915e1ab39b8cdf3d88a16e460ee6d927e11b223c0726569394fe5ba3",
    "4f1c9aee599f0d25bfd8bd7e094d5aac29756d5f275d1703c644caa39ded82ec",
    "5ea713e986fbb5859406f15ae4daa9c01da704e64d41df73f1d4516e9bf06b3b",
    "6493a324def2d22ccfa300e676d3619fbe47039f1f5d39e904937d814c590265",
    "71d228b2d21005629607733b8da973d9fedefaaa9ceec948ceb3218bb4c72a10",
    "751198d0e6563824e9b2bf0e3650cc7e1271b54ba269ba2f74c75a0a86f076ae",
    "76d0aaa5e22fa79c3ec5a7aa24ed1c6d58374e92a1f13607c01e130b1ff5e91e",
    "76dd1867fee90c6623d828d5e82bf8ccd2d707e7a40c9a192cdda9ea3027a656",
    "7bc870054dfde0ec5119d1173274fd80bb7069a2a87b13a454c9b1c53e50003a",
    "7be59ccaed13d3f21072d12e124b79e7386ff8a2530c74508350fa7926d3c573",
    "8712364325e54a52af36b9c1b7d7d2e95ec31e767c2c3adfa59bec3d1c8b3f15",
    "92d16f30c88d540f65be06897b312c8c80cbbdd426a3bfddd42e87740782c5b4",
    "94218ba9ba3476f453dc5e84ce216a0d028133d9813280297fb05a2d3f46cde4",
    "99630ac7c20fad116f8774ae57cd11e96ed9ea5df7a948217d9c850a0a6bf001",
    "aba95c2b8e52774b622c4424bdc89a993fe6f01ffd45874465eb55a484441286",
    "b0586cf1181f286759a73af1c9becdeca67c8fe6e877e5e69ff9dc2c4fbedfc3",
    "b8b87971517b7fb0b62a25fcf3756261790a22bc4289aa2cf32e56faa7255119",
    "ddecdd3cf6c020e7ae742fc25725ec4afea3ea5bd6c39a52d855c7a430ad3281",
    "e548e4558a70568304c6902c62ed7b8e996a39db154a81467e13a9ccf749efe3",
    "f03de36fbd0e08da7adcefd1a0f5ee256b6b124195427313705e5080a87140f5",
    "f2ed4c36acab6f82fab95cb51cc8424855ef2ca9f47804034ebdd1c6f934f270",
    "f823d9560fc5d15f4fe2ed6f5e7f425d9caad7560256f109d5c19633e67ba3eb",
    "fff862fe52e6fac15de5dd1b30fd58094d8238249896fd7fa8ebecbc82046c76",
}
OLD_TAG = re.compile(r"chordlab-(backend|web):(v0\.2\.(9|11|12|13|14)|local|rollback-0\.1\.[235])"
                     r"|chordlab-web:(ncm-upload-j7Y6Df|previous-public-workspace-lFk0ny|previous-author-credit-yNaLRT)")


def run(*args):
    return subprocess.check_output(args, text=True, timeout=150).strip()


def regular(p):
    return p.is_file() and not p.is_symlink() and not os.path.ismount(p)


def directory(p):
    return p.is_dir() and not p.is_symlink() and not os.path.ismount(p)


def check_store(folder, expected=None):
    require(directory(folder), "Unsafe snapshot directory")
    archive, sums = folder / "storage.tgz", folder / "SHA256SUMS"
    require(regular(archive), "Incomplete snapshot")
    if not expected and not os.path.lexists(sums):
        verify(archive)
        print("Legacy snapshot read and verified", folder)
        return
    require(regular(sums), "Checksum unavailable")
    fingerprint = digest(archive)
    require(sums.read_text().split() == [fingerprint, "storage.tgz"], "Checksum mismatch")
    if expected:
        require(fingerprint == expected, "Cloud backup differs")
        verify(archive)
    print("Verified", folder)


def preflight():
    require("CHORDLAB_TAG=v0.2.16" in Path(".env").read_text().splitlines(), "Version mismatch")
    ids = {}
    for service in ("api", "worker", "web", "media-fetch", "media-relay", "cloudflared"):
        instance = run("docker", "compose", "--profile", "tunnel", "ps", "-q", service)
        require(re.fullmatch("[a-f0-9]{12,64}", instance), "Missing " + service)
        state = run("docker", "inspect", "-f",
                    "{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{end}} {{.Config.Image}}",
                    instance).split()
        require(state[0] == "running", "Not running " + service)
        if service in ("api", "worker", "web"):
            repo = "chordlab-web" if service == "web" else "chordlab-backend"
            require(state[1:] == ["healthy", repo + ":v0.2.16"], "Unexpected service " + service)
        ids[service] = instance
    active = (BACKUPS / "engines-v0216-active").read_text().strip()
    require(re.fullmatch(r"backups/engines-v0216-[a-zA-Z0-9]{6}", active), "Rollback pointer")
    path = Path(active)
    require(directory(path) and directory(path / "previous"), "Rollback missing")
    manifest = (path / "old.sha256").read_text().splitlines()
    require(len(manifest) >= 9, "Rollback manifest")
    for line in manifest:
        expected, name = line.split()
        require(name.startswith(("backend/", "frontend/")) and ".." not in name, "Rollback path")
        data = (path / "previous" / name).read_bytes().replace(b"\r", b"")
        require(hashlib.sha256(data).hexdigest() == expected, "Rollback content mismatch")
    return ids


def stale_files():
    files = []
    for name in STALE:
        folder = BACKUPS / name
        if not directory(folder):
            continue
        children = list(folder.iterdir())
        if {p.name for p in children} in ({"storage.tgz", "SHA256SUMS"}, {"storage.tgz"}) and all(
                regular(p) for p in children):
            files.append((folder, children))
    for name, expected in ARCHIVES.items():
        path = Path(name)
        if regular(path) and digest(path) == expected:
            files.append((None, [path]))
    checks = Path("checks")
    if directory(checks):
        for path in checks.iterdir():
            if (regular(path) and path.name.endswith((".tar.gz", ".tgz"))
                    and path.stat().st_size <= 30 * 1024**2 and digest(path) in RETIRED_PACKAGES):
                files.append((None, [path]))
    return files



def previous_releases(apply):
    # Only the reviewed release staging directories, never current/previous engine files.
    for name in ("samples-v0213-a6bAxh", "barres-v0214-UZQDJu",
                 "studio-v0215-5pJEkL", "studio-v0215-vQKis1"):
        path = BACKUPS / name
        if not directory(path):
            continue
        entries = list(path.rglob("*"))
        if not all(regular(p) or directory(p) for p in entries):
            continue
        allowed = {"old.sha256", "new.sha256", "previous", "next", "source.tar.gz", "tagged", "active"}
        if not all(p.name in allowed for p in path.iterdir()):
            continue
        if not all(regular(path / sub) for sub in ("old.sha256", "new.sha256")):
            continue
        if apply:
            for entry in sorted(entries, key=lambda p: len(p.parts), reverse=True):
                if regular(entry):
                    entry.unlink()
                elif directory(entry):
                    entry.rmdir()
            path.rmdir()
            link = BACKUPS / (name.rsplit("-", 1)[0] + "-active")
            if regular(link) and link.read_text().strip() == path.as_posix():
                link.unlink()
        print("Retired release staging", name, "applied", apply)



def images(apply):
    reserved = set()
    for repo in ("chordlab-backend", "chordlab-web"):
        for tag in ("v0.2.15", "v0.2.16"):
            reserved.add(run("docker", "image", "inspect", "-f", "{{.Id}}", repo + ":" + tag))
    containers = run("docker", "ps", "-aq").split()
    require(containers, "Missing containers")
    reserved.update(run("docker", "inspect", "-f", "{{.Image}}", *containers).split())
    tags = run("docker", "image", "ls", "--format", "{{.Repository}}:{{.Tag}}").split()
    removed = 0
    for tag in tags:
        if not OLD_TAG.fullmatch(tag):
            continue
        image = run("docker", "image", "inspect", "-f", "{{.Id}}", tag)
        if image in reserved:
            print("Referenced, kept", tag)
            continue
        if apply:
            require(image == run("docker", "image", "inspect", "-f", "{{.Id}}", tag), "Image changed")
            run("docker", "image", "rm", "--no-prune", tag)
        removed += 1
    print("Retired image tags", removed, "applied", apply)


def cache_rows(*filters):
    data = run("docker", "buildx", "du", "--builder", "default", "--format", "{{json .}}", *filters)
    if data in ("", "[]") or re.fullmatch(r"Total:\s+0B", data):
        return {}
    return {entry["ID"]: entry for entry in map(json.loads, data.splitlines())}


def project_records(rows):
    markers = (
        "COPY backend/app /srv/backend/app",
        "COPY backend/requirements.txt backend/requirements-runtime-model.txt /tmp/",
        "COPY model-configs /srv/model-configs",
        "COPY model-configs/btc-large.",
        "COPY backend/app/media_fetch.py /srv/backend/app/",
        "COPY backend/app/__init__.py backend/app/media_policy.py",
        "COPY backend/requirements-media.txt /tmp/requirements-media.txt",
        "groupadd --gid 10001 studio", "/tmp/requirements-runtime-model.txt",
        "CHORDLAB_WITH_DEMUCS",
    )
    known = set()
    npm_outputs = set()
    for key, row in rows.items():
        desc = " ".join(row["Description"].split())
        if any(signal in desc for signal in markers) or re.search(
                r"\[(?:web |web:)[^]]*] (?:COPY frontend/|COPY deployment/nginx/default.conf |"
                r"RUN npm ci --no-audit --no-fund|RUN npm run build|COPY .* /src/dist /usr/share/nginx/html)", desc):
            known.add(key)
    # Generic Node commands must have the corresponding ChordLab input layers.
    for _ in range(5):
        for key, row in rows.items():
            desc = row["Description"]
            parents = row.get("Parents") or []
            if ("COPY frontend/index.html frontend/vite.config.js ./" in desc and
                    any("COPY frontend/package.json frontend/package-lock.json ./" in rows.get(grand, {}).get(
                        "Description", "") for parent in parents for grand in rows.get(parent, {}).get("Parents") or [])):
                known.add(key)
                for parent in parents:
                    if "npm ci --no-audit --no-fund" in rows.get(parent, {}).get("Description", ""):
                        known.add(parent)
                        for grand in rows[parent].get("Parents") or []:
                            if "COPY frontend/package.json frontend/package-lock.json ./" in rows.get(grand, {}).get("Description", ""):
                                known.add(grand)
            if ("npm run build" in desc and any(
                    p in known and "COPY frontend/src ./src" in rows[p]["Description"] for p in parents)):
                npm_outputs.add(key)
            if (any(parent in known for parent in parents) and any(x in desc for x in (
                    "COPY frontend/src ./src", "npm run build", "pip install --no-cache-dir -r /tmp/requirements-media.txt",
                    "RUN install -d -o 10002 -g 10002 /scratch"))):
                known.add(key)
    return {key for key in known if re.fullmatch("[a-z0-9]{20,40}", key)
            and rows[key]["Type"] == "regular" and rows[key]["Reclaimable"] is True
            and (rows[key]["Mutable"] is False or key in npm_outputs) and rows[key]["Shared"] is False}


def clean_cache(apply):
    rows = cache_rows()
    keys = project_records(rows)
    print("Project cache records", len(keys), "of", len(rows))
    other = Counter()
    for key, row in rows.items():
        if key not in keys and row["Reclaimable"] and not row["Shared"]:
            desc = row["Description"]
            label = next((s for s in ("npm", "ffmpeg", "pip install", "torch", "COPY backend/", "model-configs",
                                       "apt-get", "demucs", "node", "python", "nginx") if s in desc), "unknown")
            other[(row["Type"], label, row["Mutable"])] += 1
    print("Other cache groups", dict(other))
    if not apply or not keys:
        return
    # Only remove leaves of the audited dependency graph. A shared, unknown or
    # busy child pins all of its ancestors, even if Buildx reports them unused.
    require(not cache_rows("--filter", "id=chordlabnosuchcacheentry"), "Cache filter ignored")
    original = set(keys)
    for _ in range(12):
        parents = {key for row in rows.values() for key in row.get("Parents") or []}
        leaves = keys - parents
        if not leaves:
            break
        filters = ["--filter", "id~=^(" + "|".join(sorted(leaves)) + ")$"]
        selected = cache_rows(*filters)
        require(set(selected) == leaves and all(
            x["Shared"] is False and x["Reclaimable"] is True and x["Type"] == "regular"
            and x["Mutable"] == rows[key]["Mutable"] and x["Description"] == rows[key]["Description"]
            for key, x in selected.items()), "Unexpected cache selection")
        report = run("docker", "buildx", "prune", "--builder", "default", "--force", *filters)
        print("Cache result", len(leaves), report.splitlines()[-1] if report else "empty")
        rows = cache_rows()
        if leaves.issubset(rows):
            print("Docker retained the selected records")
            break
        keys = {key for key in original if key in rows and not rows[key]["Shared"]
                and rows[key]["Reclaimable"] and rows[key]["Type"] == "regular"}
    print("Removed", len(original - set(rows)), "retained", len(original & set(rows)))
    if original & set(rows):
        print("Remaining dependents", Counter(
            (row["Type"], row["Shared"], row["Reclaimable"])
            for row in rows.values() if original.intersection(row.get("Parents") or [])))


def retire(args):
    require(re.fullmatch(r"20\d{6}T\d{6}Z", args.stamp) and args.stamp > KEEP, "Wrong timestamp")
    require(all(re.fullmatch("[0-9a-f]{64}", value) for value in (args.verified_sha, args.cms_sha)),
            "Missing verified digests")
    ids = preflight()
    before = shutil.disk_usage(".").free
    latest = BACKUPS / args.stamp
    check_store(latest, args.verified_sha)
    check_store(BACKUPS / KEEP)
    cms = latest / "chordlab-recovery.cms"
    if os.path.lexists(cms):
        require(regular(cms) and digest(cms) == args.cms_sha, "Encrypted file changed")
    require({p.name for p in latest.iterdir()} <= {"storage.tgz", "SHA256SUMS", "chordlab-recovery.cms"},
            "New files in transfer directory")
    print("Current and rollback files verified")
    items = stale_files()
    print("Old snapshots", sum(folder is not None for folder, _ in items),
          "identified files in bytes", sum(p.stat().st_size for _, files in items for p in files))
    images(args.apply)
    previous_releases(args.apply)
    if args.apply:
        for folder, files in items:
            if folder:
                require(directory(folder) and set(folder.iterdir()) == set(files), "Snapshot changed")
            for path in files:
                require(regular(path), "File changed")
                path.unlink()
            if folder:
                folder.rmdir()
        if cms.exists():
            cms.unlink()
        # This directory staged the off-site backup. Keep the prior local recovery point.
        if args.stamp == "20261222T131554Z" and digest(latest / "storage.tgz") == args.verified_sha:
            (latest / "storage.tgz").unlink()
            (latest / "SHA256SUMS").unlink()
            latest.rmdir()
    try:
        clean_cache(args.apply)
    except (RuntimeError, KeyError, TypeError, ValueError, subprocess.SubprocessError) as err:
        print("Cache cleanup incomplete", type(err).__name__)
    require(ids == preflight(), "Container identity changed")
    print("Current containers unchanged. Free space delta in bytes", shutil.disk_usage(".").free - before)
    print(run("df", "-h", "."))
    print(run("du", "-sh", "backups"))
    print("Retained snapshots", sorted(p.name for p in BACKUPS.iterdir() if re.fullmatch(r"20\d{6}T\d{6}Z", p.name)))
    if directory(Path("checks")):
        print("Remaining old packages", [(p.name, p.stat().st_size) for p in Path("checks").iterdir()
              if regular(p) and p.stat().st_size > 1000000 and re.fullmatch(r"[a-zA-Z0-9_.-]+", p.name)][:15])
    print(run("docker", "system", "df"))
    print(run("curl", "-fsS", "--max-time", "10", "http://127.0.0.1:8766/api/v1/system/health"))
    print("Maintenance OK" if args.apply else "Preview only")


# Audited load tests and playback fixtures, not application storage.
FIXTURES = {
    "chordlab-video-check.mp4": 48230375, "guitar-180.flac": 6192478,
    "guitar-180.mp4": 6467553, "guitarset.wav": 2822444,
    "guitar-1800.flac": 61885935, "guitar-300.flac": 10302441,
}


def test_media_files():
    base = Path("checks")
    if not directory(base):
        return []
    return [base / name for name, size in FIXTURES.items()
            if regular(base / name) and (base / name).stat().st_size == size]


def cache_only(apply):
    ids = preflight()
    before = shutil.disk_usage(".").free
    try:
        samples = test_media_files()
        print("Temporary test media", len(samples), "apply", apply)
        if apply:
            for sample in samples:
                sample.unlink()
        clean_cache(apply)
    finally:
        require(ids == preflight(), "Container identity changed")
        print("Unchanged services", len(ids), "free space delta in bytes", shutil.disk_usage(".").free - before)
        print(run("df", "-h", "."))
        print(run("du", "-sh", "backups", "checks"))
        print(run("docker", "system", "df"))
        print(run("curl", "-fsS", "--max-time", "10", "http://127.0.0.1:8766/api/v1/system/health"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--cache-only", action="store_true")
    parser.add_argument("stamp", nargs="?")
    parser.add_argument("verified_sha", nargs="?")
    parser.add_argument("cms_sha", nargs="?")
    parser.add_argument("--apply", action="store_true")
    with locked():
        args = parser.parse_args()
        if args.cache_only:
            cache_only(args.apply)
        elif args.stamp and args.verified_sha and args.cms_sha:
            retire(args)
        else:
            parser.error("Specify --cache-only or all three verified snapshot values")
