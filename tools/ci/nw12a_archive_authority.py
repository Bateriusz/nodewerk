"""Dormant NW12A helpers: exact-attempt archive inventory and Git-byte snapshots.

Callers must authenticate the official API response, exact job markers and
attempt windows before supplying them. Nothing here makes an API call, consumes
a token, executes artifact members, or enrolls a CI role.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import re
import stat
import subprocess
from tempfile import TemporaryDirectory
import time
from typing import Callable, Mapping, NewType

_SHA1 = re.compile(r"[0-9a-f]{40}")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_PREFIX = "nodewerk-nw12a-demo-"
_DELIVERY_NAMES = {"release": _PREFIX + "windows", "preview": _PREFIX + "preview"}
_GIT_MODES = {b"40000": "tree", b"100644": "blob"}
_SAFE_COMPONENT = re.compile(r"[A-Za-z0-9_.-]+")
_MAX_FILES = 128
_MAX_OBJECT_BYTES = 16 * 1024 * 1024
_MAX_SNAPSHOT_BYTES = 48 * 1024 * 1024


ZipDigest = NewType("ZipDigest", str)


def api_zip_digest(value: object) -> ZipDigest:
    """GitHub REST uses the exact prefixed SHA-256 form."""
    if type(value) is not str or not value.startswith("sha256:"):
        raise ValueError("malformed Actions ZIP digest")
    return upload_zip_digest(value[7:])


def upload_zip_digest(value: object) -> ZipDigest:
    """The upload-action marker contains the full bare lowercase 64 hex digits."""
    if type(value) is not str or not _SHA256.fullmatch(value):
        raise ValueError("malformed Actions ZIP digest")
    return ZipDigest(value)


def _positive(value: object) -> bool:
    return type(value) is int and 0 < value < 10**20


def _time(value: object) -> datetime:
    if type(value) is not str or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?Z", value
    ):
        raise ValueError("invalid Actions timestamp")
    return datetime.fromisoformat(value[:-1] + "+00:00").astimezone(timezone.utc)


def _path(value: object) -> tuple[str, ...]:
    if type(value) is not str or len(value) > 400:
        raise ValueError("invalid tracked snapshot path")
    components = tuple(value.split("/"))
    if len(components) > 16 or any(
        c in {".", ".."} or not _SAFE_COMPONENT.fullmatch(c)
        or c.casefold() in {".git", "__pycache__", "sitecustomize.py", "usercustomize.py"}
        or c.casefold().endswith((".pyc", ".pyo", ".pyd", ".dll", ".so"))
        for c in components
    ):
        raise ValueError("invalid tracked snapshot path")
    return components


@dataclass(frozen=True)
class Artifact:
    id: int
    name: str
    run: int
    created: datetime
    digest: ZipDigest | None
    expired: bool


@dataclass(frozen=True)
class EarlierUpload:
    """An ID already corroborated by a completed earlier attempt's API job marker."""

    attempt: int
    started: str
    upload_completed: str
    expected_name: str


def _artifact(row: object, run: int) -> Artifact:
    if not isinstance(row, dict):
        raise ValueError("malformed run artifact row")
    identifier, name = row.get("id"), row.get("name")
    workflow = row.get("workflow_run")
    if (not _positive(identifier) or type(name) is not str or not name or len(name) > 255
            or any(ord(c) < 32 or ord(c) == 127 for c in name)
            or not isinstance(workflow, dict) or type(workflow.get("id")) is not int
            or workflow["id"] != run or type(row.get("expired")) is not bool):
        raise ValueError("malformed or foreign run artifact row")
    value = row.get("digest")
    # Old unrelated artifacts may predate service digests. Scoped side rows cannot.
    digest = None if value is None and not name.casefold().startswith(_PREFIX) else api_zip_digest(value)
    return Artifact(identifier, name, run, _time(row.get("created_at")), digest, row["expired"])


