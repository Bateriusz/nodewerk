"""Disposable, explicit NW-58 hosted administrative Windows mechanism control."""
from __future__ import annotations

import ctypes as C
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import struct
import subprocess
import sys
import time
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
SELECTOR = "tests/pr_focused/nw58_windows_fixture_probe.py::test_explicit_nw58_windows_fixture_probe"
SELF = SELECTOR.partition("::")[0]
PROBE = "tools/nw08_windows_fixture_probe.py"
INPUTS = (SELF, "tools/nw08_export_target.py", "tools/nw08_source_capture.py", PROBE)
REVIEWED = "b94b914f384a9a639b1934ab4158377ef4ff22e3"
BRANCH = "refs/heads/dot/nw58-studio-export-design"
CASES = ("ABI_POSITIVE", "WRONG_ROOT", "CASE_ALIAS", "JUNCTION", "HARD_LINK")
OUTCOME = {
    "ABI_POSITIVE": ("SEALED_BYTES", "NONE"),
    "WRONG_ROOT": ("ROOT_AUTHORITY", "NONE"),
    "CASE_ALIAS": ("EXACT_LONG_ENTRY", "WIN32_18"),
    "JUNCTION": ("NO_FOLLOW_COMPONENT", "NONE"),
    "HARD_LINK": ("SINGLE_LINK_LEAF", "NONE"),
}
DATA = b"NW58 read-only linked fixture\n"
DIGEST = sha256(DATA).hexdigest()
SEAL = b"NW58-RESULT "
MAX_RECORD = 4096
MAX_ENTRIES = 8192
MAX_BYTES = 1024
SHA = re.compile(r"[0-9a-f]{40}")
HEX = re.compile(r"[0-9a-f]{64}")
SIGNAL = re.compile(rb"NW58-(?:START|END|FAIL) (?:SETUP|CLEANUP|ABI_POSITIVE|WRONG_ROOT|CASE_ALIAS|JUNCTION|HARD_LINK)(?: [A-Z0-9_]{1,48})*")


class Reject(ValueError):
    """Only harness-owned, non-secret stage or predicate labels."""


def need(ok, code):
    if not ok:
        raise Reject(code)


def unique_record(pairs):
    out = {}
    for key, value in pairs:
        need(key not in out, "DUPLICATE_FIELD")
        out[key] = value
    return out


def _json(raw):
    return json.loads(raw, object_pairs_hook=unique_record,
                      parse_constant=lambda _: need(False, "INVALID_NUMBER"))


