import pytest

from app.media_policy import outbound_host, parse_video


@pytest.mark.parametrize(("value", "expected"), [
    ("https://youtu.be/abcdefghijk?t=20", ("youtube", "https://www.youtube.com/watch?v=abcdefghijk")),
    ("https://www.bilibili.com/video/BV1ks411n7Ct/?p=2&share_source=copy_web",
     ("bilibili", "https://www.bilibili.com/video/BV1ks411n7Ct/?p=2")),
    ("https://video.blender.org/videos/watch/23f3ef79-15dc-44c5-aa45-cf92e78a4509",
     ("blender", "https://video.blender.org/w/23f3ef79-15dc-44c5-aa45-cf92e78a4509")),
    ("https://commons.wikimedia.org/wiki/File%3ABig_Buck_Bunny_Trailer_400p.ogv",
     ("wikimedia", "https://commons.wikimedia.org/wiki/File:Big_Buck_Bunny_Trailer_400p.ogv")),
])
def test_supported_video_links_are_canonical(value, expected):
    assert parse_video(value) == expected


@pytest.mark.parametrize("value", [
    "http://youtu.be/abcdefghijk",
    "https://localhost/",
    "https://youtube.com.example.org/watch?v=abcdefghijk",
    "https://someone@www.youtube.com/watch?v=abcdefghijk",
    "https://www.youtube.com:8080/watch?v=abcdefghijk",
    "https://www.youtube.com/playlist?list=abcdef",
    "https://upload.wikimedia.org/wikipedia/commons/a/ab/subdir%2ftrack.wav",
])
def test_video_urls_require_supported_provider_and_shape(value):
    with pytest.raises(ValueError):
        parse_video(value)


def test_relay_uses_domain_boundaries():
    assert outbound_host("rr5---sn.example.googlevideo.com")
    assert outbound_host("upload.wikimedia.org")
    assert not outbound_host("googlevideo.com.example.org")
    assert not outbound_host("localhost")
