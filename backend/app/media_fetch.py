"""Private, bounded audio extraction service. Each extraction runs in a fresh process."""
import base64
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
from threading import Lock, Thread
import time
from urllib.error import HTTPError
from urllib.parse import quote, unquote, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from .media_policy import AUDIO_LIMIT, RETENTION_SECONDS, SOURCE_LIMIT, clean_title, parse_video, safe_media_name

PROXY = os.getenv("CHORDLAB_EGRESS_PROXY", "")
MAX_SECONDS = 1800
DEADLINE = 220
EXTRACTING = Lock()


class FetchError(Exception):
    pass


def command(args, timeout=35):
    result = subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            check=False, timeout=timeout)
    if result.returncode:
        raise FetchError("VIDEO_DECODE_FAILED")
    return result.stdout


class CommonsRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        try:
            address = urlsplit(newurl)
            prefix = "/wiki/Special:Redirect/file/"
            name = unquote(address.path.removeprefix(prefix), errors="strict")
            if (address.scheme == "https" and address.netloc == "commons.wikimedia.org"
                    and address.path.startswith(prefix) and safe_media_name(name)):
                canonical = "https://commons.wikimedia.org" + prefix + quote(name)
                return super().redirect_request(req, fp, code, msg, headers, canonical)
            provider, canonical = parse_video(newurl)
            if provider == "wikimedia" and urlsplit(canonical).hostname == "upload.wikimedia.org":
                return super().redirect_request(req, fp, code, msg, headers, canonical)
        except ValueError:
            pass
        raise FetchError("VIDEO_REDIRECT_UNSUPPORTED")


def public_opener():
    return build_opener(ProxyHandler({"https": PROXY} if PROXY else {}), CommonsRedirect())


def fetch_media_file(opener, url, folder):
    path = folder / "video"
    request = Request(url, headers={"User-Agent": "ChordLabStudio/0.2 (audio analysis service)"})
    with opener.open(request, timeout=12) as source, path.open("wb") as output:
        if urlsplit(source.url).hostname not in {"upload.wikimedia.org", "video.blender.org"}:
            raise FetchError("VIDEO_REDIRECT_UNSUPPORTED")
        declared = source.headers.get("Content-Length")
        if declared and int(declared) > SOURCE_LIMIT:
            raise FetchError("VIDEO_TOO_LARGE")
        received = 0
        while chunk := source.read(128 * 1024):
            received += len(chunk)
            if received > SOURCE_LIMIT:
                raise FetchError("VIDEO_TOO_LARGE")
            output.write(chunk)
    return path


def wikimedia(url, folder):
    if urlsplit(url).hostname == "commons.wikimedia.org":
        url = url.replace("/wiki/File:", "/wiki/Special:FilePath/", 1)
    title = unquote(urlsplit(url).path.rsplit("/", 1)[-1]).rsplit(".", 1)[0].replace("_", " ")
    return fetch_media_file(public_opener(), url, folder), title


def blender_video(url, folder, limit):
    opener = public_opener()
    identifier = url.rsplit("/", 1)[-1]
    endpoint = "https://video.blender.org/api/v1/videos/" + identifier
    with opener.open(Request(endpoint, headers={"User-Agent":"ChordLabStudio/0.2 (audio analysis service)"}), timeout=12) as response:
        data = json.loads(response.read(512 * 1024))
    if data.get("privacy", {}).get("id") != 1:
        raise FetchError("VIDEO_LOGIN_REQUIRED")
    if data.get("isLive"):
        raise FetchError("VIDEO_LIVE_UNSUPPORTED")
    if data.get("duration", 0) > limit:
        raise FetchError("VIDEO_TOO_LONG")
    files = list(data.get("files") or [])
    for playlist in data.get("streamingPlaylists") or []:
        files.extend(playlist.get("files") or [])
    for entry in sorted(files, key=lambda f: (f.get("size") or SOURCE_LIMIT + 1)):
        size = entry.get("size") or 0
        target = entry.get("fileUrl") or ""
        address = urlsplit(target)
        if (0 < size <= SOURCE_LIMIT and address.scheme == "https" and address.netloc == "video.blender.org"
                and address.path.startswith("/object-storage/") and safe_media_name(address.path.rsplit("/", 1)[-1])):
            return fetch_media_file(opener, target, folder), data.get("name")
    raise FetchError("VIDEO_UNAVAILABLE")


