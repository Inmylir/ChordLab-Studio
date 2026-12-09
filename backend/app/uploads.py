import hashlib
from pathlib import Path
import shutil
import tempfile
import time

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from .audio import ALLOWED_SUBTYPES, signature_ok
from .auth import current, db_session, fail
from .db import Audio, CHUNK, DEFAULT_MAX_BYTES, DEFAULT_QUOTA, GUEST_PASSWORD, GUEST_POOL_BYTES, GUEST_STORAGE_BYTES, ROOT, Setting, Upload, User, limit_value, lock_owner, low_disk, stored_bytes

router = APIRouter(prefix="/uploads")


class UploadRequest(BaseModel):
    filename: str = Field(min_length=1, max_length=180)
    size: int = Field(gt=0)
    resume_key: str = Field(pattern=r"^[a-f0-9]{64}$")


def owned_upload(db, identifier, owner):
    upload = db.get(Upload, identifier)
    if not upload or upload.owner != owner:
        fail(404, "UPLOAD_NOT_FOUND")
    return upload


def num_parts(upload):
    return (upload.size + CHUNK - 1) // CHUNK


def upload_path(upload):
    return ROOT / "uploads" / upload.id


def completed_parts(upload):
    return [i for i in range(num_parts(upload)) if (upload_path(upload) / str(i)).exists()]


def metadata(upload):
    return {"id": upload.id, "filename": upload.filename, "size": upload.size, "chunk_size": CHUNK,
            "part_count": num_parts(upload), "received": completed_parts(upload) if not upload.done else [],
            "audio_id": upload.audio_id}


@router.post("/init")
def init(body: UploadRequest, user: User = Depends(current), db: Session = Depends(db_session)):
    filename = Path(body.filename.replace("\\", "/")).name
    if Path(filename).suffix.lower().lstrip(".") not in ALLOWED_SUBTYPES:
        fail(415, "FORMAT_UNSUPPORTED")
    if any(ord(char) < 32 for char in filename):
        fail(422, "FILENAME_INVALID")
    lock_owner(db, user.id)
    match = db.scalar(select(Upload).where(Upload.owner == user.id, Upload.resume == body.resume_key))
    if match:
        if match.filename != filename or match.size != body.size:
            fail(409, "UPLOAD_RESUME_CONFLICT")
        match.updated = time.time()
        db.commit()
        return metadata(match)
    if body.size > limit_value(db, "upload_bytes", DEFAULT_MAX_BYTES):
        fail(413, "UPLOAD_TOO_LARGE")
    stored = stored_bytes(db, user.id)
    reserved = db.scalar(select(func.sum(Upload.size)).where(Upload.owner == user.id, Upload.done.is_(False))) or 0
    quota = limit_value(db, "quota_bytes", DEFAULT_QUOTA)
    if user.is_guest:
        quota = min(quota, GUEST_STORAGE_BYTES)
    if stored + reserved + body.size > quota:
        fail(413, "STORAGE_QUOTA")
    if user.is_guest:
        db.execute(update(Setting).where(Setting.name == "guest_jobs_lock").values(value=1))
        guest_audio = db.scalar(select(func.sum(Audio.size)).join(User, User.id == Audio.owner)
                                .where(User.password == GUEST_PASSWORD)) or 0
        guest_pending = db.scalar(select(func.sum(Upload.size)).join(User, User.id == Upload.owner)
                                  .where(User.password == GUEST_PASSWORD, Upload.done.is_(False))) or 0
        if guest_audio + guest_pending + body.size > GUEST_POOL_BYTES:
            fail(507, "GUEST_STORAGE_FULL")
    if low_disk():
        fail(507, "DISK_LOW")
    upload = Upload(owner=user.id, filename=filename, size=body.size, resume=body.resume_key)
    db.add(upload)
    db.commit()
    return metadata(upload)


@router.get("/{identifier}")
def status(identifier: str, user: User = Depends(current), db=Depends(db_session)):
    return metadata(owned_upload(db, identifier, user.id))


def commit_part(db, identifier, owner, part, temporary):
    lock_owner(db, owner)
    upload = owned_upload(db, identifier, owner)
    if upload.done:
        fail(409, "UPLOAD_ALREADY_COMPLETE")
    destination = upload_path(upload)
    destination.mkdir(exist_ok=True)
    temporary.replace(destination / str(part))
    upload.updated = time.time()
    db.commit()


@router.put("/{identifier}/parts/{part}", status_code=204)
async def put_part(identifier: str, part: int, request: Request, user: User = Depends(current),
                   db=Depends(db_session)):
    upload = await run_in_threadpool(owned_upload, db, identifier, user.id)
    if upload.done:
        fail(409, "UPLOAD_ALREADY_COMPLETE")
    if not 0 <= part < num_parts(upload):
        fail(416, "CHUNK_INDEX")
    expected = min(CHUNK, upload.size - part * CHUNK)
    await run_in_threadpool(db.rollback)
    received = 0
    with tempfile.NamedTemporaryFile(dir=ROOT / "uploads", delete=False, suffix=".part") as stream:
        temporary = Path(stream.name)
        try:
            async for chunk in request.stream():
                received += len(chunk)
                if received > expected:
                    fail(413, "CHUNK_TOO_LARGE")
                stream.write(chunk)
            if received != expected:
                fail(422, "CHUNK_INCOMPLETE")
            stream.close()
            await run_in_threadpool(commit_part, db, identifier, user.id, part, temporary)
        finally:
            stream.close()
            temporary.unlink(missing_ok=True)


@router.post("/{identifier}/complete")
def complete(identifier: str, user: User = Depends(current), db=Depends(db_session)):
    lock_owner(db, user.id)
    upload = owned_upload(db, identifier, user.id)
    if upload.done:
        return metadata(upload)
    if len(completed_parts(upload)) != num_parts(upload):
        fail(409, "MISSING_CHUNKS")
    if shutil.disk_usage(ROOT).free < upload.size:
        fail(507, "DISK_LOW")
    directory = upload_path(upload)
    staged = directory / "assembled"
    hash_ = hashlib.sha256()
    suffix = Path(upload.filename).suffix.lower().lstrip(".")
    try:
        with staged.open("wb") as target:
            for i in range(num_parts(upload)):
                with (directory / str(i)).open("rb") as source:
                    while block := source.read(1024 * 1024):
                        hash_.update(block)
                        target.write(block)
        if not signature_ok(staged, suffix):
            fail(415, "AUDIO_FORMAT_INVALID")
        hash_hex = hash_.hexdigest()
        audio = db.scalar(select(Audio).where(Audio.owner == user.id, Audio.sha256 == hash_hex))
        if not audio:
            audio = Audio(owner=user.id, sha256=hash_hex, size=upload.size, suffix=suffix)
            db.add(audio)
            db.flush()
            staged.replace(ROOT / "audio" / audio.id)
        upload.audio_id = audio.id
        upload.done = True
        upload.updated = time.time()
        db.commit()
    finally:
        staged.unlink(missing_ok=True)
    shutil.rmtree(directory, ignore_errors=True)
    return metadata(upload)


@router.delete("/{identifier}", status_code=204)
def remove(identifier: str, user: User = Depends(current), db=Depends(db_session)):
    lock_owner(db, user.id)
    upload = owned_upload(db, identifier, user.id)
    directory = upload_path(upload)
    db.delete(upload)
    db.commit()
    shutil.rmtree(directory, ignore_errors=True)
