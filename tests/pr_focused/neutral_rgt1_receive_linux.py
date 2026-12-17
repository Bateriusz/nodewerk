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
BOOTSTRAP_ACTION = ".github/actions/windows-build/action.yml"
BOOTSTRAP_SOURCE = "tools/nw01/bootstrap-windows.ps1"
BOOTSTRAP_STEP = "Run ./.github/actions/windows-build"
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
              BOOTSTRAP_STEP,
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


@dataclass(frozen=True)
class GitLeaf:
    path: str
    mode: str
    oid: str
    size: int


def source_path(name):
    need(type(name) is str and 0 < len(name) <= 512
         and not any(c in name for c in ("\\", "\0", ":"))
         and all(part not in ("", ".", "..") and part.casefold() != ".git"
                 and part != "__pycache__" and not part.endswith((".pyc", ".pyo", ".pth"))
                 for part in name.split("/"))
         and all(ord(c) >= 32 and ord(c) != 127 for c in name), "unsafe-source-path")
    return name


def git_object(kind, data):
    return sha1(kind + b" " + str(len(data)).encode() + b"\0" + data).hexdigest()


def source_tree(leaves, expected):
    """Validate authenticated exact path/blob/mode facts and construct Git trees."""
    need(hex_id(expected) and 0 < len(leaves) <= SOURCE_FILES_LIMIT, "invalid-source-tree")
    root, roster, folds = {}, {}, {}
    for leaf in leaves:
        need(type(leaf) is GitLeaf, "invalid-source-tree")
        name = source_path(leaf.path)
        allowed = (leaf.mode, leaf.path) == ("160000", "references/farbrausch/fr_public")
        need((allowed or leaf.mode in ("100644", "100755")) and hex_id(leaf.oid)
             and type(leaf.size) is int and 0 <= leaf.size <= SOURCE_TOTAL_LIMIT
             and (not allowed or leaf.size == 0) and name not in roster, "invalid-source-tree")
        node = root
        parts = name.split("/")
        for i, part in enumerate(parts):
            prefix = "/".join(parts[:i+1])
            need(folds.setdefault(prefix.casefold(), prefix) == prefix, "case-alias-source-tree")
            if i < len(parts)-1:
                node = node.setdefault(part, {})
                need(type(node) is dict, "prefix-alias-source-tree")
            else:
                need(part not in node, "prefix-alias-source-tree")
                node[part] = leaf
        roster[name] = leaf
    need(sum(leaf.size for leaf in roster.values()) <= SOURCE_TOTAL_LIMIT, "source-expanded-bound")

    def tree(node):
        entries = []
        for name, child in node.items():
            name = name.encode()
            if type(child) is dict:
                order, mode, oid = name + b"/", b"40000", tree(child)
            else:
                order, mode, oid = name, child.mode.encode(), child.oid
            entries.append((order, mode + b" " + name + b"\0" + bytes.fromhex(oid)))
        return git_object(b"tree", b"".join(blob for _, blob in sorted(entries)))
    need(tree(root) == expected, "source-tree-digest-differs")
    return MappingProxyType(roster)


def verify_source_archive(original, pin, prefix, roster):
    """Authenticate source data bytes against independent Git leaf metadata."""
    need(type(original) is bytes and len(original) == pin.size <= SOURCE_ZIP_LIMIT
         and sha(original) == pin.digest, "wrong-source-archive-bytes")
    need(source_path(prefix) == prefix and "/" not in prefix, "wrong-source-archive-root")
    base = prefix + "/"
    files = {name: leaf for name, leaf in roster.items() if leaf.mode != "160000"}
    dirs = {str(parent) for name in roster for parent in PurePosixPath(name).parents}
    dirs |= {name for name, leaf in roster.items() if leaf.mode == "160000"}
    verified, seen = {}, set()
    try:
        with ZipFile(BytesIO(original)) as archive:
            entries = archive.infolist()
            need(len(entries) <= len(files) + len(dirs), "source-archive-member-count")
            for entry in entries:
                name = entry.orig_filename
                need(name == entry.filename and name.startswith(base) and not entry.flag_bits & 1
                     and entry.compress_type in (ZIP_STORED, ZIP_DEFLATED), "unsafe-source-archive-entry")
                relative = name[len(base):]
                if entry.is_dir():
                    relative = relative[:-1] if relative else "."
                    need(relative in dirs and entry.file_size == 0
                         and stat.S_IFMT(entry.external_attr >> 16) in (0, stat.S_IFDIR),
                         "unexpected-source-directory")
                else:
                    source_path(relative)
                    mode = entry.external_attr >> 16
                    leaf = files.get(relative)
                    need(leaf is not None and entry.file_size == leaf.size
                         and not entry.external_attr & 0x400
                         and stat.S_IFMT(mode) in (0, stat.S_IFREG)
                         and (not mode or bool(mode & 0o111) == (leaf.mode == "100755")),
                         "wrong-source-archive-leaf")
                    with archive.open(entry) as member:
                        raw = member.read(leaf.size + 1)
                        need(len(raw) == leaf.size and git_object(b"blob", raw) == leaf.oid
                             and not member.read(1), "source-blob-differs")
                    verified[relative] = raw
                need(relative.casefold() not in seen, "duplicate-source-archive-member")
                seen.add(relative.casefold())
            need(verified.keys() == files.keys(), "source-archive-closure-differs")
    except (BadZipFile, OSError, RuntimeError, NotImplementedError, EOFError):
        raise Rejected("invalid-source-archive") from None
    return MappingProxyType(verified)


def source_import_finder(root, approved, standard):
    """Resolve code only in trusted interpreter roots or manifest-bound source."""
    import importlib.machinery as machinery
    from pathlib import Path
    import sys

    root = Path(root)
    approved_paths = frozenset(root / source_path(name) for name in approved)
    local = (root / "tools", root / "tools/ci", root / "tools/ci/pr_focused",
             root / "tests/pr_focused")
    stdlib = tuple(map(Path, standard))
    roots = (*stdlib, *local)

    class Finder:
        def find_spec(self, fullname, search=None, target=None):
            def tracked_directory(path):
                return any(path in item.parents for item in approved_paths)

            def checked(path, *, directory):
                path = Path(path)
                need(path.is_absolute() and path.resolve() == path, "shadow-import-path")
                if path.is_relative_to(root):
                    need(tracked_directory(path) if directory else path in approved_paths,
                         "untracked-source-import")
                else:
                    need(any(path == parent or path.is_relative_to(parent) for parent in stdlib),
                         "ambient-import-origin")
                return str(path)

            search = roots if search is None else search
            checked_paths = [checked(p, directory=True) for p in search]
            spec = machinery.PathFinder.find_spec(fullname, checked_paths, target)
            if spec is None:
                return None
            if spec.origin is not None:
                need(isinstance(spec.loader, (machinery.SourceFileLoader, machinery.ExtensionFileLoader)),
                     "unapproved-source-loader")
                filename = Path(checked(spec.origin, directory=False))
                need(not filename.is_relative_to(root) or filename.suffix == ".py",
                     "unapproved-source-extension")
            if spec.submodule_search_locations is not None:
                spec.submodule_search_locations = [checked(p, directory=True)
                                                   for p in spec.submodule_search_locations]
            return spec
    return Finder(), tuple(map(str, roots))


def enter_verified_imports(root, roster, *, standard):
    """Production path only: reject writable/unverified staging and ambient imports."""
    import importlib.machinery as machinery
    import os
    from pathlib import Path
    import sys

    root = Path(root)
    need(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode
         and root.is_absolute() and root.resolve() == root and root.is_dir()
         and os.statvfs(root).f_flag & os.ST_RDONLY, "no-readonly-isolated-source")
    expected = {name for name, leaf in roster.items() if leaf.mode != "160000"}
    directories = {str(parent) for name in roster for parent in PurePosixPath(name).parents}
    directories |= {name for name, leaf in roster.items() if leaf.mode == "160000"}
    actual = set()
    for path, folder_names, file_names in os.walk(root, followlinks=False):
        for name in folder_names:
            folder = Path(path) / name
            need(folder.is_dir() and not folder.is_symlink() and
                 folder.relative_to(root).as_posix() in directories and
                 os.statvfs(folder).f_flag & os.ST_RDONLY, "untracked-or-writable-source-directory")
        for name in file_names:
            file = Path(path) / name
            relative = file.relative_to(root).as_posix()
            need(relative in expected and not file.is_symlink() and file.is_file()
                 and os.statvfs(file).f_flag & os.ST_RDONLY
                 and file.stat().st_size == roster[relative].size, "untracked-or-writable-source-leaf")
            raw = file.read_bytes()
            need(git_object(b"blob", raw) == roster[relative].oid
                 and bool(file.stat().st_mode & 0o111) == (roster[relative].mode == "100755"),
                 "source-blob-differs")
            actual.add(relative)
    need(actual == expected, "source-snapshot-closure-differs")
    finder, roots = source_import_finder(root, expected, standard)
    # Python startup and this separately pinned bootstrap may have loaded stdlib.
    # No candidate project/module may be loaded from an ambient path or inherited site.
    stdlib = tuple(map(Path, standard))
    own = Path(__file__).resolve()
    for module in tuple(sys.modules.values()):
        filename = getattr(module, "__file__", None)
        if filename:
            loaded = Path(filename).resolve()
            need(loaded == own or any(loaded.is_relative_to(path) for path in stdlib),
                 "ambient-module-already-loaded")
    sys.path[:] = roots
    sys.meta_path[:] = [machinery.BuiltinImporter, machinery.FrozenImporter, finder]
    sys.path_importer_cache.clear()


