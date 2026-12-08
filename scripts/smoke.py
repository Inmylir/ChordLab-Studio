"""Upload a real recording and verify an already configured ChordLab instance."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from getpass import getpass
from hashlib import sha256
import json
import os
from pathlib import Path
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", required=True)
    parser.add_argument("--origin")
    parser.add_argument("--user", required=True)
    parser.add_argument("--audio", type=Path, required=True)
    parser.add_argument("--parallel-reads", type=int, default=0, choices=range(0, 9))
    parser.add_argument("--engine", default="auto")
    parser.add_argument("--mode", choices=("standard", "high"), default="standard")
    args = parser.parse_args()
    target = args.target.rstrip("/")
    origin = (args.origin or target).rstrip("/")
    auth = None
    base = "/api/v1"

    def request(path, method="GET", data=None, raw=False, headers=None):
        nonlocal auth
        header = {"Origin": origin, **(headers or {})}
        if auth:
            header["Cookie"] = auth
        if isinstance(data, dict):
            header["Content-Type"] = "application/json"
            data = json.dumps(data).encode("utf-8")
        try:
            with urlopen(Request(target + base + path, data=data, headers=header, method=method), timeout=70) as response:
                content = response.read()
                if path == "/auth/login":
                    values = response.headers["Set-Cookie"]
                    assert "httponly" in values.lower() and "samesite=strict" in values.lower(), "Weak auth cookie"
                    if origin.startswith("https:"):
                        assert "secure" in values.lower(), "Secure session cookie missing"
                    auth = values.split(";", 1)[0]
                if "Range" in header:
                    assert response.status == 206
                    assert "no-store" in response.headers["Cache-Control"]
                return content if raw else json.loads(content) if content else None
        except HTTPError as error:
            raise SystemExit(f"{method} {path}: HTTP {error.code} {error.read(250).decode(errors='replace')}") from None

    assert request("/system/health")["worker"] == "ready"
    password = os.environ.get("CHORDLAB_SMOKE_PASSWORD") or getpass("Password: ")
    request("/auth/login", "POST", {"username":args.user, "password":password})
    data = args.audio.read_bytes()
    request("/system/capabilities")
    info = request("/uploads/init", "POST", {"filename":args.audio.name, "size":len(data),
                                             "resume_key":sha256(data+args.audio.name.encode()).hexdigest()})
    upload = info["id"]
    if not info["audio_id"]:
        chunk = info["chunk_size"]
        for part in range(info["part_count"]):
            if part not in info["received"]:
                request(f"/uploads/{upload}/parts/{part}", "PUT", data[part*chunk:(part+1)*chunk])
        request(f"/uploads/{upload}/complete", "POST")
    started = time.monotonic()
    job = request("/analysis", "POST", {"upload_id":upload,"mode":args.mode,"engine":args.engine,"transcribe":True})
    endpoint = "/analysis/" + job["id"]
    stages = []
    deadline = started + 540
    while job["state"] in {"queued","running"} and time.monotonic() < deadline:
        if not stages or job["stage"] != stages[-1]:
            stages.append(job["stage"])
        time.sleep(1)
        job = request(endpoint + "/status")
    assert job["state"] == "complete", job
    report = request(endpoint)
    notes = request(endpoint + "/notes")["items"]
    chords = request(endpoint + "/chords")["items"]
    wave = request(endpoint + "/waveform")["peaks"]
    assert chords and wave and notes and report["midi_state"] == "completed", report
    assert len(request(endpoint + "/audio", raw=True, headers={"Range":"bytes=0-1023"})) == 1024
    result = request(endpoint + "/export", "POST", {"format":"mid","midi":"transcription"})
    midi = request(result["url"].removeprefix(base), raw=True)
    assert midi[:4] == b"MThd" and midi[8:10] == b"\x00\x01" and len(midi) > 50
    if args.parallel_reads:
        def parallel_check(index):
            suffix = ("/notes", "/waveform", "/chords?source=raw", "/status")[index % 4]
            assert request(endpoint + suffix, raw=True)
        with ThreadPoolExecutor(max_workers=args.parallel_reads) as workers:
            list(workers.map(parallel_check, range(args.parallel_reads * 2)))
    request("/auth/logout", "POST")
    print(json.dumps({"job":job["id"], "wall_seconds":round(time.monotonic()-started,2),
                      "duration":report["duration"],"models":report["models"],"chords":len(chords),"parallel_readers":args.parallel_reads,
                      "notes":len(notes),"peaks":len(wave),"midi_bytes":len(midi),"stages":stages}, ensure_ascii=False))


if __name__ == "__main__":
    main()
