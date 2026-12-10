"""Read the narrow NW12A archive formats as bounded data, never by extraction."""
from __future__ import annotations

import binascii
import hashlib
from pathlib import Path, PurePosixPath
import re
import stat
import struct
import zipfile
import zlib

_MEMBER = re.compile(r"[A-Za-z0-9._/-]+")
_MAX_TEXT = 2 * 1024 * 1024
_MAX_PNG = 8 * 1024 * 1024
_MAX_PE = 70 * 1024 * 1024
_MAX_INPUT = 512 * 1024 * 1024
_PNG = b"\x89PNG\r\n\x1a\n"
_FOOTER = struct.Struct("<8sIQQ32s32s")


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def read_members(path: Path, expected: dict[str, int], *, exact: bool = True,
                 aggregate: int = _MAX_INPUT, reserved_prefix: str | None = None) -> dict[str, bytes]:
    """Only keep bounded requested regular members, never materialize an archive."""
    if type(aggregate) is not int or not 1 <= aggregate <= _MAX_INPUT:
        raise ValueError("invalid NW12A archive budget")
    if len(expected) > 400 or any(not 0 < cap <= _MAX_PE for cap in expected.values()):
        raise ValueError("invalid expected NW12A archive shape")
    if path.stat().st_size > aggregate:
        raise ValueError("NW12A ZIP file exceeds its bound")
    with zipfile.ZipFile(path, "r") as archive:
        rows = archive.infolist()
        if len(rows) > 512:
            raise ValueError("NW12A ZIP has too many members")
        seen, result = set(), {}
        total = 0
        for row in rows:
            name = row.filename
            p = PurePosixPath(name)
            mode = (row.external_attr >> 16) & 0xFFFF
            kind = stat.S_IFMT(mode)
            if (name != row.orig_filename or not _MEMBER.fullmatch(name) or name != p.as_posix() or p.is_absolute()
                    or {"..", "."} & set(p.parts) or name.casefold() in seen
                    or row.is_dir() or kind not in {0, stat.S_IFREG} or row.flag_bits & 1
                    or row.compress_type not in {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}):
                raise ValueError("unsafe or duplicate NW12A archive member")
            seen.add(name.casefold())
            total += row.file_size
            if (not 0 <= row.file_size <= aggregate or total > aggregate
                    or (name not in expected and (exact or (reserved_prefix and name.startswith(reserved_prefix))))):
                raise ValueError("NW12A archive exceeds closed membership or aggregate bound")
            if name in expected:
                if row.file_size > expected[name]:
                    raise ValueError("NW12A archive member exceeds its named bound")
                with archive.open(row) as entry:
                    body = entry.read(expected[name] + 1)
                    if len(body) != row.file_size:
                        raise ValueError("NW12A archive member length does not match central directory")
                    result[name] = body
        if set(result) != set(expected):
            raise ValueError("NW12A archive has missing or dangling required members")
        return result


def read_png(body: bytes, width: int, height: int) -> bytes:
    """Decode only the captured RGB8/filter-zero producer format under exact extent."""
    if not (1 <= width <= 1920 and 1 <= height <= 1080) or not (
            len(body) <= _MAX_PNG and body.startswith(_PNG)):
        raise ValueError("invalid scoped NW12A PNG envelope")
    chunks = []
    pos = len(_PNG)
    while pos < len(body):
        if len(chunks) == 3 or len(body) - pos < 12:
            raise ValueError("unexpected NW12A PNG chunk sequence or tail")
        size = struct.unpack_from(">I", body, pos)[0]
        if size > len(body) - pos - 12:
            raise ValueError("truncated NW12A PNG chunk")
        tag, value = body[pos+4:pos+8], body[pos+8:pos+8+size]
        check = struct.unpack_from(">I", body, pos+8+size)[0]
        if binascii.crc32(tag + value) & 0xFFFFFFFF != check:
            raise ValueError("NW12A PNG CRC mismatch")
        chunks.append((tag, value))
        pos += size + 12
    if tuple(x[0] for x in chunks) != (b"IHDR", b"IDAT", b"IEND") or chunks[-1][1]:
        raise ValueError("unexpected NW12A PNG layout")
    if chunks[0][1] != struct.pack(">2I5B", width, height, 8, 2, 0, 0, 0):
        raise ValueError("wrong NW12A PNG image type or dimensions")
    stride = 3 * width + 1
    decoder = zlib.decompressobj()
    raw = decoder.decompress(chunks[1][1], stride * height + 1)
    if (len(raw) != stride * height or not decoder.eof or decoder.unused_data or decoder.unconsumed_tail
            or any(raw[index] != 0 for index in range(0, len(raw), stride))):
        raise ValueError("NW12A PNG inflate exceeds exact RGB8 filter-zero extent")
    return b"".join(raw[index+1:index+stride] for index in range(0, len(raw), stride))