def archive_inventory(
    fetch_page: Callable[[int, int], dict], *, run: int, attempt: int,
    attempt_started: str, attempt_observed: str, source: str, plan: str, delivery: str,
    expected_ids: Mapping[str, int], older: Mapping[int, EarlierUpload],
    max_pages: int = 20, page_size: int = 100,
) -> dict[str, Artifact]:
    """Validate all run rows before returning exact current-attempt IDs.

    Use only after required producer/runtime jobs have finished. The adapter
    must use the current run's official listing and independently validated job
    markers; this pure helper does not turn a caller's assertion into authority.
    """
    if (not _positive(run) or not _positive(attempt)
            or type(source) is not str or not _SHA1.fullmatch(source)
            or type(plan) is not str or not _SHA256.fullmatch(plan)
            or type(max_pages) is not int or not 1 <= max_pages <= 20
            or type(page_size) is not int or not 1 <= page_size <= 100
            or delivery not in ("none", "examples")):
        raise ValueError("invalid archive inventory context")
    start, observed = _time(attempt_started), _time(attempt_observed)
    if start >= observed:
        raise ValueError("empty Actions attempt window")
    if set(expected_ids) != (set(_DELIVERY_NAMES) if delivery == "examples" else set()):
        raise ValueError("wrong expected side role set")
    if (any(not _positive(i) for i in expected_ids.values())
            or len(set(expected_ids.values())) != len(expected_ids)):
        raise ValueError("invalid or duplicate expected side artifact IDs")
    older_windows = {}
    for identifier, item in older.items():
        if (not _positive(identifier) or not isinstance(item, EarlierUpload)
                or not _positive(item.attempt) or item.attempt >= attempt
                or identifier in expected_ids.values() or type(item.expected_name) is not str
                or not re.fullmatch(r"nodewerk-nw12a-demo-(?:windows|preview)-[0-9a-f]{40}-[0-9a-f]{64}-attempt-" + str(item.attempt),
                                    item.expected_name)):
            raise ValueError("invalid earlier-attempt evidence")
        then, until = _time(item.started), _time(item.upload_completed)
        if not then <= until < start:
            raise ValueError("ambiguous earlier-attempt window")
        older_windows[identifier] = (then, until, item.expected_name)

    all_rows = {}
    total = None
    for page in range(1, max_pages + 1):
        envelope = fetch_page(page, page_size)
        if not isinstance(envelope, dict):
            raise ValueError("invalid artifact listing page")
        count, rows = envelope.get("total_count"), envelope.get("artifacts")
        if type(count) is not int or not 0 <= count <= max_pages * page_size or not isinstance(rows, list):
            raise ValueError("malformed or oversized artifact listing")
        if (total is not None and count != total
                or len(rows) != min(page_size, count - len(all_rows))):
            raise ValueError("incomplete or changing artifact listing")
        total = count
        for row in rows:
            artifact = _artifact(row, run)
            if artifact.id in all_rows:
                raise ValueError("duplicate artifact ID in complete inventory")
            all_rows[artifact.id] = artifact
        if len(all_rows) == total:
            break
    if len(all_rows) != total:
        raise ValueError("incomplete bounded artifact inventory")

    result = {}
    by_id = {i: role for role, i in expected_ids.items()}
    for item in all_rows.values():
        reserved = item.name.casefold().startswith(_PREFIX)
        if not reserved and item.id not in by_id:
            continue
        if item.id in older_windows:
            then, until, expected_name = older_windows[item.id]
            if item.name != expected_name or not then <= item.created <= until:
                raise ValueError("unreconciled earlier side artifact")
            continue
        role = by_id.get(item.id)
        if (role is None or item.name != f"{_DELIVERY_NAMES[role]}-{source}-{plan}-attempt-{attempt}"
                or item.expired or not start <= item.created <= observed):
            raise ValueError("unadvertised, stale, or ambiguous NW12A side artifact")
        result[role] = item
    if set(result) != set(expected_ids):
        raise ValueError("missing exact NW12A side artifact ID")
    return result


@dataclass(frozen=True)
class TrackedFile:
    mode: str
    blob: str
    sha256: str


@dataclass(frozen=True)
class Snapshot:
    revision: str
    tree: str
    files: tuple[tuple[str, TrackedFile], ...]


