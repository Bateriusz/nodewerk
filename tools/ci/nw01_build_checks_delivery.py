"""Verify one selected hosted, nonphysical BuildChecks artifact in ci-verdict."""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import stat
import struct
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
import zipfile
import zlib


API = "https://api.github.com"
JOB = "windows-native-proofs"
UPLOAD = "Upload NW-01 build-check evidence"
ARTIFACT = "nw01-windows-build-checks"
INNER = "nw01-build-checks.zip"
ROLE = "hosted-build-checks-nonphysical"
PIN = "benchmarks/toolchain-manifest.v1.json"
IDENTITIES = "tools/nw01/tool-version-identities.json"
MEMBERS = frozenset({
    "build-checks.json", "nw01-bootstrap-provenance.json", "nw01-bootstrap-idempotence.json",
    "toolchain-manifest.v1.json",
    *("measurements/" + name + ".json" for name in (
        "closure", "size", "clang-repro", "msvc-repro", "shader", "clang-pdb", "msvc-pdb",
        "failure-recovery",
    )),
})
WORKFLOWS = frozenset({".github/workflows/ci.yml", ".github/workflows/artifact-delivery.yml"})
MIB = 1024 * 1024
MAX_JSON, MAX_OUTER, MAX_INNER, MAX_EXPANSION = 4 * MIB, 24 * MIB, 16 * MIB, 32 * MIB


class Refused(ValueError):
    """A fixed diagnostic string; do not carry signed URLs or response text."""


def require(ok, reason):
    if not ok:
        raise Refused(reason)


def digest(raw):
    return sha256(raw).hexdigest()


def object_json(raw):
    def unique(rows):
        value = dict(rows)
        require(len(value) == len(rows), "duplicate JSON member")
        return value

    def invalid(_):
        raise Refused("nonfinite JSON scalar")

    try:
        value = json.loads(raw, object_pairs_hook=unique, parse_constant=invalid)
    except (json.JSONDecodeError, UnicodeError, RecursionError):
        raise Refused("invalid JSON frame") from None
    require(type(value) is dict, "expected JSON object")
    return value


def hex_field(value, length):
    require(type(value) is str and re.fullmatch(rf"[0-9a-f]{{{length}}}", value),
            "noncanonical digest field")
    return value


def positive(value):
    if type(value) is str:
        require(re.fullmatch(r"[1-9][0-9]{0,19}", value), "noncanonical identity number")
        value = int(value)
    require(type(value) is int and 0 < value < 1 << 64, "noncanonical identity number")
    return value


@dataclass(frozen=True)
class Expected:
    repository: str
    repository_id: int
    workflow_ref: str
    workflow_path: str
    event: str
    head_repository_id: int
    head: str
    source: str
    tree: str
    plan: str
    run: int
    attempt: int
    artifact: int
    outer: str
    inner: str
    receipt: str
    pin: str
    dxc_versions: tuple[str, ...]


