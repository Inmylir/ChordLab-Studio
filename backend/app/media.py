"""Durable URL import queue, temporary media quota, and public track metadata."""
import base64
from hashlib import sha256
import json
import logging
import os
from pathlib import Path
import secrets
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from .db import (Audio, DEFAULT_MAX_SECONDS, Job, MB, MediaImport, PublishedReport, PublishedTrack,
                 ROOT, Setting, engine, limit_value, lock_owner, low_disk, uid)
from .media_policy import AUDIO_LIMIT, RESERVE_BYTES, RETENTION_SECONDS, clean_title

LOG = logging.getLogger(__name__)
ACTIVE_IMPORT = ("queued", "fetching", "cancelling")
ACTIVE_JOB = ("queued", "running")
ERRORS = {"VIDEO_TOO_LONG", "VIDEO_LIVE_UNSUPPORTED", "VIDEO_UNAVAILABLE", "VIDEO_DECODE_FAILED",
          "VIDEO_NO_AUDIO", "VIDEO_EXTRACTOR_BUSY", "VIDEO_TOO_LARGE", "VIDEO_TIMEOUT", "VIDEO_REDIRECT_UNSUPPORTED",
          "VIDEO_PROVIDER_RATE_LIMIT", "VIDEO_PROVIDER_BLOCKED", "VIDEO_LOGIN_REQUIRED"}
MEDIA_LOCK = "video_import_lock"


class MediaError(Exception):
    pass