def _git_env(objects: Path) -> dict[str, str]:
    # Accept only platform launch necessities; all ambient Git variables,
    # user/system config and replacement refs stay outside the authority.
    value = {k: os.environ[k] for k in ("PATH", "SystemRoot", "SYSTEMROOT", "WINDIR") if k in os.environ}
    return {**value, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_NO_REPLACE_OBJECTS": "1", "GIT_TERMINAL_PROMPT": "0",
            "GIT_OPTIONAL_LOCKS": "0", "GIT_OBJECT_DIRECTORY": str(objects)}


def _tree_entries(raw: bytes) -> dict[bytes, tuple[bytes, str]]:
    result = {}
    i = 0
    while i < len(raw):
        space = raw.find(b" ", i)
        end = raw.find(b"\0", space + 1)
        if space <= i or end <= space + 1 or end + 21 > len(raw):
            raise ValueError("malformed tracked tree")
        mode, name = raw[i:space], raw[space + 1:end]
        if mode not in {b"40000", b"100644", b"100755", b"120000", b"160000"} or b"/" in name or name in result:
            raise ValueError("malformed tracked tree entry")
        result[name] = (mode, raw[end + 1:end + 21].hex())
        i = end + 21
    return result


def _regular(path: Path, *, directory: bool = False) -> None:
    st = path.lstat()
    if not (stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode)) or (
        getattr(st, "st_file_attributes", 0) & 0x400  # FILE_ATTRIBUTE_REPARSE_POINT
    ):
        raise ValueError("snapshot path is not a plain file or directory")


def recheck_snapshot(
    destination: Path, receipt: Snapshot, *, revision: str, tree: str, enrolled_paths: tuple[str, ...],
) -> None:
    """Compare actual bytes to both the receipt and independently enrolled full closure."""
    _regular(destination, directory=True)
    expected = dict(receipt.files)
    if (revision != receipt.revision or tree != receipt.tree
            or len(expected) != len(receipt.files) or not 0 < len(expected) <= _MAX_FILES
            or tuple(sorted(expected)) != tuple(sorted(enrolled_paths))):
        raise ValueError("snapshot receipt disagrees with independently enrolled closure")
    seen = set()
    allowed_dirs = {str(Path(*_path(f)[:i]).as_posix()) for f in expected for i in range(1, len(_path(f)))}
    total = 0
    pending = [destination]
    while pending:
        parent = pending.pop()
        if parent.stat().st_mode & 0o222:
            raise ValueError("writable snapshot directory")
        for path in parent.iterdir():
            rel = path.relative_to(destination).as_posix()
            if rel in allowed_dirs:
                _regular(path, directory=True)
                pending.append(path)
                continue
            if rel not in expected:
                raise ValueError("unexpected snapshot file or directory")
            _regular(path)
            st = path.stat()
            total += st.st_size
            if st.st_mode & 0o333 or st.st_size > _MAX_OBJECT_BYTES or total > _MAX_SNAPSHOT_BYTES:
                raise ValueError("writable, executable or oversized snapshot file")
            actual = path.read_bytes()
            pinned = expected[rel]
            if (pinned.mode != "100644" or hashlib.sha256(actual).hexdigest() != pinned.sha256
                    or hashlib.sha1(f"blob {len(actual)}\0".encode() + actual).hexdigest() != pinned.blob):
                raise ValueError("snapshot bytes disagree with tracked Git blob")
            seen.add(rel)
    if seen != set(expected):
        raise ValueError("incomplete snapshot file inventory")