def expectation(env, event_doc, pin_bytes, identities):
    repo = env["GITHUB_REPOSITORY"]
    require(type(repo) is str and re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*/[A-Za-z0-9_-][A-Za-z0-9_.-]*", repo),
            "invalid repository identity")
    workflow_ref = env["GITHUB_WORKFLOW_REF"]
    match = re.fullmatch(re.escape(repo) + r"/([^@]+)@refs/[^\s]+", workflow_ref)
    require(env.get("GITHUB_ACTIONS") == "true" and env["GITHUB_JOB"] == "ci-verdict"
            and match and match[1] in WORKFLOWS, "foreign verdict workflow")
    event = env["GITHUB_EVENT_NAME"]
    repository_id = positive(env["GITHUB_REPOSITORY_ID"])
    require(type(event_doc["repository"]["id"]) is int and event_doc["repository"]["id"] == repository_id
            and event_doc["repository"].get("full_name") == repo, "foreign trigger repository")
    plan = object_json(env["PLAN"])
    plan_id = hex_field(plan.pop("id"), 64)
    material = json.dumps(plan, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    require(plan_id == digest(material) and plan.get("event") == event and plan["groups"]["core"] is True
            and plan["jobs"][JOB] is True, "foreign plan or unselected BuildChecks")
    source = hex_field(plan["revision"], 40)
    tree = hex_field(plan["tree"], 40)
    require(source == env["CI_REVISION"], "wrong verified checkout")
    trigger = hex_field(env["GITHUB_SHA"], 40)
    head_repo, head, tested = repository_id, trigger, trigger
    if event == "pull_request":
        pr_head = event_doc["pull_request"]["head"]
        require(type(pr_head["repo"]["id"]) is int, "malformed PR head repository")
        head_repo, head = positive(pr_head["repo"]["id"]), hex_field(pr_head["sha"], 40)
    elif event == "workflow_dispatch":
        tested = (event_doc.get("inputs") or {}).get("source") or trigger
    else:
        require(event in {"push", "schedule"}, "unsupported trigger")
    require(source == tested, "unexpected tested source for the trigger")
    attempt = positive(env["GITHUB_RUN_ATTEMPT"])
    require(positive(env["NW01_PRODUCER_ATTEMPT"]) == attempt, "earlier-attempt producer output")
    outer = env["NW01_OUTER_SHA256"]
    pin = object_json(pin_bytes)["pinned_dependencies"]["dxc_version"]
    versions = object_json(identities)["dxc"][pin]["reported_versions"]
    require(type(versions) is list and versions and all(type(v) is str and
            re.fullmatch(r"\d+\.\d+\.\d+\.\d+", v) for v in versions)
            and len(set(versions)) == len(versions), "invalid source-owned DXC version mapping")
    return Expected(repo, repository_id, workflow_ref, match[1], event, head_repo, head, source, tree,
                    plan_id, positive(env["GITHUB_RUN_ID"]), attempt, positive(env["NW01_ARTIFACT_ID"]),
                    hex_field(outer.removeprefix("sha256:"), 64), hex_field(env["NW01_INNER_SHA256"], 64),
                    hex_field(env["NW01_RECEIPT_SHA256"], 64), digest(pin_bytes),
                    tuple(versions))


def run_workflow_path_matches(path, want):
    # REST can return the path alone or append a ref. Never trust an arbitrary
    # suffix: derive both admissible spellings from the runner's workflow ref.
    ref = want.workflow_ref.split("@", 1)[1]
    short = re.sub(r"\Arefs/(?:heads|tags|pull)/", "", ref)
    return path in (want.workflow_path, f"{want.workflow_path}@{ref}",
                    f"{want.workflow_path}@{short}")


def validate_run(run, want):
    require(type(run["id"]) is int and run["id"] == want.run
            and type(run["run_attempt"]) is int and run["run_attempt"] == want.attempt
            and type(run["repository"]["id"]) is int and run["repository"]["id"] == want.repository_id
            and run["repository"]["full_name"] == want.repository
            and type(run["head_repository"]["id"]) is int
            and run["head_repository"]["id"] == want.head_repository_id
            and run["head_sha"] == want.head and run_workflow_path_matches(run["path"], want)
            and run["event"] == want.event, "foreign run, trigger or attempt")


def producer_marker(want):
    return f"Ready nw01-build-checks {want.plan} {want.attempt} {want.artifact} {want.outer}"


def validate_producer(jobs, want):
    # The repo-scoped /attempts/<attempt>/jobs endpoint supplies this binding.
    # GitHub's public job example omits run_attempt; if present it must agree.
    require(all(type(j.get("run_id")) is int and j["run_id"] == want.run
                and ("run_attempt" not in j
                     or type(j["run_attempt"]) is int and j["run_attempt"] == want.attempt) for j in jobs),
            "foreign job in current attempt")
    owners = [j for j in jobs if j["name"].split(" / ")[-1] == JOB]
    require(len(owners) == 1, "missing or duplicate current BuildChecks producer")
    owner = owners[0]
    require(owner["head_sha"] == want.head and owner["status"] == "completed"
            and owner["conclusion"] == "success", "BuildChecks producer did not succeed")
    uploads = [s for s in owner["steps"] if s["name"] == UPLOAD]
    ready = [s for s in owner["steps"] if s["name"].startswith("Ready nw01-build-checks ")]
    require(len(uploads) == len(ready) == 1 and ready[0]["name"] == producer_marker(want)
            and all(s["status"] == "completed" and s["conclusion"] == "success"
                    and type(s["number"]) is int for s in (*uploads, *ready))
            and 0 < uploads[0]["number"] < ready[0]["number"],
            "missing successful exact artifact upload marker")


def validate_artifact(artifact, want):
    run = artifact["workflow_run"]
    require(type(artifact["id"]) is int and artifact["id"] == want.artifact
            and artifact["name"] == ARTIFACT and artifact["expired"] is False
            and artifact["digest"] == "sha256:" + want.outer
            and all(type(run.get(key)) is int for key in ("id", "repository_id", "head_repository_id"))
            and run["id"] == want.run and run["repository_id"] == want.repository_id
            and run["head_repository_id"] == want.head_repository_id and run["head_sha"] == want.head
            and type(artifact["size_in_bytes"]) is int and 0 < artifact["size_in_bytes"] <= MAX_OUTER,
            "GitHub artifact disagrees with selected upload")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def storage_url(url):
    try:
        parsed = urlsplit(url)
        host = parsed.hostname or ""
        return (parsed.scheme == "https" and parsed.username is parsed.password is None
                and parsed.port in (None, 443) and not parsed.fragment
                and any(host.endswith(suffix) for suffix in (
                    ".blob.core.windows.net", ".actions.githubusercontent.com",
                )))
    except ValueError:
        return False


class Service:
    """Fixed repo-scoped GETs and only an unauthenticated signed archive redirect."""
    def __init__(self, repo, token, opener=None):
        require(bool(token) and re.fullmatch(r"[A-Za-z0-9_.-]+", token), "missing Actions read credential")
        self.base = f"{API}/repos/{repo}"
        self.token = token
        self.opener = opener if opener is not None else build_opener(NoRedirect())
        self.deadline = time.monotonic() + 90

    def remaining(self):
        left = self.deadline - time.monotonic()
        require(left > 0, "Actions read deadline exceeded")
        return min(left, 15)

    def request(self, path):
        req = Request(self.base + path, headers={
            "Accept": "application/vnd.github+json", "User-Agent": "nodewerk-buildchecks-verdict",
        })
        req.add_unredirected_header("Authorization", "Bearer " + self.token)
        return req

    def read(self, response, limit):
        output = bytearray()
        reader = response.read1 if hasattr(response, "read1") else response.read
        while len(output) <= limit:
            self.remaining()
            count = min(65536, limit + 1 - len(output))
            chunk = reader(count)
            self.remaining()
            require(len(chunk) <= count, "oversized Actions response")
            if not chunk:
                return bytes(output)
            output.extend(chunk)
        raise Refused("oversized Actions response")

    def json(self, path):
        try:
            with self.opener.open(self.request(path), timeout=self.remaining()) as response:
                return object_json(self.read(response, MAX_JSON))
        except (URLError, OSError, TimeoutError):
            raise Refused("GitHub Actions metadata unavailable") from None

    def archive(self, artifact):
        try:
            try:
                with self.opener.open(self.request(f"/actions/artifacts/{artifact}/zip"),
                                      timeout=self.remaining()) as response:
                    return self.read(response, MAX_OUTER)
            except HTTPError as error:
                with error:
                    location = error.headers.get("Location", "")
                    require(error.code in (301, 302, 303, 307, 308) and storage_url(location),
                            "invalid GitHub archive redirect")
            # An entirely new request: Authorization comes from no header,
            # cookie, opener handler or previous request.
            request = Request(location, headers={"User-Agent": "nodewerk-buildchecks-verdict"})
            with self.opener.open(request, timeout=self.remaining()) as response:
                return self.read(response, MAX_OUTER)
        except (URLError, OSError, TimeoutError):
            raise Refused("GitHub Actions archive unavailable") from None


def attempt_jobs(service, prefix):
    jobs, seen = [], set()
    expected_count = None
    for page in range(1, 11):
        response = service.json(prefix + f"/jobs?per_page=100&page={page}")
        batch, count = response["jobs"], response["total_count"]
        require(type(batch) is list and len(batch) <= 100 and type(count) is int and 0 < count <= 1000
                and (expected_count is None or expected_count == count), "malformed Actions jobs listing")
        expected_count = count
        for job in batch:
            identifier = job["id"]
            require(type(identifier) is int and identifier > 0 and identifier not in seen,
                    "duplicate or malformed Actions job ID")
            seen.add(identifier)
            jobs.append(job)
        require(len(jobs) <= count and bool(batch), "incomplete Actions jobs listing")
        if len(jobs) == count:
            return jobs
    raise Refused("Actions jobs listing exceeds its page bound")


def check_local_layout(raw, entries, central):
    """Exclude hidden local records and allow the uploader's data descriptor."""
    cursor = 0
    for entry in sorted(entries, key=lambda e: e.header_offset):
        require(entry.header_offset == cursor and cursor + 30 <= central,
                "ambiguous ZIP local record layout")
        magic, _, flags, method, _, _, crc, packed, size, name_len, extra_len = struct.unpack_from(
            "<4s5H3I2H", raw, cursor,
        )
        start = cursor + 30 + name_len + extra_len
        end = start + entry.compress_size
        expected = (entry.CRC, entry.compress_size, entry.file_size)
        require(magic == b"PK\x03\x04" and flags == entry.flag_bits and method == entry.compress_type
                and end <= central, "ZIP local record disagrees with directory")
        if flags & 8:
            require((crc, packed, size) in ((0, 0, 0), expected), "invalid ZIP local descriptor flags")
            if raw[end:end + 4] == b"PK\x07\x08":
                end += 4
            require(end + 12 <= central and struct.unpack_from("<3I", raw, end) == expected,
                    "ZIP data descriptor disagrees with directory")
            end += 12
        else:
            require((crc, packed, size) == expected, "ZIP local size disagrees with directory")
        cursor = end
    require(cursor == central, "unexpected bytes before ZIP directory")


def archive_members(raw, names, limit, total_limit, member_limit):
    require(22 <= len(raw) <= limit, "ZIP exceeds its size bound")
    try:
        # The producer and Actions each emit ordinary single-disk ZIPs.
        # Refuse polyglots, raw prefixes/trailers, and extra central records.
        magic, disk, central_disk, local_n, n, length, central, comment = struct.unpack_from(
            "<4s4H2IH", raw, len(raw) - 22,
        )
        require(magic == b"PK\x05\x06" and disk == central_disk == comment == 0
                and n == local_n == len(names) and central + length == len(raw) - 22,
                "nonordinary or ambiguous ZIP directory")
        with zipfile.ZipFile(BytesIO(raw)) as archive:
            entries = archive.infolist()
            require(len(entries) == len(names) and {e.filename for e in entries} == names
                    and min(e.header_offset for e in entries) == 0, "unexpected or duplicate ZIP member")
            require(sum(e.file_size for e in entries) <= total_limit, "ZIP expansion exceeds bound")
            check_local_layout(raw, entries, central)
            members = {}
            for entry in entries:
                require(entry.orig_filename == entry.filename and not entry.is_dir()
                        and entry.flag_bits & ~0x080e == 0
                        and entry.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                        and not entry.external_attr & 0x10 and not entry.comment
                        and stat.S_IFMT(entry.external_attr >> 16) in (0, stat.S_IFREG)
                        and 0 < entry.file_size <= member_limit
                        and 0 <= entry.header_offset < central, "unsafe ZIP member")
                with archive.open(entry) as stream:
                    data = stream.read(entry.file_size + 1)
                require(len(data) == entry.file_size, "ZIP member differs from census")
                members[entry.filename] = data
            return members
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError, EOFError, OSError, struct.error, zlib.error):
        raise Refused("invalid sealed ZIP") from None