def download(url, folder, max_seconds):
    from yt_dlp import YoutubeDL
    from yt_dlp.utils import DownloadError

    def monitor(data):
        if data.get("downloaded_bytes", 0) > SOURCE_LIMIT:
            raise DownloadError("VIDEO_TOO_LARGE")

    denied = None

    def filter_video(info, *, incomplete):
        nonlocal denied
        if info.get("is_live") or info.get("live_status") in {"is_live", "is_upcoming", "post_live"}:
            denied = "VIDEO_LIVE_UNSUPPORTED"
        duration = info.get("duration")
        if duration and duration > max_seconds:
            denied = "VIDEO_TOO_LONG"
        return denied

    settings = {
        "format": "bestaudio[protocol=https]/best[protocol=https]",
        "quiet": True, "noprogress": True, "noplaylist": True, "playlist_items": "1",
        "allowed_extractors": ["Youtube", "BiliBili", "BiliBiliShortLink", "BiliBiliPlayer"],
        "outtmpl": str(folder / "video.%(ext)s"), "max_filesize": SOURCE_LIMIT,
        "progress_hooks": [monitor], "match_filter": filter_video,
        "socket_timeout": 12, "retries": 1, "extractor_retries": 1, "fragment_retries": 1,
        "cachedir": False, "fixup": "never", "nocolor": True,
        "js_runtimes": {"node": {}} if shutil.which("node") else {},
    }
    if PROXY:
        settings["proxy"] = PROXY
    try:
        with YoutubeDL(settings) as downloader:
            info = downloader.extract_info(url, download=True)
            if denied:
                raise FetchError(denied)
            if not info or "entries" in info:
                raise FetchError("VIDEO_UNAVAILABLE")
            path = Path(downloader.prepare_filename(info))
    except DownloadError as exception:
        msg = str(exception)
        if "sign in" in msg.lower() or "login required" in msg.lower():
            raise FetchError("VIDEO_LOGIN_REQUIRED") from None
        if "HTTP Error 412" in msg or "HTTP Error 403" in msg:
            raise FetchError("VIDEO_PROVIDER_BLOCKED") from None
        if "HTTP Error 429" in msg:
            raise FetchError("VIDEO_PROVIDER_RATE_LIMIT") from None
        known = ("VIDEO_TOO_LARGE", "VIDEO_LIVE_UNSUPPORTED", "VIDEO_TOO_LONG")
        raise FetchError(next((code for code in known if code in msg), "VIDEO_UNAVAILABLE")) from None
    declared = info.get("filesize") or info.get("filesize_approx") or 0
    if declared > SOURCE_LIMIT or (path.is_file() and path.stat().st_size > SOURCE_LIMIT):
        raise FetchError("VIDEO_TOO_LARGE")
    if not path.is_file():
        raise FetchError("VIDEO_UNAVAILABLE")
    return path, info.get("title")


def extract(url, folder, max_seconds):
    provider, canonical = parse_video(url)
    if provider == "wikimedia":
        path, title = wikimedia(canonical, folder)
    elif provider == "blender":
        path, title = blender_video(canonical, folder, max_seconds)
    else:
        path, title = download(canonical, folder, max_seconds)
    probe = json.loads(command([os.getenv("CHORDLAB_FFPROBE", "ffprobe"), "-v", "error", "-protocol_whitelist", "file,pipe",
                               "-select_streams", "a", "-show_entries", "format=duration:stream=codec_type",
                               "-of", "json", str(path)]))
    length = float(probe.get("format", {}).get("duration", 0))
    if not probe.get("streams") or not math.isfinite(length) or length <= 0:
        raise FetchError("VIDEO_NO_AUDIO")
    if length > max_seconds + .05:
        raise FetchError("VIDEO_TOO_LONG")
    command([os.getenv("CHORDLAB_FFMPEG", "ffmpeg"), "-nostdin", "-v", "error", "-protocol_whitelist", "file,pipe", "-i", str(path),
             "-map", "0:a:0", "-vn", "-sn", "-dn", "-map_metadata", "-1", "-t", str(max_seconds + .10), "-c:a", "aac", "-b:a", "160k", "-ac", "2",
             "-threads", "1", "-movflags", "+faststart", str(folder / "audio.m4a")], timeout=100)
    path.unlink()
    audio = folder / "audio.m4a"
    if not 0 < audio.stat().st_size <= AUDIO_LIMIT:
        raise FetchError("VIDEO_TOO_LARGE")
    return clean_title(title, provider)