def open_overlay(pe: bytes) -> tuple[bytes, bytes, bytes]:
    if len(pe) < _FOOTER.size + 128 or len(pe) > _MAX_PE or pe[:2] != b"MZ":
        raise ValueError("invalid NW12A standalone PE envelope")
    offset = struct.unpack_from("<I", pe, 0x3c)[0]
    if (not 64 <= offset <= len(pe) - 26 or pe[offset:offset+6] != b"PE\0\0\x64\x86"
            or pe[offset+24:offset+26] != b"\x0b\x02"):
        raise ValueError("NW12A standalone is not x64 PE32+")
    magic, version, psize, msize, psha, msha = _FOOTER.unpack_from(pe, len(pe) - _FOOTER.size)
    if (magic != b"NWEMB1\0\0" or version != 1 or not 64 <= psize <= 64 * 1024 * 1024
            or not 1 <= msize <= _MAX_TEXT
            or psize + msize + _FOOTER.size > len(pe) - offset - 26):
        raise ValueError("invalid scoped NW05 embedded footer")
    end = len(pe) - _FOOTER.size
    start = end - psize - msize
    package, manifest = pe[start:start+psize], pe[start+psize:end]
    if hashlib.sha256(package).digest() != psha or hashlib.sha256(manifest).digest() != msha:
        raise ValueError("NW05 embedded package/manifest hashes disagree")
    return pe[:start], package, manifest


def _thumbnail(rgb: bytes) -> bytes:
    # Independent byte-sampling interpretation of the fixed 1920x1080 to
    # 384x216 contract, not a byte match against a producer-reported sheet hash.
    return b"".join(rgb[(y*5*1920 + x*5)*3:(y*5*1920 + x*5)*3+3]
                    for y in range(216) for x in range(384))


def preview_decodes(preview: dict[str, bytes], frames: list[dict], ticks: tuple[int, ...],
                    glyph_source: bytes) -> None:
    if (type(frames) is not list or len(frames) != 11 or len(ticks) != 11
            or any(type(f) is not dict for f in frames) or tuple(f.get("tick") for f in frames) != ticks):
        raise ValueError("preview lacks eleven exact ordered NW12A shots")
    glyph = {" ": b"\0" * 7}
    for line in glyph_source.decode("ascii").splitlines():
        char, value = line.split()
        if len(char) != 1 or char in glyph:
            raise ValueError("invalid enrolled contact-sheet glyph")
        glyph[char] = bytes.fromhex(value)
        if len(glyph[char]) != 7:
            raise ValueError("invalid enrolled contact-sheet glyph height")
    interior_hashes, visible = set(), False
    sheet_extent = (1152, 960)
    canvas = bytearray(b"\x0e\x12\x1a" * (sheet_extent[0] * sheet_extent[1]))
    for index, (frame, tick) in enumerate(zip(frames, ticks, strict=True)):
        name = f"frame-{tick:07d}.png"
        if frame.get("png") != name or frame.get("width") != 1920 or frame.get("height") != 1080:
            raise ValueError("wrong exact frame name or extent")
        rgb = read_png(preview[name], 1920, 1080)
        if frame.get("png_sha256") != sha(preview[name]) or frame.get("rgb8_sha256") != sha(rgb):
            raise ValueError("NW12A PNG actual bytes differ from runtime capture receipt")
        samples = bytearray()
        for sy in range(72):
            y = int(1080 * (0.05 + 0.90 * (sy + 0.5) / 72))
            for sx in range(128):
                x = int(1920 * (0.05 + 0.90 * (sx + 0.5) / 128))
                off = (y * 1920 + x) * 3
                samples.extend(rgb[off:off+3])
        colors = len({bytes(samples[i:i+3]) for i in range(0, len(samples), 3)})
        digest = sha(samples)
        if frame.get("interior_sha256") != digest or frame.get("interior_distinct_colors") != colors:
            raise ValueError("NW12A independent interior sample disagrees with producer receipt")
        interior_hashes.add(digest)
        visible |= colors > 1
        left, top = index % 3 * 384, index // 3 * 240
        thumb = _thumbnail(rgb)
        for y in range(216):
            base = ((top + 24 + y) * 1152 + left) * 3
            canvas[base:base+1152] = thumb[y*1152:(y+1)*1152]
        for j, char in enumerate(f"{tick / 48000:05.2f} S"):
            for gy, bits in enumerate(glyph.get(char, glyph[" "])):
                for gx in range(5):
                    if bits & (1 << (4-gx)):
                        for dy in (0, 1):
                            start = ((top+5+gy*2+dy)*1152 + left+10+j*12+gx*2)*3
                            canvas[start:start+6] = b"\xe8\xee\xf6" * 2
    if not visible or len(interior_hashes) < 2:
        raise ValueError("NW12A actual decoded preview is blank or unchanged")
    if read_png(preview["contact-sheet.png"], *sheet_extent) != canvas:
        raise ValueError("NW12A contact sheet omits, reorders or relabels verified shot content")
