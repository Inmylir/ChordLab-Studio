import hashlib
from io import BytesIO
from pathlib import Path
import secrets
import time
from zipfile import ZipFile

from fastapi.testclient import TestClient
from mido import MidiFile
import numpy as np
import pytest
import soundfile
from sqlalchemy.orm import Session

from app.audio import RATE, decode, run_ffmpeg
from app.auth import PASSWORDS
from app.db import CHUNK, Job, ROOT, User, engine
from app.main import API, app, fingerprint
from app.worker import claim, process_job


@pytest.fixture(scope="module")
def client():
    secret = secrets.token_urlsafe(24)
    username = "studio-" + secrets.token_hex(6)
    with TestClient(app, headers={"Origin": "http://testserver"}) as client:
        with Session(engine) as db:
            db.add(User(username=username, password=PASSWORDS.hash(secret), is_admin=True))
            db.commit()
        login = client.post(API + "/auth/login", json={"username":username,"password":secret})
        assert login.status_code == 200
        yield client


@pytest.fixture(scope="module")
def samples(tmp_path_factory):
    dir_ = tmp_path_factory.mktemp("recordings")
    # Deterministic signal for functional assertions. Formal evaluation uses recorded music.
    tracks = []
    for base in ((48,60,64,67),(45,57,60,64),(41,57,60,65),(43,55,59,62))*2:
        x = np.arange(RATE * 2) / RATE
        buffer = np.zeros_like(x)
        for midi in base:
            frequency = 440 * 2 ** ((midi - 69) / 12)
            partials = sum(np.sin(2*np.pi*frequency*h*x)/h**1.6 for h in range(1,5))
            buffer += .10 * partials * (np.minimum(x*70,1)) * np.exp(-1.3*(x % .5))
        tracks.extend(buffer)
    raw = dir_ / "test.wav"
    soundfile.write(raw, np.array(tracks, dtype="float32"), RATE)
    for name, args in (("mp3", ["-codec:a","libmp3lame"]), ("flac", ["-codec:a","flac"]),
                       ("ogg", ["-codec:a","libvorbis"]), ("aac", ["-codec:a","aac"]), ("m4a", ["-codec:a","aac"]),
                       ("aiff", ["-codec:a","pcm_s16be"])):
        run_ffmpeg(raw, dir_ / ("test." + name), args)
    run_ffmpeg(raw, dir_ / "test.mp4", ["-c:a", "aac"])
    large = dir_ / "test-large.wav"
    soundfile.write(large, np.tile(np.array(tracks[:RATE*2], dtype="float32"), (55,2)).reshape(-1,2), RATE)
    assert large.stat().st_size > CHUNK
    return dir_


def initialize_upload(client, name, contents):
    response = client.post(API + "/uploads/init", json={"filename":name,"size":len(contents),
                                                         "resume_key":hashlib.sha256(name.encode()+contents).hexdigest()})
    assert response.status_code == 200, response.text
    return response.json()


def upload(client, file):
    blob = file.read_bytes()
    session = initialize_upload(client, file.name, blob)
    if session["audio_id"]:
        return session
    path = API + "/uploads/" + session["id"]
    for part in range(session["part_count"]):
        reply = client.put(f"{path}/parts/{part}", content=blob[part*CHUNK:(part+1)*CHUNK])
        assert reply.status_code == 204, reply.text
    response = client.post(path + "/complete")
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("suffix", ["wav","mp3","flac","aac","m4a","mp4","ogg","aiff"])
def test_upload_formats(client, samples, suffix, tmp_path):
    current = upload(client, samples / ("test." + suffix))
    assert current["audio_id"]
    stored = ROOT / "audio" / current["audio_id"]
    assert 15.9 <= decode(stored, tmp_path / "decoded.wav", 30, suffix) <= 16.1


def test_pause_resume_and_bad_chunk(client, samples):
    blob = (samples / "test-large.wav").read_bytes()
    current = initialize_upload(client, "large.wav", blob)
    path = API + "/uploads/" + current["id"]
    assert client.post(path + "/complete").status_code == 409
    assert client.put(path + "/parts/0", content=blob[:20]).status_code == 422
    assert client.put(path + "/parts/0", content=blob[:CHUNK]).status_code == 204
    resumed = initialize_upload(client, "large.wav", blob)
    assert resumed["id"] == current["id"] and resumed["received"] == [0]
    for part in range(1, resumed["part_count"]):
        assert client.put(f"{path}/parts/{part}", content=blob[part*CHUNK:(part+1)*CHUNK]).status_code == 204
    assert client.post(path + "/complete").status_code == 200