def child(url, folder, limit):
    if os.name != "nt":
        import resource
        resource.setrlimit(resource.RLIMIT_FSIZE, (SOURCE_LIMIT, SOURCE_LIMIT))
    try:
        print(json.dumps({"title": extract(url, Path(folder), int(limit))}, ensure_ascii=True))
    except FetchError as error:
        print(json.dumps({"error": str(error)}))
    except HTTPError as error:
        limited = error.code == 429 or "too many" in str(error.reason).lower()
        code = "VIDEO_PROVIDER_RATE_LIMIT" if limited else "VIDEO_PROVIDER_BLOCKED" if error.code in {401, 403, 412} else "VIDEO_UNAVAILABLE"
        print(json.dumps({"error": code}))
    except (OSError, ValueError, subprocess.SubprocessError):
        print(json.dumps({"error": "VIDEO_UNAVAILABLE"}))


class Endpoint(BaseHTTPRequestHandler):
    def answer(self, status, value):
        body = json.dumps(value).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.answer(200, {"ready": True}) if self.path == "/health" else self.answer(404, {"error": "NOT_FOUND"})

    def do_POST(self):
        if self.path != "/extract":
            self.answer(404, {"error": "NOT_FOUND"})
            return
        self.connection.settimeout(15)
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 1 <= size <= 2048:
                raise ValueError
            content = json.loads(self.rfile.read(size))
            _, url = parse_video(content["url"])
            limit = int(content["max_seconds"])
            if not 1 <= limit <= MAX_SECONDS:
                raise ValueError
        except (TypeError, KeyError, ValueError, OSError):
            self.answer(422, {"error": "VIDEO_URL_UNSUPPORTED"})
            return
        if not EXTRACTING.acquire(blocking=False):
            self.answer(429, {"error": "VIDEO_EXTRACTOR_BUSY"})
            return
        try:
            self.respond_audio(url, limit)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            pass
        finally:
            EXTRACTING.release()

    def respond_audio(self, url, limit):
        scratch = os.getenv("CHORDLAB_FETCH_SCRATCH")
        if scratch:
            prune_scratch(scratch, DEADLINE + 15)
        with tempfile.TemporaryDirectory(prefix="chordlab-fetch-", dir=scratch) as directory:
            child_process = subprocess.Popen(
                [sys.executable, "-m", "app.media_fetch", "--child", url, directory, str(limit)],
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                start_new_session=os.name != "nt",
            )
            try:
                raw, _ = child_process.communicate(timeout=DEADLINE)
                result = json.loads(raw)
            except subprocess.TimeoutExpired:
                if os.name == "nt":
                    child_process.kill()
                else:
                    os.killpg(child_process.pid, signal.SIGKILL)
                child_process.communicate()
                self.answer(504, {"error": "VIDEO_TIMEOUT"})
                return
            except (ValueError, OSError):
                self.answer(502, {"error": "VIDEO_UNAVAILABLE"})
                return
            if "error" in result:
                self.answer(422, result)
                return
            audio = Path(directory) / "audio.m4a"
            title = base64.urlsafe_b64encode(result["title"].encode("utf-8")).decode()
            self.send_response(200)
            self.send_header("Content-Type", "audio/mp4")
            self.send_header("Content-Length", str(audio.stat().st_size))
            self.send_header("X-Media-Title", title)
            self.end_headers()
            with audio.open("rb") as data:
                shutil.copyfileobj(data, self.wfile, length=128 * 1024)


def prune_scratch(directory, maximum_age):
    deadline = time.time() - maximum_age
    for entry in Path(directory).glob("chordlab-fetch-*"):
        try:
            if not entry.is_symlink() and entry.is_dir() and entry.stat().st_mtime < deadline:
                shutil.rmtree(entry)
        except FileNotFoundError:
            continue


def sweep_scratch(directory):
    while True:
        if EXTRACTING.acquire(blocking=False):
            try:
                prune_scratch(directory, RETENTION_SECONDS)
            finally:
                EXTRACTING.release()
        time.sleep(300)


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "--child":
        child(*sys.argv[2:])
    else:
        scratch = os.getenv("CHORDLAB_FETCH_SCRATCH")
        if scratch:
            Thread(target=sweep_scratch, args=(scratch,), daemon=True).start()
        server = ThreadingHTTPServer((os.getenv("CHORDLAB_MEDIA_BIND", "0.0.0.0"), int(os.getenv("CHORDLAB_FETCH_PORT", "8891"))), Endpoint)
        server.serve_forever()
