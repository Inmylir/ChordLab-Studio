"""Fetch SMD v2 mono audio and reference MIDI from the official ZIP by HTTP ranges."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import re
import struct
from pathlib import Path
from urllib.request import Request, urlopen
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile
import zlib

URL = "https://zenodo.org/records/13753319/files/SMD-piano_v2.zip?download=1"
FOLDERS = {"midi": ".mid", "wav_22050_mono": ".wav"}


def read_range(specification):
    request = Request(URL, headers={"Range": specification, "Accept-Encoding": "identity",
                                   "User-Agent": "ChordLab Studio reproducible music evaluation"})
    with urlopen(request, timeout=100) as response:
        metadata = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", response.headers.get("Content-Range", ""))
        if response.status != 206 or not metadata:
            raise RuntimeError("Zenodo did not honor the requested byte range")
        begin, end, total = map(int, metadata.groups())
        if specification.startswith("bytes=-"):
            start_expected, end_expected = total - int(specification[7:]), total - 1
        else:
            start_expected, end_expected = map(int, specification.removeprefix("bytes=").split("-"))
        if (begin, end) != (start_expected, end_expected):
            raise RuntimeError(f"Unexpected ZIP range: {begin}–{end}")
        payload = response.read(end - begin + 2)
    if len(payload) != end - begin + 1:
        raise RuntimeError("Incomplete ZIP range")
    return payload, begin


def make_paths(infos):
    for info in infos:
        parts = info.filename.split("/")
        if len(parts) == 2 and parts[0] in FOLDERS:
            name = parts[1]
            if re.fullmatch(r"[A-Za-z0-9_.-]+", name) and name.endswith(FOLDERS[parts[0]]):
                yield info, Path(*parts)


def retrieve(info, file_data):
    if file_data[:4] != b"PK\x03\x04":
        raise ValueError(f"Unexpected ZIP local file header for {info.filename}")
    name_len, extra_len = struct.unpack_from("<HH", file_data, 26)
    offset = 30 + name_len + extra_len
    payload = file_data[offset:offset + info.compress_size]
    if info.compress_type == ZIP_DEFLATED:
        payload = zlib.decompress(payload, -15)
    elif info.compress_type != ZIP_STORED:
        raise ValueError("Unsupported ZIP compression")
    if len(payload) != info.file_size or zlib.crc32(payload) != info.CRC:
        raise ValueError(f"ZIP checksum mismatch for {info.filename}")
    return payload


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    tail, shift = read_range("bytes=-65536")
    with ZipFile(BytesIO(tail)) as archive:
        entries = list(make_paths(archive.infolist()))
    midi = [(info, path) for info, path in entries if path.parts[0] == "midi"]
    audio = [(info, path) for info, path in entries if path.parts[0] == "wav_22050_mono"]
    if len(midi) != 50 or len(audio) != 50 or {p.stem for _, p in midi} != {p.stem for _, p in audio}:
        raise RuntimeError("The pinned SMD v2 archive must contain 50 aligned pairs")
    for directory in FOLDERS:
        (args.output / directory).mkdir(parents=True, exist_ok=True)

    def save(info, dest, payload):
        file = args.output / dest
        data = retrieve(info, payload)
        temporary = file.with_suffix(file.suffix + ".part")
        temporary.write_bytes(data)
        temporary.replace(file)

    # The MIDI members are consecutive in the archive; request them in one range.
    first_midi = min(shift + info.header_offset for info, _ in midi)
    last_midi = max(shift + info.header_offset + info.compress_size for info, _ in midi) + 4096
    mid_blob, _ = read_range(f"bytes={first_midi}-{last_midi}")
    for info, path in midi:
        save(info, path, mid_blob[shift + info.header_offset - first_midi:])

    def fetch(item):
        info, path = item
        target = args.output / path
        if target.is_file() and target.stat().st_size == info.file_size:
            if zlib.crc32(target.read_bytes()) == info.CRC:
                return
        first = shift + info.header_offset
        payload, _ = read_range(f"bytes={first}-{first + info.compress_size + 4096}")
        save(info, path, payload)
        print(path.name, flush=True)

    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(fetch, audio))
    print("Verified all 50 SMD v2 mono WAV and MIDI pairs.")


if __name__ == "__main__":
    main()
