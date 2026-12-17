"""Detached input boundary for the disposable neutral RGT1 Focused receiver.

The caller supplies independently authenticated GitHub facts and a supervised
original read stream. This module does not discover, download or execute an
artifact, and accepting its input is not a renderer or replay verdict.
"""
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha1, sha256
from io import BytesIO
import json
import math
from pathlib import PurePosixPath
import re
import stat
from types import MappingProxyType
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile


REPOSITORY = "Bateriusz/nodewerk"
PR = 299
REF = "refs/heads/dot/nw295-rdl12-typed-geometry-tables"
WORKFLOW = ".github/workflows/pr-focused-tests.yml"
SELECTOR = "tests/pr_focused/nw299_rgt1_init_windows.py::test_neutral_rgt1_init"
ROLE = "neutral-renderer16-rgt1-init-v1"
EVIDENCE = "evidence/neutral-rgt1-init/"
LIMIT = 16 * 1024**2
NWP_LIMIT = 2 * 1024**2
LOG_LIMIT = 64 * 1024
SOURCE_ZIP_LIMIT = 48 * 1024**2
SOURCE_TOTAL_LIMIT = 160 * 1024**2
SOURCE_FILES_LIMIT = 2048
FLAGS = (9, 11)
WRITERS = (601, 604, 1108, 1109, 1112, 1116, 1117, 1120)
READER_FILES = frozenset((
    "bootstrap-provenance.json", "toolchain.json", "source-files.json",
    "source-objects.json", "setup.json", "graphics-tools.log",
    "runtime-configure.log", "runtime-build.log", "reader-configure.log",
    "reader-build.log", "reader-CMakeCache.txt", "reader-CMakeCXXCompiler.cmake",
))
CAPTURES = {"vertices.bin": 1920, "indices.bin": 240}
MEMBER_LIMITS = {
    "focused-receipt.json": LOG_LIMIT,
    **{EVIDENCE + name: LOG_LIMIT for name in
       ("ci-payload.json", "receipt.json", "pre-device.json")},
    **{EVIDENCE + f"arm-{flag}.nwp": NWP_LIMIT for flag in FLAGS},
    **{EVIDENCE + f"arm-{flag}/{name}": size
       for flag in FLAGS for name, size in CAPTURES.items()},
    **{EVIDENCE + f"{stage}.{channel}": LOG_LIMIT
       for stage in ("prepare", "byte-control", "arm-9", "arm-11")
       for channel in ("stdout", "stderr")},
    **{EVIDENCE + "reader/" + name: 4 * 1024**2 for name in READER_FILES},
}


class Rejected(ValueError):
    """Fixed stage/code only; never include inbound paths, logs or raw data."""
    def __init__(self, code):
        self.code = code
        super().__init__("neutral Focused receiver: " + code)


def need(condition, code):
    if not condition:
        raise Rejected(code)


def sha(raw):
    return sha256(raw).hexdigest()


def hex_id(value, width=40):
    return type(value) is str and re.fullmatch("[0-9a-f]{" + str(width) + "}", value) is not None


def positive(value):
    return type(value) is int and 0 < value < 10**20


def pairs(rows):
    value = {}
    for key, item in rows:
        need(key not in value, "duplicate-json-key")
        value[key] = item
    return value


def finite_float(text):
    value = float(text)
    need(math.isfinite(value), "nonfinite-json")
    return value


def reject_constant(_):
    raise Rejected("nonfinite-json")


def object_json(raw):
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=pairs,
                           parse_constant=reject_constant, parse_float=finite_float)
    except Rejected:
        raise
    except (UnicodeError, ValueError, RecursionError):
        raise Rejected("invalid-json") from None
    need(type(value) is dict, "invalid-json-object")
    return value


@dataclass(frozen=True)
class Attempt:
    head: str
    base: str
    tree: str
    workflow_id: int
    run: int
    number: int
    job: int
    artifact: int

    def __post_init__(self):
        need(all(hex_id(x) for x in (self.head, self.base, self.tree))
             and all(positive(x) for x in
                     (self.workflow_id, self.run, self.number, self.job, self.artifact)),
             "invalid-frozen-attempt")

    @property
    def context(self):
        return dict(role="focused-tests", event="workflow_dispatch", repository=REPOSITORY,
                    pr_number=PR, source_sha=self.head, head_sha=self.head, base_sha=self.base,
                    tree=self.tree, source_ref=REF, run_id=str(self.run),
                    run_attempt=str(self.number))

    @property
    def artifact_name(self):
        return f"focused-tests-{PR}-{self.head}-{self.number}"