def snapshot_tree(
    *, git_executable: Path, object_directory: Path, revision: str, tree: str,
    enrolled_paths: tuple[str, ...], destination: Path, checkout_root: Path, evidence_root: Path,
) -> Snapshot:
    """Materialize by object ID from a pinned, independently admitted Git tree.

    The caller supplies the pinned Git executable and a fresh private destination
    outside both checkout and evidence roots. This function never imports or runs
    snapshot code. The eventual isolated launcher remains a separate concern.
    """
    if (type(revision) is not str or not _SHA1.fullmatch(revision)
            or type(tree) is not str or not _SHA1.fullmatch(tree)
            or not 0 < len(enrolled_paths) <= _MAX_FILES):
        raise ValueError("invalid snapshot authority")
    paths = {p: _path(p) for p in enrolled_paths}
    if len(paths) != len(enrolled_paths) or len({p.casefold() for p in paths}) != len(paths):
        raise ValueError("duplicate snapshot path")
    if not all(p.is_absolute() for p in (git_executable, object_directory, destination, checkout_root, evidence_root)):
        raise ValueError("snapshot roots and Git executable must be absolute")
    for excluded in (checkout_root, evidence_root):
        resolved = excluded.resolve()
        if resolved != excluded or destination.is_relative_to(resolved) or resolved.is_relative_to(destination):
            raise ValueError("snapshot overlaps checkout or downloaded evidence")
    _regular(object_directory, directory=True)
    resolved_objects, resolved_destination = object_directory.resolve(), destination.resolve()
    if (resolved_objects != object_directory or resolved_destination != destination
            or resolved_destination.is_relative_to(resolved_objects.parent)
            or resolved_objects.is_relative_to(resolved_destination)):
        raise ValueError("overlapping or aliased snapshot roots")
    for marker in ("alternates", "http-alternates"):
        if os.path.lexists(resolved_objects / "info" / marker):
            raise ValueError("snapshot object alternates are not admitted")
    if os.path.lexists(destination):
        raise ValueError("snapshot destination must not already exist")

    deadline = time.monotonic() + 30
    with TemporaryDirectory(prefix="nw12a-git-reader-", dir=destination.parent) as inner:
        isolated = Path(inner)
        (isolated / "refs").mkdir()
        (isolated / "objects").mkdir()
        (isolated / "HEAD").write_text("ref: refs/heads/not-present\n", encoding="ascii")
        (isolated / "config").write_text("[core]\n\trepositoryformatversion = 0\n\tbare = true\n",
                                         encoding="ascii")
        env = _git_env(resolved_objects)

        def git_read(*args: str) -> bytes:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ValueError("snapshot Git read deadline exceeded")
            return subprocess.run((str(git_executable), "--no-replace-objects", "--git-dir", str(isolated),
                                   "cat-file", *args), cwd=isolated, env=env, check=True,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=min(10, remaining)).stdout

        def read_object(kind: str, identifier: str) -> bytes:
            meta = git_read("-t", identifier).rstrip(b"\n")
            size = git_read("-s", identifier).rstrip(b"\n")
            if meta != kind.encode() or not re.fullmatch(rb"(0|[1-9][0-9]{0,8})", size) or int(size) > _MAX_OBJECT_BYTES:
                raise ValueError("unexpected snapshot Git object type or size")
            raw = git_read(kind, identifier)
            if len(raw) != int(size) or hashlib.sha1(f"{kind} {len(raw)}\0".encode() + raw).hexdigest() != identifier:
                raise ValueError("snapshot Git object identity mismatch")
            return raw

        if read_object("commit", revision).split(b"\n", 1)[0] != f"tree {tree}".encode():
            raise ValueError("tested commit does not bind supplied tree")
        cached = {}
        payloads = {}
        total = 0
        for path, parts in sorted(paths.items()):
            cursor = tree
            for index, part in enumerate(parts):
                if cursor not in cached:
                    cached[cursor] = _tree_entries(read_object("tree", cursor))
                entry = cached[cursor].get(part.encode())
                expected_mode = b"100644" if index == len(parts) - 1 else b"40000"
                if entry is None or entry[0] != expected_mode:
                    raise ValueError("missing or non-regular enrolled Git path")
                cursor = entry[1]
            data = read_object(_GIT_MODES[b"100644"], cursor)
            total += len(data)
            if total > _MAX_SNAPSHOT_BYTES:
                raise ValueError("snapshot aggregate byte budget exceeded")
            payloads[path] = (data, TrackedFile("100644", cursor, hashlib.sha256(data).hexdigest()))

    destination.mkdir(mode=0o700)
    for path, (data, _) in payloads.items():
        out = destination.joinpath(*paths[path])
        out.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with out.open("xb") as handle:
            handle.write(data)
        out.chmod(0o444)
    for parent, _, _ in os.walk(destination, topdown=False, followlinks=False):
        Path(parent).chmod(0o555)
    receipt = Snapshot(revision, tree, tuple((p, pin) for p, (_, pin) in payloads.items()))
    recheck_snapshot(destination, receipt, revision=revision, tree=tree, enrolled_paths=enrolled_paths)
    return receipt
