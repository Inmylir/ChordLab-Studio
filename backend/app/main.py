from contextlib import asynccontextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
import shutil
import time
from typing import Literal

from fastapi import APIRouter, Depends, FastAPI, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import Text, cast, delete, func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .auth import COOKIE, PASSWORDS, USERNAME, admin, browser_user, current, db_session, digest, fail, login, rate, request_identity, verify_login
from .contracts import (Analyze, ChordRevision, Credentials, ExportRequest, NoteRevision, Options, Registration,
                        SeparationRequest, TranscriptionRequest)
from .db import (Audio, CHUNK, DEFAULT_MAX_BYTES, DEFAULT_MAX_SECONDS, DEFAULT_QUOTA, Export, GUEST_PASSWORD, GUEST_SECONDS, Invite, MAX_GUEST_JOBS, MediaImport, PublishedReport, PublishedTrack,
                 Job, Login, MB, PARALLEL_PER_USER, PUBLIC_ORIGIN, ROOT, Result, Revision, Setting, Upload, User,
                 engine, initialize, limit_value, lock_owner, low_disk, uid)
from .media import fetch_endpoint, media_lock, publish_report, quota_bytes, storage_used
from .media_api import router as media_router
from .media_policy import RESERVE_BYTES
from .separation import MAX_SECONDS as STEM_MAX_SECONDS, available as separation_available
from .uploads import owned_upload
from .uploads import router as upload_router
from .worker import ACTIVE, HEARTBEAT, MULTIVIEW_MODEL, collect_audio, remove_job

API = "/api/v1"
VERSION = "0.2.15"
ANALYSIS_REVISION = "0.1.4"
MIDI_ANALYSIS_REVISION = "0.1.5"


@asynccontextmanager
async def lifespan(app):
    initialize()
    yield


app = FastAPI(title="ChordLab Studio", version=VERSION, lifespan=lifespan,
              docs_url=API + "/docs", openapi_url=API + "/openapi.json", redoc_url=None)
api = APIRouter(prefix=API)


@app.middleware("http")
async def protect(request: Request, handler):
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        if request.headers.get("origin") != PUBLIC_ORIGIN or request.headers.get("sec-fetch-site") == "cross-site":
            return JSONResponse({"detail": "ORIGIN_INVALID"}, status_code=403)
        length = request.headers.get("content-length")
        if length is not None and length.isdecimal() and int(length) > 12 * MB:
            return JSONResponse({"detail": "REQUEST_TOO_LARGE"}, status_code=413)
    result = await handler(request)
    result.headers["Cache-Control"] = "private, no-store"
    result.headers["X-Content-Type-Options"] = "nosniff"
    result.headers["Referrer-Policy"] = "same-origin"
    return result


@app.exception_handler(RequestValidationError)
async def bad_request(request, exc):
    return JSONResponse({"detail": "VALIDATION_FAILED", "fields": [list(error["loc"]) for error in exc.errors()]},
                        status_code=422)


def public_user(user):
    return {"username": user.username, "admin": user.is_admin, "guest": user.is_guest,
            "retention_days": user.retention_days}


