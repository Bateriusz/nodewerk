"""Receive a Stage A build-only ZIP using an independently supplied service pin."""
import hashlib
from dataclasses import dataclass
from io import BytesIO
import json
from pathlib import Path
import re
import struct
from zipfile import ZipFile

from candytron_stage_a import PROFILE
from candytron_stage_a_originals import unique_object, zip_inventory

CAP = 16 * 1024**2
MANIFEST = "build-receipt.json"
REPOSITORY = "Bateriusz/nodewerk"
ROUTE = ".github/workflows/diagnostic-artifacts.yml"
CLAIM = "diagnostic-build-only"
HEX = re.compile(r"[0-9a-f]{64}")
GIT_SHA = re.compile(r"[0-9a-f]{40}")
LOCAL_HEADER = struct.Struct("<4s5H3I2H")
COMPONENTS = frozenset({"probe", "launcher", "plan", "schema"})


@dataclass(frozen=True)
class BuildPin:
    # Construct only from the authorized exact workflow and service artifact,
    # never from a manifest inside the ZIP.
    commit: str
    tree: str
    branch: str
    pr: int
    run: int
    attempt: int
    artifact: int
    zip_size: int
    zip_sha256: str
    # Expected effective toolchain identity, authenticated separately by caller.
    toolchain_sha256: str
    # Independently reviewed complete list of (component role, ZIP basename).
    members: tuple[tuple[str, str], ...]


def need(value, message):
    if not value:
        raise ValueError(message)


def digest(value):
    return hashlib.sha256(value).hexdigest()


def manifest_for(pin, files):
    return dict(profile=PROFILE, claim=CLAIM, repository=REPOSITORY, workflow=ROUTE,
                commit=pin.commit, tree=pin.tree, branch=pin.branch, pr=pin.pr,
                run=pin.run, attempt=pin.attempt,
                toolchain_sha256=pin.toolchain_sha256, files=files)


def validate_pin(pin):
    need(type(pin) is BuildPin and type(pin.members) is tuple and 4 <= len(pin.members) <= 16,
         "invalid independent build pin")
    need(all(type(x) is int and x > 0 for x in (pin.pr, pin.run, pin.attempt, pin.artifact, pin.zip_size))
         and pin.zip_size <= CAP
         and all(type(x) is str and pat.fullmatch(x) for x, pat in
                 ((pin.commit, GIT_SHA), (pin.tree, GIT_SHA), (pin.zip_sha256, HEX),
                  (pin.toolchain_sha256, HEX)))
         and type(pin.branch) is str
         and re.fullmatch(r"diag/candytron-stage-a-[a-z0-9-]{1,48}", pin.branch),
         "invalid independent build pin")
    roles, names = set(), set()
    for entry in pin.members:
        need(type(entry) is tuple and len(entry) == 2, "invalid build member pin")
        role, name = entry
        need(type(role) is str and type(name) is str
             and (role in COMPONENTS or re.fullmatch(r"helper-[a-z0-9-]{1,32}", role))
             and re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,80}", name)
             and not name.endswith(".") and name != MANIFEST
             and role not in roles and name not in names, "invalid build member pin")
        roles.add(role)
        names.add(name)
    need(COMPONENTS <= roles, "missing build component")
    return names


def check_zip_metadata(raw, z):
    """No comments or opaque extra fields in the current small build envelope."""
    entries = z.infolist()
    need(not z.comment and all(not i.comment for i in entries),
         "diagnostic build ZIP comments are not allowed")
    for item in entries:
        need(not item.extra, "diagnostic build ZIP extra fields are not allowed")
        at = item.header_offset
        need(0 <= at <= len(raw) - LOCAL_HEADER.size, "invalid diagnostic local ZIP header")
        marker, *_, name_size, extra_size = LOCAL_HEADER.unpack_from(raw, at)
        need(marker == b"PK\x03\x04", "invalid diagnostic local ZIP header")
        need(extra_size == 0, "diagnostic build ZIP extra fields are not allowed")
        start = at + LOCAL_HEADER.size
        name = item.orig_filename.encode("ascii")
        need(name_size == len(name) and raw[start:start + name_size] == name,
             "diagnostic local ZIP member mismatch")


def receive_build(path, pin: BuildPin):
    """Output metadata only. Caller authenticates artifact metadata and toolchain."""
    names = validate_pin(pin)
    with Path(path).open("rb") as stream:
        raw = stream.read(pin.zip_size + 1)
    need(len(raw) == pin.zip_size and digest(raw) == pin.zip_sha256, "diagnostic build ZIP identity")
    with ZipFile(BytesIO(raw)) as z:
        need(zip_inventory(z) == names | {MANIFEST}, "diagnostic build ZIP inventory")
        check_zip_metadata(raw, z)
        need(sum(i.file_size for i in z.infolist()) <= CAP, "diagnostic build ZIP expansion limit")
        need(z.getinfo(MANIFEST).file_size <= 128 * 1024, "diagnostic build receipt extent")
        raw_manifest = z.read(MANIFEST)
        record = json.loads(raw_manifest, object_pairs_hook=unique_object)
        components = {}
        for role, name in pin.members:
            payload = z.read(name)
            need(payload, "empty diagnostic build component")
            components[role] = dict(name=name, bytes=len(payload), sha256=digest(payload))
        expected = manifest_for(pin, components)
        # Compare JSON types too: Python equality would accept True or 1.0 as 1.
        canonical = lambda obj: json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)
        need(canonical(record) == canonical(expected), "diagnostic build manifest binding")
    return dict(artifact=pin.artifact, zip_size=pin.zip_size, zip_sha256=pin.zip_sha256,
                manifest_sha256=digest(raw_manifest), build=expected)