def bind_candidate(attempt, pull, main, head_rows, base_rows):
    need(pull.get("number") == PR and pull.get("state") == "open"
         and pull.get("head", {}).get("sha") == attempt.head
         and pull.get("head", {}).get("ref") == REF.removeprefix("refs/heads/")
         and pull.get("head", {}).get("repo", {}).get("full_name") == REPOSITORY
         and pull.get("base", {}).get("sha") == attempt.base
         and pull.get("base", {}).get("ref") == "main" and main == attempt.base,
         "stale-or-foreign-candidate")
    for path in (WORKFLOW, BOOTSTRAP_ACTION, BOOTSTRAP_SOURCE):
        head_input = head_rows.get(path)
        need(head_input is not None and head_input == base_rows.get(path)
             and head_input.mode == "100644", "wrong-stock-focused-bootstrap-source")


READER_PREFIXES = ("CMakeLists.txt", "CMakePresets.json", "src", "tools", "schemas",
                   "cmake", "shaders", "fixtures/graphs/golden-field-digests.json",
                   "tests/pr_focused/neutral_rgt1_init.nwgraph",
                   "tests/pr_focused/nw299_rgt1_init_windows.py")
CMAKE_PROFILE = {"CMAKE_BUILD_TYPE": "Debug", "NW_BUILD_PROFILE": "dev", "NW_ENABLE_DLSS": "OFF"}
DXC_ARCHIVE = BytePin(13222255, "b58725ac191df0686994fb9d54d27ee8dd3f180b023d562733112a499ea1195c")
MAX_TOOL_LAUNCHES = 59


def windows_profile_text(raw):
    try:
        # Match Path.read_text's universal newline parsing. Hash raw bytes at
        # the surrounding custody boundary, never this normalized projection.
        return raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    except UnicodeError:
        raise Rejected("wrong-reader-profile") from None


def verify_reader_setup(members, roster, attempt, rules_raw, bootstrap_window):
    """Non-Git-dependent equivalent of the exact Focused reader receipt joins."""
    from pathlib import PureWindowsPath

    read = lambda name: members[EVIDENCE + "reader/" + name]
    obj = lambda name: object_json(read(name))
    context = {**attempt.context, "selector": SELECTOR}
    bound, tools = obj("setup.json"), obj("toolchain.json")
    setup_time = bound.get("setup_seconds")
    need(bound.get("identity") == context and bound.get("setup_seconds_limit") == 480
         and type(setup_time) in (int, float) and 0 <= setup_time <= 460
         and positive(bound.get("slots")), "wrong-reader-setup-identity")
    for name, field in (("toolchain.json", "toolchain_sha256"),
                        ("source-files.json", "source_files_sha256"),
                        ("bootstrap-provenance.json", "bootstrap_sha256")):
        need(sha(read(name)) == bound.get(field), "wrong-reader-setup-digest")
    expected = {name: leaf.oid for name, leaf in roster.items() if leaf.mode in ("100644", "100755")
                and any(name == root or name.startswith(root+"/") for root in READER_PREFIXES)}
    sources = obj("source-files.json")
    need(obj("source-objects.json") == expected and sources.keys() == expected.keys()
         and all(hex_id(digest, 64) for digest in sources.values()), "wrong-reader-source-closure")
    # Stock Windows bootstrap may emit a BOM; the raw member digest was already joined.
    bootstrap = object_json(read("bootstrap-provenance.json").removeprefix(b"\xef\xbb\xbf"))
    need(bootstrap.get("schema_version") == "1" and bootstrap.get("source_commit") == attempt.head
         and tools.get("bootstrap_sha256") == bound["bootstrap_sha256"]
         and tools.get("identity_rules_sha256") == sha(rules_raw), "wrong-bootstrap-identity")
    from datetime import timedelta
    generated = date(bootstrap.get("generated_at_utc"))
    began, ended = bootstrap_window
    need(began <= generated < ended + timedelta(seconds=1), "wrong-bootstrap-clock")
    declared = bootstrap.get("tools", {}).get("DXC", {})
    need(type(declared) is dict and declared.get("expected_version") == "1.8.2407"
         and type(declared.get("executable")) is str, "wrong-declared-dxc-version")
    declared_dxc = PureWindowsPath(declared["executable"])
    rules = object_json(rules_raw)
    compiler = rules.get("dxc", {}).get("1.8.2407", {}).get("reported_banner")
    need(type(compiler) is str and tools.get("dxc_banner") ==
         compiler + " (416fab6b5); dxil.dll: 1.8(101.8.2407.12)", "wrong-windows-dxc-banner")
    selected = bound.get("tools", {})
    need(set(selected) == {"reader", "nw02", "dxc", "dxcompiler.dll", "dxil.dll"}
         and "clang-cl.exe" in tools.get("files", {}), "wrong-reader-tool-roster")
    paths = {}
    for key, row in selected.items():
        need(type(row) is dict and set(row) == {"path", "sha256"} and type(row["path"]) is str
             and hex_id(row["sha256"], 64), "wrong-reader-tool-identity")
        pos = PureWindowsPath(row["path"])
        need(pos.is_absolute(), "wrong-reader-tool-path")
        paths[key] = pos
    need(declared_dxc.is_absolute() and declared_dxc == paths["dxc"],
         "wrong-declared-dxc-executable")
    for name in ("dxc", "dxcompiler.dll", "dxil.dll"):
        tool = "dxc.exe" if name == "dxc" else name
        need(selected[name] == tools["files"].get(tool)
             and paths[name] == paths["dxc"].with_name(tool), "wrong-windows-dxc-custody")
    headers = bound.get("runtime_headers", {})
    need(set(headers) == {"compute_fixture_dxil.h", "display_fixture_dxil.h"}
         and all(hex_id(digest, 64) for digest in headers.values()), "wrong-reader-header-roster")
    cache = windows_profile_text(read("reader-CMakeCache.txt"))
    cmake = windows_profile_text(read("reader-CMakeCXXCompiler.cmake"))
    for key, value in CMAKE_PROFILE.items():
        need(re.findall(r"^" + key + r":[^=\n]+=(.*)$", cache, re.M) == [value],
             "wrong-reader-profile")
    configured = re.findall(r'^set\(CMAKE_CXX_COMPILER "([^";]+)"\)$', cmake, re.M)
    clang = tools["files"]["clang-cl.exe"]
    need(type(clang) is dict and hex_id(clang.get("sha256"), 64) and type(clang.get("path")) is str
         and len(configured) == 1 and PureWindowsPath(configured[0]) == PureWindowsPath(clang["path"]),
         "wrong-reader-compiler")
    return {key: row["sha256"] for key, row in selected.items()}


