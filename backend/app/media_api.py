"""Authorized video import endpoints and the anonymous metadata feed."""
import time

from fastapi import APIRouter, Depends, Query
from pydantic import Field
from sqlalchemy import func, select

from .auth import current, db_session, fail, rate
from .contracts import Options
from .engine_policy import DEFAULT, chord_engines
from .db import DEFAULT_QUOTA, Job, MediaImport, PublishedReport, PublishedTrack, Result, Upload, limit_value, lock_owner, low_disk, stored_bytes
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
    if body.engine != DEFAULT and body.engine not in chord_engines():
        fail(422, "CHORD_ENGINE_UNAVAILABLE")
    options["engine"] = body.engine
    options["publish_details"] = body.publish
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


def published_tracks():
    return (select(PublishedTrack.job_id.label("id"), PublishedTrack.title, PublishedTrack.provider,
                   PublishedTrack.url, Job.updated.label("completed"), Result.payload["duration"].label("duration"),
                   Result.payload["key"].label("key"), Result.payload["rhythm"]["bpm"].label("bpm"),
                   Result.payload["rhythm"]["meter"].label("meter"), PublishedReport.job_id.is_not(None).label("detailed"))
            .select_from(PublishedTrack).join(Job, Job.id == PublishedTrack.job_id).join(Result, Result.id == Job.id)
            .outerjoin(PublishedReport, PublishedReport.job_id == PublishedTrack.job_id).where(Job.state == "complete"))


@router.get("/public/recent")
def recent(offset: int = Query(0, ge=0), q: str = Query("", max_length=120), db=Depends(db_session)):
    query = published_tracks()
    if q.strip():
        query = query.where(PublishedTrack.title.icontains(q.strip(), autoescape=True))
    rows = db.execute(query.order_by(Job.updated.desc(), PublishedTrack.job_id).offset(offset).limit(26)).mappings().all()
    return {"items": [dict(row) for row in rows[:25]], "has_more": len(rows) > 25}


@router.get("/public/analyses/{job_id}")
def public_analysis(job_id: str, db=Depends(db_session)):
    row = db.execute(published_tracks().where(Job.id == job_id)).mappings().one_or_none()
    if row is None:
        fail(404, "PUBLIC_ANALYSIS_NOT_FOUND")
    report = dict(row)
    if report["detailed"]:
        fields = ("chords", "keys", "rhythm", "structure", "notes", "midi_state")
        data = db.execute(select(*(Result.payload[field] for field in fields))
                          .join(PublishedReport, PublishedReport.job_id == Result.id)
                          .where(Result.id == job_id)).one_or_none()
        if data is None:
            fail(404, "PUBLIC_ANALYSIS_NOT_FOUND")
        report.update(zip(fields, data))
    return report
