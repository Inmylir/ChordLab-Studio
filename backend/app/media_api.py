"""Authorized video import endpoints and the anonymous metadata feed."""
import time

from fastapi import APIRouter, Depends
from pydantic import Field
from sqlalchemy import func, select

from .auth import current, db_session, fail, rate
from .contracts import Options
from .db import DEFAULT_QUOTA, Job, MediaImport, PublishedTrack, Result, Upload, limit_value, lock_owner, low_disk, stored_bytes
from .media import ACTIVE_IMPORT, fetch_endpoint, media_lock, quota_bytes, storage_used
from .media_policy import AUDIO_LIMIT, RESERVE_BYTES, parse_video

router = APIRouter()


class VideoRequest(Options):
    url: str = Field(min_length=8, max_length=1024)
    publish: bool = True


def status_info(task):
    return {"id": task.id, "state": task.state, "error": task.error, "analysis_id": task.job_id,
            "provider": task.provider, "audio_expires": task.expires}


@router.post("/video-imports", status_code=202)
def queue_video(body: VideoRequest, user=Depends(current), db=Depends(db_session)):
    if user.is_guest:
        fail(403, "ACCOUNT_REQUIRED")
    if not fetch_endpoint():
        fail(503, "VIDEO_IMPORT_DISABLED")
    try:
        provider, url = parse_video(body.url)
    except ValueError:
        fail(422, "VIDEO_URL_UNSUPPORTED")
    rate("video:" + user.id, 10)
    media_lock(db)
    lock_owner(db, user.id)
    pending = select(MediaImport).where(MediaImport.owner == user.id, MediaImport.state.in_(ACTIVE_IMPORT))
    duplicate = db.scalar(pending.where(MediaImport.url == url, MediaImport.state != "cancelling").order_by(MediaImport.created.desc()).limit(1))
    if duplicate:
        return status_info(duplicate)
    if db.scalar(select(func.count()).select_from(pending.subquery())) >= 2:
        fail(429, "VIDEO_QUEUE_LIMIT")
    if quota_bytes(db) < storage_used(db) + RESERVE_BYTES:
        fail(507, "VIDEO_STORAGE_FULL")
    retained = stored_bytes(db, user.id)
    pending_upload = db.scalar(select(func.sum(Upload.size)).where(Upload.owner == user.id, Upload.done.is_(False))) or 0
    pending_video = db.scalar(select(func.count()).select_from(pending.subquery())) * AUDIO_LIMIT
    if retained + pending_upload + pending_video + AUDIO_LIMIT > limit_value(db, "quota_bytes", DEFAULT_QUOTA):
        fail(413, "STORAGE_QUOTA")
    if low_disk():
        fail(507, "DISK_LOW")
    options = {k: getattr(body, k) for k in ("mode", "smooth", "transcribe")}
    options["engine"] = "auto"
    if options["transcribe"] is None:
        options["transcribe"] = body.mode != "quick"
    task = MediaImport(owner=user.id, url=url, provider=provider, options=options, publish=body.publish)
    db.add(task)
    db.commit()
    return status_info(task)


@router.get("/video-imports/{identifier}")
def video_status(identifier: str, user=Depends(current), db=Depends(db_session)):
    task = db.get(MediaImport, identifier)
    if task is None or task.owner != user.id:
        fail(404, "VIDEO_IMPORT_NOT_FOUND")
    return status_info(task)


@router.delete("/video-imports/{identifier}", status_code=204)
def cancel_import(identifier: str, user=Depends(current), db=Depends(db_session)):
    media_lock(db)
    task = db.get(MediaImport, identifier)
    if task is None or task.owner != user.id:
        fail(404, "VIDEO_IMPORT_NOT_FOUND")
    if task.state == "ready":
        fail(409, "VIDEO_ALREADY_IMPORTED")
    task.state = "cancelling" if task.state in {"fetching", "cancelling"} else "cancelled"
    task.lease, task.updated = None, time.time()
    db.commit()


@router.get("/public/recent")
def recent(db=Depends(db_session)):
    found = db.execute(
        select(PublishedTrack.title, PublishedTrack.provider, PublishedTrack.url, Job.updated,
               Result.payload["duration"], Result.payload["key"], Result.payload["rhythm"]["bpm"])
        .join(Job, Job.id == PublishedTrack.job_id).join(Result, Result.id == Job.id)
        .where(Job.state == "complete").order_by(Job.updated.desc(), PublishedTrack.job_id).limit(25)
    ).all()
    return {"items": [{"title": title, "provider": provider, "url": url, "completed": stamp,
                       "duration": duration, "key": key, "bpm": bpm}
                      for title, provider, url, stamp, duration, key, bpm in found]}