def expect_windows_timing(observed, times, trace):
    """Validate reported cutoffs and conservative intervals from original job logs.

    trace maps fixed stage names to UTC start/retired datetime upper/lower
    bounds supplied by the authenticated log reader, not to claimed work or
    retirement durations extracted from producer JSON.
    """
    start_ms = observed.get("auth_started_ms")
    elapsed = observed.get("bootstrap_elapsed_at_selector_s")
    need(type(start_ms) is int and 10**12 <= start_ms < 10**13
         and type(elapsed) in (int, float) and 0 <= elapsed < 680 and len(times) == 5,
         "invalid-windows-authorization-clock")
    auth, bootstrap, selected, validate, upload = times
    start = start_ms / 1000
    sec = lambda x: x.timestamp()
    need(sec(auth[0]) <= start <= sec(auth[1])+1
         and sec(auth[1]) <= sec(bootstrap[0]) <= sec(bootstrap[1]) <= sec(selected[0])
         and start+elapsed >= sec(selected[0])
         and start+elapsed <= sec(selected[1])+1
         and sec(selected[1])+1 <= start+700 and sec(validate[1])+1 <= start+720
         and sec(upload[1])+1 <= start+900 and sec(upload[1])+1-sec(upload[0]) <= 180,
         "windows-authorization-envelope-exceeded")
    expected = ("before_setup", "after_setup", "after_preparation", "after_byte_control",
                "retired_arm_9", "retired_arm_11")
    timing = observed.get("phase_offsets_from_authorization_s", {})
    need(set(timing) == set(expected)
         and all(type(timing[key]) in (int, float) for key in expected),
         "invalid-windows-owner-offsets")
    offsets = [timing[key] for key in expected]
    need(elapsed <= offsets[0] <= offsets[1] <= offsets[2] <= offsets[3] <= offsets[4]
         <= offsets[5] <= 680 and offsets[1]-offsets[0] <= 480
         and offsets[2]-offsets[1] <= 120, "invalid-windows-owner-offsets")
    stages = ("prepare", "byte-control", "arm-9", "arm-11")
    need(set(trace) == set(stages), "missing-windows-owner-trace")
    last = sec(selected[0])
    for stage in stages:
        led, done = trace[stage]
        began, ended = sec(led), sec(done)
        need(last <= began <= ended <= min(start+680, sec(selected[1])+1), "wrong-windows-owner-order")
        limit = {"prepare": 120, "byte-control": 15, "arm-9": 60, "arm-11": 60}[stage]
        need(ended-began <= limit, "windows-owner-outer-bound-exceeded")
        index = {"prepare": 2, "byte-control": 3, "arm-9": 4, "arm-11": 5}[stage]
        need(ended <= start+offsets[index]+0.001, "windows-retirement-trace-disagrees")
        last = ended
    return {"work_cutoff_s": 50, "retirement_reserve_s": 10, "outer_bound_s": 60,
            "separate_retirement_measurement": "NOT_OBSERVED"}


def replay_tool_call(run, arguments, *, validator):
    """Classify failures at the pinned verifier process boundary, not by raw stderr."""
    from subprocess import TimeoutExpired

    is_validator = validator is not None and arguments[0] == validator
    try:
        output = run(arguments)
    except (ValueError, OSError) as error:
        if not is_validator:
            raise
        # Keep actual absolute/child timeout distinct from validator rejection.
        if isinstance(error, TimeoutError) or isinstance(error.__cause__, TimeoutExpired) or (
            str(error) in ("solid surface replay: verification deadline expired before launch",
                           "solid surface replay: verification deadline expired during tool invocation")
        ):
            raise Rejected("time-bound") from None
        if isinstance(error, OSError) or isinstance(error.__cause__, OSError):
            raise Rejected("native-validator-io") from None
        raise Rejected("native-validator-rejected") from None
    if is_validator:
        need(output == b"", "native-validator-rejected")
    return output


def verify_stock_shader(replay, *, slot, blob, program):
    """Map the exact stocked source-vs-actual comparison at its API boundary."""
    try:
        return replay.verify(hlsl=program.hlsl, slot=slot, actual_dxil=blob,
                             entry_point=program.entry_point, target=program.target,
                             thread_group=program.thread_group, family=program.family)
    except Rejected:
        raise
    except ValueError as error:
        if str(error) == ("raster shader replay: sealed " + program.entry_point +
                          " differs from independently compiled program"):
            raise Rejected("independent-program-mismatch") from None
        raise


def replay_actual_pair(members, witness, replay, *, phase=lambda _: None):
    """Derive the real writer closure, independently replay all 16 actual slots."""
    pre = object_json(members[EVIDENCE + "pre-device.json"])
    records = {}
    for flag in FLAGS:
        phase(f"arm-{flag}")
        arm = str(flag)
        raw = members[EVIDENCE + f"arm-{flag}.nwp"]
        reopened = witness.wire.decode_package(raw, allow_dev=False, max_total_bytes=NWP_LIMIT,
                                               max_section_bytes=NWP_LIMIT)
        needed = witness.actual_writers(reopened)
        need(tuple(sorted(needed)) == WRITERS, "wrong-actual-init-writer-closure")
        actual = witness.roster(reopened.shaders, "shader_id")
        seen = {}

        def bind_actual(role):
            slot, program = role.shader_id, role.generated
            need(slot in needed and slot not in seen, "wrong-replay-source-slot")
            blob = actual[slot].blob
            receipt = verify_stock_shader(replay, slot=slot, blob=blob, program=program)
            need(type(receipt) is dict and receipt.keys() ==
                 {"windows_dxil_sha256", "linux_dxil_sha256", "canonical_ir_sha256"}
                 and receipt["windows_dxil_sha256"] == sha(blob) ==
                 pre["packages"][arm]["writers"][str(slot)]
                 and all(hex_id(value, 64) for value in receipt.values()),
                 "wrong-actual-writer-proof")
            seen[slot] = receipt
            return blob

        admitted = witness.admit(flag, raw, bind_actual, release=True)
        need(admitted.package_bytes is raw and admitted.package_sha256 == sha(raw)
             and tuple(sorted(seen)) == WRITERS, "wrong-independent-admission")
        records[arm] = {str(slot): seen[slot] for slot in sorted(seen)}
    need(records["9"] == records["11"], "wrong-replayed-pair")
    witness.compare_captures(*(members[EVIDENCE + f"arm-{flag}/{name}"]
                               for flag in FLAGS for name in CAPTURES))
    return records


def verify_windows_observed(members, attempt, adapter_identity, times, trace):
    observed = object_json(members[EVIDENCE + "receipt.json"])
    pre = object_json(members[EVIDENCE + "pre-device.json"])

    def events(name, count):
        lines = members[EVIDENCE + name].splitlines()
        need(len(lines) == count, "wrong-native-transcript")
        return tuple(object_json(line) for line in lines)

    control, = events("byte-control.stdout", 1)
    arm_a = pre["packages"]["9"]
    need(control == {"event": "typed-retained-byte-control", "wrong_before_initialize_calls": 0,
                     "replaced_after_read_initialize_calls": 1, "device_opens": 0,
                     "consumed_bytes": arm_a["bytes"], "consumed_sha256": arm_a["sha256"]}
         and control == observed.get("byte_admission_control"), "wrong-native-byte-handoff")
    need(observed.get("normal_startup") == observed.get("physical") == "NOT_RUN"
         and type(observed.get("frames_rendered")) is int and observed["frames_rendered"] == 0
         and type(observed.get("frames_presented")) is int and observed["frames_presented"] == 0,
         "wrong-native-frame-or-acceptance")
    candidates, allocations = {}, {}
    for flag in FLAGS:
        arm = str(flag)
        ready, retired = events(f"arm-{flag}.stdout", 2)
        need(not any(b"NW299_TYPED_INIT_FAILURE=" in members[EVIDENCE+f"{stage}.stderr"]
                     for stage in ("byte-control", f"arm-{flag}")), "native-first-failure")
        candidates[arm] = adapter_identity(ready, pre["packages"][arm]["sha256"], "ready")
        need(set(retired) == {"event", "vertices", "indices", "frames_rendered", "frames_presented",
                              "fence_retired", "vertices_copy", "indices_copy"},
             "wrong-native-transcript")
        need(retired["event"] == "typed-retained-init" and retired["fence_retired"] is True
             and retired["vertices"] == 1920 and retired["indices"] == 240
             and type(retired["frames_rendered"]) is int and retired["frames_rendered"] == 0
             and type(retired["frames_presented"]) is int and retired["frames_presented"] == 0,
             "wrong-native-retirement")
        allocations[arm] = {}
        for kind, actual_size in (("vertices", 1920), ("indices", 240)):
            row = retired[kind+"_copy"]
            parts = {"resources", "upload", "descriptor_bytes", "swapchain", "readback"}
            need(type(row) is dict and set(row) == parts | {"projected"}
                 and all(type(x) is int and x >= 0 for x in row.values())
                 and row["resources"] > 0 and row["swapchain"] == 0
                 and row["descriptor_bytes"] % 64 == 0 and row["readback"] >= actual_size
                 and row["projected"] == sum(row[name] for name in parts) <= 128 * 1024**2,
                 "wrong-native-allocation")
            allocations[arm][kind] = row
    need(candidates["9"] == candidates["11"] == observed.get("adapter")
         and allocations == observed.get("allocations")
         and observed.get("identity") == {**attempt.context, "selector": SELECTOR},
         "wrong-native-adapter-or-attempt")
    return expect_windows_timing(observed, times, trace)


def with_pinned_replay(path, work_end, solid, raster, operation):
    """Require the authenticated read-only archive and the stock owned tool group."""
    import os
    from pathlib import Path

    need(path is not None, "missing-pinned-compiler-archive")
    path = Path(path)
    need(path.is_absolute() and path.resolve() == path and path.is_file()
         and not path.is_symlink() and os.statvfs(path).f_flag & os.ST_RDONLY,
         "missing-pinned-compiler-archive")
    read_original(lambda: path.open("rb"), DXC_ARCHIVE, limit=DXC_ARCHIVE.size)
    launches = 0

    class BoundedReplay(solid.SolidSurfaceReplay):
        def _run(self, arguments):
            nonlocal launches
            need(launches < MAX_TOOL_LAUNCHES, "replay-tool-submission-bound")
            launches += 1
            return replay_tool_call(super()._run, arguments, validator=getattr(self, "validator", None))

    with solid.shared_replay_archive(path, owned_group=True):
        with BoundedReplay(archive=path, expires=work_end) as tooling:
            records = operation(raster.RasterShaderReplay(tooling))
            metrics = tooling.metrics()
    need(metrics["matched_slots"] == 16 and 0 < metrics["distinct_compiles"] <= 8
         and launches == 3 + 3*metrics["distinct_compiles"] + 2*metrics["matched_slots"],
         "wrong-replay-tool-metrics")
    return records, {**metrics, "direct_tool_launches": launches}