def validate_inner(inner, want):
    require(digest(inner) == want.inner, "foreign or changed inner ZIP")
    members = archive_members(inner, MEMBERS | {"receipt.json"}, MAX_INNER, MAX_EXPANSION, MAX_JSON)
    receipt_bytes = members.pop("receipt.json")
    require(digest(receipt_bytes) == want.receipt, "inner ZIP does not contain the pre-upload receipt")
    receipt = object_json(receipt_bytes)
    require(set(receipt) == {"schema", "role", "context", "expected_context_sha256", "members"}
            and type(receipt["schema"]) is int and receipt["schema"] == 1
            and receipt["role"] == ROLE, "foreign or unsupported BuildChecks receipt")
    expected = {
        "schema": 1, "role": "BuildChecks", "source": want.source, "tree": want.tree,
        "repository": want.repository, "workflow_ref": want.workflow_ref, "job": JOB, "run": want.run,
        "attempt": want.attempt, "plan_id": want.plan, "pin_sha256": want.pin,
    }
    context = receipt["context"]
    require(type(context) is dict and set(context) == {*expected, "invocation_id", "dxc_sha256", "dxc_version"}
            and all(type(context[k]) is type(v) and context[k] == v for k, v in expected.items())
            and context["dxc_version"] in want.dxc_versions,
            "foreign sealed invocation context")
    hex_field(context["invocation_id"], 32)
    hex_field(context["dxc_sha256"], 64)
    hex_field(receipt["expected_context_sha256"], 64)
    declared = receipt["members"]
    require(type(declared) is dict and set(declared) == set(members), "wrong receipt member inventory")
    for name, data in members.items():
        item = declared[name]
        require(type(item) is dict and set(item) == {"size", "sha256"}
                and type(item["size"]) is int and item["size"] == len(data)
                and item["sha256"] == digest(data), "member bytes differ from pre-upload seal")
    require(digest(members["toolchain-manifest.v1.json"]) == want.pin, "foreign source toolchain pin")
    summary = object_json(members["build-checks.json"])
    require(summary.get("mode") == "BuildChecks" and summary.get("source_commit") == want.source
            and summary.get("invocation_context") == context
            and summary.get("expected_context_sha256") == receipt["expected_context_sha256"]
            and summary.get("build_checks_passed") is True and summary.get("full_baseline_passed") is False
            and summary.get("physical_fixture_execution_verified") is False, "foreign or physical BuildChecks summary")


