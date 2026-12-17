"""Durable queue runner. A fresh bounded subprocess owns each unit of inference."""
import argparse
import gc
import logging
import os
from pathlib import Path
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import time

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from .db import (Audio, DEFAULT_MAX_SECONDS, DEFAULT_QUOTA, Export, Invite, Job, Limit, Login, MediaImport, ROOT, Result,
                 Setting, Upload, User, engine, initialize, limit_value, lock_owner, low_disk, stored_bytes)

from .media import claim_import, media_lock, process_import, prune_imports, quota_bytes, refresh_import, storage_used

TIMEOUT = int(os.getenv("CHORDLAB_TASK_TIMEOUT", "1800"))
LEASE_SECONDS = 60
LOG = logging.getLogger(__name__)
ACTIVE = ("queued", "running")
HEARTBEAT = "worker_heartbeat"
MULTIVIEW_MODEL = "btc-ismir19-btc-cl-int8-multiview-v1"


def claim():
    now = time.time()
    token = secrets.token_hex(16)
    with Session(engine) as db:
        stale = (Job.state == "running") & (Job.updated < now - LEASE_SECONDS)
        db.execute(update(Job).where(stale, Job.cancel.is_(True))
                   .values(state="cancelled", stage="cancelled", lease=None, updated=now))
        db.execute(update(Job).where(stale, Job.attempt >= 3)
                   .values(state="failed", stage="failed", error="WORKER_INTERRUPTED", lease=None, updated=now))
        db.execute(update(Job).where(stale, Job.attempt < 3)
                   .values(state="queued", stage="queued", lease=None, updated=now))
        query = select(Job.id).where(Job.state == "queued").order_by(Job.created).limit(1)
        if engine.dialect.name == "postgresql":
            query = query.with_for_update(skip_locked=True)
        row = db.execute(update(Job).where(Job.id == query.scalar_subquery(), Job.state == "queued")
                         .values(state="running", stage="preprocess", updated=now, lease=token, attempt=Job.attempt + 1)
                         .returning(Job.id)).scalar_one_or_none()
        db.commit()
    return (row, token) if row else None


def worker_state(job_id, token, **changes):
    with Session(engine) as db:
        row = db.execute(update(Job).where(Job.id == job_id, Job.lease == token, Job.state == "running")
                         .values(updated=time.time(), **changes).returning(Job.cancel)).scalar_one_or_none()
        db.commit()
        return row


def heartbeat():
    with Session(engine) as db:
        db.merge(Setting(name=HEARTBEAT, value=int(time.time())))
        db.commit()


