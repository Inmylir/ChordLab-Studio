"""Canonical public video links and the downloader's outbound host policy."""
import re
from urllib.parse import parse_qs, quote, unquote, urlsplit

SOURCE_LIMIT = 96 * 1024 * 1024
AUDIO_LIMIT = 48 * 1024 * 1024
RESERVE_BYTES = SOURCE_LIMIT + 2 * AUDIO_LIMIT
RETENTION_SECONDS = 6 * 3600

DIRECT_SUFFIXES = {".webm", ".ogv", ".ogg", ".oga", ".opus", ".mp4", ".mp3", ".flac", ".wav"}
OUTBOUND_DOMAINS = (
    "youtube.com", "youtu.be", "youtube-nocookie.com", "googlevideo.com", "ytimg.com",
    "bilibili.com", "biliapi.net", "bilibili.tv", "bilivideo.com", "bilivideo.cn",
    "hdslb.com", "b23.tv", "bilivideo.net", "wikimedia.org", "blender.org",
)


def outbound_host(host):
    return any(host == base or host.endswith("." + base) for base in OUTBOUND_DOMAINS)


def parse_video(value):
    if any(ord(c) < 32 for c in value) or "\\" in value:
        raise ValueError("VIDEO_URL_UNSUPPORTED")
    url = urlsplit(value.strip())
    if url.scheme != "https" or url.username is not None or url.password is not None or url.port not in {None, 443}:
        raise ValueError("VIDEO_URL_UNSUPPORTED")
    host = url.hostname
    parts = url.path.strip("/").split("/")
    if host in {"youtu.be", "youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}:
        video_id = ""
        if host == "youtu.be" and len(parts) == 1:
            video_id = parts[0]
        elif url.path == "/watch":
            identifiers = parse_qs(url.query, max_num_fields=32).get("v", [])
            if len(identifiers) == 1:
                video_id = identifiers[0]
        elif len(parts) == 2 and parts[0] in {"shorts", "live", "embed"}:
            video_id = parts[1]
        if re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
            return "youtube", "https://www.youtube.com/watch?v=" + video_id
    if host in {"bilibili.com", "www.bilibili.com", "m.bilibili.com"} and len(parts) == 2 and parts[0] == "video":
        if re.fullmatch(r"(?:BV[0-9A-Za-z]{10}|av[0-9]{1,15})", parts[1]):
            page = parse_qs(url.query, max_num_fields=32).get("p", ["1"])
            if len(page) == 1 and re.fullmatch(r"[1-9][0-9]{0,3}", page[0]):
                return "bilibili", "https://www.bilibili.com/video/" + parts[1] + "/?p=" + page[0]
    if host == "b23.tv" and len(parts) == 1 and re.fullmatch(r"[A-Za-z0-9]{3,16}", parts[0]):
        return "bilibili", "https://b23.tv/" + parts[0]
    if host == "video.blender.org":
        identifier = parts[-1]
        if (parts[:-1] in [["w"], ["videos", "watch"]]
                and re.fullmatch(r"[A-Za-z0-9]{20,24}|[a-f0-9-]{36}", identifier)):
            return "blender", "https://video.blender.org/w/" + identifier
    if host == "commons.wikimedia.org" and url.path.startswith("/wiki/"):
        ref = unquote(url.path.removeprefix("/wiki/"), errors="strict")
        if ref.startswith("File:"):
            name = ref.removeprefix("File:")
            if safe_media_name(name):
                return "wikimedia", "https://commons.wikimedia.org/wiki/File:" + quote(name.replace(" ", "_"))
    if host == "upload.wikimedia.org":
        name = unquote(parts[-1], errors="strict")
        prefix_ok = len(parts) == 5 and parts[:2] == ["wikipedia", "commons"]
        if (prefix_ok and re.fullmatch(r"[0-9a-f]", parts[2]) and re.fullmatch(r"[0-9a-f]{2}", parts[3])
                and parts[3].startswith(parts[2]) and safe_media_name(name)):
            return "wikimedia", "https://upload.wikimedia.org/" + "/".join([*parts[:-1], quote(name)])
    raise ValueError("VIDEO_URL_UNSUPPORTED")


def safe_media_name(name):
    return (1 <= len(name) <= 230 and all(c.isprintable() and c not in "/\\" for c in name)
            and "." in name and "." + name.rsplit(".", 1)[-1].lower() in DIRECT_SUFFIXES)


def clean_title(value, fallback):
    title = " ".join(str(value or "").split()).strip()
    title = "".join(c for c in title if c.isprintable() and c not in '/\\')[:140].strip(". ")
    return title or fallback