def verify(want, service):
    prefix = f"/actions/runs/{want.run}/attempts/{want.attempt}"
    validate_run(service.json(prefix), want)
    validate_producer(attempt_jobs(service, prefix), want)
    metadata = service.json(f"/actions/artifacts/{want.artifact}")
    validate_artifact(metadata, want)
    raw = service.archive(want.artifact)
    require(len(raw) == metadata["size_in_bytes"] and digest(raw) == want.outer, "changed GitHub outer ZIP")
    inner = archive_members(raw, {INNER}, MAX_OUTER, MAX_INNER, MAX_INNER)[INNER]
    validate_inner(inner, want)


def main():
    try:
        env = os.environ
        root = Path(__file__).resolve().parents[2]
        pin = (root / PIN).read_bytes()
        identities = (root / IDENTITIES).read_bytes()
        event = Path(env["GITHUB_EVENT_PATH"])
        require(event.stat().st_size <= MAX_JSON, "oversized trigger payload")
        want = expectation(env, object_json(event.read_bytes()), pin, identities)
        for path, data in ((PIN, pin), (IDENTITIES, identities)):
            shown = subprocess.check_output(
                ["git", "-C", str(root), "show", f"{want.source}:{path}"],
                stderr=subprocess.DEVNULL, timeout=15,
            )
            require(shown == data, "live toolchain pin differs from selected source")
        verify(want, Service(want.repository, env["GH_TOKEN"]))
    except Refused as exc:
        print(f"NW-01 BuildChecks verdict refused: {exc}", file=sys.stderr)
        return 1
    except (KeyError, TypeError, ValueError, AttributeError, OSError, RecursionError,
            subprocess.SubprocessError):
        # Do not emit arbitrary API values, tokens, redirect URLs, or paths.
        print("NW-01 BuildChecks verdict refused: invalid or unavailable evidence", file=sys.stderr)
        return 1
    print(f"Verified nonphysical NW-01 BuildChecks artifact {want.artifact}, attempt {want.attempt}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