def process_job(job_id, token):
    from .audio import AudioError, decode, peaks, playback, prepare
    from .chords import VERSION, extract, recognize
    from .btc_onnx import BTC_VERSION, available, load_model, predict
    from .theory import annotate, keys, rhythm, structure
    from .transcription import DECODER_VERSION, MODEL_VERSION, projection, refine_inversions, transcribe
    from .separation import MODEL_ID as SEPARATION_MODEL, PITCHED_STEMS, run as run_separation

    def checkpoint(stage=None):
        changes = {"stage": stage} if stage else {}
        if stage:
            LOG.info("Analysis %s stage: %s", job_id, stage)
        if worker_state(job_id, token, **changes) is not False:
            raise InterruptedError

    with Session(engine) as db:
        job = db.get(Job, job_id)
        if not job or job.lease != token:
            return
        audio = db.get(Audio, job.audio_id)
        audio_id, suffix, owner, options = audio.id, audio.suffix, job.owner, job.options
        setting = db.get(Setting, "duration")
        max_duration = setting.value if setting else DEFAULT_MAX_SECONDS
    source = ROOT / "audio" / audio_id
    play = ROOT / "playback" / f"{audio_id}.m4a"
    try:
        checkpoint("preprocess")
        if low_disk():
            raise AudioError("DISK_LOW")
        with tempfile.TemporaryDirectory(prefix=job_id + "-", dir=ROOT / "inference") as workspace:
            work = Path(workspace)
            mono = work / "mono.wav"
            playable = None if play.is_file() else work / "play.m4a"
            duration, decoded_source = prepare(source, mono, playable, max_duration, suffix, checkpoint)
            if playable is not None:
                playable.replace(play)
            waveform = peaks(mono)
            checkpoint("features")
            features = extract(mono, options["mode"], checkpoint)
            checkpoint("theory")
            whole_key, key_segments = keys(features, duration)
            beat_info = rhythm(features, duration)
            sections = structure(features, duration)
            checkpoint("chords")
            chord_model = VERSION
            model_warnings = []
            wanted = options.get("engine", "auto")
            variant = wanted
            if wanted == "auto":
                can_fuse = options["mode"] != "quick" and available("btc-large") and available("btc-cl-int8")
                variant = "multiview" if can_fuse else "temporal"
            required = {
                "classic": ("btc-large",),
                "temporal": ("btc-large",),
                "fusion": ("btc-large", "btc-cl-int8"),
                "multiview": ("btc-large", "btc-cl-int8"),
                "electronic": ("btc-large", "btc-cl-int8"),
                "electronic-short": ("btc-large", "btc-cl-int8"),
                "ensemble": ("btc-cl-int8", "chordnet-2e1d-int8"),
            }.get(variant, (variant,))
            ready = all(available(name) for name in required)
            if options["mode"] != "quick" and ready:
                try:
                    chords, raw = predict(mono, duration, features.bass, options["smooth"], checkpoint,
                                          variant=variant, beats=beat_info["beats"], keys=key_segments,
                                          harmonic=options["mode"] == "high", chroma=features.chroma)
                finally:
                    load_model.cache_clear()
                versions = {"classic": BTC_VERSION, "temporal": BTC_VERSION + "-temporal",
                            "fusion": "btc-ismir19-btc-cl-int8-fusion",
                            "multiview": MULTIVIEW_MODEL,
                            "electronic": "btc-ismir19-btc-cl-int8-electronic-v1",
                            "electronic-short": "btc-ismir19-btc-cl-int8-short-rc1"}
                chord_model = versions.get(variant, "chordmini-" + variant)
            else:
                chords, raw = recognize(features, duration, options["mode"], options["smooth"])
                if options["mode"] != "quick":
                    model_warnings.append("BTC_MODEL_MISSING")
            del features
            gc.collect()
            notes, warnings, midi_state = [], model_warnings, "disabled"
            midi_profile = options.get("midi_profile", "general")
            if options["transcribe"]:
                checkpoint("transcribe")
                try:
                    notes = transcribe(mono, duration, checkpoint, profile=midi_profile)
                    midi_state = "completed"
                except InterruptedError:
                    raise
                except Exception:
                    LOG.exception("Transcription failed for %s", job_id)
                    warnings.append("MIDI_FAILED")
                    midi_state = "failed"
            original_notes = list(notes)
            stem_audio = {}
            if stem_mode := options.get("stem_mode"):
                checkpoint("separate")
                sources = run_separation(decoded_source, work, decoded_source.suffix.lstrip(".") or suffix, duration)
                selected = {"all": PITCHED_STEMS, "accompaniment": ("bass", "other"),
                            "vocals": ("vocals",), "bass": ("bass",)}[stem_mode]
                for stem, stem_wave in sources.items():
                    checkpoint()
                    compressed = work / f"{stem}.m4a"
                    playback(stem_wave, compressed, duration, "wav")
                    stem_audio[stem] = compressed
                    if stem in selected:
                        checkpoint("stem_transcribe")
                        voice = work / f"{stem}-mono.wav"
                        decode(stem_wave, voice, max_duration + 1, "wav")
                        notes.extend(transcribe(voice, duration, checkpoint, track=f"stem-{stem}"))
                notes.sort(key=lambda event: (event["start"], event["track"], event["pitch"]))
            if original_notes and options["mode"] == "high" and options["smooth"]:
                chords = refine_inversions(chords, projection(original_notes, "bass"))
            annotate(chords, key_segments)
            if raw is not chords:
                annotate(raw, key_segments)
            checkpoint("publish")
            payload = {
                "duration": round(duration, 6), "waveform": waveform, "chords": chords, "raw_chords": raw,
                "key": whole_key, "keys": key_segments, "rhythm": beat_info, "structure": sections,
                "notes": notes, "melody": projection(original_notes, "melody"), "bass": projection(original_notes, "bass"),
                "stems": list(stem_audio),
                "models": {"chord": chord_model, "midi": MODEL_VERSION if options["transcribe"] else None,
                           "midi_decoder": f"{DECODER_VERSION}:{midi_profile}" if options["transcribe"] else None,
                           "separation": SEPARATION_MODEL if stem_audio else None},
                "confidence": {"chord": "BTC mean frame softmax or a bounded transform of the top-two chroma template score margin. Neither is calibrated.",
                               "key": "Correlation margin between the top two key profiles",
                               "midi": "Mean Basic Pitch activation across the predicted note"},
                "midi_state": midi_state, "warnings": warnings,
            }
            with Session(engine) as db:
                if stem_audio:
                    media_lock(db)
                    lock_owner(db, owner)
                    new_bytes = sum(path.stat().st_size for path in stem_audio.values())
                    reserved = db.scalar(select(func.sum(Upload.size)).where(Upload.owner == owner, Upload.done.is_(False))) or 0
                    if stored_bytes(db, owner) + reserved + new_bytes > limit_value(db, "quota_bytes", DEFAULT_QUOTA):
                        raise AudioError("STORAGE_QUOTA")
                    if db.scalar(select(MediaImport.id).where(MediaImport.audio_id == audio_id).limit(1)):
                        if storage_used(db) + new_bytes > quota_bytes(db):
                            raise AudioError("VIDEO_STORAGE_FULL")
                finished = db.execute(update(Job).where(Job.id == job_id, Job.lease == token, Job.cancel.is_(False))
                                      .values(state="complete", stage="complete", lease=None, updated=time.time())
                                      .returning(Job.id)).scalar_one_or_none()
                if finished:
                    written = []
                    try:
                        for stem, prepared in stem_audio.items():
                            destination = ROOT / "stems" / f"{job_id}-{stem}.m4a"
                            prepared.replace(destination)
                            written.append(destination)
                        db.add(Result(id=job_id, payload=payload))
                        db.commit()
                    except Exception:
                        for destination in written:
                            destination.unlink(missing_ok=True)
                        raise
    except AudioError as exc:
        worker_state(job_id, token, state="failed", stage="failed", error=str(exc), lease=None)
    except InterruptedError:
        return
    except Exception:
        LOG.exception("Analysis failed for %s", job_id)
        worker_state(job_id, token, state="failed", stage="failed", error="ANALYSIS_FAILED", lease=None)


