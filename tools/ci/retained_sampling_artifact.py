"""Receive the exact neutral retained sampling ZIP by immutable Actions ID."""
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
from urllib.request import Request, build_opener
from zipfile import ZipFile

from delivery_receipt import BASE, NoCredentialRedirect

MAX_ARCHIVE_BYTES = 64 * 1024**2
MAX_EXTRACTED_BYTES = 128 * 1024**2
MAX_FILES = 256
DIGEST = re.compile(r"[a-f0-9]{64}")
ID = re.compile(r"[1-9][0-9]{0,19}")


def need(condition, reason):
    if not condition:
        raise ValueError("retained sampling archive: " + reason)


def validate_metadata(metadata, identifier, identity, payload_sha, archive_sha):
    need(ID.fullmatch(identifier) and DIGEST.fullmatch(payload_sha) and DIGEST.fullmatch(archive_sha),
         "missing exact artifact ID or custody digests")
    name = f"neutral-retained-sampling-{identity['attempt']}-{identity['plan']}-{payload_sha}"
    need(str(metadata.get("id")) == identifier and metadata.get("name") == name
         and metadata.get("expired") is False and metadata.get("digest") == "sha256:" + archive_sha
         and str(metadata.get("workflow_run", {}).get("id")) == identity["run"],
         "artifact is stale, foreign or differs from the immutable upload receipt")
    size = metadata.get("size_in_bytes")
    need(type(size) is int and 0 < size <= MAX_ARCHIVE_BYTES, "artifact ZIP size exceeds its bound")
    return size


def verified_zip(stream, destination, archive_sha, size, deadline):
    read, actual = 0, sha256()
    with destination.open("xb") as raw:
        while block := deadline.call("receive artifact ZIP bytes", stream.read, 1024**2):
            read += len(block)
            need(read <= size, "downloaded ZIP exceeds its authenticated size")
            actual.update(block)
            raw.write(block)
    need(read == size and actual.hexdigest() == archive_sha, "downloaded ZIP differs from the service archive SHA-256")


def extract(zip_path, output, deadline, *, max_files=MAX_FILES, max_size=MAX_EXTRACTED_BYTES):
    output.mkdir()
    with ZipFile(zip_path) as archive:
        members = archive.infolist()
        need(0 < len(members) <= max_files and sum(item.file_size for item in members) <= max_size,
             "closed archive member or extracted size bound exceeded")
        names = set()
        for item in members:
            path = PurePosixPath(item.filename)
            mode = stat.S_IFMT(item.external_attr >> 16)
            need(re.fullmatch(r"[A-Za-z0-9_.\-/]+", item.filename) and not path.is_absolute()
                 and path.as_posix() == item.filename and all(part not in ("", ".", "..") for part in path.parts)
                 and not item.is_dir() and mode in (0, stat.S_IFREG) and not item.flag_bits & 1
                 and item.filename not in names, "nonordinary or duplicate archive member")
            names.add(item.filename)
        for item in members:
            target = output / item.filename
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(item) as source, target.open("xb") as destination:
                deadline.call("extract authenticated archive member", shutil.copyfileobj, source, destination, 1024**2)


def receive(output, identifier, identity, payload_sha, archive_sha, token, deadline):
    repo = identity["repository"]
    need(re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo) and ID.fullmatch(identifier)
         and ID.fullmatch(identity["run"]) and ID.fullmatch(identity["attempt"]) and DIGEST.fullmatch(identity["plan"])
         and bool(token), "missing authorized current repository, run, attempt or artifact")
    opener = build_opener(NoCredentialRedirect)
    address = f"{BASE}/repos/{repo}/actions/artifacts/{identifier}"
    headers = {"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json",
               "User-Agent": "nodewerk-retained-sampling"}
    with opener.open(Request(address, headers=headers), timeout=min(20, deadline.remaining("read service artifact metadata"))) as service:
        metadata = deadline.call("read bounded service artifact metadata", service.read, 64 * 1024 + 1)
    need(len(metadata) <= 64 * 1024, "oversized service artifact metadata")
    size = validate_metadata(json.loads(metadata), identifier, identity, payload_sha, archive_sha)
    output.parent.mkdir(parents=True, exist_ok=True)
    need(not output.exists() and not output.is_symlink() and output.parent.resolve() == output.parent.absolute(),
         "output must be a fresh ordinary directory")
    zip_path = output.parent / "retained-sampling.zip"
    with opener.open(Request(address + "/zip", headers=headers), timeout=min(20, deadline.remaining("download service ZIP"))) as stream:
        verified_zip(stream, zip_path, archive_sha, size, deadline)
    extract(zip_path, output, deadline)
