"""Read-only Stage A input receiver; pinned originals only, never extracts a ZIP."""
import argparse
import hashlib
from io import BytesIO
import json
from pathlib import Path, PurePosixPath
import re
import stat
import struct
from zipfile import ZipFile

from candytron_stage_a import CASES, ORIGINAL_RUN, ORIGINALS, PROFILE

BASE = "af2e180cbdb9c71997dd54e19a8f1911b75c248b"
TREE = "862479c496a48ca61c3b1682e6149d9f191b6e7e"
TARGETS = (
    ("sample.candytron-opening", "2048850df9a216a44fce31717423c2c32f4c9cf7fe29c061811c8ce611d650bd"),
    ("sample.candytron", "b12d456d0f7051ba0e71a7461d181f7c6a805784aa940e7b975f239ad7405e61"),
)
MAX_EXPANDED = 64 * 1024**2
MAX_MEMBERS = 64
MEMBER = re.compile(r"[A-Za-z0-9._/-]+")
MANIFEST_HASH = re.compile(r"[0-9a-f]{64}")
NAMES = (b"AUDI", b"CAP ", b"FRAM", b"INIT", b"PARM", b"RES ", b"RSIG", b"SHDR")
HEADER = struct.Struct("<8sHHIIIQQIIQQ")
ENTRY = struct.Struct("<4sIIQQI")


def need(condition, detail):
    if not condition:
        raise ValueError(detail)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def unique_object(items):
    result = {}
    for key, value in items:
        need(key not in result, "duplicate JSON key")
        result[key] = value
    return result


def zip_inventory(z):
    infos = z.infolist()
    need(0 < len(infos) <= MAX_MEMBERS, "ZIP member count")
    names = set()
    folded = set()
    expanded = 0
    for info in infos:
        name = info.orig_filename
        parts = name.split("/")
        need(name == info.filename and MEMBER.fullmatch(name) is not None
             and all(part not in ("", ".", "..") and not part.endswith(".") for part in parts)
             and not PurePosixPath(name).is_absolute(), "unsafe ZIP member")
        need(name.casefold() not in folded, "duplicate ZIP member")
        need(info.create_system != 3 or stat.S_IFMT(info.external_attr >> 16) in (0, stat.S_IFREG),
             "nonregular ZIP member")
        need(not info.is_dir() and not info.flag_bits & 1, "unsupported ZIP member")
        expanded += info.file_size
        need(expanded <= MAX_EXPANDED, "ZIP expansion limit")
        names.add(name)
        folded.add(name.casefold())
    return names


def original(path, index):
    artifact, size, archive_sha, nwp_sha = ORIGINALS[index]
    target, receipt_sha = TARGETS[index]
    with Path(path).open("rb") as stream:
        raw = stream.read(size + 1)
    need(len(raw) == size and digest(raw) == archive_sha, "original ZIP identity")
    with ZipFile(BytesIO(raw)) as z:
        names = zip_inventory(z)
        need({"receipt.json", "FHD/film.nwp", "FHD/nodewerk-player.exe"} <= names,
             "missing original ZIP member")
        receipt = z.read("receipt.json")
        need(digest(receipt) == receipt_sha, "original production receipt identity")
        r = json.loads(receipt, object_pairs_hook=unique_object)
        need((r["repository"], r["source"], r["tree"], r["run"], r["attempt"],
              r["role"], r["target"]["id"]) ==
             ("Bateriusz/nodewerk", BASE, TREE, *map(str, ORIGINAL_RUN), "production-three-resolution.v1", target),
             "original production receipt scope")
        files = r["files"]
        need(set(files) == names - {"receipt.json"}, "production receipt member inventory")
        nwp = exe = None
        for name, sha in files.items():
            value = z.read(name)
            need(MANIFEST_HASH.fullmatch(sha) is not None and digest(value) == sha,
                 "production receipt member digest")
            if name == "FHD/film.nwp":
                nwp = value
            elif name == "FHD/nodewerk-player.exe":
                exe = value
        need(digest(nwp) == nwp_sha and exe.find(nwp) >= 0
             and exe.find(nwp, exe.find(nwp) + 1) == -1, "original embedded FHD NWP")
    return artifact, nwp