def remove_job(db, job):
    export_paths = [ROOT / "exports" / identifier for identifier in
                    db.scalars(select(Export.id).where(Export.job_id == job.id))]
    export_paths.extend((ROOT / "stems").glob(job.id + "-*.m4a"))
    db.delete(job)
    return export_paths


def collect_audio(db, audio):
    if db.scalar(select(Job.id).where(Job.audio_id == audio.id).limit(1)):
        return []
    if db.scalar(select(Upload.id).where(Upload.audio_id == audio.id).limit(1)):
        return []
    files = [ROOT / "audio" / audio.id, ROOT / "playback" / f"{audio.id}.m4a"]
    db.delete(audio)
    return files


def cleanup():
    now = time.time()
    files = []
    directories = []
    with Session(engine) as db:
        owners = list(db.scalars(select(User.id)))
    for owner in owners:
        with Session(engine) as db:
            lock_owner(db, owner)
            user = db.get(User, owner)
            if not user:
                continue
            guest_expired = user.is_guest and not db.scalar(
                select(Login.digest).where(Login.owner == owner, Login.expires > now).limit(1)
            )
            if guest_expired and db.scalar(select(Job.id).where(Job.owner == owner, Job.state.in_(ACTIVE)).limit(1)):
                continue
            expired = select(Upload).where(Upload.owner == owner)
            if not guest_expired:
                expired = expired.where(Upload.updated < now - 72 * 3600)
            for staged in db.scalars(expired):
                directories.append(ROOT / "uploads" / staged.id)
                db.delete(staged)
            expired_jobs = select(Job).where(Job.owner == owner, Job.state.not_in(ACTIVE))
            if not guest_expired:
                expired_jobs = expired_jobs.where(Job.updated < now - user.retention_days * 86400)
            for job in db.scalars(expired_jobs):
                files.extend(remove_job(db, job))
            db.flush()
            for audio in db.scalars(select(Audio).where(Audio.owner == owner)):
                files.extend(collect_audio(db, audio))
            if guest_expired:
                db.flush()
                db.delete(user)
            db.commit()
    with Session(engine) as db:
        for exported in db.scalars(select(Export).where(Export.expires < now)):
            files.append(ROOT / "exports" / exported.id)
            db.delete(exported)
        db.execute(delete(Login).where(Login.expires < now))
        db.execute(delete(Invite).where(Invite.expires < now))
        db.execute(delete(Limit).where(Limit.reset < now))
        db.commit()
    for path in files:
        path.unlink(missing_ok=True)
    for path in directories:
        shutil.rmtree(path, ignore_errors=True)
    for path in (ROOT / "uploads").glob("*.part"):
        if path.is_file() and path.stat().st_mtime < now - 72 * 3600:
            path.unlink(missing_ok=True)