def _identity():
    need(sys.platform == "win32" and C.sizeof(C.c_void_p) == 8
         and os.environ.get("GITHUB_ACTIONS") == "true"
         and os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch", "NOT_WINDOWS_FOCUSED")
    source = os.environ.get("GITHUB_SHA", "")
    run, attempt = (os.environ.get(name, "") for name in ("GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT"))
    expected = {"role": "focused-tests", "repository": "Bateriusz/nodewerk",
                "source_sha": source, "source_ref": BRANCH, "pr_number": 294,
                "head_sha": source, "run_id": run, "run_attempt": attempt}
    context = _json(os.environ.get("NW_CI_CONTEXT", "{}"))
    base = context.get("base_sha", "") if isinstance(context, dict) else ""
    need(SHA.fullmatch(source) and SHA.fullmatch(base)
         and all(re.fullmatch(r"[1-9][0-9]{0,20}", x) for x in (run, attempt))
         and os.environ.get("GITHUB_REF") == BRANCH
         and os.environ.get("GITHUB_REPOSITORY") == expected["repository"]
         and context == {**expected, "base_sha": base}, "BAD_FOCUSED_IDENTITY")
    return context


def _ordinary(path, *, directory):
    s = path.lstat()
    attrs = getattr(s, "st_file_attributes", 0)
    need(not path.is_symlink() and not attrs & 0x400
         and (path.is_dir() if directory else path.is_file()), "UNSAFE_FIXTURE_PATH")


def _runner_temp():
    temp = Path(os.environ["RUNNER_TEMP"])
    need(temp.is_absolute() and not temp.anchor.startswith("\\\\"), "UNSAFE_RUNNER_TEMP")
    for p in (*reversed(temp.parents), temp):
        _ordinary(p, directory=True)
    need(temp.resolve(strict=True) == temp and not temp.is_relative_to(ROOT)
         and not ROOT.is_relative_to(temp), "UNSAFE_RUNNER_TEMP")
    return temp


def _lf(data):
    if b"\r" in data:
        need(data.count(b"\r\n") == data.count(b"\n"), "MIXED_WORKTREE_EOL")
        data = data.replace(b"\r\n", b"\n")
        need(b"\r" not in data, "MIXED_WORKTREE_EOL")
    return data


def _hashes():
    for relative in INPUTS:
        _ordinary(ROOT / relative, directory=False)
    return {p: sha256(_lf((ROOT / p).read_bytes())).hexdigest() for p in INPUTS}


def _git_blobs(raw, count):
    pos = 0
    blobs = []
    for _ in range(count):
        end = raw.find(b"\n", pos, pos + 80)
        need(end >= 0, "GIT_BLOB_HEADER")
        header = re.fullmatch(rb"([0-9a-f]{40}) blob ([0-9]{1,6})", raw[pos:end])
        need(header is not None, "GIT_BLOB_HEADER")
        size = int(header[2])
        start, pos = end + 1, end + 1 + size
        need(size <= 64 * 1024 and pos < len(raw) and raw[pos:pos + 1] == b"\n", "GIT_BLOB_BOUNDS")
        data = raw[start:pos]
        oid = sha1_git_blob(data)
        need(oid == header[1], "GIT_BLOB_ID")
        blobs.append(data)
        pos += 1
    need(pos == len(raw), "GIT_BLOB_TAIL")
    return blobs


def sha1_git_blob(data):
    from hashlib import sha1
    return sha1(b"blob " + str(len(data)).encode("ascii") + b"\x00" + data).hexdigest().encode("ascii")


def _tracked_source(git, source):
    # These are descendants of the owned child, with fixed read-only local
    # Git requests. Batch blob reads avoid a process launch per source file.
    def g(*args, data=None):
        input_mode = {"stdin": subprocess.DEVNULL} if data is None else {"input": data}
        p = subprocess.run([git, *args], cwd=ROOT, **input_mode,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=5, check=False)
        need(p.returncode == 0 and len(p.stdout) <= 256 * 1024, "GIT_AUTHENTICATION")
        return p.stdout

    revisions = g("rev-parse", "HEAD", "HEAD^{tree}").decode("ascii").splitlines()
    need(len(revisions) == 2 and revisions[0] == source and SHA.fullmatch(revisions[1]), "GIT_HEAD_TREE")
    tree = revisions[1]
    queries = [f"{source}:{p}" for p in INPUTS] + [f"{REVIEWED}:{p}" for p in INPUTS[1:]]
    blobs = _git_blobs(g("cat-file", "--batch", data=("\n".join(queries) + "\n").encode("ascii")),
                       len(queries))
    hashes = _hashes()
    for index, (path, body) in enumerate(zip(INPUTS, blobs)):
        need(sha256(body).hexdigest() == hashes[path], "GIT_INPUT_BYTES")
        if index:
            need(body == blobs[len(INPUTS) + index - 1], "PROBE_DIFFERS_FROM_REVIEW")
            mod = ModuleType(Path(path).stem)
            mod.__file__ = path
            sys.modules[mod.__name__] = mod
            exec(compile(body, path, "exec", dont_inherit=True), mod.__dict__)
    return tree, hashes


def _dll(name):
    return C.WinDLL(name + ".dll", use_last_error=True, winmode=0x800)


def _api(dll, name, result, *args):
    method = getattr(dll, name)
    method.restype, method.argtypes = result, args
    return method


P, D, B, W = C.c_void_p, C.c_uint32, C.c_int32, C.c_wchar_p


class _IndependentMetadata:
    """Raw SDK buffers, deliberately not the candidate's ctypes structures."""

    def __init__(self):
        dll = _dll("kernel32")
        self.open = _api(dll, "CreateFileW", P, W, D, D, P, D, D, P)
        self.query = _api(dll, "GetFileInformationByHandleEx", B, P, C.c_int, P, D)
        self.close = _api(dll, "CloseHandle", B, P)

    def get(self, path, kind, size):
        # Metadata only and an existing object; no-follow applies to the test leaf.
        handle = self.open(str(path), 0x80, 7, None, 3, 0x02200000, None)
        need(handle not in (None, C.c_void_p(-1).value), "INDEPENDENT_OPEN")
        out = (C.c_ubyte * size)()
        try:
            need(self.query(handle, kind, out, size), "INDEPENDENT_QUERY")
        except BaseException as first:
            if not self.close(handle):
                first.add_note("Independent metadata handle retirement unconfirmed.")
            raise
        need(self.close(handle), "INDEPENDENT_CLOSE")
        return bytes(out)

    def identity(self, path):
        return struct.unpack("<Q16s", self.get(path, 18, 24))

    def links(self, path):
        return struct.unpack_from("<I", self.get(path, 1, 24), 16)[0]

    def tag(self, path):
        return struct.unpack("<II", self.get(path, 9, 8))


def _admin():
    k, a = _dll("kernel32"), _dll("advapi32")
    current = _api(k, "GetCurrentProcess", P)
    close = _api(k, "CloseHandle", B, P)
    open_token = _api(a, "OpenProcessToken", B, P, D, C.POINTER(P))
    token_info = _api(a, "GetTokenInformation", B, P, C.c_int, P, D, C.POINTER(D))
    create_sid = _api(a, "CreateWellKnownSid", B, C.c_int, P, P, C.POINTER(D))
    membership = _api(a, "CheckTokenMembership", B, P, P, C.POINTER(B))
    count_rid = _api(a, "GetSidSubAuthorityCount", C.POINTER(C.c_ubyte), P)
    get_rid = _api(a, "GetSidSubAuthority", C.POINTER(D), P, D)
    sid, n, member = C.create_string_buffer(68), D(68), B()
    need(create_sid(26, None, sid, C.byref(n)) and membership(None, sid, C.byref(member))
         and member.value == 1, "HOSTED_ADMIN_GROUP")
    token = P()
    need(open_token(current(), 0x0008, C.byref(token)), "TOKEN_OPEN")
    try:
        elevated, got = D(), D()
        need(token_info(token, 20, C.byref(elevated), 4, C.byref(got)) and elevated.value == 1,
             "HOSTED_TOKEN_ELEVATION")
        label = C.create_string_buffer(512)
        need(token_info(token, 25, label, len(label), C.byref(got)) and 16 <= got.value <= len(label),
             "HOSTED_TOKEN_INTEGRITY")
        pointer = P.from_buffer(label).value
        offset = (pointer or 0) - C.addressof(label)
        need(0 <= offset <= got.value - 12, "HOSTED_TOKEN_SID_BOUNDS")
        count = count_rid(pointer)[0]
        need(0 < count <= 15 and offset + 8 + 4 * count <= got.value, "HOSTED_TOKEN_SID_BOUNDS")
        rid = get_rid(pointer, count - 1)[0]
        need(0x3000 <= rid < 0x5000, "HOSTED_TOKEN_INTEGRITY")
    except BaseException as first:
        if not close(token):
            first.add_note("Hosted token handle retirement unconfirmed.")
        raise
    need(close(token), "TOKEN_CLOSE")
    return {"administrators": True, "elevated": True, "integrity": "system" if rid >= 0x4000 else "high"}


class _Observe:
    def __init__(self, real):
        self.real, self.handles, self.opens, self.reads, self.closed, self.infos = real, set(), [], 0, 0, []

    def __getattr__(self, name):
        return getattr(self.real, name)

    def root(self, path):
        handle = self.real.root(path)
        self.handles.add(handle)
        return handle

    def child(self, parent, name, directory):
        self.opens.append(name)
        handle = self.real.child(parent, name, directory)
        self.handles.add(handle)
        return handle

    def info(self, handle, directory):
        row = self.real.info(handle, directory)
        self.infos.append(row)
        return row

    def read(self, handle, size):
        self.reads += 1
        return self.real.read(handle, size)

    def close(self, handle):
        self.real.close(handle)
        self.handles.remove(handle)
        self.closed += 1


def _snapshot(api, paths, *, names=False):
    out = []
    for path in paths:
        attrs, tag = api.tag(path)
        if attrs & 0x400:
            out.append((api.identity(path), attrs, tag, None))
        elif attrs & 0x10:
            _ordinary(path, directory=True)
            entries = tuple(sorted(item.name for item in path.iterdir())) if names else None
            out.append((api.identity(path), attrs, tag, entries))
        else:
            need(path.stat().st_size <= MAX_BYTES, "FIXTURE_FILE_SIZE")
            out.append((api.identity(path), attrs, tag, sha256(path.read_bytes()).hexdigest()))
    return out


def _suffix_observations(recorder, attempted):
    return recorder.opens[-len(attempted):] == list(attempted) and not recorder.handles


def _arm(module, root, case, stamp, leaf_id):
    # Root authority originates in the fixture creator, not an opened leaf.
    good, twin = root / "Bound", root / "Twin"
    name = "Long Fixture.nwgraph"
    folder = twin if case == "WRONG_ROOT" else good
    fixture = module.FixtureRoot(folder.anchor, folder.parts[1:], stamp[0], stamp[1])
    leaf = {"CASE_ALIAS": ("long fixture.nwgraph",), "JUNCTION": ("Junction", name),
            "HARD_LINK": ("Hard.nwgraph",)}.get(case, (name,))
    recorder = _Observe(module._Win32())
    try:
        result = module._probe(recorder, fixture, leaf, max_bytes=MAX_BYTES, max_entries=MAX_ENTRIES)
    except module.ProbeError as exc:
        # Never pass generic failure, missing files, unobserved unsupported APIs
        # or unconfirmed cleanup as a successful negative.
        msg = str(exc)
        need(not recorder.reads and not recorder.handles and not getattr(exc, "__notes__", []),
             "NEGATIVE_RETIREMENT")
        if case == "WRONG_ROOT":
            need(msg == "Opened directory is not the independently authorized fixture root."
                 and _suffix_observations(recorder, ("Twin",)), "WRONG_ROOT_PREDICATE")
        elif case == "CASE_ALIAS":
            need(msg == "long directory entry failed (Win32 18)."
                 and _suffix_observations(recorder, leaf)
                 and any((r.volume, r.file_id) == leaf_id for r in recorder.infos if not r.directory),
                 "CASE_ALIAS_PREDICATE")
        elif case == "JUNCTION":
            need(_suffix_observations(recorder, ("Junction",))
                 and ((msg == "Handle type, tag, volume or identity did not qualify."
                       and any(r.attributes & 0x400 and r.reparse_tag == 0xA0000003 for r in recorder.infos))
                      or msg == "Existing relative open unconfirmed (NTSTATUS 0xC000050B)."),
                 "JUNCTION_PREDICATE")
        elif case == "HARD_LINK":
            need(msg == "Handle type, tag, volume or identity did not qualify."
                 and _suffix_observations(recorder, leaf)
                 and any(r.links == 2 and (r.volume, r.file_id) == leaf_id
                         for r in recorder.infos if not r.directory), "HARD_LINK_PREDICATE")
        else:
            # Positive controls must never reinterpret any native error as success.
            status = re.search(r"\((?:Win32 [0-9]+|NTSTATUS 0x[0-9A-F]{8})\)", msg)
            raise Reject("ABI_POSITIVE_FAILED" + ((" " + status.group(0)[1:-1].upper().replace(" ", "_"))
                                                 if status else "")) from None
        stage, native_status = OUTCOME[case]
        if case == "JUNCTION" and msg.endswith("0xC000050B)."):
            native_status = "NTSTATUS_0XC000050B"
        return {"predicate": case, "status": "REFUSED", "read_calls": 0, "retired": True,
                "stage": stage, "native_status": native_status}
    with result:
        need(case == "ABI_POSITIVE" and _suffix_observations(recorder, leaf), "UNEXPECTED_ADMISSION")
        key, = result.receipts
        receipt = result.receipts[key]
        need((key.owner, key.name, key.role) == ("", name, "windows-fixture")
             and receipt.stamp.identity == struct.pack("<Q16s", *leaf_id)
             and receipt.stamp.extent == len(DATA) and receipt.sha256 == DIGEST
             and result.read(key, 0, len(DATA)) == DATA and recorder.reads == 2,
             "ABI_CAPTURE_BYTES")
    return {"predicate": case, "status": "CAPTURED", "read_calls": 2, "retired": True,
            "bytes": len(DATA), "sha256": DIGEST, "identity_matched": True,
            "stage": OUTCOME[case][0], "native_status": OUTCOME[case][1]}


def _make_and_probe(root, module, api, begin):
    bound, twin, target = root / "Bound", root / "Twin", root / "Bound" / "Target"
    for p in (bound, twin, target):
        p.mkdir()
    name = "Long Fixture.nwgraph"
    leaf = bound / name
    # Bind authority before constructing any alternative leaf, not from its parent.
    stamp = api.identity(bound)
    for p in (leaf, twin / name, target / name):
        with p.open("xb") as out:
            need(out.write(DATA) == len(DATA), "FIXTURE_WRITE")
    leaf_id = api.identity(leaf)
    need(api.identity(twin)[0] == stamp[0] and api.identity(twin) != stamp
         and api.identity(bound / "long fixture.nwgraph") == leaf_id, "FIXTURE_ALIAS_SETUP")
    stable = (bound, twin, target, leaf, twin / name, target / name)
    before = _snapshot(api, stable)
    observations = []
    for case in CASES:
        begin(case)
        if case == "JUNCTION":
            cmd = Path(os.environ["SystemRoot"]) / "System32" / "cmd.exe"
            p = subprocess.run([cmd, "/d", "/q", "/c", "mklink", "/J", "Junction", "Target"],
                               cwd=bound, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, timeout=5, check=False)
            junction = bound / "Junction"
            need(p.returncode == 0 and junction.is_junction(), "JUNCTION_SETUP_UNQUALIFIED")
            attr, tag = api.tag(junction)
            linked = str(junction.readlink())
            if linked.startswith(("\\\\?\\", "\\??\\")):
                linked = linked[4:]
            need(attr & 0x400 and tag == 0xA0000003 and Path(linked) == target,
                 "JUNCTION_SETUP_UNQUALIFIED")
        if case == "HARD_LINK":
            hard = bound / "Hard.nwgraph"
            os.link(leaf, hard)
            need(api.links(leaf) == api.links(hard) == 2 and api.identity(hard) == leaf_id,
                 "HARD_LINK_SETUP_UNQUALIFIED")
        started = time.monotonic()
        observed_paths = stable + tuple(p for p in (bound / "Junction", bound / "Hard.nwgraph")
                                        if os.path.lexists(p))
        observed_before = _snapshot(api, observed_paths, names=True)
        arm = _arm(module, root, case, stamp, leaf_id)
        need(_snapshot(api, observed_paths, names=True) == observed_before, "FIXTURE_CHANGED_BY_PROBE")
        observations.append({**arm, "fixture_unchanged": True, "ms": round(1000 * (time.monotonic() - started))})
        print(f"NW58-END {case} {observations[-1]['ms']}", flush=True)
    need(_snapshot(api, stable) == before, "FIXTURE_CHANGES_PERSISTED")
    return observations


def _cleanup(root, api):
    name = "Long Fixture.nwgraph"
    # No recursive walk. Every known boundary is either a plain parent or the
    # individually checked junction leaf removed as a link.
    bound, twin, target = root / "Bound", root / "Twin", root / "Bound" / "Target"
    for directory in (root, bound, twin, target):
        if os.path.lexists(directory):
            _ordinary(directory, directory=True)
    junction = bound / "Junction"
    if os.path.lexists(junction):
        attrs, tag = api.tag(junction)
        need(attrs & 0x400 and tag == 0xA0000003 and junction.is_junction(), "CLEANUP_JUNCTION_UNCONFIRMED")
        junction.rmdir()
    for path in (bound / "Hard.nwgraph", bound / name, twin / name, target / name):
        if os.path.lexists(path):
            _ordinary(path, directory=False)
            path.unlink()
    for directory in (target, bound, twin, root):
        if os.path.lexists(directory):
            directory.rmdir()
    need(not os.path.lexists(root), "FIXTURE_CLEANUP_UNCONFIRMED")


def _child(nonce, git):
    started = time.monotonic()
    stage = "SETUP"
    try:
        print("NW58-START SETUP", flush=True)
        identity = _identity()
        need(re.fullmatch(r"nw58-[0-9a-f]{24}", nonce) and Path(git).is_absolute(), "CHILD_ARGUMENTS")
        root = _runner_temp() / nonce
        tree, hashes = _tracked_source(git, identity["source_sha"])
        import nw08_windows_fixture_probe as module
        token = _admin()
        api = _IndependentMetadata()
        root.mkdir()  # Exclusive creation; neither runner data nor ambient TEMP chosen by the probe.
        try:
            print("NW58-END SETUP", flush=True)
            def begin(case):
                nonlocal stage
                stage = case
                print(f"NW58-START {case}", flush=True)

            arms = _make_and_probe(root, module, api, begin)
        except BaseException as first:
            try:
                _cleanup(root, api)
            except BaseException:
                first.add_note("Fixture cleanup unconfirmed.")
            raise
        stage = "CLEANUP"
        print("NW58-START CLEANUP", flush=True)
        _cleanup(root, api)
        print("NW58-END CLEANUP", flush=True)
        result = {"schema": "nw58-hosted-ntfs-child-v1", "identity": identity, "tree": tree,
                  "hashes": hashes, "token": token, "arms": arms, "fixture_removed": True,
                  "environment": {"windows_build": sys.getwindowsversion().build,
                                  "python": list(sys.version_info[:3]), "pointer_bits": 64,
                                  "filesystem": "NTFS", "fixed_local": True},
                  "elapsed_ms": round(1000 * (time.monotonic() - started))}
        data = json.dumps(result, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
        need(len(data) <= MAX_RECORD, "CHILD_RECORD_CAP")
        sys.stdout.buffer.write(SEAL + data + b"\n")
        sys.stdout.buffer.flush()
        return 0
    except BaseException as exc:
        if isinstance(exc, Reject):
            reason = str(exc)
        elif type(getattr(exc, "winerror", None)) is int:
            reason = f"NATIVE_OR_HARNESS_ERROR WIN32_{exc.winerror}"
        else:
            reason = "NATIVE_OR_HARNESS_ERROR"
        reason = reason if re.fullmatch(r"[A-Z0-9_]{1,48}(?: (?:WIN32_[0-9]+|NTSTATUS_0X[0-9A-F]{8}))?", reason) else "UNKNOWN"
        print(f"NW58-FAIL {stage} {reason}", flush=True)
        if getattr(exc, "__notes__", []):
            print("NW58-FAIL CLEANUP UNCONFIRMED", flush=True)
        return 1


def _bounded_int(value, high):
    return type(value) is int and 0 <= value <= high


def _validate_record(data, identity, hashes):
    need(len(data) <= MAX_RECORD, "RECORD_CAP")
    row = _json(data)
    need(type(row) is dict and set(row) == {"schema", "identity", "tree", "hashes", "token", "arms",
                                             "fixture_removed", "environment", "elapsed_ms"},
         "BAD_RECORD_FIELDS")
    need(row["schema"] == "nw58-hosted-ntfs-child-v1" and row["identity"] == identity
         and SHA.fullmatch(row["tree"]) and row["hashes"] == hashes
         and all(HEX.fullmatch(v) for v in hashes.values()) and row["fixture_removed"] is True
         and _bounded_int(row["elapsed_ms"], 30_000), "BAD_RECORD_IDENTITY")
    t, e = row["token"], row["environment"]
    need(type(t) is dict and set(t) == {"administrators", "elevated", "integrity"}
         and t["administrators"] is True and t["elevated"] is True and t["integrity"] in ("high", "system")
         and type(e) is dict and set(e) == {"windows_build", "python", "pointer_bits", "filesystem", "fixed_local"}
         and _bounded_int(e["windows_build"], 100_000) and e["windows_build"] >= 20_000
         and type(e["python"]) is list and len(e["python"]) == 3 and e["python"][:2] == [3, 12]
         and all(_bounded_int(i, 1000) for i in e["python"])
         and e["pointer_bits"] == 64 and e["filesystem"] == "NTFS" and e["fixed_local"] is True,
         "BAD_RECORD_ENVIRONMENT")
    arms = row["arms"]
    need(type(arms) is list and len(arms) == len(CASES), "MISSING_NATIVE_ARMS")
    for index, (arm, name) in enumerate(zip(arms, CASES)):
        stage, native_status = OUTCOME[name]
        if name == "JUNCTION" and type(arm) is dict and arm.get("native_status") == "NTSTATUS_0XC000050B":
            native_status = "NTSTATUS_0XC000050B"
        expected = {"predicate": name, "status": "REFUSED", "read_calls": 0, "retired": True,
                    "stage": stage, "native_status": native_status, "fixture_unchanged": True}
        if index == 0:
            expected.update(status="CAPTURED", read_calls=2, bytes=len(DATA), sha256=DIGEST,
                            identity_matched=True)
        need(type(arm) is dict and set(arm) == set(expected) | {"ms"}
             and all(arm[k] == v and type(arm[k]) is type(v) for k, v in expected.items())
             and _bounded_int(arm["ms"], 30_000), "BAD_ARM_RECORD")
    return row


class _Signals:
    """Only emit fixed safe phase markers; the owner also retains bounded raw tails."""

    def __init__(self):
        self.fragment = b""

    def __call__(self, raw):
        parts = (self.fragment + raw).split(b"\n")
        self.fragment = parts.pop()[-256:]
        for line in parts:
            line = line.rstrip(b"\r")
            if SIGNAL.fullmatch(line):
                print(line.decode("ascii"), flush=True)


def test_explicit_nw58_windows_fixture_probe():
    identity = _identity()
    hashes = _hashes()
    root = _runner_temp()
    nonce = "nw58-" + secrets.token_hex(12)
    need(not os.path.lexists(root / nonce), "FIXTURE_ALREADY_EXISTS")
    git = shutil.which("git.exe")
    need(git is not None, "GIT_UNAVAILABLE")
    sys.path.insert(0, str(ROOT / "tools"))
    from ci import runner_budget

    owner_started = time.monotonic()
    owner = runner_budget.OwnedBuilds(30, 30, 30, 15)
    signals = _Signals()
    # Forward only minimal Windows/Python/Actions context, not job secrets.
    allowed = {"SYSTEMROOT", "WINDIR", "OS", "GITHUB_ACTIONS", "GITHUB_EVENT_NAME",
               "GITHUB_REPOSITORY", "GITHUB_REF", "GITHUB_SHA", "GITHUB_RUN_ID",
               "GITHUB_RUN_ATTEMPT", "RUNNER_TEMP", "NW_CI_CONTEXT"}
    env = {k: v for k, v in os.environ.items() if k.upper() in allowed}
    env["NW_CI_CPU_SLOTS"] = "1"
    try:
        result = owner.call("nw58/hosted-fixture", owner.family(),
                            [sys.executable, "-I", "-S", "-B", ROOT / SELF, nonce, git],
                            cwd=root, env=env, phase="source", timeout=30, emit=signals,
                            emit_stderr=lambda _: None)
    except runner_budget.BoundedCommandFailure as exc:
        # Keep the first cause in the owner. Public output uses fixed phase
        # labels already emitted from the child, never raw native errors.
        phase = exc.result.primary.phase if exc.result.primary is not None else "unknown"
        phase = phase.upper().replace("-", "_") if re.fullmatch(r"[a-z-]{1,30}", phase) else "UNKNOWN"
        retired = "RETIRED" if exc.result.safe_to_release else "RETIREMENT_UNCONFIRMED"
        raise Reject(f"OWNER_{phase} {retired}") from None
    need(result.returncode == 0 and result.safe_to_release and result.tree_empty and result.output_retired
         and not os.path.lexists(root / nonce), "OWNER_OR_FIXTURE_RETIREMENT")
    records = [line[len(SEAL):] for line in result.tail.splitlines() if line.startswith(SEAL)]
    need(len(records) == 1, "ONE_CHILD_RECORD_REQUIRED")
    receipt = _validate_record(records[0], identity, hashes)
    receipt.update(schema="nw58-hosted-ntfs-v1", selector=SELECTOR, lane="HOSTED_ADMIN_MECHANISM_ONLY",
                   ordinary_account="NOT_RUN", writer="NOT_RUN", physical="NOT_RUN",
                   owner={"exit": 0, "tree_empty": True, "pipes_retired": True, "fixture_removed": True,
                          "work_seconds": 30, "retirement_seconds": 15,
                          "observed_ms": round(1000 * (time.monotonic() - owner_started))})
    directory = ROOT
    for part in ("build", "pr-focused", "evidence"):
        directory /= part
        directory.mkdir(exist_ok=True)
        _ordinary(directory, directory=True)
    with (directory / "nw58-hosted-ntfs.json").open("x", encoding="utf-8", newline="\n") as out:
        out.write(json.dumps(receipt, sort_keys=True, indent=2, ensure_ascii=True) + "\n")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(2)
    raise SystemExit(_child(*sys.argv[1:]))
