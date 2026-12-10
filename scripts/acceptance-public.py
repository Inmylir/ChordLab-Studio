"""End-to-end checks for a live ChordLab HTTPS site using two isolated sessions."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from getpass import getpass
from hashlib import sha256
import json
import os
from pathlib import Path
import struct
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen


class Client:
    def __init__(self, origin):
        self.origin = origin.rstrip("/")
        self.cookie = None

    def request(self, path, method="GET", data=None, expected=200, headers=None, raw=False):
        modifiers = {"User-Agent": "ChordLab-Acceptance/1.0", "Origin": self.origin, **(headers or {})}
        if self.cookie:
            modifiers["Cookie"] = self.cookie
        if isinstance(data, dict):
            modifiers["Content-Type"] = "application/json"
            data = json.dumps(data).encode()
        request = Request(self.origin + "/api/v1" + path, data=data, headers=modifiers, method=method)
        try:
            response = urlopen(request, timeout=80)
        except HTTPError as error:
            response = error
        with response:
            assert response.code == expected, f"{method} {path} returned {response.code}, expected {expected}"
            content = response.read()
            header = response.headers
        if "cache-control" in header:
            assert "no-store" in header["cache-control"]
        assert header.get("cf-cache-status", "").upper() not in {"HIT", "STALE", "UPDATING"}
        return (content if raw else json.loads(content) if content else None), header

    def login(self, name, password):
        _, headers = self.request("/auth/login", "POST", {"username": name, "password": password})
        self.set_cookie(headers)

    def start_guest(self):
        profile, headers = self.request("/auth/guest", "POST")
        assert profile["guest"] and not profile["admin"]
        self.set_cookie(headers)
        self.request("/admin/jobs", expected=403)

    def set_cookie(self, headers):
        cookie = headers["Set-Cookie"]
        for value in ("secure", "httponly", "samesite=strict"):
            assert value in cookie.lower(), "Unexpected authentication cookie"
        self.cookie = cookie.split(";", 1)[0]


def upload(owner, other, file, require_multiple=True):
    digest = sha256()
    with file.open("rb") as stream:
        for piece in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(piece)
    metadata = {"filename": file.name, "size": file.stat().st_size, "resume_key": digest.hexdigest()}
    report, _ = owner.request("/uploads/init", "POST", metadata)
    path = "/uploads/" + report["id"]
    if require_multiple:
        assert report["part_count"] >= 2, "Use a new sample larger than one upload chunk"
    other.request(path, expected=404)
    byte_size = report["chunk_size"]
    with file.open("rb") as stream:
        for index, part in enumerate(iter(lambda: stream.read(byte_size), b"")):
            section = f"{path}/parts/{index}"
            owner.request(section, "PUT", part, expected=204)
            if index == 0:
                resumed, _ = owner.request("/uploads/init", "POST", metadata)
                assert resumed["id"] == report["id"] and resumed["received"] == [0], resumed
    owner.request(path + "/complete", "POST")
    return report["id"], report["part_count"]


def finished_analysis(owner, job):
    endpoint = "/analysis/" + job["id"]
    started = time.monotonic()
    while job["state"] in {"queued", "running"} and time.monotonic() - started < 480:
        time.sleep(1)
        job, _ = owner.request(endpoint + "/status")
    assert job["state"] == "complete", job["state"]
    report, _ = owner.request(endpoint)
    assert report["midi_state"] == "completed" and report["models"]["chord"]
    return endpoint, report, round(time.monotonic() - started, 2)


def export_midi(owner, other, guest, endpoint):
    export, _ = owner.request(endpoint + "/export", "POST", {"format": "mid"}, expected=201)
    midi_path = export["url"].removeprefix("/api/v1")
    midi, midi_headers = owner.request(midi_path, raw=True)
    assert midi[:4] == b"MThd" and struct.unpack(">H", midi[8:10]) == (1,)
    assert "no-store" in midi_headers["Cache-Control"]
    other.request(midi_path, expected=404)
    guest.request(midi_path, expected=401)
    return midi


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", required=True)
    parser.add_argument("--guest", action="store_true", help="Use private guest sessions")
    parser.add_argument("--owner")
    parser.add_argument("--other")
    parser.add_argument("--audio", type=Path, required=True)
    parser.add_argument("--allow-single-part", action="store_true", help="Allow a small regression fixture")
    parser.add_argument("--piano", action="store_true", help="Verify the piano profile on the same audio after general analysis")
    parser.add_argument("--midi-output", type=Path, help="Save the verified MIDI locally. With --piano saves the piano export.")
    args = parser.parse_args()
    if not args.target.startswith("https://"):
        parser.error("Public acceptance requires an HTTPS origin.")
    owner, other, guest = (Client(args.target) for _ in range(3))
    _, _ = guest.request("/system/health")
    recent, _ = guest.request("/public/recent")
    assert "items" in recent
    if args.guest:
        owner.start_guest()
        other.start_guest()
    else:
        if not (args.owner and args.other):
            parser.error("Supply --owner and --other, or use --guest.")
        owner.login(args.owner, os.environ.get("CHORDLAB_ACCEPT_OWNER_PASSWORD") or getpass("Owner account password: "))
        other.login(args.other, os.environ.get("CHORDLAB_ACCEPT_OTHER_PASSWORD") or getpass("Other account password: "))
    upload_id, parts = upload(owner, other, args.audio, require_multiple=not args.allow_single_part)
    job, _ = owner.request("/analysis", "POST", {"upload_id": upload_id, "mode": "standard"}, expected=202)
    endpoint, report, elapsed = finished_analysis(owner, job)
    with ThreadPoolExecutor(max_workers=4) as workers:
        wave, chords, notes, beats = [response[0] for response in workers.map(
            owner.request, (endpoint + p for p in ("/waveform", "/chords", "/notes", "/beats"))
        )]
    assert wave["peaks"] and chords["items"] and notes["items"] and "beats" in beats
    audio, headers = owner.request(endpoint + "/audio", expected=206, headers={"Range": "bytes=0-1023"}, raw=True)
    assert len(audio) == 1024 and headers["Content-Range"].startswith("bytes 0-1023/")
    assert "no-store" in headers["Cache-Control"]
    other.request(endpoint, expected=404)
    other.request(endpoint + "/notes", expected=404)
    other.request(endpoint + "/audio", expected=404)
    guest.request(endpoint + "/audio", expected=401)
    midi = export_midi(owner, other, guest, endpoint)
    result = {"elapsed_analysis_seconds": elapsed, "bytes": args.audio.stat().st_size,
              "parts": parts, "duration": report["duration"], "chords": len(chords["items"]),
              "notes": len(notes["items"]), "midi_bytes": len(midi),
              "range": "206 bytes 0-1023", "cache_status": headers.get("CF-Cache-Status"), "isolation": "passed"}
    if args.piano:
        assert report["models"]["midi_decoder"] == "sample-clock-v1:general"
        action = endpoint + "/transcribe"
        request = {"profile": "piano"}
        other.request(action, "POST", request, expected=404)
        piano, _ = owner.request(action, "POST", request, expected=202)
        assert piano["id"] != job["id"]
        piano_endpoint, piano_report, piano_elapsed = finished_analysis(owner, piano)
        profile = piano_report["models"]["midi_decoder"]
        assert profile == "sample-clock-v1:piano"
        piano_notes, _ = owner.request(piano_endpoint + "/notes")
        assert piano_notes["items"] and piano_notes["items"] != notes["items"]
        midi = export_midi(owner, other, guest, piano_endpoint)
        cached, _ = owner.request(action, "POST", request, expected=202)
        assert cached["cached"] is True
        result["piano"] = {"profile": profile, "seconds": piano_elapsed,
                           "notes": len(piano_notes["items"]), "midi_bytes": len(midi)}
    if args.midi_output:
        args.midi_output.write_bytes(midi)
    if not args.guest:
        owner.request("/auth/logout", "POST", expected=204)
        owner.request(endpoint + "/notes", expected=401)
        other.request("/auth/logout", "POST", expected=204)
    print(json.dumps(result))


if __name__ == "__main__":
    main()