def stop_process(process):
    if process.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill.exe", "/PID", str(process.pid), "/T", "/F"], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=10, check=False)
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    process.wait(timeout=15)


def run_one(job_id, token):
    env = dict(os.environ, OPENBLAS_NUM_THREADS=os.getenv("CHORDLAB_MODEL_THREADS", "1"),
               OMP_NUM_THREADS=os.getenv("CHORDLAB_MODEL_THREADS", "1"), MKL_NUM_THREADS="1", NUMBA_NUM_THREADS="1")
    process = subprocess.Popen([sys.executable, "-m", "app.worker", "--job", job_id, token], env=env,
                               start_new_session=os.name != "nt")
    started = time.monotonic()
    outcome, error = "failed", "WORKER_EXITED"
    try:
        while process.poll() is None:
            heartbeat()
            cancelled = worker_state(job_id, token)
            if cancelled:
                outcome, error = "cancelled", None
                break
            if cancelled is None or time.monotonic() - started > TIMEOUT:
                error = "TASK_TIMEOUT"
                break
            time.sleep(1)
    finally:
        stop_process(process)
        if os.name != "nt" and error == "WORKER_EXITED" and process.returncode == -signal.SIGKILL:
            error = "WORKER_RESOURCE_LIMIT"
        with Session(engine) as db:
            db.execute(update(Job).where(Job.id == job_id, Job.lease == token)
                       .values(state=outcome, stage=outcome, error=error, lease=None, updated=time.time()))
            db.commit()
        with Session(engine) as db:
            complete = db.scalar(select(Job.state).where(Job.id == job_id)) == "complete"
        if not complete:
            for path in (ROOT / "stems").glob(job_id + "-*.m4a"):
                path.unlink(missing_ok=True)
        for path in (ROOT / "inference").glob(job_id + "-*"):
            shutil.rmtree(path, ignore_errors=True)


def run_import(identifier, token):
    process = subprocess.Popen([sys.executable, "-m", "app.worker", "--import", identifier, token],
                               start_new_session=os.name != "nt")
    started = time.monotonic()
    error = "VIDEO_INTERRUPTED"
    try:
        while process.poll() is None:
            heartbeat()
            if not refresh_import(identifier, token):
                break
            if time.monotonic() - started > 255:
                error = "VIDEO_TIMEOUT"
                break
            time.sleep(1)
    finally:
        stop_process(process)
        refresh_import(identifier, token, state="failed", lease=None, error=error)
        for path in (ROOT / "inference").glob(identifier + "-*"):
            shutil.rmtree(path, ignore_errors=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--job", nargs=2)
    parser.add_argument("--import", dest="media_import", nargs=2)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--health", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    if args.health:
        with Session(engine) as db:
            row = db.get(Setting, HEARTBEAT)
            raise SystemExit(0 if row and row.value > time.time() - 45 else 1)
    if args.job:
        process_job(*args.job)
        return
    if args.media_import:
        process_import(*args.media_import)
        return
    initialize()
    last_cleanup = 0
    while True:
        heartbeat()
        if time.monotonic() - last_cleanup >= 300 or not last_cleanup:
            cleanup()
            prune_imports()
            last_cleanup = time.monotonic()
        job = claim()
        remote = None
        if job:
            run_one(*job)
        else:
            remote = claim_import()
            if remote:
                run_import(*remote)
        if args.once:
            return
        if not job and not remote:
            time.sleep(1.5)


if __name__ == "__main__":
    main()