@dataclass(frozen=True)
class BytePin:
    size: int
    digest: str

    def __post_init__(self):
        need(positive(self.size) and hex_id(self.digest, 64), "invalid-byte-pin")


def date(value):
    try:
        stamp = datetime.fromisoformat(value)
    except (ValueError, TypeError, OverflowError):
        raise Rejected("invalid-provider-time") from None
    need(stamp.utcoffset() is not None, "invalid-provider-time")
    return stamp


def bind_original(attempt, run, job, row, *, now):
    """Check rows from the *attempt* endpoint and distinct artifact-ID lookup."""
    need(run.get("id") == attempt.run and run.get("run_attempt") == attempt.number
         and run.get("workflow_id") == attempt.workflow_id and run.get("path") == WORKFLOW
         and run.get("head_sha") == attempt.head and run.get("head_branch") == REF.removeprefix("refs/heads/")
         and run.get("event") == "workflow_dispatch"
         and (run.get("status"), run.get("conclusion")) == ("completed", "success")
         and run.get("repository", {}).get("full_name") == REPOSITORY
         and run.get("head_repository", {}).get("full_name") == REPOSITORY,
         "foreign-run-attempt")
    need(job.get("id") == attempt.job and job.get("run_id") == attempt.run
         and job.get("run_attempt") == attempt.number and job.get("head_sha") == attempt.head
         and job.get("name") == "focused-tests" and "windows-2025" in job.get("labels", [])
         and (job.get("status"), job.get("conclusion")) == ("completed", "success"),
         "foreign-windows-job")
    wanted = ("Authenticate PR branch before candidate code or cache access",
              "Execute only the explicitly selected Windows tests",
              "Validate focused artifact paths before publication",
              "Retain selected Windows collection and outcomes")
    rows = job.get("steps", [])
    matched = []
    for name in wanted:
        selection = [step for step in rows if step.get("name") == name]
        need(len(selection) == 1 and
             (selection[0].get("status"), selection[0].get("conclusion")) == ("completed", "success"),
             "missing-passed-windows-step")
        step = selection[0]
        begin, end = date(step.get("started_at")), date(step.get("completed_at"))
        need(begin <= end and (not matched or matched[-1][1] <= begin),
             "windows-step-order")
        matched.append((begin, end))
    start, end = matched[-1]
    run_receipt = row.get("workflow_run", {})
    need(row.get("id") == attempt.artifact and row.get("name") == attempt.artifact_name
         and row.get("expired") is False and run_receipt.get("id") == attempt.run
         and run_receipt.get("head_sha") == attempt.head
         and start <= date(row.get("created_at")) <= end
         and end <= now < date(row.get("expires_at")), "foreign-artifact")
    checksum = row.get("digest")
    need(type(checksum) is str and checksum.startswith("sha256:"), "missing-provider-digest")
    pin = BytePin(row.get("size_in_bytes"), checksum[7:])
    need(pin.size <= LIMIT, "artifact-compressed-bound")
    return pin, tuple(matched)


def read_original(open_stream, pin, *, limit=LIMIT):
    """Hash the bounded stream once; pass the returned bytes unchanged to ZIP."""
    need(pin.size <= limit, "artifact-compressed-bound")
    stream = open_stream()
    content = bytearray()
    with stream:
        while len(content) <= pin.size:
            want = min(65536, pin.size + 1 - len(content))
            part = stream.read(want)
            need(type(part) is bytes and len(part) <= want, "invalid-original-stream")
            if not part:
                break
            content.extend(part)
    raw = bytes(content)
    need(len(raw) == pin.size and sha(raw) == pin.digest, "original-bytes-differ")
    return raw


def canonical_path(name):
    need(type(name) is str and bool(name) and name.isascii()
         and not any(c in name for c in ("\\", "\0", ":"))
         and all(part not in ("", ".", "..") and not part.startswith(".git")
                 for part in name.split("/"))
         and all(32 < ord(c) < 127 for c in name), "unsafe-evidence-path")
    return name