class Reader:
    def __init__(self, value):
        self.rest = memoryview(value)

    def take(self, n):
        need(n <= len(self.rest), "truncated original section")
        value, self.rest = self.rest[:n], self.rest[n:]
        return value

    def integer(self, width=4):
        return int.from_bytes(self.take(width), "little")

    def count(self, limit=1024):
        n = self.integer()
        need(n <= limit, "original section count")
        return n

    def field(self, limit):
        return bytes(self.take(self.count(limit)))

    def string(self):
        length = self.integer(2)
        need(length <= 256, "original table string extent")
        return bytes(self.take(length))


def tables(data):
    need(HEADER.size + 32 <= len(data) <= MAX_EXPANDED, "invalid original NWP length")
    magic, major, minor, header, flags, reserved, directory, total, count, entry, end, extra = HEADER.unpack_from(data)
    need((magic, major, minor, header, flags, reserved, directory, total, count, entry, end, extra) ==
         (b"NWPKG1\n\x00", 1, 2, 64, 5, 0, 64, len(data), len(NAMES), 32, len(data) - 32, 0),
         "original NWP envelope")
    need(hashlib.sha256(data[:end]).digest() == data[end:], "original NWP checksum")
    cursor = header + count * entry
    found = {}
    for index, name in enumerate(NAMES):
        kind, eflags, records, offset, size, ereserved = ENTRY.unpack_from(data, directory + index * entry)
        need((kind, eflags, offset, ereserved) == (name, 0, cursor, 0)
             and 0 < size <= end - offset, "original NWP section bounds")
        cursor += size
        if name in (b"RSIG", b"SHDR"):
            found[name] = records, data[offset:cursor]
    need(cursor == end, "original NWP section coverage")
    return (decode_table(*found[b"RSIG"], root=True), decode_table(*found[b"SHDR"], root=False))


def decode_table(records, data, *, root):
    reader = Reader(data)
    need(reader.integer(2) == 1, "original table version")
    blobs = tuple(reader.field(2 * 1024**2) for _ in range(reader.count()))
    need(all(blobs) and len(set(blobs)) == len(blobs), "invalid original blob table")
    need(reader.count() == records, "original table record count")
    result = {}
    for _ in range(records):
        ident = reader.integer()
        need(ident not in result, "duplicate original table identifier")
        first, second = reader.string(), reader.string()
        if root:
            reader.integer()  # dword cost
            blob = reader.integer()
            for _ in range(reader.count(128)):
                reader.string()
                reader.string()
                reader.take(12)
        else:
            blob, root_id = reader.integer(), reader.integer()
            reader.integer()  # flags
            reader.string()  # family
            reader.take(12)  # group dimensions
        need(blob < len(blobs), "invalid original blob index")
        result[ident] = blobs[blob] if root else (first, second, root_id, blobs[blob])
    need(not reader.rest, "trailing original record bytes")
    return result


def pair(tables_, shader, root):
    roots, shaders = tables_
    need(shader in shaders and root in roots, "absent original pair")
    entry, target, root_id, dxil = shaders[shader]
    need((entry, target, root_id) == (b"RasterSubdivideCS", b"cs_6_0", root), "original PSO tuple")
    return dxil, roots[root]


def receive(opening, full):
    packs = dict(original(path, index) for index, path in enumerate((opening, full)))
    decoded = {key: tables(value) for key, value in packs.items()}
    result = []
    for case in CASES:
        shader, root = pair(decoded[case.artifact], case.shader, case.root)
        need((shader, root) == pair(decoded[ORIGINALS[1][0]], case.full_shader, case.full_root),
             "original Opening/full pair mismatch")
        need((len(shader), digest(shader), len(root), digest(root)) ==
             (case.shader_bytes, case.shader_sha256, 148, case.root_sha256),
             "original pair pin mismatch")
        result.append(dict(role=case.role, artifact=case.artifact, shader=case.shader, root=case.root,
                           shader_bytes=len(shader), shader_sha256=digest(shader),
                           root_bytes=len(root), root_sha256=digest(root)))
    return dict(profile=PROFILE, claim="original-input-readback-only", run=ORIGINAL_RUN[0],
                attempt=ORIGINAL_RUN[1], source=BASE, tree=TREE, pairs=result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--opening", type=Path, required=True)
    parser.add_argument("--full", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(receive(args.opening, args.full), sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