PHASES = frozenset(("source", "provider", "original-stream", "parse", "reader", "windows-receipt",
                    "tool-archive", "arm-9", "arm-11", "seal", "retire", "deadline", "owner-exit"))
CAUSE_CODES = frozenset((
    "time-bound", "io", "malformed", "input-rejected", "owner-exit", "owner-retirement",
    "owner-admission", "source-tree-digest-differs", "source-blob-differs",
    "foreign-run-attempt", "foreign-windows-job", "missing-passed-windows-step", "foreign-artifact",
    "original-bytes-differ", "artifact-compressed-bound", "artifact-expanded-bound", "nested-seal-differs",
    "wrong-reader-profile", "wrong-declared-dxc-executable", "wrong-declared-dxc-version",
    "wrong-reader-setup-identity", "wrong-reader-setup-digest", "wrong-bootstrap-clock",
    "wrong-windows-dxc-banner", "wrong-native-byte-handoff", "wrong-native-retirement",
    "native-validator-rejected", "native-validator-io", "independent-program-mismatch",
    "wrong-observation-completion",
    "missing-pinned-compiler-archive", "wrong-actual-writer-proof", "wrong-replay-source-slot",
    "wrong-actual-init-writer-closure", "wrong-detached-proof-roster", "wrong-linux-owner-chronology",
    "receiver-preparation-deadline", "receiver-replay-deadline", "receiver-observation-deadline",
))


def closed_cause(error):
    if isinstance(error, Rejected) and error.code in CAUSE_CODES:
        return error.code
    if isinstance(error, TimeoutError):
        return "time-bound"
    if isinstance(error, OSError):
        return "io"
    if isinstance(error, (KeyError, TypeError)):
        return "malformed"
    return "input-rejected"


def first_worker_cause(private, attempt, phase, cause, started, clock):
    """Worker call before unwinding; first attempt-bound phase/code wins."""
    need(phase in PHASES and cause in CAUSE_CODES, "invalid-first-cause-stage")
    record = {"phase": phase, "cause": cause, "offset": max(0, clock()-started),
              "identity": attempt.context, "artifact": attempt.artifact}
    try:
        with (private / "first.json").open("xb") as handle:
            handle.write(json.dumps(record, allow_nan=False).encode())
    except FileExistsError:
        pass


class OwnerTrace:
    """Private pure sink for the pinned LinuxOwner's trusted control messages."""
    def __init__(self, name, clock):
        self.name, self.clock = name, clock
        self.launch_requested = self.admitted = self.retired = self.first = self.fault_retired = None
        self.active_exit = None

    def check_live(self):
        # The stock owner's pre-launch checks precede START. A check after
        # START and before failure or retirement can run only after Popen
        # returned and the command entered the active table. Pure clock read.
        if self.launch_requested is not None and self.admitted is None and self.first is None:
            self.admitted = self.clock()

    def write(self, line):
        if line.startswith("START CI " + self.name + " work="):
            if self.launch_requested is None:
                self.launch_requested = self.clock()
        elif line.startswith("RETIRED CI " + self.name + " exit=0 "):
            if self.retired is None:
                self.retired = self.clock()
                # A short successful command can retire before the first
                # post-launch check. Retirement itself confirms admission.
                if self.admitted is None:
                    self.admitted = self.retired
        elif line == "RETIRED CI " + self.name + " after fault":
            if self.fault_retired is None:
                self.fault_retired = self.clock()
        elif line.startswith("FAIL CI Linux owner: ") and self.first is None:
            # Read the clock before interpreting this event and before the
            # stock owner begins cleanup. Never retain or echo the raw line.
            when = self.clock()
            reason = line.removeprefix("FAIL CI Linux owner: ")
            if reason in ("Linux verification phase deadline exceeded",
                           "Linux verification deadline before admission",
                           self.name + ": work deadline exceeded",
                           self.name + ": work deadline exceeded during result verification",
                           self.name + ": work deadline before admission"):
                phase, cause = "deadline", "time-bound"
            elif reason == self.name + ": descendants remain after exit":
                phase, cause = "retire", "owner-retirement"
            elif re.fullmatch(re.escape(self.name) + r": command exited -?[1-9][0-9]{0,9}", reason):
                # Store only the closed integer status from LinuxOwner.poll().
                self.active_exit = int(reason.rsplit(" ", 1)[1])
                phase, cause = "owner-exit", "owner-exit"
            else:
                phase, cause = "owner-exit", "owner-admission"
            self.first = (when, phase, cause)
        return len(line)

    def flush(self):
        pass


class DetachedFailure(Rejected):
    def __init__(self, record):
        self.failure = record
        super().__init__("owned-" + record["first"]["phase"])


@dataclass(frozen=True)
class ParentCompletion:
    receipt_sha256: str
    attempt: Attempt
    committed_offset: float
    terminal_offset: float
    authority: object


_COMPLETION_AUTHORITY = object()


def accept_completed_receipt(completion, data, attempt):
    """Residual receipt bytes alone can never confer a completed attempt."""
    need(type(completion) is ParentCompletion and completion.authority is _COMPLETION_AUTHORITY
         and completion.attempt == attempt and 0 <= completion.committed_offset < completion.terminal_offset
         and type(data) is bytes and 0 < len(data) <= LOG_LIMIT
         and sha(data) == completion.receipt_sha256, "no-parent-completion")
    receipt = object_json(data)
    need(receipt.get("identity") == attempt.context and receipt.get("artifact") == attempt.artifact
         and receipt.get("state") == "verified", "wrong-parent-completed-receipt")
    return receipt


def private_record_bytes(path):
    import os
    fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        need(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and 0 < info.st_size <= LOG_LIMIT,
             "wrong-private-record-bounds")
        raw = stream.read(LOG_LIMIT+1)
        need(len(raw) == info.st_size, "wrong-private-record-bounds")
    return raw


def bounded_private_record(path):
    return object_json(private_record_bytes(path))


def complete_observation(private, attempt, observation, work_end, *, started, clock):
    """Keep the after-write clock and exact bytes join in an independent marker."""
    raw = json.dumps(observation, sort_keys=True, allow_nan=False).encode()
    need(len(raw) <= LOG_LIMIT and clock() < work_end, "receiver-observation-bound")
    with (private / "observed.json").open("xb") as output:
        need(output.write(raw) == len(raw), "wrong-observation-completion")
    completed = clock()
    need(completed < work_end, "receiver-observation-deadline")
    marker = json.dumps({"observation_sha256": sha(raw), "completed_offset": completed-started,
                         "identity": attempt.context, "artifact": attempt.artifact},
                        sort_keys=True, allow_nan=False).encode()
    with (private / "observed-complete.json").open("xb") as output:
        need(output.write(marker) == len(marker), "wrong-observation-completion")
    need(clock() < work_end, "receiver-observation-deadline")


def linux_owner_timing(record, completed, tape, *, started, joined, work_end, hard_end):
    worker = record.get("linux_worker")
    need(type(worker) is dict and worker.keys() == {"started_offset", "replay_completed_offset"}
         and all(type(value) in (int, float) and math.isfinite(value)
                 for value in (*worker.values(), completed))
         and tape.launch_requested is not None and tape.admitted is not None
         and tape.retired is not None and tape.first is None, "wrong-linux-owner-chronology")
    requested = tape.launch_requested-started
    admitted, retired, joined = (tape.admitted-started, tape.retired-started, joined-started)
    limit, cutoff = work_end-started, hard_end-started
    need(0 <= requested <= admitted <= retired and
         requested <= worker["started_offset"] <= worker["replay_completed_offset"]
         <= completed <= retired <= joined < limit <= 180 and limit < cutoff <= 200,
         "wrong-linux-owner-chronology")
    return {"owner_launch_requested_offset": requested, "owner_admitted_offset": admitted,
            **worker, "observation_completed_offset": completed,
            "group_retired_offset": retired, "owner_joined_offset": joined,
            "work_deadline_offset": limit, "terminal_offset": cutoff}


