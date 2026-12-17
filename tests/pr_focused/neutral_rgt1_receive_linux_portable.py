"""Synthetic file-backed receiver intake tests; no CI, real artifact or device."""
from dataclasses import replace
from datetime import datetime, timezone
from io import BytesIO
import json
from pathlib import Path
import stat
import sys
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import neutral_rgt1_receive_linux as r


A = r.Attempt("1"*40, "2"*40, "3"*40, 4, 5, 2, 6, 7)
SUCCESS = {"status": "completed", "conclusion": "success"}


def enc(value):
    return json.dumps(value, sort_keys=True).encode()


def pin(raw):
    return r.BytePin(len(raw), r.sha(raw))


def make_zip(files, *, special=None):
    sink = BytesIO()
    with ZipFile(sink, "w", ZIP_DEFLATED) as archive:
        for name, value in files.items():
            archive.writestr(special if special is not None and special.filename == name else name, value)
    return sink.getvalue()


def sealed(files):
    name = r.EVIDENCE + "ci-payload.json"
    files[name] = enc({"role": r.ROLE, "identity": {**A.context, "selector": r.SELECTOR},
                       "files": {key.removeprefix(r.EVIDENCE): r.sha(data)
                                 for key, data in files.items()
                                 if key.startswith(r.EVIDENCE) and key != name}})
    return files


def packet():
    files = {name: b"" for name in r.MEMBER_LIMITS}
    context = {**A.context, "selector": r.SELECTOR}
    files["focused-receipt.json"] = enc({
        "schema": "nodewerk-focused-tests-v1", "identity": A.context, "requested": [r.SELECTOR],
        "collected": [r.SELECTOR], "collection_skips": [], "selection_failure": None,
        "exit_code": 0, "results": {r.SELECTOR: {key: "passed" for key in ("setup", "call", "teardown")}},
    })
    captures, packages = {}, {}
    for flag in r.FLAGS:
        data = str(flag).encode()
        files[r.EVIDENCE + f"arm-{flag}.nwp"] = data
        packages[str(flag)] = {"bytes": len(data), "sha256": r.sha(data),
                               "writers": {str(x): r.sha(str(x).encode()) for x in r.WRITERS}}
        capture = {}
        for name, size in r.CAPTURES.items():
            contents = bytes((flag,)) * size
            files[r.EVIDENCE + f"arm-{flag}/{name}"] = contents
            capture[name] = r.sha(contents)
        captures[str(flag)] = capture
    pre = {"packages": packages, "nonexecuted_wrong_peer": 604, "source_sha256": r.sha(b"fixture")}
    files[r.EVIDENCE + "pre-device.json"] = enc(pre)
    files[r.EVIDENCE + "receipt.json"] = enc({"identity": context, "status": "passed",
                                             "package_manifest": pre, "captures": captures})
    return sealed(files)


def provider(raw):
    start = lambda seconds: f"2026-12-17T05:00:{seconds:02}Z"
    step_names = ("Authenticate PR branch before candidate code or cache access",
                  "Execute only the explicitly selected Windows tests",
                  "Validate focused artifact paths before publication",
                  "Retain selected Windows collection and outcomes")
    job = {**SUCCESS, "id": A.job, "run_id": A.run, "run_attempt": A.number, "head_sha": A.head,
           "name": "focused-tests", "labels": ["windows-2025"],
           "steps": [{**SUCCESS, "name": name, "started_at": start(i*5), "completed_at": start(i*5+4)}
                     for i, name in enumerate(step_names)]}
    run = {**SUCCESS, "id": A.run, "run_attempt": A.number, "head_sha": A.head, "workflow_id": A.workflow_id,
           "path": r.WORKFLOW, "head_branch": r.REF.removeprefix("refs/heads/"), "event": "workflow_dispatch",
           "repository": {"full_name": r.REPOSITORY}, "head_repository": {"full_name": r.REPOSITORY}}
    row = {"id": A.artifact, "name": A.artifact_name, "expired": False,
           "workflow_run": {"id": A.run, "head_sha": A.head}, "created_at": start(16),
           "expires_at": "2026-12-18T05:00:00Z", "size_in_bytes": len(raw), "digest": "sha256:" + r.sha(raw)}
    now = datetime(2026, 12, 17, 5, 1, tzinfo=timezone.utc)
    return run, job, row, now


def test_file_backed_attempt_zip_and_immutable_reads(tmp_path):
    files = packet()
    raw = make_zip(files)
    run, job, row, now = provider(raw)
    authority, times = r.bind_original(A, run, job, row, now=now)
    assert authority == pin(raw) and len(times) == 4
    archive = tmp_path / "original.zip"
    archive.write_bytes(raw)
    opens = []
    def read_once():
        opens.append(archive.name)
        return archive.open("rb")
    original = r.read_original(read_once, authority)
    archive.write_bytes(make_zip({**files, "foreign.txt": b"after hashing"}))
    admitted = r.admit_packet(original, authority, A)
    assert dict(admitted) == files and opens == ["original.zip"]
    with pytest.raises(r.Rejected, match="original-bytes-differ"):
        r.read_original(read_once, authority)
    with pytest.raises(TypeError):
        admitted["focused-receipt.json"] = b"impossible"


