"""Private #219 pilot archive format: a bounded stream, not hosted qualification."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import stat
import struct
import zlib
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

MIB = 1024 * 1024
CHUNK = MIB
MEMBERS = 512
METADATA = 2 * MIB
FAILURE_METADATA = 8 * MIB
MANIFEST = "_pilot_manifest.json"
HEX = re.compile(r"[0-9a-f]{64}")
COMPONENT = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,127}")
DOS_NAMES = {"CON", "PRN", "AUX", "NUL"} | {
    f"{family}{n}" for family in ("COM", "LPT") for n in range(1, 10)
}


@dataclass(frozen=True)
class Envelope:
    wire: int
    decoded: int


ENVELOPES = {"bunt": Envelope(16 * MIB, 64 * MIB), "start004": Envelope(128 * MIB, 768 * MIB)}
FHD = 1920 * 1080 * 16
SMALL = 64 * 48 * 16
RAW_SUFFIX = ".rgba32f"
INNER_RESERVE = 65536  # provider wrapper overhead must fit inside the wire caps too
FORMAT = "nodewerk.start004-full-pilot-archive.v1"


def check(ok, message):
    if not ok:
        raise ValueError(message)


def closed(value, names):
    return type(value) is dict and set(value) == set(names)


def match(pattern, value):
    return type(value) is str and pattern.fullmatch(value) is not None


def strict_json(data):
    def pairs(items):
        row = dict(items)
        check(len(row) == len(items), "duplicate JSON member")
        return row

    def finite(raw):
        value = float(raw)
        check(math.isfinite(value), "nonfinite JSON value")
        return value

    def invalid(_):
        raise ValueError("nonfinite JSON token")

    return json.loads(data, object_pairs_hook=pairs, parse_float=finite, parse_constant=invalid)


def canonical(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode()


def read_json(path, limit=METADATA):
    check(path.is_file() and not path.is_symlink(), "missing regular JSON")
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    check(len(raw) <= limit, "JSON extent")
    return strict_json(raw)


def write_json(path, value):
    raw = canonical(value)
    check(len(raw) <= METADATA, "JSON write extent")
    temp = path.with_suffix(path.suffix + ".new")
    with temp.open("xb") as stream:
        stream.write(raw)
    temp.replace(path)


def safe_name(name):
    parts = name.split("/")
    return (0 < len(name) <= 480 and 0 < len(parts) <= 16 and
            all(COMPONENT.fullmatch(p) and not p.endswith(".") and
                p.split(".")[0].upper() not in DOS_NAMES for p in parts))


def select_raw_cap(owner, name):
    if not name.endswith(RAW_SUFFIX):
        return METADATA
    if owner == "bunt":
        return SMALL
    return SMALL if name.split("/")[0] in ("neutral", "neutral-edited") else FHD


def file_digest(path, cap):
    check(path.is_file() and not path.is_symlink() and path.stat().st_size <= cap, "file extent")
    with path.open("rb") as stream:
        return copy_stream(stream, None, cap)


def copy_stream(source, target, cap):
    digest = hashlib.sha256()
    size = 0
    while block := source.read(min(CHUNK, max(1, cap - size + 1))):
        size += len(block)
        check(size <= cap, "streamed extent exceeded")
        digest.update(block)
        if target is not None:
            target.write(block)
    return {"size": size, "sha256": digest.hexdigest()}


def bounded_zip(path, count):
    """Reject enormous or inconsistent central directories before ZipFile parses them."""
    size = path.stat().st_size
    with path.open("rb") as stream:
        check(size >= 22, "ZIP end record absent")
        stream.seek(-22, 2)
        magic, disk, origin, here, total, central_size, central_pos, comment = struct.unpack(
            "<4s4H2LH", stream.read(22))
    check(magic == b"PK\x05\x06" and disk == origin == comment == 0 and
          0 < here == total <= count and 0 < central_size <= METADATA and
          central_pos + central_size + 22 == size, "bounded ZIP end record")
    return ZipFile(path)


def decode_member(archive, info, target, cap):
    """Validate actual decompressed size even when a malicious header understates it."""
    stream = archive.fp
    stream.seek(info.header_offset)
    head = stream.read(30)
    check(len(head) == 30, "truncated local ZIP header")
    sig, ver, flags, codec, tm, date, crc, stored, decoded, name_len, extra_len = struct.unpack(
        "<4s5H3L2H", head)
    check(sig == b"PK\x03\x04" and flags == info.flag_bits and codec == info.compress_type and
          name_len == len(info.filename) and extra_len <= 256, "local ZIP member header")
    check(stream.read(name_len) == info.filename.encode("ascii"), "local ZIP name differs")
    stream.seek(extra_len, 1)
    end = stream.tell() + info.compress_size
    check(end <= archive.start_dir, "local ZIP body overlaps archive directory")
    if flags & 8:
        check((crc, stored, decoded) == (0, 0, 0) or
              (crc, stored, decoded) == (info.CRC, info.compress_size, info.file_size), "local ZIP size claims")
    else:
        check((crc, stored, decoded) == (info.CRC, info.compress_size, info.file_size), "local ZIP size claims")
    digest, actual, checksum = hashlib.sha256(), 0, 0

    def put(block):
        nonlocal actual, checksum
        actual += len(block)
        check(actual <= cap, "ZIP actual decoded extent exceeded")
        if block:
            digest.update(block)
            checksum = zlib.crc32(block, checksum)
            target.write(block)

    decoder = zlib.decompressobj(-15) if codec == ZIP_DEFLATED else None
    while stream.tell() < end:
        data = stream.read(min(CHUNK, end - stream.tell()))
        check(data, "truncated ZIP body")
        if decoder is None:
            put(data)
        else:
            while data:
                put(decoder.decompress(data, min(CHUNK, cap - actual + 1)))
                check(not decoder.unused_data, "trailing compressed data")
                data = decoder.unconsumed_tail
    if decoder is not None:
        check(decoder.eof and not decoder.unused_data, "unfinished deflate stream")
    check(actual == info.file_size and checksum == info.CRC, "decoded ZIP length or CRC mismatch")
    if flags & 8:
        if stream.read(4) != b"PK\x07\x08":
            stream.seek(-4, 1)
        claims = stream.read(12)
        check(len(claims) == 12 and struct.unpack("<3L", claims) ==
              (info.CRC, info.compress_size, info.file_size), "unbound ZIP data descriptor")
    return {"size": actual, "sha256": digest.hexdigest()}, stream.tell()


def checked_members(archive, count, decoded, member_cap):
    infos, names, aliases = archive.infolist(), set(), set()
    check(not archive.comment and 0 < len(infos) <= count, "ZIP inventory")
    total = 0
    for info in infos:
        name = info.orig_filename
        mode = stat.S_IFMT(info.external_attr >> 16)
        check(safe_name(name) and name == info.filename and name.casefold() not in aliases and
              not info.is_dir() and mode in (0, stat.S_IFREG) and not info.external_attr & 0x10 and
              info.compress_type in (ZIP_DEFLATED, ZIP_STORED) and not info.flag_bits & ~0x808 and
              0 <= info.file_size <= member_cap(name), "ZIP member name/type/extent")
        total += info.file_size
        check(total <= decoded, "ZIP decoded declared extent")
        names.add(name)
        aliases.add(name.casefold())
    check(not any("/".join(name.split("/")[:n]).casefold() in aliases
                  for name in names for n in range(1, len(name.split("/")))), "ZIP prefix collision")
    return infos


def unzip_outer(archive_path, destination, owner):
    caps = ENVELOPES[owner]
    check(archive_path.stat().st_size <= caps.wire, "provider outer transport extent")
    with bounded_zip(archive_path, 1) as archive:
        infos = checked_members(archive, 1, caps.wire - INNER_RESERVE,
                                lambda _: caps.wire - INNER_RESERVE)
        [info] = infos
        check(info.filename == owner + ".zip", "unexpected provider archive wrapper")
        with destination.open("xb") as out:
            actual, end = decode_member(archive, info, out, min(caps.wire - INNER_RESERVE, info.file_size))
        check(info.header_offset == 0 and end == archive.start_dir, "outer archive local layout")
    return actual


def unpack(archive_path, destination, owner, scope, *, raw_names):
    caps = ENVELOPES[owner]
    check(archive_path.stat().st_size <= caps.wire - INNER_RESERVE, "inner wire extent")
    destination.mkdir(exist_ok=False)
    with bounded_zip(archive_path, MEMBERS) as archive:
        infos = checked_members(archive, MEMBERS, caps.decoded, lambda n: select_raw_cap(owner, n))
        manifest_info = next((i for i in infos if i.filename == MANIFEST), None)
        check(manifest_info is not None, "missing pilot manifest")
        from io import BytesIO

        buffer = BytesIO()
        _, manifest_end = decode_member(archive, manifest_info, buffer, manifest_info.file_size)
        raw = buffer.getvalue()
        manifest = strict_json(raw)
        check(closed(manifest, ("format", "scope", "role", "disposition", "stages", "first_failure",
                                "omitted", "members")) and manifest["format"] == FORMAT and
              manifest["scope"] == scope and manifest["role"] == owner and
              manifest["disposition"] in ("producer-complete", "stopped") and
              type(manifest["members"]) is dict and type(manifest["omitted"]) is list,
              "archive scope or manifest shape")
        receipts = manifest["members"]
        raw_members = {name for name in receipts if name.endswith(RAW_SUFFIX)}
        check(raw_members <= raw_names and (manifest["disposition"] != "producer-complete" or raw_members == raw_names),
              "raw evidence member names do not match exact stock inventory")
        check(set(receipts) == {i.filename for i in infos} - {MANIFEST}, "archive inventory changed")
        omissions = manifest["omitted"]
        check(len(omissions) <= MEMBERS and len(set(omissions)) == len(omissions) and
              all(type(n) is str and safe_name(n) and n not in receipts and n != MANIFEST for n in omissions) and
              (manifest["disposition"] == "stopped" or not omissions), "unsealed content or invalid omissions")
        total, spans = len(raw), [(manifest_info.header_offset, manifest_end)]
        for info in infos:
            name = info.filename
            if name == MANIFEST:
                continue
            entry = receipts[name]
            check(closed(entry, ("size", "sha256")) and type(entry["size"]) is int and
                  entry["size"] == info.file_size and match(HEX, entry["sha256"]), "typed archive member")
            check(shutil.disk_usage(destination).free >= info.file_size, "scratch archive exhausted")
            path = destination / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as out:
                found, end = decode_member(archive, info, out, min(info.file_size, caps.decoded - total))
            spans.append((info.header_offset, end))
            check(found == entry, "member digest or streamed extent")
            total += found["size"]
        previous_end = 0
        for start, end in sorted(spans):
            check(previous_end == start < end, "hidden, unowned or overlapping local ZIP data")
            previous_end = end
        check(previous_end == archive.start_dir, "unowned ZIP data before directory")
    return manifest


def directories(area):
    if not area.exists():
        return {}
    check(area.is_dir() and not area.is_symlink(), "invalid evidence area")
    paths, alias = {}, set()
    # Do not recurse into unknown symlinks/junctions, including junctions on Windows.
    pending = [area]
    while pending:
        for path in pending.pop().iterdir():
            name = path.relative_to(area).as_posix()
            check(safe_name(name) and name.casefold() not in alias and name != MANIFEST and
                  not path.is_symlink() and not getattr(path, "is_junction", lambda: False)() and
                  len(alias) < 2 * MEMBERS, "unsafe/oversized evidence tree")
            alias.add(name.casefold())
            if path.is_dir():
                pending.append(path)
            else:
                check(path.is_file(), "not a regular evidence input")
                paths[name] = path
    return paths


def seal(area, destination, owner, *, scope, stages, first_failure, priority=()):
    caps = ENVELOPES[owner]
    complete = first_failure is None
    files, below, omitted = directories(area), {}, []
    decoded = metadata = 0
    priority_set = set(priority)
    for name in sorted(files, key=lambda n: (n not in priority_set, n != "receipt.json", n.endswith(RAW_SUFFIX), n)):
        path, raw = files[name], name.endswith(RAW_SUFFIX)
        extent = path.stat().st_size
        wanted = (complete or not raw or name in priority_set)
        fits = (extent <= select_raw_cap(owner, name) and decoded + extent <= caps.decoded - METADATA and
                len(below) < MEMBERS - 1 and (complete or raw or metadata + extent <= FAILURE_METADATA))
        if not (wanted and fits):
            check(not complete, "complete evidence exceeds producer bounds")
            omitted.append(name)
            continue
        below[name] = path
        decoded += extent
        if not raw:
            metadata += extent
    check(len(omitted) <= MEMBERS, "omitted inventory exceeds bound")
    temporary = destination.with_suffix(".tmp")
    check(not destination.exists() and not temporary.exists(), "archive already exists")
    try:
        table = {}
        with ZipFile(temporary, "x", ZIP_DEFLATED, compresslevel=3, allowZip64=False) as archive:
            for name, path in below.items():
                with path.open("rb") as source, archive.open(name, "w") as out:
                    table[name] = copy_stream(source, out, min(path.stat().st_size, select_raw_cap(owner, name)))
                check(temporary.stat().st_size <= caps.wire - INNER_RESERVE, "producer wire extent")
            manifest = canonical(dict(format=FORMAT, scope=scope, role=owner,
                                      disposition="producer-complete" if complete else "stopped", stages=stages,
                                      first_failure=first_failure, omitted=sorted(omitted), members=table))
            check(len(manifest) <= METADATA, "producer manifest extent")
            archive.writestr(MANIFEST, manifest)
        check(temporary.stat().st_size <= caps.wire - INNER_RESERVE, "sealed wire extent")
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)
