"""Verify a licensed public video link from import through analysis and public metadata."""
import argparse
from getpass import getpass
import json
import os
import time
from urllib.request import Request, urlopen


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", required=True)
    parser.add_argument("--origin")
    parser.add_argument("--user", required=True)
    parser.add_argument("--video", required=True)
    parser.add_argument("--private", action="store_true")
    parser.add_argument("--mode", default="standard", choices=("standard", "quick", "high"))
    args = parser.parse_args()
    target = args.target.rstrip("/")
    origin = args.origin or target
    cookie = ""
    prefix = "/api/v1"

    def request(path, method="GET", payload=None, anonymous=False, raw=False, headers=None):
        nonlocal cookie
        options = {"Origin": origin, **(headers or {})}
        if cookie and not anonymous:
            options["Cookie"] = cookie
        body = json.dumps(payload).encode() if payload is not None else None
        if body is not None:
            options["Content-Type"] = "application/json"
        with urlopen(Request(target + prefix + path, data=body, method=method, headers=options), timeout=35) as response:
            if path == "/auth/login":
                cookie = response.headers["Set-Cookie"].split(";", 1)[0]
            return response.read() if raw else json.load(response)

    assert request("/system/health")["worker"] == "ready"
    assert request("/system/capabilities")["video_import"]
    request("/auth/login", "POST", {"username":args.user,
            "password":os.environ.get("CHORDLAB_SMOKE_PASSWORD") or getpass("Password: ")})
    started = time.monotonic()
    ticket = request("/video-imports", "POST", {"url":args.video, "mode":args.mode, "publish":not args.private})
    stages = []
    while ticket["state"] in {"queued", "fetching"} and time.monotonic() - started < 300:
        if not stages or stages[-1] != ticket["state"]:
            stages.append(ticket["state"])
        time.sleep(1.0)
        ticket = request("/video-imports/" + ticket["id"])
    if ticket["state"] != "ready":
        raise SystemExit(json.dumps({"video":args.video, "provider":ticket["provider"], "error":ticket["error"],
                                     "state":ticket["state"]}, ensure_ascii=False))
    endpoint = "/analysis/" + ticket["analysis_id"]
    status = request(endpoint + "/status")
    while status["state"] in {"queued", "running"} and time.monotonic() - started < 480:
        time.sleep(1.0)
        status = request(endpoint + "/status")
    assert status["state"] == "complete", status.get("error")
    report = request(endpoint)
    chords = request(endpoint + "/chords")["items"]
    beats = request(endpoint + "/beats")
    assert chords and report["duration"] > 0 and "beats" in beats
    assert len(request(endpoint + "/audio", raw=True, headers={"Range":"bytes=0-1023"})) == 1024
    if args.mode != "quick":
        output = request(endpoint + "/export", "POST", {"format":"mid"})
        midi = request(output["url"].removeprefix(prefix), raw=True)
        assert midi.startswith(b"MThd")
    recent = request("/public/recent", anonymous=True)["items"]
    assert report["published"] == (not args.private)
    if not args.private:
        assert any(item["url"] == report["video_source"]["url"] for item in recent)
    assert all("owner" not in item and "analysis_id" not in item for item in recent)
    print(json.dumps({"video":args.video, "provider":ticket["provider"], "wall_seconds":round(time.monotonic()-started, 2),
                      "duration":report["duration"], "chords":len(chords), "bpm":beats["bpm"],
                      "models":report["models"], "public":not args.private, "fetched_stages":stages}, ensure_ascii=False))


if __name__ == "__main__":
    main()