def traced_raise(error, code, literal, *, owner=None, command=None):
    """Find a raise instruction in the exact stock code, not a copied message."""
    import dis

    if code is None:
        return False
    instructions = tuple(dis.get_instructions(code))
    raises = set()
    for i, instruction in enumerate(instructions):
        if instruction.opname != "LOAD_CONST" or instruction.argval != literal:
            continue
        for site in instructions[i+1:i+9]:
            if site.opname == "RAISE_VARARGS":
                if site.arg == 1:
                    raises.add(site.offset)
                break
            if "JUMP" in site.opname or site.opname.startswith("RETURN"):
                break
    trace = error.__traceback__
    while trace is not None:
        frame = trace.tb_frame
        if trace.tb_lasti in raises and frame.f_code is code:
            if owner is None or (frame.f_locals.get("self") is owner
                                 and frame.f_locals.get("cmd") is command):
                return True
        trace = trace.tb_next
    return False


def active_child_cause(error, owner, command, tape):
    """Corroborate the captured active-child poll against the original raise."""
    if tape.active_exit is None or tape.launch_requested is None:
        return False
    run = getattr(owner.run, "__func__", None)
    code = getattr(run, "__code__", None)
    expected = (f"{command.name}: command exited {tape.active_exit}",)
    pending, seen = [error], set()
    while pending and len(seen) < 8:
        current = pending.pop()
        if current is None or id(current) in seen:
            continue
        seen.add(id(current))
        if (type(current) is RuntimeError and current.args == expected
            and traced_raise(current, code, ": command exited ", owner=owner, command=command)):
            return True
        pending.extend((current.__cause__, current.__context__))
    return False


def cleanup_failure(error, owner):
    run = getattr(owner.run, "__func__", None)
    restore = getattr(run, "__globals__", {}).get("_subreaper")
    code = getattr(getattr(restore, "__wrapped__", None), "__code__", None)
    if (isinstance(error, OSError) and error.strerror == "restore child subreaper"
        and traced_raise(error, code, "restore child subreaper")):
        return "subreaper-restore"
    return None


def owned_result(attempt, private, owner, command, promote, *, started, clock):
    """Join one pinned worker. Parent clock and completion, not a PASS file."""
    from contextlib import redirect_stdout

    need(owner is not None and command is not None and owner.work_end <= started+180
         and owner.hard_end <= started+200 and callable(promote), "unbound-receiver-owner")
    tape = OwnerTrace(command.name, clock)
    parent_phase = "owner-exit"
    try:
        with redirect_stdout(tape):
            owner.run([command], workers=1, check=tape.check_live)
        joined = clock()
        parent_phase = "seal"
        need(joined < owner.hard_end, "receiver-terminal-deadline")
        need(not (private / "first.json").exists() and not (private / "first.json").is_symlink(),
             "stale-worker-failure")
        raw = private_record_bytes(private / "observed.json")
        record = object_json(raw)
        marker = bounded_private_record(private / "observed-complete.json")
        need(marker.keys() == {"observation_sha256", "completed_offset", "identity", "artifact"}
             and marker["observation_sha256"] == sha(raw) and marker["identity"] == attempt.context
             and marker["artifact"] == attempt.artifact, "wrong-observation-completion")
        need(record.get("identity") == attempt.context and record.get("artifact") == attempt.artifact
             and record.get("state") == "observed" and record.get("matched_slots") == 16
             and hex_id(record.get("original_sha256"), 64), "wrong-detached-observation")
        claims = record.get("proofs")
        slots = {str(slot) for slot in WRITERS}
        need(type(claims) is dict and claims.keys() == {"9", "11"}
             and type(claims["9"]) is dict and claims["9"].keys() == slots
             and claims["9"] == claims["11"]
             and all(type(row) is dict and set(row) ==
                     {"windows_dxil_sha256", "linux_dxil_sha256", "canonical_ir_sha256"}
                     and all(hex_id(value, 64) for value in row.values())
                     for row in claims["9"].values()), "wrong-detached-proof-roster")
        arenas = record.get("arm_bytes")
        need(type(arenas) is dict and arenas.keys() == {"9", "11"}
             and all(type(row) is dict and row.keys() == {"package_sha256", "capture_sha256"}
                     and hex_id(row["package_sha256"], 64) and type(row["capture_sha256"]) is dict
                     and row["capture_sha256"].keys() == CAPTURES.keys()
                     and all(hex_id(value, 64) for value in row["capture_sha256"].values())
                     for row in arenas.values())
             and arenas["9"]["package_sha256"] != arenas["11"]["package_sha256"],
             "wrong-detached-arm-custody")
        timing = linux_owner_timing(record, marker["completed_offset"], tape, started=started, joined=joined,
                                    work_end=owner.work_end, hard_end=owner.hard_end)
        receipt_sha = promote({**record, "linux_timing": timing}, owner.hard_end)
        committed = clock()
        need(hex_id(receipt_sha, 64) and committed < owner.hard_end, "late-or-unbound-parent-completion")
        return ParentCompletion(receipt_sha, attempt, committed-started, owner.hard_end-started,
                                _COMPLETION_AUTHORITY)
    except Exception as error:
        # On owner failure its first observation predates cleanup. Without an
        # authenticated first owner clock, no worker file wins the ordering.
        admitted_floor = tape.admitted
        if tape.first is not None:
            when, phase, cause = tape.first
            if tape.active_exit is not None:
                if active_child_cause(error, owner, command, tape):
                    # The stock nonzero branch is reached only for an actual
                    # active child, and can run before the first live check.
                    # It proves launch occurred, not precisely when Popen
                    # returned. Bound the first record by START and poll.
                    admitted_floor = tape.launch_requested
                else:
                    # A Popen OSError must not gain authority even if its
                    # untrusted text resembles the stock active-exit event.
                    admitted_floor = None
                    cause = "owner-admission"
        else:
            when, phase, cause = clock(), parent_phase, closed_cause(error)
        first = {"phase": phase, "cause": cause, "offset": max(0, when-started)}
        parent = dict(first)
        if tape.first is not None and admitted_floor is not None:
            try:
                failure = bounded_private_record(private / "first.json")
                offset = failure.get("offset")
                if (failure.get("identity") == attempt.context and failure.get("artifact") == attempt.artifact
                    and failure.get("phase") in PHASES and failure.get("cause") in CAUSE_CODES
                    and type(offset) in (int, float)
                    and 0 <= offset < min(owner.work_end-started, when-started)
                    and admitted_floor-started <= offset):
                    first = {key: failure[key] for key in ("phase", "cause", "offset")}
            except (OSError, Rejected):
                pass
        raise DetachedFailure({"identity": attempt.context, "artifact": attempt.artifact,
                              "first": first, "owner": parent,
                              "retirement_confirmed": tape.retired is not None or tape.fault_retired is not None,
                              "cleanup_failure": cleanup_failure(error, owner)}) from None


def unavailable_transport():
    """No implicit runtime, network credential, connection or download route."""
    raise Rejected("no-admitted-deadline-controlled-transport")


def worker_failure_boundary(private, attempt, phase, started, clock):
    from contextlib import contextmanager

    @contextmanager
    def record_failure():
        try:
            yield
        except Exception as error:
            failed_phase = phase()
            try:
                first_worker_cause(private, attempt, failed_phase, closed_cause(error), started, clock)
            except (OSError, Rejected):
                pass
            raise Rejected("worker-" + failed_phase) from None
    return record_failure()