@pytest.mark.parametrize(("table", "change", "reason"), [
    ("run", {"run_attempt": 1}, "foreign-run-attempt"),
    ("run", {"conclusion": "failure"}, "foreign-run-attempt"),
    ("job", {"labels": ["ubuntu-latest"]}, "foreign-windows-job"),
    ("job", {"id": A.job+1}, "foreign-windows-job"),
    ("row", {"id": A.artifact+1}, "foreign-artifact"),
    ("row", {"expired": True}, "foreign-artifact"),
    ("row", {"created_at": "2026-12-17T05:00:00Z"}, "foreign-artifact"),
    ("row", {"digest": None}, "missing-provider-digest"),
    ("row", {"size_in_bytes": r.LIMIT+1}, "artifact-compressed-bound"),
])
def test_provider_authority_fails_closed(table, change, reason):
    run, job, row, now = provider(make_zip(packet()))
    {"run": run, "job": job, "row": row}[table].update(change)
    with pytest.raises(r.Rejected, match=reason):
        r.bind_original(A, run, job, row, now=now)


def test_skipped_upload_cannot_join_windows_attempt():
    run, job, row, now = provider(make_zip(packet()))
    job["steps"][-1]["conclusion"] = "skipped"
    with pytest.raises(r.Rejected, match="missing-passed-windows-step"):
        r.bind_original(A, run, job, row, now=now)


@pytest.mark.parametrize(("name", "reason"), [
    ("../foreign", "unsafe-evidence-path"),
    ("evidence\\foreign", "unsafe-evidence-path"),
    ("/root", "unsafe-evidence-path"),
    ("evidence/NEUTRAL-RGT1-INIT/receipt.json", "unsafe-evidence-member"),
])
def test_unsafe_member_with_fresh_original_digest(name, reason):
    files = packet()
    files[name] = files.pop("focused-receipt.json")
    raw = make_zip(files)
    with pytest.raises(r.Rejected, match=reason):
        r.admit_packet(raw, pin(raw), A)


def test_symlink_prefix_alias_case_alias_and_expanded_limits():
    files = packet()
    layer = ZipInfo(r.EVIDENCE + "receipt.json")
    layer.create_system = 3
    layer.external_attr = (stat.S_IFLNK | 0o777) << 16
    raw = make_zip(files, special=layer)
    with pytest.raises(r.Rejected, match="unsafe-evidence-member"):
        r.admit_packet(raw, pin(raw), A)
    for nodes, reason in (({"a": 1, "a/b": 1}, "prefix-alias-evidence-member"),
                          ({"a": 1, "A": 1}, "unsafe-evidence-member")):
        raw = make_zip({name: b"a" for name in nodes})
        with pytest.raises(r.Rejected, match=reason):
            r.unpack_original(raw, pin(raw), limits=nodes)
    raw = make_zip(files)
    with pytest.raises(r.Rejected, match="artifact-expanded-bound"):
        r.unpack_original(raw, pin(raw), total=1)
    files["foreign.bin"] = b"extra"
    raw = make_zip(files)
    with pytest.raises(r.Rejected, match="unexpected-evidence-members"):
        r.admit_packet(raw, pin(raw), A)


@pytest.mark.parametrize(("arm", "data", "rebound", "reason"), [
    (9, b"99999999", False, "nested-seal-differs"),
    (11, b"99999999", True, "wrong-package-or-writer-roster"),
    (11, b"9", True, "wrong-package-or-writer-roster"),
])
def test_changed_actual_package_even_after_resealing(arm, data, rebound, reason):
    files = packet()
    files[r.EVIDENCE + f"arm-{arm}.nwp"] = data
    raw = make_zip(sealed(files) if rebound else files)
    with pytest.raises(r.Rejected, match=reason):
        r.admit_packet(raw, pin(raw), A)


@pytest.mark.parametrize(("raw", "reason"), [
    (b'{"x":1,"x":2}', "duplicate-json-key"),
    (b'{"x":{"y":0,"y":1}}', "duplicate-json-key"),
    (b'{"x":NaN}', "nonfinite-json"),
    (b'{"x":1e999}', "nonfinite-json"),
    (b'[{}]', "invalid-json-object"),
])
def test_invalid_json_is_not_normalized(raw, reason):
    with pytest.raises(r.Rejected, match=reason):
        r.object_json(raw)


def test_receipt_cannot_supply_own_context_or_selector():
    files = packet()
    raw = make_zip(files)
    with pytest.raises(r.Rejected, match="foreign-or-failed-focused-receipt"):
        r.admit_packet(raw, pin(raw), replace(A, base="a"*40))
    outer = json.loads(files["focused-receipt.json"])
    outer["collected"].append("tests/sibling.py::test_other")
    files["focused-receipt.json"] = enc(outer)
    raw = make_zip(files)
    with pytest.raises(r.Rejected, match="foreign-or-failed-focused-receipt"):
        r.admit_packet(raw, pin(raw), A)