def midi_from_response(client, endpoint, options):
    response = client.post(endpoint+"/export", json={"format":"mid", **options})
    assert response.status_code == 201, response.text
    download = client.get(response.json()["url"])
    assert download.status_code == 200
    midi = MidiFile(file=BytesIO(download.content))
    assert midi.type == 1
    for track in midi.tracks:
        on = set()
        for msg in track:
            if msg.type == "note_on":
                assert msg.note not in on and 0 < msg.velocity <= 127
                on.add(msg.note)
            if msg.type == "note_off":
                on.remove(msg.note)
        assert not on
    assert any(msg.type == "note_on" for track in midi.tracks for msg in track)
    return response.json()["url"]


@pytest.mark.parametrize("mode", ["quick", "standard", "high"])
@pytest.mark.parametrize("transcribe", [True, False])
def test_auto_cache_tracks_model_availability(monkeypatch, tmp_path, mode, transcribe):
    import app.main as main
    monkeypatch.setenv("CHORDLAB_MODEL_PATH", str(tmp_path))
    opts = dict(engine="auto", mode=mode, transcribe=transcribe, smooth=True)
    assert main.chord_engines() == []
    degraded = fingerprint(opts)
    for ext in ("json", "onnx"):
        (tmp_path / f"btc-large.{ext}").touch()
    single = fingerprint(opts)
    for ext in ("json", "onnx"):
        (tmp_path / f"btc-cl-int8.{ext}").touch()
    assert len({degraded, single, fingerprint(opts)}) == 3
    assert main.chord_engines() == ["multiview", "electronic", "electronic-short"]
    assert main.default_chord_model(main.chord_engines()) == "btc-ismir19-btc-cl-int8-multiview-v1"
    assert fingerprint(opts) == fingerprint(dict(opts, engine="multiview"))
    assert fingerprint(opts) != fingerprint(dict(opts, engine="electronic"))


def test_retired_engines_are_not_api_choices():
    from app.contracts import Analyze, Options
    from app.main import job_options
    from pydantic import ValidationError
    schema = Analyze.model_json_schema()["properties"]["engine"]
    assert schema["enum"] == ["multiview", "electronic", "electronic-short"]
    assert schema["default"] == "multiview"
    for old in ("auto", "classic", "temporal", "fusion", "ensemble", "btc-cl-int8", "chordnet-2e1d-int8"):
        assert job_options(Options(engine=old))["engine"] == "multiview"
    with pytest.raises(ValidationError):
        Options(engine="unrecognized")