def unpack_original(raw, pin, *, limits=MEMBER_LIMITS, total=LIMIT):
    """Read closed ordinary members from immutable original bytes only."""
    need(type(raw) is bytes and len(raw) == pin.size <= LIMIT and sha(raw) == pin.digest,
         "original-bytes-differ")
    try:
        with ZipFile(BytesIO(raw)) as archive:
            entries = archive.infolist()
            need(len(entries) == len(limits), "unexpected-evidence-members")
            folded = set()
            names = {}
            expanded = 0
            for item in entries:
                name = canonical_path(item.orig_filename)
                folded_name = name.casefold()
                mode = stat.S_IFMT(item.external_attr >> 16)
                need(name == item.filename and folded_name not in folded and not item.is_dir()
                     and not item.flag_bits & 1 and mode in (0, stat.S_IFREG)
                     and not item.external_attr & 0x400
                     and item.compress_type in (ZIP_STORED, ZIP_DEFLATED), "unsafe-evidence-member")
                need(name in limits and 0 <= item.file_size <= limits[name],
                     "unexpected-evidence-member-or-size")
                folded.add(folded_name)
                names[name] = item
                expanded += item.file_size
                need(expanded <= total, "artifact-expanded-bound")
            for name in folded:
                need(not any(str(parent) in folded for parent in PurePosixPath(name).parents),
                     "prefix-alias-evidence-member")
            result = {}
            for name, item in names.items():
                with archive.open(item) as member:
                    part = member.read(item.file_size + 1)
                    need(len(part) == item.file_size and not member.read(1),
                         "archive-member-size-differs")
                result[name] = part
    except (BadZipFile, OSError, RuntimeError, NotImplementedError, EOFError):
        raise Rejected("invalid-zip") from None
    return MappingProxyType(result)


def admit_packet(original, pin, attempt):
    members = unpack_original(original, pin)
    outer = object_json(members["focused-receipt.json"])
    need(outer.get("identity") == attempt.context and outer.get("schema") == "nodewerk-focused-tests-v1"
         and outer.get("requested") == [SELECTOR] and outer.get("collected") == [SELECTOR]
         and outer.get("collection_skips") == [] and "selection_failure" in outer
         and outer["selection_failure"] is None and type(outer.get("exit_code")) is int
         and outer["exit_code"] == 0 and outer.get("results") ==
         {SELECTOR: {"setup": "passed", "call": "passed", "teardown": "passed"}},
         "foreign-or-failed-focused-receipt")
    context = {**attempt.context, "selector": SELECTOR}
    seal = object_json(members[EVIDENCE + "ci-payload.json"])
    inventory = {name.removeprefix(EVIDENCE): sha(value) for name, value in members.items()
                 if name.startswith(EVIDENCE) and name != EVIDENCE + "ci-payload.json"}
    need(seal == {"role": ROLE, "identity": context, "files": inventory}, "nested-seal-differs")
    observed = object_json(members[EVIDENCE + "receipt.json"])
    pre_device = object_json(members[EVIDENCE + "pre-device.json"])
    need(observed.get("identity") == context and observed.get("status") == "passed"
         and observed.get("package_manifest") == pre_device
         and pre_device.get("nonexecuted_wrong_peer") == 604
         and hex_id(pre_device.get("source_sha256"), 64), "wrong-native-attempt")
    packages, captures = pre_device.get("packages"), observed.get("captures")
    flags = {str(flag) for flag in FLAGS}
    need(type(packages) is dict and packages.keys() == flags
         and type(captures) is dict and captures.keys() == flags, "wrong-arm-roster")
    for flag in FLAGS:
        arm = str(flag)
        package = members[EVIDENCE + f"arm-{flag}.nwp"]
        row = packages[arm]
        need(type(row) is dict and row.keys() == {"bytes", "sha256", "writers"}
             and type(row["bytes"]) is int and 0 < len(package) == row["bytes"]
             and sha(package) == row["sha256"] and type(row["writers"]) is dict
             and row["writers"].keys() == {str(x) for x in WRITERS}
             and all(hex_id(value, 64) for value in row["writers"].values()),
             "wrong-package-or-writer-roster")
        actual = {name: members[EVIDENCE + f"arm-{flag}/{name}"] for name in CAPTURES}
        need(all(len(raw) == CAPTURES[name] for name, raw in actual.items())
             and captures[arm] == {name: sha(raw) for name, raw in actual.items()},
             "wrong-capture-digest-or-size")
    need(packages["9"]["sha256"] != packages["11"]["sha256"]
         and packages["9"]["writers"] == packages["11"]["writers"],
         "wrong-pair-package-or-writer-identity")
    return members