def detached_worker(attempt, transport, work_end, *, started, private, clock, standard):
    """Owned worker; only separately admitted transport may supply API and inputs."""
    from importlib import import_module
    import os
    import sys
    from pathlib import Path

    need(sys.platform == "linux" and os.getpgrp() == os.getpid() and clock() < work_end,
         "no-private-receiver-group")
    if transport is None:
        return unavailable_transport()
    phase = "provider"
    worker_started = clock()

    def mark(next_phase):
        nonlocal phase
        phase = next_phase

    with worker_failure_boundary(private, attempt, lambda: phase, started, clock):
        admission = transport(attempt, work_end)
        need(clock() < work_end, "receiver-preparation-deadline")
        bind_candidate(attempt, admission.pull, admission.main, admission.head_tree, admission.base_tree)
        mark("source")
        source = source_tree(tuple(admission.head_tree.values()), attempt.tree)
        source_zip = read_original(admission.open_source, admission.source_pin, limit=SOURCE_ZIP_LIMIT)
        source_bytes = verify_source_archive(source_zip, admission.source_pin, admission.source_root, source)
        rules_raw = source_bytes["tools/nw01/tool-version-identities.json"]
        fixture = source_bytes["tests/pr_focused/neutral_rgt1_init.nwgraph"]
        del source_bytes, source_zip
        mark("provider")
        pin, times = bind_original(attempt, admission.run, admission.job, admission.artifact, now=admission.now)
        mark("original-stream")
        original = read_original(admission.open_artifact, pin)
        mark("parse")
        members = admit_packet(original, pin, attempt)
        mark("reader")
        setup = verify_reader_setup(members, source, attempt, rules_raw, times[1])
        need(object_json(members[EVIDENCE+"pre-device.json"])["source_sha256"] == sha(fixture),
             "wrong-neutral-fixture")
        mark("source")
        enter_verified_imports(admission.snapshot, source, standard=standard)
        witness, solid, raster, guard = (import_module(name) for name in (
            "neutral_rgt1_init", "solid_surface_shader_verify", "raster_shader_verify",
            "debris_retained_geometry"))
        mark("windows-receipt")
        timing = verify_windows_observed(members, attempt, guard.adapter_identity, times, admission.trace)
        mark("tool-archive")
        gxx = Path("/usr/bin/g++")
        with gxx.open("rb") as stream:
            gxx_hash = sha256()
            for chunk in iter(lambda: stream.read(65536), b""):
                gxx_hash.update(chunk)
        need(hex_id(admission.gxx_sha256, 64) and gxx_hash.hexdigest() == admission.gxx_sha256,
             "wrong-host-validator-compiler")
        records, metrics = with_pinned_replay(
            admission.compiler_archive, work_end, solid, raster,
            lambda replay: replay_actual_pair(members, witness, replay, phase=mark))
        replay_done = clock()
        need(replay_done < work_end, "receiver-replay-deadline")
        arm_bytes = {str(flag): {"package_sha256": sha(members[EVIDENCE+f"arm-{flag}.nwp"]),
                                  "capture_sha256": {
                                      name: sha(members[EVIDENCE+f"arm-{flag}/{name}"]) for name in CAPTURES}}
                     for flag in FLAGS}
        observed = {
            "identity": attempt.context, "artifact": attempt.artifact, "state": "observed",
            "original_sha256": pin.digest, "outer_receipt_sha256": sha(members["focused-receipt.json"]),
            "nested_receipt_sha256": sha(members[EVIDENCE+"receipt.json"]),
            "nested_seal_sha256": sha(members[EVIDENCE+"ci-payload.json"]),
            "source": "github-tree-verified-archive", "source_archive_sha256": admission.source_pin.digest,
            "windows_tools": setup, "windows_timing": timing, "proofs": records,
            "metrics": metrics, "matched_slots": 16, "compiler_archive_sha256": DXC_ARCHIVE.digest,
            "arm_bytes": arm_bytes, "linux_worker": {"started_offset": worker_started-started,
                                                    "replay_completed_offset": replay_done-started},
            "host_gxx_sha256": gxx_hash.hexdigest(), "normal_startup": "NOT_RUN", "physical": "NOT_RUN",
        }
        mark("seal")
        complete_observation(private, attempt, observed, work_end, started=started, clock=clock)
        return observed


def run_detached(attempt, private, linux_owned, command_builder, promote, *, clock, handoff=None):
    """No standalone R3 fresh budget and no rehearsal launch authority.

    A real caller needs a separately admitted existing-app clock/reference
    bridge. Until supplied and authorized, do not invoke command_builder,
    create an owner, or open any file/stream from these arguments.
    """
    return unavailable_transport()


def seal_detached_attempt(record, stop, guard, controller, destination):
    """Keep all partial/late bytes private until the trusted owner has retired."""
    import os

    need(controller.resolve() == controller and controller.is_dir() and
         destination.parent.resolve() == destination.parent and destination.parent.is_dir() and
         destination.parent != controller and not os.path.lexists(destination),
         "wrong-detached-seal-path")
    temporary = controller / "verified-receipt.json"
    need(not os.path.lexists(temporary), "wrong-detached-seal-path")
    deadline = guard.Deadline(stop, "detached neutral Focused receiver")
    promoted = False
    try:
        # Use the fixed projected receipt only, never raw logs or capture bytes.
        verdict = {**record, "state": "verified", "receiver": "neutral-rgt1-linux-v1"}
        receipt_sha = guard.seal(temporary, verdict, deadline)
        deadline.remaining("promote exact detached receipt")
        promoted = True
        os.replace(temporary, destination)
        deadline.remaining("complete detached receipt")
        return receipt_sha
    except BaseException:
        for path in ((temporary, destination) if promoted else (temporary,)):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass  # The trusted controller still returns no eligible receipt.
        raise


@dataclass(frozen=True)
class ClockReading:
    """Trusted local monotonic/UTC sample with a conservative UTC error bound."""
    monotonic: float
    utc: float
    error: float

    def __post_init__(self):
        need(all(type(value) in (int, float) and math.isfinite(value)
                 for value in (self.monotonic, self.utc, self.error))
             and self.monotonic >= 0 and self.utc > 0 and 0 <= self.error < 30,
             "unbounded-controller-clock")


@dataclass(frozen=True)
class ReadEffect:
    """Descriptor for the existing authorized app; never a URL or executable."""
    generation: str
    kind: str
    attempt: Attempt

    def reads(self):
        """Fixed scope for the existing app bridge, not a dispatcher."""
        a = self.attempt
        if self.kind == "authenticated-metadata":
            return (("open-pr", PR), ("main-ref", "main"), ("commit-and-tree", a.head),
                    ("commit-and-tree", a.base), ("workflow-id", a.workflow_id),
                    ("run-attempt", (a.run, a.number)), ("producer-job", a.job),
                    ("producer-job-log", a.job), ("original-artifact-metadata", a.artifact),
                    ("exact-source-archive-metadata", a.head))
        if self.kind == "original-artifact-reference":
            return (("original-artifact-reference", a.artifact),)
        if self.kind == "fresh-candidate":
            return (("open-pr", PR), ("main-ref", "main"))
        raise Rejected("unsupported-read-effect")


@dataclass(frozen=True)
class OriginalReference:
    artifact: int
    size: int
    digest: str
    valid_until_utc: float
    handle: object

    def __repr__(self):
        return f"OriginalReference(artifact={self.artifact}, size={self.size}, handle=<private>)"


@dataclass(frozen=True)
class ExpirySignal:
    generation: str
    monotonic_deadline: float


@dataclass(frozen=True)
class LinuxBudget:
    handoff_sha256: str
    work_end: float
    hard_end: float
    rehearsal: bool


APP_EFFECTS = ("authenticated-metadata", "original-artifact-reference", "fresh-candidate")
ACQUISITION_SECONDS = 30
WORK_SECONDS = 180
RETIRE_SECONDS = 20
MAX_HOST_SAMPLE_AGE = 2.0  # portable admission bound, not a host readiness claim


SELECTOR_FILE = "tests/pr_focused/nw299_rgt1_init_windows.py"
SELECTOR_GIT_BLOB = "770b02ff3c5a773ce4b450e82e3646e96314b66c"
# Timing contract for the exact selector implementation and bounded owner in
# the authenticated HEAD tree. A source change (including a carry re-pin)
# requires reviewing these projections and updating the pin deliberately.
WINDOWS_PRODUCER = "tools/ci/pr_focused/neutral_rgt1_init_windows.py"
WINDOWS_OWNER = "tools/ci/bounded_build.py"
PRODUCER_TIMING_SOURCE = {
    WINDOWS_PRODUCER: ("37c1dee3d57c04aeaa38eb03b056311fc432f75a", 23367),
    WINDOWS_OWNER: ("1bd79e407782c9b113129157469d36adf409e1f7", 23886),
}
PRE_REFERENCE_WORKFLOW_BLOB = "76eef151cec35071e09d79fc0e2083a0c3e3d35d"
PRE_REFERENCE_LOG_LIMIT = 1024**2
FOCUSED_GROUP = ('##[group]Run python tools/ci/development.py focused --tests-json '
                 '"$env:FOCUSED_TESTS_JSON" --output build/pr-focused')
NS_PER_SECOND = 10**9
PRINTED_HALF_MILLISECOND = 500_000  # owned() uses f"{remaining:.3f}".
WINDOWS_WORK_OFFSET = 680
WINDOWS_ARM_SPAN = 60
WINDOWS_BYTE_SPAN = 15
WINDOWS_PREP_MARGIN = 5
WINDOWS_PREP_SPAN = 120
WINDOWS_PREP_BUNDLE_OFFSET = WINDOWS_WORK_OFFSET - 2*WINDOWS_ARM_SPAN
WINDOWS_BYTE_AND_MARGIN = WINDOWS_BYTE_SPAN + WINDOWS_PREP_MARGIN
# label, largest local hard reservation, cleanup part, latest hard end
# from authorization. The cap applies to the *reported* reservation as well
# as to END. run_command() cannot successfully launch inside its cleanup slot.
PRODUCER_PHASES = (
    ("typed INIT source, compile and actual writer closure", WINDOWS_PREP_SPAN - WINDOWS_BYTE_AND_MARGIN,
     10, WINDOWS_PREP_BUNDLE_OFFSET - WINDOWS_BYTE_AND_MARGIN),
    ("actual authoring byte handoff without device", WINDOWS_BYTE_SPAN, 5, WINDOWS_PREP_BUNDLE_OFFSET),
    ("renderer16 INIT arm 9", WINDOWS_ARM_SPAN, 10, WINDOWS_WORK_OFFSET - WINDOWS_ARM_SPAN),
    ("renderer16 INIT arm 11", WINDOWS_ARM_SPAN, 10, WINDOWS_WORK_OFFSET),
)