def test_analysis_real_dsp_and_access(client, samples):
    uploaded = upload(client, samples / "test.wav")
    body = {"upload_id":uploaded["id"],"mode":"standard","transcribe":True}
    response = client.post(API+"/analysis", json=body)
    assert response.status_code == 202, response.text
    id_ = response.json()["id"]
    endpoint = API + "/analysis/" + id_
    assert client.get(endpoint + "/status").json()["state"] == "queued"
    task, token = claim()
    assert task == id_
    process_job(task, token)
    summary = client.get(endpoint).json()
    assert summary["state"] == "complete", summary
    assert summary["midi_state"] == "completed", summary
    assert summary["models"]["midi_decoder"] == "sample-clock-v1:general"
    caps = client.get(API + "/system/capabilities").json()
    if "multiview" in caps["chord_engines"]:
        assert caps["chord_engine"] == summary["models"]["chord"] == "btc-ismir19-btc-cl-int8-multiview-v1"
    assert summary["duration"] == 16
    assert summary["rhythm"]["bpm"]
    assert len(summary["keys"]) == 1 and "confidence" in summary["key"]
    wave = client.get(endpoint+"/waveform").json()
    assert wave["step"] > 0 and max(abs(row[1]) for row in wave["peaks"]) > .1
    chords = client.get(endpoint+"/chords").json()
    assert len(chords["items"]) >= 3
    assert all(a["end"] <= b["start"] + .000001 for a,b in zip(chords["items"],chords["items"][1:]))
    assert chords["items"][-1]["end"] == summary["duration"]
    audio = client.get(endpoint+"/audio", headers={"Range":"bytes=0-1023"})
    assert audio.status_code == 206 and len(audio.content) == 1024
    assert audio.headers["cache-control"] == "private, no-store"
    changed = [{"start":row["start"],"end":row["end"],"chord":row["chord"]} for row in chords["items"]]
    changed[0]["chord"] = "Cm7"
    edit = client.patch(endpoint+"/chords", json={"version":0,"items":changed})
    assert edit.status_code == 200 and edit.json()["items"][0]["chord"] == "Cm7"
    assert client.patch(endpoint+"/chords", json={"version":0,"items":changed}).status_code == 409
    assert client.patch(endpoint+"/chords", json={"version":1,"items":None}).json()["items"] == chords["items"]
    assert client.get(endpoint+"/chords").json() == {"version": 2, "items": chords["items"]}
    notes_response = client.get(endpoint+"/notes")
    assert notes_response.headers["content-type"] == "application/json"
    assert notes_response.headers["cache-control"] == "private, no-store"
    notes = notes_response.json()
    original_velocity = notes["items"][0]["velocity"]
    assert len({n["pitch"] for n in notes["items"]}) >= 5
    assert any(a["pitch"] != b["pitch"] and b["start"] < a["end"]
               for a,b in zip(notes["items"],notes["items"][1:]))
    first_note = notes["items"][0]
    changed_velocity = 77 if original_velocity != 77 else 78
    first_note["velocity"] = changed_velocity
    edited_notes = client.patch(endpoint+"/notes", json=notes)
    assert edited_notes.status_code == 200, edited_notes.text
    assert any(n["velocity"] == changed_velocity and n["start"] == first_note["start"] and n["pitch"] == first_note["pitch"]
               for n in edited_notes.json()["items"])
    assert client.get(endpoint+"/notes").json() == edited_notes.json()
    assert client.get(endpoint+"/notes?source=optimized").json()["items"][0]["velocity"] == original_velocity
    assert client.patch(endpoint+"/notes", json={"version":1,"items":[]}).status_code == 200
    assert client.get(endpoint+"/notes").json() == {"version": 2, "items": []}
    assert client.patch(endpoint+"/notes", json={"version":2,"items":None}).status_code == 200
    assert client.get(endpoint+"/notes").json()["items"][0]["velocity"] == original_velocity
    export_url = midi_from_response(client, endpoint, {"midi":"transcription"})
    midi_from_response(client, endpoint, {"midi":"chords","style":"arpeggio","voicing":"smooth"})
    bundle = client.post(endpoint+"/export",json={"format":"zip"}).json()
    bundle_file = client.get(bundle["url"]).content
    assert {"chords.lab","transcription.mid","analysis.json"} <= set(ZipFile(BytesIO(bundle_file)).namelist())
    assert client.post(API+"/analysis", json=body).json()["cached"] is True
    invite = client.post(API+"/admin/invites").json()["invite"]
    with TestClient(app, headers={"Origin":"http://testserver"}) as other:
        response = other.post(API+"/auth/register",json={"username":"other","password":secrets.token_urlsafe(24),"invite":invite})
        assert response.status_code == 201, response.text
        assert other.get(endpoint+"/audio").status_code == 404
        assert other.post(endpoint+"/transcribe", json={"profile":"piano"}).status_code == 404
        assert other.get(export_url).status_code == 404
        assert other.get(API+"/uploads/"+uploaded["id"]).status_code == 404
        assert other.get(API+"/history").json()["items"] == []
        assert other.get(API+"/history", params={"q":"test"}).json()["items"] == []
        assert other.post(API+"/admin/invites").status_code == 403
    assert client.get(API+"/history", params={"q":"TEST.WAV"}).json()["items"]
    assert not client.get(API+"/history", params={"q":"%"}).json()["items"]
    assert client.get(API+"/history", params={"q":"x"*121}).status_code == 422
    assert client.get(API+"/history").json()["items"]
    assert client.delete(endpoint).status_code == 204
    assert client.get(endpoint).status_code == 404


def test_piano_transcription_profile(client, samples):
    staged = upload(client, samples / "test.wav")
    job = client.post(API + "/analysis", json={"upload_id": staged["id"], "mode": "quick"}).json()
    task, token = claim()
    assert task == job["id"]
    process_job(task, token)

    quick = client.get(f"{API}/analysis/{task}").json()
    assert quick["options"]["engine"] == "multiview"
    assert quick["midi_state"] == "disabled"
    caps = client.get(API+"/system/capabilities").json()
    assert quick["models"]["chord"] == caps["chord_engine"]
    with Session(engine) as db:
        old = db.get(Job, task)
        old.options = dict(old.options, engine="classic")
        db.commit()
    path = f"{API}/analysis/{task}/transcribe"
    assert client.post(path, json={"profile": "unknown"}).status_code == 422
    response = client.post(path, json={"profile": "piano"})
    assert response.status_code == 202, response.text
    assert response.json()["options"]["engine"] == "multiview"
    piano_job, token = claim()
    assert piano_job == response.json()["id"] and piano_job != task
    process_job(piano_job, token)

    endpoint = f"{API}/analysis/{piano_job}"
    summary = client.get(endpoint).json()
    assert summary["models"]["midi_decoder"] == "sample-clock-v1:piano"
    assert summary["midi_state"] == "completed"
    midi_from_response(client, endpoint, {"midi": "transcription"})
    assert client.post(path, json={"profile": "piano"}).json()["cached"] is True
    retry = client.post(f"{API}/analysis/{task}/retry").json()
    assert retry["options"]["engine"] == "multiview"
    assert client.get(f"{API}/analysis/{task}").json()["options"]["engine"] == "classic"
    assert client.post(f"{API}/analysis/{retry['id']}/cancel").is_success


