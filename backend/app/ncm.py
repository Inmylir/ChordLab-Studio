"""Unwrap locally uploaded NCM containers without reading tags or artwork."""

import struct
from pathlib import Path
from typing import BinaryIO, Callable

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

SIGNATURE = b"CTENFDAM"
CORE_KEY = b"hzHRAmso5kInbaxW"
KEY_PREFIX = b"neteasecloudmusic"
BLOCK_SIZE = 1024 * 1024


class NcmError(ValueError):
    pass


def read_exact(stream: BinaryIO, count: int) -> bytes:
    value = stream.read(count)
    if len(value) != count:
        raise NcmError("NCM_INVALID")
    return value


def read_size(stream: BinaryIO) -> int:
    return struct.unpack("<I", read_exact(stream, 4))[0]


def audio_mask(stream: BinaryIO) -> bytes:
    size = read_size(stream)
    if not 16 <= size <= 4096 or size % 16:
        raise NcmError("NCM_INVALID")
    wrapped = bytes(value ^ 0x64 for value in read_exact(stream, size))
    cipher = Cipher(algorithms.AES(CORE_KEY), modes.ECB()).decryptor()
    unpad = padding.PKCS7(128).unpadder()
    try:
        key = unpad.update(cipher.update(wrapped) + cipher.finalize()) + unpad.finalize()
    except ValueError as exc:
        raise NcmError("NCM_INVALID") from exc
    if not key.startswith(KEY_PREFIX) or len(key) == len(KEY_PREFIX):
        raise NcmError("NCM_INVALID")
    key = key[len(KEY_PREFIX):]

    state = list(range(256))
    cursor = 0
    for index, value in enumerate(state):
        cursor = (cursor + value + key[index % len(key)]) & 255
        state[index], state[cursor] = state[cursor], value
    keystream = bytearray(256)
    for offset in range(256):
        first = (offset + 1) & 255
        second = (first + state[first]) & 255
        keystream[offset] = state[(state[first] + state[second]) & 255]
    return bytes(keystream)


def audio_payload(stream: BinaryIO, size: int, mask: bytes) -> tuple[int, str]:
    tag_size = read_size(stream)
    if tag_size > size - stream.tell() - 13:
        raise NcmError("NCM_INVALID")
    stream.seek(tag_size, 1)
    read_exact(stream, 5)
    frame_size, image_size = read_size(stream), read_size(stream)
    base = stream.tell()
    if base + image_size + 4 > size:
        raise NcmError("NCM_INVALID")

    # Some writers reserve a fixed cover frame and pad after the artwork.
    # Older containers use only the artwork length to locate the audio.
    offsets = [base + image_size]
    if frame_size > image_size and base + frame_size + 4 <= size:
        offsets.insert(0, base + frame_size)
    raw_mp3 = None
    for offset in offsets:
        stream.seek(offset)
        header = bytes(value ^ pad for value, pad in zip(read_exact(stream, 4), mask))
        if header == b"fLaC":
            return offset, "flac"
        if header.startswith(b"ID3"):
            return offset, "mp3"
        if (header[0] == 0xff and header[1] & 0xe0 == 0xe0
                and header[1] & 0x18 != 0x08 and header[1] & 0x06 == 0x02
                and header[2] & 0xf0 != 0xf0 and header[2] & 0x0c != 0x0c):
            raw_mp3 = offset if raw_mp3 is None else raw_mp3
    if raw_mp3 is not None:
        return raw_mp3, "mp3"
    raise NcmError("NCM_AUDIO_UNSUPPORTED")


def unpack(source: Path, directory: Path, checkpoint: Callable[[], None]) -> Path:
    with source.open("rb") as stream:
        if read_exact(stream, 10)[:8] != SIGNATURE:
            raise NcmError("NCM_INVALID")
        mask = audio_mask(stream)
        offset, suffix = audio_payload(stream, source.stat().st_size, mask)
        stream.seek(offset)
        target = directory / f"unwrapped.{suffix}"
        repeated = mask * (BLOCK_SIZE // len(mask))
        full_mask = int.from_bytes(repeated, "little")
        checkpoint()
        with target.open("xb") as output:
            block_count = 0
            while block := stream.read(BLOCK_SIZE):
                if block_count and block_count % 8 == 0:
                    checkpoint()
                count = len(block)
                key = full_mask if count == BLOCK_SIZE else int.from_bytes(repeated[:count], "little")
                output.write((int.from_bytes(block, "little") ^ key).to_bytes(count, "little"))
                block_count += 1
        return target