def check_producer_phases(marks, auth_ns, group_end, selected_end):
    last = group_end
    prep_hard_upper = None
    for index, (_, cap, cleanup, latest_offset) in enumerate(PRODUCER_PHASES):
        _, _, opened, reserved = marks[2*index]
        _, _, retired, _ = marks[2*index+1]
        latest = auth_ns + latest_offset*NS_PER_SECOND
        if index == 1:
            # byte_control's hard end must also fit the *particular* prep
            # bundle. That bundle retained byte-control time + a 5 s margin.
            latest = min(latest, prep_hard_upper + WINDOWS_BYTE_AND_MARGIN*NS_PER_SECOND)
        lower = reserved - PRINTED_HALF_MILLISECOND
        upper = reserved + PRINTED_HALF_MILLISECOND
        need(reserved > 0 and upper > cleanup*NS_PER_SECOND and
             lower <= cap*NS_PER_SECOND and opened+lower <= latest,
             "wrong-producer-work-reservation")
        need(last <= opened <= retired <= min(latest, selected_end)
             and retired <= opened+min(cap*NS_PER_SECOND, upper),
             "wrong-producer-retirement-clock")
        if index == 0:
            prep_hard_upper = min(latest, opened+min(cap*NS_PER_SECOND, upper))
        last = retired


def pre_reference_log(attempt, record, times):
    """Parse only authority and clock lines in the authentic producer transcript."""
    need(type(record) is dict and record.keys() == {"job", "run", "attempt", "body"}
         and all(type(record[key]) is int for key in ("job", "run", "attempt"))
         and (record["job"], record["run"], record["attempt"]) ==
             (attempt.job, attempt.run, attempt.number), "wrong-pre-reference-log-identity")
    raw = record["body"]
    need(type(raw) is bytes and 0 < len(raw) <= PRE_REFERENCE_LOG_LIMIT, "missing-or-unbounded-producer-log")
    try:
        rows = raw.decode("utf-8").splitlines()
    except UnicodeError:
        raise Rejected("wrong-producer-log-format") from None
    need(0 < len(rows) <= 8192 and all(len(row) <= 16384 for row in rows), "missing-or-unbounded-producer-log")
    auth, _, selected, validate, upload = times

    def stamp(value):
        # Preserve provider fractional digits as integer ns. Only the
        # producer's rounded .3f reservation has a half-millisecond interval;
        # don't invent a delivery-latency or float rounding allowance.
        match = re.fullmatch(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d{1,9}))?Z", value)
        need(match is not None, "wrong-producer-log-clock")
        whole, fraction = match.groups()
        return (int(date(whole+"Z").timestamp())*NS_PER_SECOND
                + int((fraction or "").ljust(9, "0")))

    fields = set(("FOCUSED_TESTS_JSON", "NW_CI_CONTEXT", "NW_CI_FOCUSED_STARTED_MS"))
    env, marks = {}, []
    group = None
    close = None
    bad = False
    highlights = tuple((event+" "+label, index, event)
                       for index, (label, *_limits) in enumerate(PRODUCER_PHASES) for event in ("START", "END"))
    for row in rows:
        timestamp, sep, value = row.partition(" ")
        if not sep:
            continue
        if value == FOCUSED_GROUP:
            need(group is None, "duplicate-producer-request")
            group = stamp(timestamp)
            continue
        if group is not None and close is None:
            if value == "##[endgroup]":
                close = stamp(timestamp)
                continue
            key, colon, val = value.strip().partition(": ")
            if colon and key in fields:
                need(key not in env, "duplicate-producer-log-authority")
                env[key] = val
        for prefix, index, event in highlights:
            if value.startswith(prefix):
                tail = value[len(prefix):]
                if event == "START":
                    match = re.fullmatch(r" remaining=([0-9]{1,3})\.([0-9]{3})s", tail)
                    need(match is not None, "wrong-producer-work-reservation")
                    whole, fraction = match.groups()
                    remaining = int(whole)*NS_PER_SECOND + int(fraction)*10**6
                else:
                    need(tail == " process-tree and output retired", "wrong-producer-retirement-marker")
                    remaining = None
                marks.append((index, event, stamp(timestamp), remaining))
                break
        if "NW299_RGT1_FAILURE=" in value:
            bad = True
    need(group is not None and close is not None and env.keys() == fields and not bad,
         "missing-producer-log-authority")
    try:
        selector = json.loads(env["FOCUSED_TESTS_JSON"])
    except (ValueError, RecursionError):
        raise Rejected("wrong-producer-log-selector") from None
    need(selector == [SELECTOR], "wrong-producer-log-selector")
    expected = {key: value for key, value in attempt.context.items() if key not in {"tree", "event"}}
    need(object_json(env["NW_CI_CONTEXT"].encode()) == expected, "foreign-producer-log-context")
    millis = env["NW_CI_FOCUSED_STARTED_MS"]
    need(re.fullmatch(r"[1-9][0-9]{12}", millis) is not None, "wrong-producer-log-clock")
    start = int(millis)*10**6
    def sec(value):
        return int(value.timestamp())*NS_PER_SECOND + value.microsecond*1000
    step_end = sec(selected[1]) + NS_PER_SECOND  # provider step summaries are whole seconds
    need(sec(auth[0]) <= start < sec(auth[1])+NS_PER_SECOND and sec(selected[0]) <= group <= close
         <= step_end <= start+700*NS_PER_SECOND and sec(validate[1])+NS_PER_SECOND <= start+720*NS_PER_SECOND
         and sec(upload[1])+NS_PER_SECOND <= start+900*NS_PER_SECOND
         and sec(upload[1])+NS_PER_SECOND-sec(upload[0]) <= 180*NS_PER_SECOND,
         "wrong-producer-log-clock")
    need([(i, event) for i, event, _, _ in marks] ==
         [(i, event) for i in range(4) for event in ("START", "END")], "wrong-producer-marker-roster")
    check_producer_phases(marks, start, close, step_end)
    return {"job": attempt.job, "run": attempt.run, "attempt": attempt.number,
            "decoded_log_sha256": sha(raw), "auth_started_ms": int(millis),
            "retired_from_authorization_s": [(marks[i][2]-start)/NS_PER_SECOND for i in (1, 3, 5, 7)]}


def seal_read_facts(attempt, payload, sample):
    """Validate candidate, source and provider facts before requesting a reference."""
    from datetime import timezone

    fields = {"pull", "current_main", "head_commit", "base_commit", "head_leaves", "base_leaves",
              "run", "job", "artifact", "producer_log", "source_archive_size",
              "source_archive_sha256"}
    need(type(payload) is dict and payload.keys() == fields, "wrong-acquisition-facts")
    head, base = payload["head_commit"], payload["base_commit"]
    need(type(head) is dict and head == {"sha": attempt.head, "tree": attempt.tree}
         and type(base) is dict and base.keys() == {"sha", "tree"} and base["sha"] == attempt.base
         and hex_id(base["tree"]), "wrong-acquired-commit")
    for key in ("head_leaves", "base_leaves"):
        need(type(payload[key]) in (list, tuple) and 0 < len(payload[key]) <= SOURCE_FILES_LIMIT,
             "wrong-acquired-tree-bound")
    need(all(type(payload[key]) is dict for key in ("pull", "run", "job", "artifact"))
         and type(payload["job"].get("steps")) is list and len(payload["job"]["steps"]) <= 128,
         "wrong-acquired-provider-bound")
    head_rows = source_tree(tuple(payload["head_leaves"]), attempt.tree)
    base_rows = source_tree(tuple(payload["base_leaves"]), base["tree"])
    bind_candidate(attempt, payload["pull"], payload["current_main"], head_rows, base_rows)
    selector = head_rows.get(SELECTOR_FILE)
    need(selector is not None and selector.mode == "100644" and selector.oid == SELECTOR_GIT_BLOB
         and selector.size == 627, "missing-reviewed-source-selector")
    need(head_rows[WORKFLOW].oid == PRE_REFERENCE_WORKFLOW_BLOB, "unreviewed-producer-log-workflow")
    for path, (oid, size) in PRODUCER_TIMING_SOURCE.items():
        leaf = head_rows.get(path)
        need(leaf is not None and (leaf.mode, leaf.oid, leaf.size) == ("100644", oid, size),
             "unreviewed-producer-timing-source")
    pin, steps = bind_original(attempt, payload["run"], payload["job"], payload["artifact"],
                               now=datetime.fromtimestamp(sample.utc + sample.error, timezone.utc))
    source_pin = BytePin(payload["source_archive_size"], payload["source_archive_sha256"])
    need(source_pin.size <= SOURCE_ZIP_LIMIT, "wrong-acquired-source")
    producer = pre_reference_log(attempt, payload["producer_log"], steps)
    expiry = date(payload["artifact"]["expires_at"]).timestamp()
    compact = {
        "source": {**attempt.context, "base_tree": base["tree"]},
        "original": {"id": attempt.artifact, "job": attempt.job, "workflow": attempt.workflow_id,
                     "size": pin.size, "sha256": pin.digest, "expires_at": expiry},
        "stock": {path: head_rows[path].oid for path in (WORKFLOW, BOOTSTRAP_ACTION, BOOTSTRAP_SOURCE)},
        "producer_log": {**producer, "timing_source": {
            path: head_rows[path].oid for path in PRODUCER_TIMING_SOURCE}},
        "source_archive": {"size": source_pin.size, "sha256": source_pin.digest},
        "steps": [[start.isoformat(), end.isoformat()] for start, end in steps],
    }
    return compact, head_rows, base_rows, pin, expiry