def test_csrf_and_stale_job(client, samples):
    assert client.post(API+"/admin/invites",headers={"Origin":"https://different.example"}).status_code == 403
    staged = upload(client,samples/"test.flac")
    job = client.post(API+"/analysis",json={"upload_id":staged["id"],"mode":"quick"}).json()
    id_, token = claim()
    assert id_ == job["id"]
    with Session(engine) as db:
        db.get(Job,id_).updated = time.time()-80
        db.commit()
    restored, new_token = claim()
    assert restored == id_ and token != new_token
    response = client.post(API+"/analysis/"+id_+"/cancel")
    assert response.json()["cancel"]
    assert client.delete(API+"/auth/data").status_code == 409
    with Session(engine) as db:
        row = db.get(Job,id_)
        row.state = "cancelled"
        row.stage = "cancelled"
        db.commit()
    assert client.delete(API+"/auth/data").status_code == 204
    assert client.get(API+"/history").json()["items"] == []
    assert client.get(API+"/auth/me").status_code == 200


def test_video_import_quota_public_metadata_and_expiration(client, samples, monkeypatch):
    from app import media
    from app.db import MediaImport

    monkeypatch.setenv("CHORDLAB_FETCH_URL", "http://extractor")
    monkeypatch.setenv("CHORDLAB_VIDEO_STORAGE_MB", "192")
    link = "https://commons.wikimedia.org/wiki/File:Example.ogg"
    initial = client.post(API + "/video-imports", json={"url":link, "mode":"quick", "publish":True})
    assert initial.status_code == 202, initial.text
    ticket = initial.json()["id"]
    assert client.post(API + "/video-imports", json={"url":link}).json()["id"] == ticket
    another = client.post(API + "/video-imports", json={"url":"https://youtu.be/abcdefghijk"})
    assert another.status_code == 507 and another.json()["detail"] == "VIDEO_STORAGE_FULL"

    def sample_response(_url, _duration, output):
        content = (samples / "test.m4a").read_bytes()
        output.write_bytes(content)
        return "Licensed example", len(content), hashlib.sha256(content).hexdigest()

    monkeypatch.setattr(media, "receive", sample_response)
    assert media.claim_import()[0] == ticket
    with Session(engine) as db:
        token = db.get(MediaImport, ticket).lease
    media.process_import(ticket, token)
    task = client.get(API + "/video-imports/" + ticket).json()
    assert task["state"] == "ready", task
    job_id, lease = claim()
    assert job_id == task["analysis_id"]
    process_job(job_id, lease)
    endpoint = API + "/analysis/" + job_id
    assert client.get(endpoint).json()["state"] == "complete"
    assert client.get(endpoint + "/audio", headers={"Range":"bytes=0-99"}).status_code == 206

    with TestClient(app) as guest:
        items = guest.get(API + "/public/recent").json()["items"]
        assert any(track["title"] == "Licensed example" and track["url"] == link and track["id"] == job_id for track in items)
        assert all("analysis_id" not in track and "owner" not in track for track in items)
        assert guest.get(endpoint + "/audio").status_code == 401
        assert guest.get(API + "/video-imports/" + ticket).status_code == 401

    with Session(engine) as db:
        db.get(MediaImport, ticket).expires = time.time() - 1
        db.commit()
    media.prune_imports()
    assert client.get(endpoint + "/audio").json()["detail"] == "VIDEO_AUDIO_EXPIRED"
    assert client.get(endpoint + "/chords").json()["items"]
    assert client.get(API + "/public/analyses/" + job_id).json()["chords"]
    assert client.get(endpoint).json()["video_source"]["expired"]
    assert client.patch(endpoint + "/visibility", json={"published":False}).json() == {"published":False}
    assert not any(track["url"] == link for track in client.get(API + "/public/recent").json()["items"])
    assert client.post(API + "/video-imports", json={"url":"https://youtu.be/abcdefghijk"}).status_code == 202