class RedirectDenied(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        return None


def fetch_endpoint():
    return os.getenv("CHORDLAB_FETCH_URL", "").rstrip("/")


def publish_report(db, job, source=None, *, detailed=True):
    if db.get(PublishedTrack, job.id) is None:
        if source is None:
            source = db.scalar(select(MediaImport).where(MediaImport.audio_id == job.audio_id).limit(1))
        db.add(PublishedTrack(job_id=job.id, title=clean_title(Path(job.filename).stem, "Music"),
                              provider=source.provider if source else "upload", url=source.url if source else None))
        db.flush()
    if detailed and db.get(PublishedReport, job.id) is None:
        db.add(PublishedReport(job_id=job.id))


def quota_bytes(db):
    default = max(0, int(os.getenv("CHORDLAB_VIDEO_STORAGE_MB", "512"))) * MB
    return limit_value(db, "video_storage_bytes", default)


def media_lock(db):
    db.execute(update(Setting).where(Setting.name == MEDIA_LOCK).values(value=1))


def paths(audio_id):
    return (ROOT / "audio" / audio_id, ROOT / "playback" / f"{audio_id}.m4a")


def cached_paths(db, audio_id):
    yield from paths(audio_id)
    for identifier in db.scalars(select(Job.id).where(Job.audio_id == audio_id)):
        yield from (ROOT / "stems").glob(identifier + "-*.m4a")


def storage_used(db):
    size = db.scalar(select(func.count()).select_from(MediaImport).where(MediaImport.state.in_(ACTIVE_IMPORT))) * RESERVE_BYTES
    for audio in db.scalars(select(MediaImport.audio_id).where(MediaImport.audio_id.is_not(None), MediaImport.expired.is_(False))):
        for path in cached_paths(db, audio):
            try:
                size += path.stat().st_size
            except FileNotFoundError:
                pass
    return size


def claim_import():
    if not fetch_endpoint():
        return None
    now, token = time.time(), secrets.token_hex(16)
    with Session(engine) as db:
        media_lock(db)
        db.execute(update(MediaImport).where(MediaImport.state == "cancelling", MediaImport.updated < now - 255)
                   .values(state="cancelled", updated=now))
        stale = (MediaImport.state == "fetching") & (MediaImport.updated < now - 60)
        db.execute(update(MediaImport).where(stale, MediaImport.attempt >= 2)
                   .values(state="failed", updated=now, lease=None, error="VIDEO_INTERRUPTED"))
        db.execute(update(MediaImport).where(stale, MediaImport.attempt < 2)
                   .values(state="queued", updated=now, lease=None))
        if storage_used(db) > quota_bytes(db):
            db.commit()
            return None
        query = select(MediaImport.id).where(MediaImport.state == "queued").order_by(MediaImport.created).limit(1)
        if low_disk():
            db.execute(update(MediaImport).where(MediaImport.id == query.scalar_subquery())
                       .values(state="failed", updated=now, error="DISK_LOW"))
            db.commit()
            return None
        task = db.execute(update(MediaImport).where(MediaImport.id == query.scalar_subquery())
                          .values(state="fetching", lease=token, updated=now, attempt=MediaImport.attempt + 1)
                          .returning(MediaImport.id)).scalar_one_or_none()
        db.commit()
    return (task, token) if task else None


def refresh_import(identifier, token, **changes):
    with Session(engine) as db:
        result = db.execute(update(MediaImport).where(
            MediaImport.id == identifier, MediaImport.lease == token, MediaImport.state == "fetching",
        ).values(updated=time.time(), **changes).returning(MediaImport.id)).scalar_one_or_none()
        db.commit()
    return result is not None


def receive(url, limit, output):
    payload = json.dumps({"url": url, "max_seconds": limit}).encode()
    opener = build_opener(ProxyHandler({}), RedirectDenied())
    request = Request(fetch_endpoint() + "/extract", data=payload, headers={"Content-Type": "application/json"})
    try:
        with opener.open(request, timeout=235) as source:
            size = int(source.headers.get("Content-Length", 0))
            if source.headers.get_content_type() != "audio/mp4" or not 0 < size <= AUDIO_LIMIT:
                raise MediaError("VIDEO_TOO_LARGE")
            title = base64.urlsafe_b64decode(source.headers["X-Media-Title"]).decode("utf-8")
            digest = sha256()
            count = 0
            with output.open("wb") as data:
                while chunk := source.read(128 * 1024):
                    count += len(chunk)
                    if count > size:
                        raise MediaError("VIDEO_TOO_LARGE")
                    digest.update(chunk)
                    data.write(chunk)
            if count != size:
                raise MediaError("VIDEO_UNAVAILABLE")
            return title, size, digest.hexdigest()
    except HTTPError as exc:
        try:
            code = json.loads(exc.read(512)).get("error")
        except (ValueError, OSError):
            code = None
        raise MediaError(code if code in ERRORS else "VIDEO_UNAVAILABLE") from None
    except (ValueError, URLError, OSError):
        raise MediaError("VIDEO_UNAVAILABLE") from None


def process_import(identifier, token):
    with Session(engine) as db:
        task = db.get(MediaImport, identifier)
        if task is None or task.lease != token:
            return
        url = task.url
        limit = min(limit_value(db, "duration", DEFAULT_MAX_SECONDS), 1800)
    try:
        with tempfile.TemporaryDirectory(prefix=identifier + "-", dir=ROOT / "inference") as directory:
            temporary = Path(directory) / "source.m4a"
            title, size, digest = receive(url, limit, temporary)
            with Session(engine) as db:
                media_lock(db)
                task = db.get(MediaImport, identifier)
                if task is None or task.lease != token:
                    return
                lock_owner(db, task.owner)
                audio_id = uid()
                audio_path = paths(audio_id)[0]
                temporary_digest = sha256(("video:" + identifier + ":" + digest).encode()).hexdigest()
                audio = Audio(id=audio_id, owner=task.owner, sha256=temporary_digest, size=size, suffix="m4a")
                db.add(audio)
                db.flush()
                options = dict(task.options)
                detailed = options.pop("publish_details", False)
                job = Job(owner=task.owner, audio_id=audio_id, filename=clean_title(title, task.provider) + ".m4a",
                          size=size, options=options, fingerprint=uid(), state="queued", stage="queued")
                db.add(job)
                db.flush()
                task.state, task.lease, task.updated = "ready", None, time.time()
                task.audio_id, task.job_id = audio_id, job.id
                task.expires = time.time() + RETENTION_SECONDS
                if task.publish:
                    publish_report(db, job, source=task, detailed=detailed)
                temporary.replace(audio_path)
                try:
                    db.commit()
                except Exception:
                    audio_path.unlink(missing_ok=True)
                    raise
    except MediaError as exc:
        refresh_import(identifier, token, state="failed", lease=None, error=str(exc))
    except Exception:
        LOG.exception("Video import failed for %s", identifier)
        refresh_import(identifier, token, state="failed", lease=None, error="VIDEO_UNAVAILABLE")


def prune_imports():
    now = time.time()
    with Session(engine) as db:
        media_lock(db)
        expired = select(MediaImport).where(MediaImport.expires <= now, MediaImport.expired.is_(False))
        for task in db.scalars(expired):
            if task.audio_id:
                lock_owner(db, task.owner)
                active = db.scalar(select(Job.id).where(Job.audio_id == task.audio_id, Job.state.in_(ACTIVE_JOB)).limit(1))
                if active:
                    continue
                for path in cached_paths(db, task.audio_id):
                    path.unlink(missing_ok=True)
                db.execute(update(Audio).where(Audio.id == task.audio_id).values(size=0))
            task.expired = True
        db.execute(delete(MediaImport).where(
            MediaImport.updated < now - 86400, MediaImport.job_id.is_(None),
            MediaImport.expired.is_(True) | MediaImport.audio_id.is_(None),
            MediaImport.state.not_in(ACTIVE_IMPORT),
        ))
        db.commit()