class Acquisitions:
    """Serialized acceptance only. Existing app callbacks execute outside it.

    This source-only controller cannot yield a production launch capability.
    The existing app-to-managed-host bridge and trusted clock transport have
    not been admitted. A successful rehearsal returns an inert budget only.
    """
    def __init__(self, attempt, clock, arm_expiry):
        from threading import Lock
        from uuid import uuid4

        need(type(attempt) is Attempt, "wrong-acquisition-attempt")
        self.attempt, self.clock = attempt, clock
        self._lock = Lock()
        self._generation = uuid4().hex
        self._start = self._last = clock()
        need(type(self._start) is ClockReading, "unbounded-controller-clock")
        self.state = "OPEN"
        self.terminal_cause = None
        self._step = 0
        self._pending = None
        self._facts = self._private_ref = self._handoff = None
        self._timer = ExpirySignal(self._generation, self._start.monotonic+ACQUISITION_SECONDS)
        # The caller's existing scheduler, if admitted, registers this one
        # local timer. It is not a connector cancel API or a backend deadline.
        try:
            need(callable(arm_expiry), "acquisition-timer-unavailable")
            arm_expiry(self._timer, self.expire)
        except Exception:
            with self._lock:
                if self.state == "OPEN":
                    self._terminate("acquisition-timer-unavailable")

    def expire(self, timer):
        """A raised scheduler event can close the gate without any app callback."""
        with self._lock:
            if timer is not self._timer or self.state not in {"OPEN", "ACCEPTED"}:
                return False
            if self._check_clock() is not None:
                # A broken scheduler fired its single timer early. Do not
                # leave an unbounded pending request relying on another event.
                self._terminate("acquisition-timer-before-cutoff")
            return True

    def _terminate(self, cause):
        # This quarantines eligibility only. It cannot cancel a remote GET.
        self.state, self.terminal_cause = "TERMINAL", cause
        self._pending = self._facts = self._private_ref = self._handoff = None

    def _read_clock(self):
        sample = self.clock()
        need(type(sample) is ClockReading, "unbounded-controller-clock")
        delta = sample.monotonic-self._start.monotonic
        need(sample.monotonic >= self._last.monotonic and sample.utc >= self._last.utc
             and abs((sample.utc-self._start.utc)-delta) <= sample.error+self._start.error+1e-6,
             "acquisition-clock-discontinuity")
        self._last = sample
        need(delta < ACQUISITION_SECONDS, "acquisition-deadline")
        return sample

    def _check_clock(self):
        try:
            return self._read_clock()
        except Exception as error:
            self._terminate(error.code if type(error) is Rejected else "unbounded-controller-clock")
            return None

    def next_effect(self):
        with self._lock:
            if self.state != "OPEN" or self._check_clock() is None or self._pending is not None:
                return None
            self._pending = ReadEffect(self._generation, APP_EFFECTS[self._step], self.attempt)
            return self._pending

    def abandon(self, cause="acquisition-revoked"):
        need(cause in {"acquisition-revoked", "acquisition-timeout"}, "unknown-acquisition-terminal")
        with self._lock:
            if self.state in {"OPEN", "ACCEPTED"}:
                self._terminate(cause)

    def complete(self, effect, response=None, *, failed=False):
        """Apply one callback only if still timely. Late replies are inert."""
        with self._lock:
            if self.state != "OPEN" or self._check_clock() is None:
                return False
            if effect is not self._pending or effect is None:
                self._terminate("foreign-or-duplicate-acquisition")
                return False
            if failed:
                self._terminate("acquisition-app-failed")
                return False
            self._pending = None
            try:
                if effect.kind == APP_EFFECTS[0]:
                    self._facts = seal_read_facts(self.attempt, response, self._last)
                elif effect.kind == APP_EFFECTS[1]:
                    _, _, _, pin, expiry = self._facts
                    need(type(response) is OriginalReference and response.artifact == self.attempt.artifact
                         and (response.size, response.digest) == (pin.size, pin.digest)
                         and response.handle is not None and type(response.valid_until_utc) in (int, float)
                         and math.isfinite(response.valid_until_utc)
                         and self._last.utc+self._last.error < min(expiry, response.valid_until_utc),
                         "wrong-or-expired-original-reference")
                    self._private_ref = response
                else:
                    compact, head, base, _, expiry = self._facts
                    need(type(response) is dict and response.keys() == {"pull", "current_main"},
                         "wrong-fresh-candidate")
                    bind_candidate(self.attempt, response["pull"], response["current_main"], head, base)
                    closed = self._read_clock()
                    valid_until = min(expiry, self._private_ref.valid_until_utc)
                    need(closed.utc+closed.error < valid_until, "expired-acquisition-handoff")
                    self._handoff = json.dumps({
                        **compact, "generation": self._generation,
                        "closed_utc_upper": closed.utc+closed.error,
                        "acquisition_utc_cutoff": self._start.utc-self._start.error+ACQUISITION_SECONDS,
                        "work_utc_cutoff": self._start.utc-self._start.error+WORK_SECONDS,
                        "hard_utc_cutoff": self._start.utc-self._start.error+WORK_SECONDS+RETIRE_SECONDS,
                        "reference_valid_until": valid_until,
                    }, sort_keys=True, allow_nan=False).encode()
                    self.state = "ACCEPTED"
                if self.state == "OPEN":
                    self._read_clock()  # charge validation to the same acquisition window
            except Exception as error:
                self._terminate(error.code if type(error) is Rejected else "malformed-acquisition")
                return False
            self._step += 1
            return True

    def consume_rehearsal(self, host, *, minimum_work):
        """Atomic synthetic consumption. It never returns a handle or launch grant."""
        with self._lock:
            if self.state != "ACCEPTED" or self._check_clock() is None:
                return None
            packet = self._handoff
            try:
                facts = object_json(packet)
                need(type(host) is ClockReading and type(minimum_work) in (int, float)
                     and math.isfinite(minimum_work) and minimum_work > 0,
                     "unbounded-handoff-clock")
                # The lower host sample must not precede trusted closure.
                # Its upper sample debits all uncertainty from remaining time.
                low, high = host.utc-host.error, host.utc+host.error
                need(low >= facts["closed_utc_upper"], "host-before-acquisition-close")
                current_low = self._last.utc-self._last.error
                current_high = self._last.utc+self._last.error
                effective_high = max(high, current_high)
                need(effective_high < min(facts["acquisition_utc_cutoff"], facts["reference_valid_until"]),
                     "expired-acquisition-handoff")
                # A host sample may predate consumption. Grade the complete
                # asymmetric uncertainty bracket and debit intervening time
                # for eligibility; do not restart its monotonic deadline.
                need(current_high-low <= MAX_HOST_SAMPLE_AGE and high-current_low <= MAX_HOST_SAMPLE_AGE,
                     "stale-linux-clock-sample")
                expire = facts["reference_valid_until"]
                work_utc = min(facts["work_utc_cutoff"], expire)
                remain_at_sample = work_utc-high
                owned_at_consume = work_utc-effective_high
                terminal_at_sample = min(facts["hard_utc_cutoff"], work_utc+RETIRE_SECONDS)-high
                need(minimum_work <= owned_at_consume <= WORK_SECONDS
                     and terminal_at_sample-remain_at_sample <= RETIRE_SECONDS,
                     "insufficient-owned-work-budget")
                result = LinuxBudget(sha(packet), host.monotonic+remain_at_sample,
                                     host.monotonic+terminal_at_sample, True)
            except Exception as error:
                self._terminate(error.code if type(error) is Rejected else "malformed-handoff")
                return None
            self.state = "CONSUMED"
            self._facts = self._private_ref = self._handoff = None
            return result

    def launch(self):
        """The source-only change deliberately has no installed app bridge."""
        self.abandon()
        raise Rejected("no-admitted-deadline-controlled-transport")