def test_guest_can_analyze_and_export_in_the_same_browser(samples):
    from app.auth import GUEST_COOKIE, digest
    from app.db import Login, PublishedReport
    from app.worker import cleanup

    headers = {"Origin": "http://testserver"}
    with TestClient(app, headers=headers) as guest, TestClient(app, headers=headers) as other:
        assert guest.get(API + "/auth/me").status_code == 401
        assert guest.post(API + "/auth/guest", headers={"Origin": "https://different.example"}).status_code == 403
        created = guest.post(API + "/auth/guest")
        assert created.status_code == 200 and created.json()["guest"] is True
        assert "HttpOnly" in created.headers["set-cookie"] and "Max-Age=86400" in created.headers["set-cookie"]
        assert guest.post(API + "/auth/guest").json() == created.json()
        assert guest.get(API + "/admin/jobs").status_code == 403
        assert guest.post(API + "/video-imports", json={"url": "https://youtu.be/abcdefghijk"}).status_code == 403

        uploaded = upload(guest, samples / "test.wav")
        queued = guest.post(API + "/analysis", json={"upload_id": uploaded["id"], "mode": "quick"})
        assert queued.status_code == 202
        job_id = queued.json()["id"]
        public = API + "/public/analyses/" + job_id
        assert other.get(public).status_code == 404
        identifier, lease = claim()
        assert identifier == job_id
        process_job(identifier, lease)
        endpoint = API + "/analysis/" + job_id
        assert guest.get(endpoint).json()["state"] == "complete"
        assert guest.get(API + "/history").json()["items"][0]["id"] == job_id
        feed = guest.get(API + "/public/recent").json()["items"]
        title = next(row["title"] for row in feed if row["id"] == job_id)
        found = guest.get(API + "/public/recent", params={"q":title}).json()["items"]
        assert any(r["id"] == job_id for r in found)
        assert not guest.get(API + "/public/recent", params={"q":"%_not-present"}).json()["items"]
        assert guest.get(endpoint + "/audio", headers={"Range": "bytes=0-99"}).status_code == 206
        assert guest.get(endpoint).json()["public_report"] is True
        shown = other.get(public).json()
        assert shown["detailed"] and shown["title"] == "test"
        assert shown["chords"] == guest.get(endpoint + "/chords?source=optimized").json()["items"]
        assert set(shown) == {"id", "title", "provider", "url", "completed", "duration", "key", "bpm", "meter", "detailed",
                              "chords", "keys", "rhythm", "structure", "notes", "midi_state"}
        assert other.get(public).headers["Cache-Control"] == "private, no-store"
        output = midi_from_response(guest, endpoint, {"midi": "chords"})
        assert other.post(API + "/auth/guest").json()["guest"]
        assert other.get(endpoint).status_code == 404
        for resource in ("audio", "waveform", "notes", "chords", "stems/bass"):
            assert other.get(endpoint + "/" + resource).status_code == 404
        assert other.patch(endpoint + "/visibility", json={"published": False}).status_code == 404
        assert other.get(output).status_code == 404
        assert guest.patch(endpoint + "/visibility", json={"published": False}).status_code == 200
        assert other.get(public).status_code == 404
        assert all(row["id"] != job_id for row in other.get(API + "/public/recent").json()["items"])
        assert guest.patch(endpoint + "/visibility", json={"published": True}).status_code == 200
        assert other.get(public).json()["detailed"]
        with Session(engine) as db:
            db.delete(db.get(PublishedReport, job_id))  # A listing published before full reports were introduced.
            db.commit()
        summary = other.get(public).json()
        assert summary["detailed"] is False and "chords" not in summary and "notes" not in summary
        assert guest.patch(endpoint + "/visibility", json={"published": True}).status_code == 200

        account_password = secrets.token_urlsafe(24)
        with Session(engine) as db:
            db.add(User(username="guest-switch-admin", password=PASSWORDS.hash(account_password), is_admin=True))
            db.commit()
        guest_login = guest.cookies.get(GUEST_COOKIE)
        assert guest.post(API + "/auth/login", json={"username": "guest-switch-admin",
                                                     "password": account_password}).json()["admin"]
        assert guest.get(API + "/admin/jobs").status_code == 200
        assert guest.get(endpoint).status_code == 404
        assert guest.post(API + "/auth/logout").status_code == 204
        assert guest.get(endpoint).status_code == 200

        with Session(engine) as db:
            login = db.get(Login, digest(guest_login))
            owner_id = login.owner
            login.expires = time.time() - 1
            db.commit()
        cleanup()
        assert other.get(public).status_code == 404
        with Session(engine) as db:
            assert db.get(User, owner_id) is None
            assert db.get(Job, job_id) is None
        assert guest.get(endpoint).status_code == 401