@api.post("/auth/guest")
def start_guest(request: Request, response: Response, db=Depends(db_session)):
    existing = browser_user(db, request)
    if existing is not None:
        return public_user(existing)
    # Limit account creation independently of file and task quotas.
    db.rollback()
    rate("guest:new", 60, 300)
    guest = User(username="guest-" + uid(), password=GUEST_PASSWORD, retention_days=GUEST_SECONDS // 86400)
    db.add(guest)
    db.flush()
    login(db, response, guest)
    return public_user(guest)


@api.post("/auth/login")
def sign_in(body: Credentials, request: Request, response: Response, db=Depends(db_session)):
    source = request_identity(request)
    rate("login:" + source, 15, 900)
    rate("account:" + digest(body.username.lower()), 18, 900)
    user = verify_login(db, body.username, body.password)
    if user is None:
        fail(401, "LOGIN_INVALID")
    login(db, response, user, request.cookies.get(COOKIE))
    return public_user(user)


@api.post("/auth/register", status_code=201)
def register(body: Registration, request: Request, response: Response, db=Depends(db_session)):
    rate("registration:" + request_identity(request), 8, 900)
    username = body.username.lower()
    if not USERNAME.fullmatch(username) or username.startswith("guest-"):
        fail(422, "USERNAME_INVALID")
    invite = db.execute(delete(Invite).where(Invite.digest == digest(body.invite), Invite.expires > time.time())
                        .returning(Invite.digest)).scalar_one_or_none()
    if not invite:
        fail(403, "INVITE_INVALID")
    user = User(username=username, password=PASSWORDS.hash(body.password))
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        fail(409, "USERNAME_TAKEN")
    login(db, response, user, request.cookies.get(COOKIE))
    return public_user(user)


@api.get("/auth/me")
def profile(user=Depends(current)):
    return public_user(user)


@api.post("/auth/logout", status_code=204)
def logout(request: Request, response: Response, db=Depends(db_session)):
    token = request.cookies.get(COOKIE)
    if token and len(token) == 43:
        db.execute(delete(Login).where(Login.digest == digest(token)))
        db.commit()
    response.delete_cookie(COOKIE, secure=PUBLIC_ORIGIN.startswith("https"), httponly=True, samesite="strict")


class Retention(BaseModel):
    days: int = Field(ge=1, le=365)


@api.patch("/auth/retention")
def retention(body: Retention, user=Depends(current), db=Depends(db_session)):
    if user.is_guest:
        fail(403, "ACCOUNT_REQUIRED")
    db.execute(update(User).where(User.id == user.id).values(retention_days=body.days))
    db.commit()
    return {"retention_days": body.days}


def public_job(job):
    return {key: getattr(job, key) for key in ("id", "filename", "size", "state", "stage", "error",
                                          "created", "updated", "options", "attempt", "cancel")}


def owned_job(db, job_id, user, allow_admin=False):
    job = db.get(Job, job_id)
    if not job or job.owner != user.id and not (allow_admin and user.is_admin):
        fail(404, "ANALYSIS_NOT_FOUND")
    return job


def job_result(db, job):
    row = db.get(Result, job.id)
    if job.state != "complete" or not row:
        fail(409, "ANALYSIS_NOT_READY")
    return row.payload


def result_fields(db, job, *fields):
    if job.state != "complete":
        fail(409, "ANALYSIS_NOT_READY")
    row = db.execute(select(*(Result.payload[field] for field in fields)).where(Result.id == job.id)).one_or_none()
    if row is None:
        fail(409, "ANALYSIS_NOT_READY")
    return dict(zip(fields, row))


def enqueue(db, user, audio_id, filename, size, options, fingerprint, *, publish, reuse=True):
    owner = user.id
    if user.is_guest:
        db.execute(update(Setting).where(Setting.name == "guest_jobs_lock").values(value=1))
    jobs = select(Job).where(Job.owner == owner, Job.audio_id == audio_id, Job.fingerprint == fingerprint)
    if reuse and not options.get("stem_mode"):
        cached = db.scalar(jobs.where(Job.state == "complete").order_by(Job.created.desc()))
        if cached and (ROOT / "playback" / f"{audio_id}.m4a").is_file():
            old = db.get(Result, cached.id)
            if old and old.payload.get("midi_state") != "failed":
                if user.is_guest and publish == (db.get(PublishedReport, cached.id) is not None):
                    return dict(public_job(cached), cached=True)
                clone = Job(owner=owner, audio_id=audio_id, filename=filename, size=size, options=options,
                            fingerprint=fingerprint, state="complete", stage="complete")
                db.add(clone)
                db.flush()
                db.add(Result(id=clone.id, payload=old.payload))
                if publish:
                    publish_report(db, clone)
                db.commit()
                return dict(public_job(clone), cached=True)
        matches_visibility = Job.id.in_(select(PublishedReport.job_id))
        active = db.scalar(jobs.where(Job.state.in_(ACTIVE), matches_visibility if publish else ~matches_visibility))
        if active and not active.cancel:
            return public_job(active)
    if not (ROOT / "audio" / audio_id).is_file():
        fail(410, "VIDEO_AUDIO_EXPIRED")
    active_count = db.scalar(select(func.count()).select_from(Job).where(Job.owner == owner, Job.state.in_(ACTIVE)))
    if active_count >= (1 if user.is_guest else PARALLEL_PER_USER):
        fail(429, "QUEUE_LIMIT")
    if user.is_guest:
        queued = db.scalar(select(func.count()).select_from(Job).join(User, User.id == Job.owner)
                           .where(Job.state.in_(ACTIVE), User.password == GUEST_PASSWORD))
        if queued >= MAX_GUEST_JOBS:
            fail(429, "GUEST_QUEUE_LIMIT")
    if low_disk():
        fail(507, "DISK_LOW")
    job = Job(owner=owner, audio_id=audio_id, filename=filename, size=size, options=options, fingerprint=fingerprint)
    db.add(job)
    if publish:
        db.flush()
        publish_report(db, job)
    db.commit()
    return public_job(job)


def job_options(body, transcribe=None):
    options = {key: getattr(body, key) for key in ("mode", "smooth", "transcribe", "engine")}
    if options["mode"] == "quick":
        options["engine"] = "auto"
    elif options["engine"] not in chord_engines():
        fail(422, "CHORD_ENGINE_UNAVAILABLE")
    if transcribe is not None:
        options["transcribe"] = transcribe
    elif options["transcribe"] is None:
        options["transcribe"] = options["mode"] != "quick"
    return options


def fingerprint(options):
    revision = MIDI_ANALYSIS_REVISION if options.get("transcribe") else ANALYSIS_REVISION
    if options.get("engine", "auto") == "auto" and options.get("mode") != "quick":
        revision += ":" + default_chord_model(chord_engines())
    return sha256(json.dumps([revision, options], sort_keys=True).encode()).hexdigest()


@api.post("/analysis", status_code=202)
def start(body: Analyze, user=Depends(current), db=Depends(db_session)):
    lock_owner(db, user.id)
    upload = owned_upload(db, body.upload_id, user.id)
    if not upload.done:
        fail(409, "UPLOAD_INCOMPLETE")
    options = job_options(body)
    return enqueue(db, user, upload.audio_id, upload.filename, upload.size, options, fingerprint(options), publish=True)


@api.post("/analysis/{job_id}/retry", status_code=202)
def retry(job_id: str, body: Options | None = None, user=Depends(current), db=Depends(db_session)):
    lock_owner(db, user.id)
    job = owned_job(db, job_id, user)
    if job.state in ACTIVE:
        fail(409, "JOB_ACTIVE")
    options = job_options(body) if body is not None else job.options
    return enqueue(db, user, job.audio_id, job.filename, job.size, options, fingerprint(options),
                   publish=db.get(PublishedReport, job.id) is not None, reuse=False)


@api.post("/analysis/{job_id}/transcribe", status_code=202)
def start_transcription(job_id: str, body: TranscriptionRequest | None = None, user=Depends(current), db=Depends(db_session)):
    lock_owner(db, user.id)
    job = owned_job(db, job_id, user)
    options = dict(job.options, transcribe=True)
    options.pop("stem_mode", None)
    if body is not None:
        if body.profile == "general":
            options.pop("midi_profile", None)
        else:
            options["midi_profile"] = body.profile
    return enqueue(db, user, job.audio_id, job.filename, job.size, options, fingerprint(options),
                   publish=db.get(PublishedReport, job.id) is not None)


@api.post("/analysis/{job_id}/separate", status_code=202)
def separate(job_id: str, body: SeparationRequest | None = None, user=Depends(current), db=Depends(db_session)):
    lock_owner(db, user.id)
    job = owned_job(db, job_id, user)
    if user.is_guest:
        fail(403, "ACCOUNT_REQUIRED")
    if not separation_available():
        fail(501, "SEPARATION_UNAVAILABLE")
    duration = result_fields(db, job, "duration")["duration"]
    if duration > STEM_MAX_SECONDS:
        fail(422, "SEPARATION_TOO_LONG")
    mode = body.source if body else "all"
    options = dict(job.options, transcribe=True, stem_mode=mode)
    signature = fingerprint(options)
    existing = db.scalar(select(Job).where(Job.owner == user.id, Job.audio_id == job.audio_id,
                                          Job.fingerprint == signature, Job.cancel.is_(False),
                                          Job.state.in_((*ACTIVE, "complete")))
                         .order_by(Job.created.desc()).limit(1))
    if existing and (ROOT / "audio" / job.audio_id).is_file():
        return public_job(existing)
    return enqueue(db, user, job.audio_id, job.filename, job.size, options, signature,
                   publish=db.get(PublishedReport, job.id) is not None, reuse=False)


@api.get("/analysis/{job_id}/stems/{stem}")
@api.head("/analysis/{job_id}/stems/{stem}")
def stem_audio(job_id: str, stem: Literal["drums", "bass", "other", "vocals"],
               user=Depends(current), db=Depends(db_session)):
    job = owned_job(db, job_id, user)
    stem_tracks = result_fields(db, job, "stems")["stems"] or []
    path = ROOT / "stems" / f"{job.id}-{stem}.m4a"
    if stem not in stem_tracks or not path.is_file():
        fail(404, "STEM_NOT_FOUND")
    return FileResponse(path, media_type="audio/mp4", filename=f"{stem}.m4a")


@api.get("/analysis/{job_id}/status")
def job_status(job_id: str, user=Depends(current), db=Depends(db_session)):
    return public_job(owned_job(db, job_id, user))


@api.get("/analysis/{job_id}")
def analysis(job_id: str, user=Depends(current), db=Depends(db_session)):
    job = owned_job(db, job_id, user)
    summary = public_job(job)
    if job.state == "complete":
        fields = ("duration", "key", "keys", "rhythm", "structure", "models", "confidence", "midi_state", "warnings", "stems")
        summary.update(result_fields(db, job, *fields))
        summary["published"] = db.get(PublishedTrack, job.id) is not None
        summary["public_report"] = db.get(PublishedReport, job.id) is not None
        source = db.scalar(select(MediaImport).where(MediaImport.audio_id == job.audio_id))
        summary["video_source"] = ({"provider": source.provider, "url": source.url,
                                    "expires": source.expires, "expired": source.expired} if source else None)
    return summary


class VisibilityUpdate(BaseModel):
    published: bool


@api.patch("/analysis/{job_id}/visibility")
def visibility(job_id: str, body: VisibilityUpdate, user=Depends(current), db=Depends(db_session)):
    lock_owner(db, user.id)
    job = owned_job(db, job_id, user)
    if job.state != "complete":
        fail(409, "ANALYSIS_NOT_READY")
    track = db.get(PublishedTrack, job.id)
    if body.published:
        publish_report(db, job)
    elif track:
        db.delete(track)
    db.commit()
    return {"published": body.published}


@api.get("/analysis/{job_id}/audio")
@api.head("/analysis/{job_id}/audio")
def audio(job_id: str, user=Depends(current), db=Depends(db_session)):
    job = owned_job(db, job_id, user)
    if job.state != "complete":
        fail(409, "ANALYSIS_NOT_READY")
    path = ROOT / "playback" / f"{job.audio_id}.m4a"
    if not path.is_file():
        expired = db.scalar(select(MediaImport.id).where(MediaImport.audio_id == job.audio_id, MediaImport.expired.is_(True)).limit(1))
        fail(404, "VIDEO_AUDIO_EXPIRED" if expired else "AUDIO_NOT_FOUND")
    return FileResponse(path, media_type="audio/mp4")


def current_revision(db, job, kind):
    return db.scalar(select(Revision).where(Revision.job_id == job.id, Revision.kind == kind)
                     .order_by(Revision.sequence.desc()).limit(1))


def selected(db, job, result, kind, source):
    revision = current_revision(db, job, kind) if source == "edited" else None
    version = revision.sequence if revision else 0
    if revision and revision.payload is not None:
        return {"version": version, "items": revision.payload}
    key = "raw_chords" if source == "raw" and kind == "chords" else kind
    return {"version": version, "items": result[key]}


@api.get("/analysis/{job_id}/{kind}", response_class=JSONResponse)
def data(job_id: str, kind: Literal["waveform", "chords", "keys", "beats", "structure", "notes"],
         source: Literal["edited", "raw", "optimized"] = "edited", user=Depends(current), db=Depends(db_session)):
    job = owned_job(db, job_id, user)
    if job.state != "complete":
        fail(409, "ANALYSIS_NOT_READY")
    version = 0
    edited = None
    if source == "edited" and kind in {"chords", "notes"}:
        statement = select(Revision.sequence, cast(Revision.payload, Text)).where(
            Revision.job_id == job.id, Revision.kind == kind,
        ).order_by(Revision.sequence.desc()).limit(1)
        revision = db.execute(statement).one_or_none()
        if revision:
            version, edited = revision
    if edited is None or edited == "null":
        key = "raw_chords" if source == "raw" and kind == "chords" else "rhythm" if kind == "beats" else kind
        # Casting the database-generated JSON fragment to text skips building a Python object per note.
        row = db.execute(select(cast(Result.payload[key], Text)).where(Result.id == job.id)).one_or_none()
        if row is None:
            fail(409, "ANALYSIS_NOT_READY")
        items = row[0] if row[0] is not None else "null"
    else:
        items = edited
    if kind in {"chords", "notes"}:
        items = f'{{"version":{version},"items":{items}}}'
    return Response(items, media_type="application/json")


def edit(job_id, kind, body, user, db):
    from .chord_symbols import parse
    from .annotation import annotate
    lock_owner(db, user.id)
    job = owned_job(db, job_id, user)
    fields = (kind, "duration", "keys") if kind == "chords" else (kind, "duration")
    result = result_fields(db, job, *fields)
    old = current_revision(db, job, kind)
    sequence = old.sequence if old else 0
    if body.version != sequence:
        fail(409, "REVISION_CONFLICT")
    items = None
    if body.items is not None:
        items = []
        prior = 0.0
        original_rows = old.payload if old and old.payload is not None else result[kind]
        chord_metadata = {(entry["start"], entry["end"], entry["chord"]): entry for entry in original_rows} if kind == "chords" else {}
        for item in sorted(body.items, key=lambda row: (row.start, row.end)):
            if item.end - item.start < 0.001 or item.end > result["duration"] + .000001:
                fail(422, "TIME_RANGE_INVALID")
            if kind == "chords":
                if item.start < prior - 0.000001:
                    fail(422, "CHORD_OVERLAP")
                try:
                    unchanged = chord_metadata.get((item.start, item.end, item.chord))
                    items.append(dict(unchanged) if unchanged else parse(item.chord, item.start, item.end))
                except ValueError:
                    fail(422, "CHORD_INVALID")
                prior = item.end
            else:
                note = item.model_dump()
                note["pitch_bends"] = [max(-36, min(36, bend)) for bend in note["pitch_bends"]]
                items.append(note)
        if kind == "chords":
            annotate(items, result["keys"])
    db.add(Revision(job_id=job.id, sequence=sequence + 1, kind=kind, payload=items))
    job.updated = time.time()
    db.commit()
    return {"version": sequence + 1, "items": result[kind] if items is None else items}


@api.patch("/analysis/{job_id}/chords")
def edit_chords(job_id: str, body: ChordRevision, user=Depends(current), db=Depends(db_session)):
    return edit(job_id, "chords", body, user, db)


@api.patch("/analysis/{job_id}/notes")
def edit_notes(job_id: str, body: NoteRevision, user=Depends(current), db=Depends(db_session)):
    return edit(job_id, "notes", body, user, db)


@api.post("/analysis/{job_id}/export", status_code=201)
def export(job_id: str, body: ExportRequest, user=Depends(current), db=Depends(db_session)):
    from .exports import create_export
    lock_owner(db, user.id)
    job = owned_job(db, job_id, user)
    payload = job_result(db, job)
    chords = selected(db, job, payload, "chords", body.source)["items"]
    notes = selected(db, job, payload, "notes", body.source)["items"]
    if body.format == "mid" and body.midi in {"transcription", "melody", "bass"} and not notes:
        fail(409, "MIDI_NO_NOTES")
    if body.format == "mid" and body.midi == "multitrack" and len({n["track"] for n in notes if not payload.get("stems") or n["track"].startswith("stem-")}) < 2:
        fail(409, "MULTITRACK_UNAVAILABLE")
    if low_disk():
        fail(507, "DISK_LOW")
    active = db.scalar(select(func.count()).select_from(Export).join(Job, Job.id == Export.job_id)
                       .where(Job.owner == user.id, Export.expires > time.time()))
    if active >= 40:
        fail(429, "EXPORT_LIMIT")
    identifier = uid()
    filename = Path(job.filename).stem[:130] + "." + body.format
    exported = Export(id=identifier, job_id=job.id, filename=filename, expires=time.time() + 3600)
    report = dict(payload, file={"name": job.filename, "size": job.size, "analysis_id": job.id},
                  source=body.source, chords=chords, notes=notes)
    report.pop("waveform", None)
    if body.format == "zip":
        report["edited_chords"] = selected(db, job, payload, "chords", "edited")["items"]
        report["edited_notes"] = selected(db, job, payload, "notes", "edited")["items"]
    target = ROOT / "exports" / identifier
    try:
        create_export(target, payload, chords, notes, body, report)
        db.add(exported)
        db.commit()
    except Exception:
        target.unlink(missing_ok=True)
        raise
    return {"id": identifier, "url": f"{API}/exports/{identifier}", "filename": filename}


@api.get("/exports/{identifier}")
def download(identifier: str, user=Depends(current), db=Depends(db_session)):
    row = db.get(Export, identifier)
    path = ROOT / "exports" / identifier
    if not row or row.expires <= time.time() or not path.is_file():
        fail(404, "EXPORT_NOT_FOUND")
    owned_job(db, row.job_id, user)
    return FileResponse(path, filename=row.filename, media_type="application/octet-stream")


@api.post("/analysis/{job_id}/cancel")
def cancel(job_id: str, user=Depends(current), db=Depends(db_session)):
    lock_owner(db, user.id)
    job = owned_job(db, job_id, user, allow_admin=True)
    db.execute(update(Job).where(Job.id == job.id, Job.state == "queued")
               .values(state="cancelled", stage="cancelled", cancel=True, updated=time.time()))
    db.execute(update(Job).where(Job.id == job.id, Job.state == "running").values(cancel=True))
    db.commit()
    db.refresh(job)
    return public_job(job)


@api.delete("/analysis/{job_id}", status_code=204)
def delete_job(job_id: str, user=Depends(current), db=Depends(db_session)):
    lock_owner(db, user.id)
    job = owned_job(db, job_id, user)
    if job.state in ACTIVE:
        fail(409, "JOB_ACTIVE")
    audio_row = db.get(Audio, job.audio_id)
    paths = remove_job(db, job)
    db.flush()
    if not db.scalar(select(Job.id).where(Job.audio_id == audio_row.id).limit(1)):
        db.execute(delete(Upload).where(Upload.audio_id == audio_row.id))
        paths.extend(collect_audio(db, audio_row))
    db.commit()
    for path in paths:
        path.unlink(missing_ok=True)


@api.delete("/auth/data", status_code=204)
def delete_all_data(user=Depends(current), db=Depends(db_session)):
    media_lock(db)
    lock_owner(db, user.id)
    db.execute(delete(MediaImport).where(MediaImport.owner == user.id))
    jobs = list(db.scalars(select(Job).where(Job.owner == user.id)))
    if any(job.state in ACTIVE for job in jobs):
        fail(409, "JOB_ACTIVE")
    paths = [path for job in jobs for path in remove_job(db, job)]
    uploads = list(db.scalars(select(Upload).where(Upload.owner == user.id)))
    for upload in uploads:
        db.delete(upload)
    db.flush()
    for audio in db.scalars(select(Audio).where(Audio.owner == user.id)):
        paths.extend(collect_audio(db, audio))
    db.commit()
    for upload in uploads:
        shutil.rmtree(ROOT / "uploads" / upload.id, ignore_errors=True)
    for path in paths:
        path.unlink(missing_ok=True)


@api.get("/history")
def history_state(limit: int = Query(default=40, ge=1, le=100), offset: int = Query(default=0, ge=0),
                  q: str = Query("", max_length=120), user=Depends(current), db=Depends(db_session)):
    query = select(Job).where(Job.owner == user.id).order_by(Job.created.desc(), Job.id.desc())
    if q.strip():
        query = query.where(Job.filename.icontains(q.strip(), autoescape=True))
    return {"items": [public_job(row) for row in db.scalars(query.offset(offset).limit(limit))]}


@api.get("/system/health")
def health(db=Depends(db_session)):
    db.execute(text("select 1"))
    note = db.get(Setting, HEARTBEAT)
    return {"database": "ready", "worker": "ready" if note and note.value > time.time() - 45 else "offline",
            "version": VERSION}


def chord_engines():
    folder = Path(os.getenv("CHORDLAB_MODEL_PATH", str(Path(__file__).resolve().parents[2] / "model-configs")))
    def present(model):
        return (folder / f"{model}.onnx").is_file() and (folder / f"{model}.json").is_file()
    engines = ["auto"]
    if present("btc-large"):
        engines.extend(("classic", "temporal"))
    for candidate in ("btc-cl-int8", "chordnet-2e1d-int8"):
        if present(candidate):
            engines.append(candidate)
    if {"temporal", "btc-cl-int8"}.issubset(engines):
        engines.extend(("fusion", "multiview", "electronic", "electronic-short"))
    if {"btc-cl-int8", "chordnet-2e1d-int8"}.issubset(engines):
        engines.append("ensemble")
    return engines


def default_chord_model(engines):
    if "multiview" in engines:
        return MULTIVIEW_MODEL
    if "temporal" in engines:
        return "btc-large-ismir19-onnx-temporal"
    return "chordlab-chroma-1.1"


@api.get("/system/capabilities")
def capabilities(db=Depends(db_session)):
    engines = chord_engines()
    chord_engine = default_chord_model(engines)
    return {"max_bytes": limit_value(db, "upload_bytes", DEFAULT_MAX_BYTES),
            "max_seconds": limit_value(db, "duration", DEFAULT_MAX_SECONDS), "chunk_bytes": CHUNK,
            "modes": ["quick", "standard", "high"], "chord_engine": chord_engine, "chord_engines": engines,
            "midi": "basic-pitch-0.4.0-icassp2022-onnx", "separation": separation_available(),
            "separation_max_seconds": STEM_MAX_SECONDS,
            "video_import": bool(fetch_endpoint()), "video_storage_bytes": quota_bytes(db),
            "video_storage_full": bool(fetch_endpoint()) and storage_used(db) + RESERVE_BYTES > quota_bytes(db)}


@api.post("/admin/invites", status_code=201)
def new_invite(user=Depends(admin), db=Depends(db_session)):
    code = secrets.token_urlsafe(32)
    db.add(Invite(digest=digest(code), expires=time.time() + 7 * 86400))
    db.commit()
    return {"invite": code, "expires_in": 7 * 86400}


@api.get("/admin/jobs")
def all_jobs(user=Depends(admin), db=Depends(db_session)):
    return {"items": [public_job(job) for job in db.scalars(select(Job).order_by(Job.created.desc()).limit(100))]}


class Limits(BaseModel):
    max_mb: int = Field(ge=1, le=2000)
    max_seconds: int = Field(ge=1, le=3600)
    quota_mb: int = Field(ge=1, le=20000)
    video_storage_mb: int | None = Field(default=None, ge=0, le=20000)


@api.patch("/admin/limits")
def set_limits(body: Limits, user=Depends(admin), db=Depends(db_session)):
    values = {"upload_bytes": body.max_mb * MB, "duration": body.max_seconds, "quota_bytes": body.quota_mb * MB}
    if body.video_storage_mb is not None:
        values["video_storage_bytes"] = body.video_storage_mb * MB
    for key, value in values.items():
        db.merge(Setting(name=key, value=value))
    db.commit()
    return values


api.include_router(upload_router)
api.include_router(media_router)
app.include_router(api)
