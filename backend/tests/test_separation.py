"""Exercise the optional real Demucs and Basic Pitch path on a licensed recording."""
from collections import Counter
from io import BytesIO
import os
from pathlib import Path
import time
from zipfile import ZipFile

from mido import MidiFile
import pytest

from app.main import API
from app.separation import STEMS, available
from app.worker import claim, process_job
from test_pipeline import client, upload


def test_separation_midi_tracks(client):
    clip = os.getenv("CHORDLAB_SEPARATION_TEST_AUDIO")
    if not clip or not available():
        pytest.skip("Set CHORDLAB_SEPARATION_TEST_AUDIO and a verified Demucs checkpoint")
    started = time.perf_counter()

    staged = upload(client, Path(clip))
    queued = client.post(API + "/analysis", json={"upload_id": staged["id"], "mode": "quick"})
    assert queued.status_code == 202, queued.text
    base = queued.json()["id"]
    task, lease = claim()
    assert task == base
    process_job(task, lease)
    endpoint = API + "/analysis/" + base
    assert client.get(endpoint).json()["state"] == "complete"

    queued = client.post(endpoint + "/separate", json={"source": "all"})
    assert queued.status_code == 202, queued.text
    job = queued.json()["id"]
    assert job != base
    duplicate = client.post(endpoint + "/separate", json={"source": "all"})
    assert duplicate.json()["id"] == job
    task, lease = claim()
    assert task == job
    process_job(task, lease)

    endpoint = API + "/analysis/" + job
    result = client.get(endpoint).json()
    assert result["state"] == "complete", result
    assert set(result["stems"]) == set(STEMS)
    for stem in STEMS:
        response = client.get(endpoint + "/stems/" + stem, headers={"Range": "bytes=0-1023"})
        assert response.status_code == 206 and len(response.content) == 1024
    counts = Counter(row["track"] for row in client.get(endpoint + "/notes").json()["items"])
    assert counts["transcription"] > 0
    expected = {name for name in counts if name.startswith("stem-")}
    assert len(expected) >= 2, counts
    exported = client.post(endpoint + "/export", json={"format": "zip"})
    assert exported.status_code == 201, exported.text
    with ZipFile(BytesIO(client.get(exported.json()["url"]).content)) as archive:
        midi = MidiFile(file=BytesIO(archive.read("multitrack.mid")))
        assert midi.type == 1
        assert {track.name for track in midi.tracks[1:]} == expected
        original = MidiFile(file=BytesIO(archive.read("transcription.mid")))
        assert [track.name for track in original.tracks[1:]] == ["transcription"]
    print(f"Stem pipeline {time.perf_counter() - started:.2f}s, MIDI notes {dict(counts)}")
