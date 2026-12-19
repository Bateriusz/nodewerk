"""Synthetic file-backed receiver intake tests; no CI, real artifact or device."""
from dataclasses import replace
from datetime import datetime, timedelta, timezone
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
                  r.BOOTSTRAP_STEP,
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
           "workflow_run": {"id": A.run, "head_sha": A.head}, "created_at": start(21),
           "expires_at": "2026-12-18T05:00:00Z", "size_in_bytes": len(raw), "digest": "sha256:" + r.sha(raw)}
    now = datetime(2026, 12, 17, 5, 1, tzinfo=timezone.utc)
    return run, job, row, now


def test_file_backed_attempt_zip_and_immutable_reads(tmp_path):
    files = packet()
    raw = make_zip(files)
    run, job, row, now = provider(raw)
    authority, times = r.bind_original(A, run, job, row, now=now)
    assert authority == pin(raw) and len(times) == 5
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


def test_git_tree_archive_source_blob_and_exact_gitlink_only():
    raw = b"supplied source\n"
    leaf = r.GitLeaf("a.py", "100644", r.git_object(b"blob", raw), len(raw))
    link = r.GitLeaf("references/farbrausch/fr_public", "160000", "4"*40, 0)
    sub = r.git_object(b"tree", b"160000 fr_public\0" + bytes.fromhex(link.oid))
    sub = r.git_object(b"tree", b"40000 farbrausch\0" + bytes.fromhex(sub))
    tree = r.git_object(b"tree", b"100644 a.py\0" + bytes.fromhex(leaf.oid)
                        + b"40000 references\0" + bytes.fromhex(sub))
    roster = r.source_tree((link, leaf), tree)
    source = make_zip({"nodewerk-head/a.py": raw})
    assert dict(r.verify_source_archive(source, pin(source), "nodewerk-head", roster)) == {"a.py": raw}
    altered = make_zip({"nodewerk-head/a.py": b"substituted code"})
    with pytest.raises(r.Rejected, match="source-blob-differs"):
        r.verify_source_archive(altered, pin(altered), "nodewerk-head", roster)
    extra = make_zip({"nodewerk-head/a.py": raw, "nodewerk-head/references/farbrausch/fr_public/code.py": b"x"})
    with pytest.raises(r.Rejected, match="wrong-source-archive-leaf"):
        r.verify_source_archive(extra, pin(extra), "nodewerk-head", roster)
    with pytest.raises(r.Rejected, match="source-tree-digest-differs"):
        r.source_tree((link, leaf), "5"*40)
    with pytest.raises(r.Rejected, match="case-alias-source-tree"):
        r.source_tree((leaf, replace(leaf, path="A.py")), tree)
    with pytest.raises(r.Rejected, match="prefix-alias-source-tree"):
        r.source_tree((leaf, replace(leaf, path="a.py/z.py")), tree)


def test_import_finder_cannot_select_an_ambient_or_untracked_shadow(tmp_path, monkeypatch):
    import importlib.util

    root = tmp_path / "source"
    ambient = tmp_path / "ambient"
    roots = ("tools", "tools/ci", "tools/ci/pr_focused", "tests/pr_focused")
    for path in roots:
        folder = root / path
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "other.py").write_text("VALUE = 'approved'\n")
    ambient.mkdir()
    (ambient / "good.py").write_text("raise RuntimeError('SHADOW MUST NOT RUN')\n")
    (root / "tools/good.py").write_text("VALUE = 41\n")
    (root / "tools/foreign.py").write_text("raise RuntimeError('UNTRACKED MUST NOT RUN')\n")
    monkeypatch.syspath_prepend(str(ambient))
    monkeypatch.setenv("PYTHONPATH", str(ambient))
    monkeypatch.chdir(ambient)
    roster = {f"{path}/other.py" for path in roots} | {"tools/good.py"}
    finder, _ = r.source_import_finder(root, roster, ())
    loader = finder.find_spec("good")
    module = importlib.util.module_from_spec(loader)
    loader.loader.exec_module(module)
    assert module.VALUE == 41
    with pytest.raises(r.Rejected, match="ambient-import-origin"):
        finder.find_spec("good", [str(ambient)])
    with pytest.raises(r.Rejected, match="untracked-source-import"):
        finder.find_spec("foreign")
    with pytest.raises(r.Rejected, match="no-readonly-isolated-source"):
        r.enter_verified_imports(root, {}, standard=())


def test_missing_compiler_cannot_launch_an_installer(tmp_path):
    class Forbidden:
        def __getattribute__(self, key):
            raise AssertionError("archive admission must precede replay")
    for missing in (None, tmp_path / "missing", "relative.tar.gz"):
        with pytest.raises(r.Rejected, match="missing-pinned-compiler-archive"):
            r.with_pinned_replay(missing, 100, Forbidden(), Forbidden(),
                                 lambda _: pytest.fail("must not start"))


def exact_linux_owner():
    """This is the actual stock containment helper, not a simulated scheduler."""
    import importlib.util
    from hashlib import sha1
    import os

    path = Path(os.environ.get("NW299_LINUX_OWNER", str(
        Path(__file__).resolve().parents[2] / "tools/ci/linux_owned.py")))
    raw = path.read_bytes()
    assert sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest() == (
        "1f2e3f56ef22d49f002dbd2b2be77e82ade9d3c6")
    spec = importlib.util.spec_from_file_location("nw299_exact_linux_owner", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(spec.name)
    return module


def own(stock, scratch, code, *, seconds=2, cleanup=.4):
    from time import monotonic
    start = monotonic()
    owner = stock.LinuxOwner(seconds, cleanup, hard_end=start+seconds+cleanup)
    code = code.replace("__OWNER_ZERO__", repr(start))
    command = stock.Command("neutral fixture", [sys.executable, "-I", "-S", "-B", "-c", code],
                            scratch, {}, seconds, deadline=owner.work_end)
    return owner, command, start, monotonic


@pytest.mark.skipif(sys.platform != "linux", reason="actual LinuxOwner process group model")
def test_real_linux_preparation_timeout_does_not_launch_or_publish(tmp_path):
    stock = exact_linux_owner()
    owner, command, start, clock = own(stock, tmp_path,
        "from pathlib import Path; import time; Path('preparing').touch(); time.sleep(30); Path('replay').touch()",
        seconds=.22)
    writes = []
    with pytest.raises(r.Rejected, match="owned-deadline"):
        r.owned_result(A, tmp_path, owner, command, lambda *x: writes.append(x),
                       started=start, clock=clock)
    assert (tmp_path/"preparing").is_file() and not (tmp_path/"replay").exists() and writes == []


@pytest.mark.skipif(sys.platform != "linux", reason="actual LinuxOwner process group model")
@pytest.mark.parametrize("first", [None, "arm-11"])
def test_real_linux_retirement_and_first_later_arm_failure(tmp_path, first):
    import os

    stock = exact_linux_owner()
    fault = dict(phase=first, cause="wrong-actual-writer-proof", identity=A.context, artifact=A.artifact)
    # Worker succeeds in arm A, then ends with a still-active child. In the
    # arm-B case it also records the original proof failure before exiting.
    source = f"""from pathlib import Path
import subprocess,sys,time,json
started=__OWNER_ZERO__
time.sleep(.08)  # Let the real owner record confirmed admission before this worker fault.
Path('arm-9-completed').touch()
p=subprocess.Popen([sys.executable,'-I','-S','-B','-c','import time; time.sleep(30)'])
Path('descendant').write_text(str(p.pid))
if {first is not None}:
 f={fault!r}; f['offset']=time.monotonic()-started
 Path('first.json').write_text(json.dumps(f))
 sys.exit(7)
"""
    owner, command, start, clock = own(stock, tmp_path, source)
    writes = []
    with pytest.raises(r.DetachedFailure, match="owned-" + (first or "retire")) as err:
        r.owned_result(A, tmp_path, owner, command, lambda *x: writes.append(x),
                       started=start, clock=clock)
    record = err.value.failure
    assert record["retirement_confirmed"]
    assert record["owner"]["cause"] == ("owner-exit" if first else "owner-retirement")
    if first:
        assert record["first"]["cause"] == "wrong-actual-writer-proof"
        assert record["first"]["offset"] < record["owner"]["offset"]
    assert (tmp_path/"arm-9-completed").is_file() and writes == []
    pid = int((tmp_path/"descendant").read_text())
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


def test_failed_seal_does_not_leave_published_receipt(tmp_path):
    from types import SimpleNamespace
    from time import monotonic

    controller = tmp_path/"private"
    controller.mkdir()
    published = tmp_path/"receipt.json"

    def fail(path, obj, deadline):
        path.write_bytes(enc(obj))
        raise ValueError("injected seal failure after recording")

    guard = SimpleNamespace(Deadline=lambda *_: None, seal=fail)
    with pytest.raises(ValueError, match="injected"):
        r.seal_detached_attempt({"state": "observed"}, monotonic()+2, guard, controller, published)
    assert not published.exists() and list(controller.iterdir()) == []


def test_windows_receipt_is_not_a_retirement_duration_measurement():
    from datetime import timedelta
    origin = datetime(2026, 12, 17, 5, tzinfo=timezone.utc)
    at = lambda seconds: origin + timedelta(seconds=seconds)
    marked = {"auth_started_ms": int(origin.timestamp()*1000), "bootstrap_elapsed_at_selector_s": 20,
              "phase_offsets_from_authorization_s": dict(before_setup=21, after_setup=38, after_preparation=60,
                                                         after_byte_control=70, retired_arm_9=110,
                                                         retired_arm_11=160)}
    steps = tuple((at(a), at(b)) for a,b in ((0,3), (4,16), (18,167), (167,170), (170,175)))
    trace = {key: (at(a),at(b)) for key,a,b in
             (("prepare",38,59),("byte-control",60,69),("arm-9",71,109),("arm-11",112,159))}
    assert r.expect_windows_timing(marked, steps, trace) == {
        "work_cutoff_s": 50, "retirement_reserve_s": 10, "outer_bound_s": 60,
        "separate_retirement_measurement": "NOT_OBSERVED",
    }
    trace["arm-11"] = (at(112), at(173))
    with pytest.raises(r.Rejected):
        r.expect_windows_timing(marked, steps, trace)


def test_two_real_neutral_packages_visit_all_sixteen_slots_and_reject_wrong_peer():
    """Actual source projection/package reopen; mock shader compiler/verifier."""
    from hashlib import blake2s
    import struct
    from test_nw03_package_contract import make_dxil_container

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"tools/ci/pr_focused"))
    try:
        import neutral_rgt1_init as w
    finally:
        sys.path.pop(0)

    def structural(role):
        kind = {"cs_6_0": 5, "vs_6_0": 1, "ps_6_0": 0}[role.generated.target]
        raw = make_dxil_container(shader_type=kind)
        return raw[:4] + blake2s(str(role.shader_id).encode(), digest_size=16).digest() + raw[20:]

    models = {i: w.model_of(w.source_leaf(i), structural, release=True) for i in r.FLAGS}
    expected = {role.shader_id: structural(role) for role in w.source_leaf(9).shaders}
    phases, seen = [], []

    class SyntheticIndependent:
        def verify(self, *, slot, actual_dxil, **role):
            seen.append((slot, role["entry_point"]))
            if actual_dxil != expected[slot]:
                raise ValueError("valid structure, wrong independent actual slot")
            return {"windows_dxil_sha256": r.sha(actual_dxil), "linux_dxil_sha256": r.sha(b"compiled"+actual_dxil),
                    "canonical_ir_sha256": r.sha(role["hlsl"].encode())}

    def sealed_pair():
        packages, output = {}, {}
        for flag, model in models.items():
            raw = w.wire.encode_package(model)
            output[r.EVIDENCE+f"arm-{flag}.nwp"] = raw
            packages[str(flag)] = {"writers": {str(row.shader_id): r.sha(row.blob) for row in model.shaders
                                               if row.shader_id in r.WRITERS}}
            output[r.EVIDENCE+f"arm-{flag}/indices.bin"] = struct.pack("<60I", *range(60))
            output[r.EVIDENCE+f"arm-{flag}/vertices.bin"] = b"".join(
                struct.pack("<8f", *row) for row in ((0,)*8,)*24 + tuple(w.box_rows(flag)))
        output[r.EVIDENCE+"pre-device.json"] = enc({"packages": packages})
        return output

    matched = r.replay_actual_pair(sealed_pair(), w, SyntheticIndependent(), phase=phases.append)
    assert tuple(sorted(map(int, matched["9"]))) == r.WRITERS
    assert [slot for slot, _ in seen] == list(r.WRITERS)*2
    assert phases == ["arm-9", "arm-11"]
    foreign = next(row.blob for row in models[11].shaders if row.shader_id == 601)
    models[11] = replace(models[11], shaders=tuple(replace(row, blob=foreign)
                         if row.shader_id == 604 else row for row in models[11].shaders))
    seen.clear()
    with pytest.raises(ValueError, match="wrong independent actual slot"):
        r.replay_actual_pair(sealed_pair(), w, SyntheticIndependent())
    assert [slot for slot, _ in seen] == list(r.WRITERS) + [601, 604]


def test_first_worker_cause_is_exclusive_and_attempt_bound(tmp_path):
    r.first_worker_cause(tmp_path, A, "arm-11", "wrong-actual-writer-proof", 600, lambda: 601)
    r.first_worker_cause(tmp_path, A, "arm-11", "wrong-replay-source-slot", 600, lambda: 602)
    assert r.bounded_private_record(tmp_path/"first.json") == {
        "artifact": A.artifact, "identity": A.context, "offset": 1, "phase": "arm-11",
        "cause": "wrong-actual-writer-proof",
    }


def synthetic_observation():
    same = {str(slot): {kind: "b"*64 for kind in (
        "windows_dxil_sha256", "linux_dxil_sha256", "canonical_ir_sha256")} for slot in r.WRITERS}
    return {"state": "observed", "matched_slots": 16, "original_sha256": "c"*64,
            "identity": A.context, "artifact": A.artifact, "proofs": {"9": same, "11": same},
            "arm_bytes": {str(flag): {"package_sha256": r.sha(str(flag).encode()),
                                      "capture_sha256": {name: r.sha((name+str(flag)).encode())
                                                         for name in r.CAPTURES}} for flag in r.FLAGS}}


def record_worker(observation, *, delay=0, block_marker=False):
    return f"""from pathlib import Path
import sys,time
sys.path.insert(0,{str(Path(__file__).resolve().parent)!r})
import neutral_rgt1_receive_linux as r
started=__OWNER_ZERO__
work_started=time.monotonic()-started
row={observation!r}
row['linux_worker']={{'started_offset': work_started,'replay_completed_offset': time.monotonic()-started}}
time.sleep({delay!r})
a=r.Attempt({A.head!r},{A.base!r},{A.tree!r},{A.workflow_id},{A.run},{A.number},{A.job},{A.artifact})
try:
 with r.worker_failure_boundary(Path.cwd(), a, lambda: 'seal', started, time.monotonic):
  if {block_marker!r}:
   Path('observed-complete.json').write_bytes(b'pre-existing marker')
  r.complete_observation(Path.cwd(), a, row, started+2, started=started, clock=time.monotonic)
except r.Rejected:
 raise SystemExit(7) from None
"""


@pytest.mark.skipif(sys.platform != "linux", reason="actual LinuxOwner process group model")
def test_real_owner_joins_all_sixteen_before_private_promotion(tmp_path):
    stock = exact_linux_owner()
    observation = synthetic_observation()
    owner, command, start, clock = own(stock, tmp_path, record_worker(observation))
    committed = []

    def promote(row, _):
        committed.append(enc({**row, "state": "verified"}))
        return r.sha(committed[-1])

    authority = r.owned_result(A, tmp_path, owner, command, promote, started=start, clock=clock)
    receipt = r.accept_completed_receipt(authority, committed[0], A)
    assert receipt["arm_bytes"] == observation["arm_bytes"]
    t = receipt["linux_timing"]
    assert t["owner_launch_requested_offset"] <= t["started_offset"] <= t["replay_completed_offset"]
    assert t["owner_launch_requested_offset"] <= t["owner_admitted_offset"] <= t["group_retired_offset"]
    assert t["replay_completed_offset"] <= t["observation_completed_offset"] <= t["group_retired_offset"]
    assert t["group_retired_offset"] <= t["owner_joined_offset"]
    assert t["owner_joined_offset"] < authority.committed_offset < authority.terminal_offset
    with pytest.raises(r.Rejected, match="no-parent-completion"):
        r.accept_completed_receipt(None, committed[0], A)
    broken = {**observation, "proofs": {"9": observation["proofs"]["9"], "11": {}}}
    (tmp_path/"observed.json").unlink()
    (tmp_path/"observed-complete.json").unlink()
    owner, command, start, clock = own(stock, tmp_path, record_worker(broken))
    with pytest.raises(r.DetachedFailure, match="owned-seal") as rejected:
        r.owned_result(A, tmp_path, owner, command, promote, started=start, clock=clock)
    assert rejected.value.failure["first"]["cause"] == "wrong-detached-proof-roster"
    assert len(committed) == 1


def test_later_worker_record_cannot_rewrite_parent_first_cause(tmp_path):
    from types import SimpleNamespace

    when = iter((20.1, 20.15, 20.2, 20.3, 20.4, 20.5, 20.6))
    clock = lambda: next(when)

    def run(*_, **kwargs):
        print("START CI neutral fixture work=1.0s", flush=True)
        kwargs["check"]()
        print("FAIL CI Linux owner: neutral fixture: command exited 7", flush=True)
        r.first_worker_cause(tmp_path, A, "arm-11", "wrong-actual-writer-proof", 20, clock)
        print("RETIRED CI neutral fixture after fault", flush=True)
        raise RuntimeError("sensitive raw cleanup text outside closed vocabulary")

    owner = SimpleNamespace(run=run, work_end=21, hard_end=22)
    with pytest.raises(r.DetachedFailure, match="owned-owner-exit") as rejected:
        r.owned_result(A, tmp_path, owner, SimpleNamespace(name="neutral fixture"),
                       lambda *_: pytest.fail("cannot promote later failure"), started=20, clock=clock)
    assert rejected.value.failure["first"] == rejected.value.failure["owner"]
    assert rejected.value.failure["retirement_confirmed"] and "sensitive" not in str(rejected.value.failure)


@pytest.mark.skipif(sys.platform != "linux", reason="actual LinuxOwner process group model")
def test_late_actual_replace_with_failed_unlink_has_no_parent_authority(tmp_path, monkeypatch):
    from types import SimpleNamespace

    observed = tmp_path/"observation"
    observed.mkdir()
    private = tmp_path/"controller"
    private.mkdir()
    leaked = tmp_path/"unqualified.json"
    stock = exact_linux_owner()
    owner, command, start, clock = own(stock, observed, record_worker(synthetic_observation()))
    clean = Path.unlink

    def refuse(path, *args, **kwargs):
        if path == leaked:
            raise PermissionError("injected unlink failure")
        return clean(path, *args, **kwargs)

    class Deadline:
        def __init__(self, _stop, _detail):
            pass

        def remaining(self, label):
            if label == "complete detached receipt":
                assert leaked.is_file()  # os.replace genuinely ran.
                raise TimeoutError("injected late actual replacement")

    def stage(path, record, _deadline):
        raw = enc(record)
        path.write_bytes(raw)
        return r.sha(raw)

    guard = SimpleNamespace(Deadline=Deadline, seal=stage)
    monkeypatch.setattr(Path, "unlink", refuse)
    with pytest.raises(r.DetachedFailure, match="owned-seal"):
        authority = r.owned_result(A, observed, owner, command,
                                   lambda row, stop: r.seal_detached_attempt(row, stop, guard, private, leaked),
                                   started=start, clock=clock)
    assert "authority" not in locals()
    raw = leaked.read_bytes()
    assert r.object_json(raw)["state"] == "verified"
    with pytest.raises(r.Rejected, match="no-parent-completion"):
        r.accept_completed_receipt(None, raw, A)


def setup_packet(newline, *, profile="Debug", declared_path=None, declared_version="1.8.2407",
                 banner=None, generated="2026-12-17T05:00:06.1234567Z"):
    begin = datetime(2026, 12, 17, 5, 0, 5, tzinfo=timezone.utc)
    end = datetime(2026, 12, 17, 5, 0, 12, tzinfo=timezone.utc)
    root = r"C:\runner\toolbin"
    dxc = root + r"\dxc.exe"
    active = {k: {"path": root + "\\" + n, "sha256": "e"*64}
              for k, n in (("dxc", "dxc.exe"), ("dxcompiler.dll", "dxcompiler.dll"),
                           ("dxil.dll", "dxil.dll"), ("reader", "nodewerk-studio-preview.exe"),
                           ("nw02", "nw_graph_cli.exe"))}
    rules = enc({"dxc": {"1.8.2407": {"reported_banner": "dxcompiler.dll: 1.8 - 1.8.2407.7"}}})
    bootstrap = b"\xef\xbb\xbf" + enc({
        "schema_version": "1", "source_commit": A.head,
        "generated_at_utc": generated,
        "tools": {"DXC": {"expected_version": declared_version, "executable": declared_path or dxc}},
    })
    tools = enc({"bootstrap_sha256": r.sha(bootstrap), "identity_rules_sha256": r.sha(rules),
                 "dxc_banner": banner or "dxcompiler.dll: 1.8 - 1.8.2407.7 (416fab6b5); dxil.dll: 1.8(101.8.2407.12)",
                 "files": {"dxc.exe": active["dxc"], "dxcompiler.dll": active["dxcompiler.dll"],
                           "dxil.dll": active["dxil.dll"],
                           "clang-cl.exe": {"path": root+r"\clang-cl.exe", "sha256": "a"*64}}})
    files = {
        "bootstrap-provenance.json": bootstrap, "toolchain.json": tools,
        "source-files.json": enc({"tools/source.py": "d"*64}), "source-objects.json": enc({"tools/source.py": "b"*40}),
        "reader-CMakeCache.txt": (newline.join((f"CMAKE_BUILD_TYPE:STRING={profile}", "NW_BUILD_PROFILE:STRING=dev",
                                               "NW_ENABLE_DLSS:BOOL=OFF"))+newline).encode(),
        "reader-CMakeCXXCompiler.cmake": (f'set(CMAKE_CXX_COMPILER "{root}\\clang-cl.exe")' + newline).encode(),
    }
    bound = {"identity": {**A.context, "selector": r.SELECTOR}, "setup_seconds_limit": 480,
             "setup_seconds": 31, "slots": 2, "tools": active,
             "runtime_headers": {name: "c"*64 for name in ("compute_fixture_dxil.h", "display_fixture_dxil.h")}}
    for filename, key in (("bootstrap-provenance.json", "bootstrap_sha256"), ("toolchain.json", "toolchain_sha256"),
                          ("source-files.json", "source_files_sha256")):
        bound[key] = r.sha(files[filename])
    files["setup.json"] = enc(bound)
    roster = {"tools/source.py": r.GitLeaf("tools/source.py", "100644", "b"*40, 3)}
    return {r.EVIDENCE+"reader/"+name: data for name, data in files.items()}, roster, A, rules, (begin, end)


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_windows_profile_text_both_newlines_and_wrong_profile(newline):
    args = setup_packet(newline)
    raw = args[0][r.EVIDENCE+"reader/reader-CMakeCache.txt"]
    assert newline.encode() in raw
    assert r.verify_reader_setup(*args)["dxc"] == "e"*64
    assert args[0][r.EVIDENCE+"reader/reader-CMakeCache.txt"] == raw
    with pytest.raises(r.Rejected, match="wrong-reader-profile"):
        r.verify_reader_setup(*setup_packet(newline, profile="Release"))


@pytest.mark.parametrize("receipt_kind", ["fresh", "missing-m3", "stale-helper-source", "stale-attempt"])
def test_exact_731_member_reader_inventory_rejects_pre_m3_receipts(receipt_kind):
    # Only names/objects are exercised; no Windows build or executable is
    # available here. The ordinary exact-tree join, not a constant count,
    # rejects both a missing new input and an old helper at the same count.
    members, _, attempt, rules, window = setup_packet("\r\n")
    prefix = r.EVIDENCE + "reader/"
    expected = {f"tools/synthetic_{i:03d}.py": "b"*40 for i in range(729)}
    native = "src/graph/nw_graph.cpp"
    m3 = "tools/nw06_work_chain15.py"
    expected.update({
        native: "3731c6c0d5a819854154abf51910753e2fff70f5",
        m3: "de4ed3a1b48cca7bdb996938413d36023c97ba19",
    })
    roster = {path: r.GitLeaf(path, "100644", oid, 1) for path, oid in expected.items()}
    reported = dict(expected)
    bound = r.object_json(members[prefix+"setup.json"])
    if receipt_kind == "missing-m3":
        del reported[m3]
    elif receipt_kind == "stale-helper-source":
        reported[native] = "c2860137bdaee4eaba8fa10eba39cfcdb7155cdc"
    elif receipt_kind == "stale-attempt":
        bound["identity"]["source_sha"] = "9"*40
    # This deliberately invented value is a receipt projection, never a
    # promoted digest. No previously observed or known Windows helper SHA.
    dummy = "f"*64
    bound["tools"]["nw02"]["sha256"] = dummy
    members[prefix+"source-objects.json"] = enc(reported)
    members[prefix+"source-files.json"] = enc({path: "d"*64 for path in reported})
    bound["source_files_sha256"] = r.sha(members[prefix+"source-files.json"])
    members[prefix+"setup.json"] = enc(bound)
    assert len(roster) == 731
    if receipt_kind == "fresh":
        assert r.verify_reader_setup(members, roster, attempt, rules, window)["nw02"] == dummy
    else:
        reason = ("wrong-reader-setup-identity" if receipt_kind == "stale-attempt"
                  else "wrong-reader-source-closure")
        with pytest.raises(r.Rejected, match=reason):
            r.verify_reader_setup(members, roster, attempt, rules, window)


@pytest.mark.parametrize(("change", "reason"), [
    ({"declared_path": r"C:\stale\dxc.exe"}, "wrong-declared-dxc-executable"),
    ({"declared_version": "1.9.0"}, "wrong-declared-dxc-version"),
    ({"banner": "dxcompiler.dll: 1.8 - 1.8.2407.7 (416fab6b5); wrong validator"}, "wrong-windows-dxc-banner"),
])
def test_sealed_wrong_bootstrap_tool_decl_or_active_banner(change, reason):
    with pytest.raises(r.Rejected, match=reason):
        r.verify_reader_setup(*setup_packet("\r\n", **change))


def test_windows_api_must_observe_the_exact_stock_bootstrap():
    run, job, row, now = provider(make_zip(packet()))
    job["steps"] = [step for step in job["steps"] if step["name"] != r.BOOTSTRAP_STEP]
    with pytest.raises(r.Rejected, match="missing-passed-windows-step"):
        r.bind_original(A, run, job, row, now=now)


def test_linux_receipt_rejects_wrong_independent_chronology():
    from types import SimpleNamespace
    tape = SimpleNamespace(launch_requested=101, admitted=102, retired=104, first=None)
    def check(start, replay, observation, joined=105):
        return r.linux_owner_timing({"linux_worker": {"started_offset": start,
                                                     "replay_completed_offset": replay}},
                                   observation, tape, started=100, joined=joined,
                                   work_end=280, hard_end=300)
    assert check(2, 2.5, 3)["group_retired_offset"] == 4
    for start, replay, observation, joined in (
        (0, 2, 3, 105), (2, 5, 3, 105), (3, 2, 3, 105), (2, 3, 5, 106),
        (2, 3, 4, 103), (2, 3, 4, 280),
    ):
        with pytest.raises(r.Rejected, match="wrong-linux-owner-chronology"):
            check(start, replay, observation, joined)


def closed_failure_fixture(case):
    """Runs inside the owned test worker; fake only the tool process responses."""
    from types import SimpleNamespace

    if case == "reader-setup":
        members, *other = setup_packet("\r\n")
        key = r.EVIDENCE + "reader/setup.json"
        obj = json.loads(members[key])
        obj["setup_seconds"] = 999
        members[key] = enc(obj)
        r.verify_reader_setup(members, *other)
    if case == "bootstrap-clock":
        r.verify_reader_setup(*setup_packet("\r\n", generated="2026-12-17T06:00:06Z"))
    if case in ("validator", "program"):
        import raster_shader_verify as stock_replay

        stock_replay.layout = lambda raw, target: ((), "shape")
        stock_replay.program = lambda dump, platform, digest, **role: dump

        class RecordedTools:
            work = Path.cwd()
            validator = Path("/never-run/validate-dxil")
            dxc = Path("/never-run/dxc")
            compile_count = checked_slots = 0

            def _setup(self):
                pass

            def _run(self, args):
                def stub(argv):
                    if argv[0] == self.validator:
                        if case == "validator":
                            raise ValueError("raw validator output is not publishable")
                        return b""
                    if "-dumpbin" in argv:
                        return argv[-1].read_bytes()
                    assert argv[0] == self.dxc and "-Fo" in argv
                    (self.work/argv[argv.index("-Fo")+1]).write_bytes(b"linux code")
                    return b""
                return r.replay_tool_call(stub, args, validator=self.validator)

        program = SimpleNamespace(hlsl="uint witness;", entry_point="RetainedV12ProceduralGeometryTableCS",
                                  target="cs_6_0", thread_group=(64, 1, 1), family="compute.nw06.retained_init.v12")
        r.verify_stock_shader(stock_replay.RasterShaderReplay(RecordedTools()), slot=604,
                              blob=b"different Windows code", program=program)
    pytest.fail("fixture must not return")


@pytest.fixture
def stock_verifier_paths(monkeypatch):
    # A focused selection must not depend on imports from earlier tests.
    tools = Path(__file__).resolve().parents[2] / "tools"
    monkeypatch.syspath_prepend(str(tools))
    monkeypatch.syspath_prepend(str(tools / "ci"))


@pytest.mark.usefixtures("stock_verifier_paths")
@pytest.mark.skipif(sys.platform != "linux", reason="actual LinuxOwner process group model")
@pytest.mark.parametrize(("case", "phase", "cause"), [
    ("reader-setup", "reader", "wrong-reader-setup-identity"),
    ("bootstrap-clock", "reader", "wrong-bootstrap-clock"),
    ("validator", "arm-11", "native-validator-rejected"),
    ("program", "arm-11", "independent-program-mismatch"),
])
def test_real_failure_mapping_through_owned_channel(tmp_path, case, phase, cause):
    stock = exact_linux_owner()
    paths = [p for p in sys.path if p and Path(p).is_absolute()]
    code = f"""import sys,time
from pathlib import Path
sys.path[:0]= {paths!r}
import neutral_rgt1_receive_linux_portable as fixture
time.sleep(.08)  # The owner confirms process admission before the injected worker fault.
try:
 with fixture.r.worker_failure_boundary(Path.cwd(), fixture.A, lambda: {phase!r},
                                        __OWNER_ZERO__, time.monotonic):
  fixture.closed_failure_fixture({case!r})
except fixture.r.Rejected:
 raise SystemExit(7) from None
"""
    owner, command, start, clock = own(stock, tmp_path, code)
    with pytest.raises(r.DetachedFailure) as err:
        r.owned_result(A, tmp_path, owner, command, lambda *_: pytest.fail("no promotion"),
                       started=start, clock=clock)
    failure = err.value.failure
    assert failure["first"]["phase"] == phase and failure["first"]["cause"] == cause
    assert failure["first"]["offset"] < failure["owner"]["offset"]
    assert "raw validator output" not in str(failure)


@pytest.mark.parametrize("owner_event", [False, True])
def test_same_attempt_preadmission_worker_file_cannot_win(tmp_path, owner_event):
    from types import SimpleNamespace

    r.first_worker_cause(tmp_path, A, "reader", "wrong-bootstrap-clock", 10, lambda: 10.1)
    ticks = iter((10.2, 10.25, 10.3, 10.4))

    def run(*_, **kwargs):
        if owner_event:
            print("START CI neutral fixture work=0.8s", flush=True)
            kwargs["check"]()
        print("FAIL CI Linux owner: Linux verification deadline before admission", flush=True)
        raise RuntimeError("nothing admitted")

    owner = SimpleNamespace(run=run, work_end=11, hard_end=12)
    with pytest.raises(r.DetachedFailure) as err:
        r.owned_result(A, tmp_path, owner, SimpleNamespace(name="neutral fixture"),
                       lambda *_: pytest.fail("no promotion"), started=10, clock=lambda: next(ticks))
    assert err.value.failure["first"] == err.value.failure["owner"]
    assert err.value.failure["first"]["cause"] == "time-bound"


@pytest.mark.skipif(sys.platform != "linux", reason="actual LinuxOwner process group model")
def test_owner_separates_replay_from_delayed_or_failed_observation(tmp_path):
    stock = exact_linux_owner()
    observation = synthetic_observation()
    own_path = tmp_path/"complete"
    own_path.mkdir()
    owner, command, start, clock = own(stock, own_path, record_worker(observation, delay=.12))
    events = []
    def promote(row, _):
        events.append(row)
        return r.sha(enc({**row, "state": "verified"}))

    r.owned_result(A, own_path, owner, command, promote, started=start, clock=clock)
    measured = events[0]["linux_timing"]
    assert measured["observation_completed_offset"] - measured["replay_completed_offset"] >= .1
    assert measured["observation_completed_offset"] <= measured["group_retired_offset"]
    fault_path = tmp_path/"incomplete"
    fault_path.mkdir()
    owner, command, start, clock = own(stock, fault_path, record_worker(observation, delay=.08, block_marker=True))
    with pytest.raises(r.DetachedFailure, match="owned-seal") as failed:
        r.owned_result(A, fault_path, owner, command, promote, started=start, clock=clock)
    assert failed.value.failure["first"]["cause"] == "io" and len(events) == 1
    assert (fault_path/"observed.json").is_file()


@pytest.mark.usefixtures("stock_verifier_paths")
@pytest.mark.skipif(sys.platform != "linux", reason="stock Linux verifier wrapper")
def test_stock_validator_spawn_failure_and_controlled_process_rejection(tmp_path, monkeypatch):
    from time import monotonic
    from types import SimpleNamespace
    import subprocess
    import solid_surface_shader_verify as stock

    exact = Path(stock.__file__).read_bytes()
    from hashlib import sha1
    assert sha1(b"blob " + str(len(exact)).encode() + b"\0" + exact).hexdigest() == (
        "24a147d916e5142f59b971233c588f057b422785")
    capped = stock.SolidSurfaceReplay(archive=tmp_path/"unused", expires=monotonic()+4)
    capped.root, capped.work = tmp_path, tmp_path
    pinned_test_process = Path(sys.executable)
    argv = [pinned_test_process, "-I", "-S", "-B", "-c", "raise SystemExit(7)"]

    def unavailable(*_, **__):
        raise PermissionError("private failing tool location")

    with monkeypatch.context() as injected:
        injected.setattr(stock, "subprocess", SimpleNamespace(Popen=unavailable, DEVNULL=subprocess.DEVNULL,
                          TimeoutExpired=subprocess.TimeoutExpired))
        with pytest.raises(r.Rejected, match="native-validator-io") as error:
            r.replay_tool_call(capped._run, argv, validator=pinned_test_process)
        assert "private failing tool" not in str(error.value)
    # Actual stock _run starts only this bounded controlled Python substitute,
    # not the real compiler/validator. Its observed nonzero exit is rejection.
    with pytest.raises(r.Rejected, match="native-validator-rejected"):
        r.replay_tool_call(capped._run, argv, validator=pinned_test_process)


@pytest.mark.skipif(sys.platform != "linux", reason="exact stock LinuxOwner lifecycle")
@pytest.mark.parametrize("launch_error", ["private spawn details", "neutral fixture: command exited 7",
                                         "chained-lookalike"])
def test_stock_owner_launch_error_beats_record_written_during_popen(tmp_path, monkeypatch, launch_error):
    from types import SimpleNamespace
    import subprocess

    stock = exact_linux_owner()
    owner, command, start, clock = own(stock, tmp_path, "raise AssertionError('not launched')")
    fake_records = []

    def fail_after_start(*_, **__):
        # Real LinuxOwner has emitted START before invoking this Popen stub.
        # No process was admitted; a same-attempt file is not launch evidence.
        r.first_worker_cause(tmp_path, A, "reader", "wrong-bootstrap-clock", start, clock)
        fake_records.append(r.bounded_private_record(tmp_path/"first.json"))
        if launch_error == "chained-lookalike":
            try:
                raise RuntimeError("neutral fixture: command exited 7")
            except RuntimeError as lookalike:
                raise PermissionError("neutral fixture: command exited 7") from lookalike
        raise PermissionError(launch_error)

    monkeypatch.setattr(stock, "subprocess", SimpleNamespace(Popen=fail_after_start, DEVNULL=subprocess.DEVNULL))
    with pytest.raises(r.DetachedFailure) as err:
        r.owned_result(A, tmp_path, owner, command, lambda *_: pytest.fail("no promotion"),
                       started=start, clock=clock)
    observed = err.value.failure
    assert len(fake_records) == 1 and fake_records[0]["offset"] < observed["owner"]["offset"]
    assert observed["first"] == observed["owner"]
    assert observed["owner"]["cause"] == "owner-admission" and not observed["retirement_confirmed"]
    assert "private spawn details" not in str(observed)


@pytest.mark.skipif(sys.platform != "linux", reason="exact stock LinuxOwner active table")
@pytest.mark.parametrize("restore_fails", [False, True])
def test_real_immediate_exit_keeps_worker_record_before_first_live_check(tmp_path, monkeypatch, restore_fails):
    import ctypes
    import errno
    import subprocess
    from types import SimpleNamespace

    stock = exact_linux_owner()
    code = f"""import sys,time
from pathlib import Path
sys.path.insert(0, {str(Path(__file__).resolve().parent)!r})
import neutral_rgt1_receive_linux as r
a=r.Attempt({A.head!r},{A.base!r},{A.tree!r},{A.workflow_id},{A.run},{A.number},{A.job},{A.artifact})
try:
 with r.worker_failure_boundary(Path.cwd(), a, lambda: 'arm-11',
                                __OWNER_ZERO__, time.monotonic):
  raise r.Rejected("independent-program-mismatch")
except r.Rejected:
 raise SystemExit(7) from None
"""
    owner, command, start, clock = own(stock, tmp_path, code)
    launched, checked_live, set_subreaper = [], [], []
    real_check = r.OwnerTrace.check_live
    libc = ctypes.CDLL(None, use_errno=True)

    def prctl(operation, argument, *remaining):
        if operation == 36:
            set_subreaper.append(argument)
        result = libc.prctl(operation, argument, *remaining)
        if restore_fails and operation == 36 and len(set_subreaper) == 2:
            # Restore the real test parent's state, then surface the failure
            # through the untouched stock generator and exception chaining.
            assert result == 0
            ctypes.set_errno(errno.EIO)
            return -1
        return result

    monkeypatch.setattr(stock, "ctypes", SimpleNamespace(
        CDLL=lambda *args, **kwargs: SimpleNamespace(prctl=prctl),
        c_int=ctypes.c_int, byref=ctypes.byref, get_errno=ctypes.get_errno))

    def watch_check(tape):
        if tape.launch_requested is not None:
            checked_live.append(clock())
        return real_check(tape)

    def launched_but_already_exited(*args, **kwargs):
        child = subprocess.Popen(*args, **kwargs)
        try:
            # Synchronize the parent on the actual short child's exit before
            # returning from the launch hook. No sleeps or fake poll result.
            assert child.wait(timeout=1.5) == 7
            launched.append(child.pid)
            return child
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=1)

    monkeypatch.setattr(r.OwnerTrace, "check_live", watch_check)
    monkeypatch.setattr(stock, "subprocess",
                        SimpleNamespace(Popen=launched_but_already_exited, DEVNULL=subprocess.DEVNULL))
    with pytest.raises(r.DetachedFailure, match="owned-arm-11") as err:
        r.owned_result(A, tmp_path, owner, command, lambda *_: pytest.fail("no promotion"),
                       started=start, clock=clock)
    evidence = err.value.failure
    assert len(launched) == 1 and checked_live == []
    assert evidence["retirement_confirmed"]
    assert evidence["first"]["cause"] == "independent-program-mismatch"
    assert evidence["owner"]["cause"] == "owner-exit"
    assert evidence["cleanup_failure"] == ("subreaper-restore" if restore_fails else None)
    assert len(set_subreaper) == 2
    assert 0 < evidence["first"]["offset"] < evidence["owner"]["offset"]


class RehearsalClock:
    def __init__(self):
        self.base = datetime(2026, 12, 17, 5, 1, tzinfo=timezone.utc).timestamp()
        self.elapsed = self.drift = 0
        self.error = .05
        self.armed = []

    def arm_expiry(self, signal, callback):
        self.armed.append((signal, callback))

    def advance_to(self, elapsed):
        self.elapsed = elapsed
        due = [(timer, callback) for timer, callback in self.armed
               if timer.monotonic_deadline <= self().monotonic]
        for timer, callback in due:
            self.armed.remove((timer, callback))
            callback(timer)

    def __call__(self):
        return r.ClockReading(1000+self.elapsed, self.base+self.elapsed+self.drift, self.error)

    def host(self, *, offset=.3, error=.05):
        return r.ClockReading(9000+self.elapsed, self.base+self.elapsed+offset, error)


# Literal fixture authority, independent of the receiver's phase projections.
LOG_PHASES = (
    "typed INIT source, compile and actual writer closure",
    "actual authoring byte handoff without device",
    "renderer16 INIT arm 9",
    "renderer16 INIT arm 11",
)


def producer_transcript(attempt, *, selector=None, auth_ms=None, late=False, phases=None):
    origin = datetime(2026, 12, 17, 5, tzinfo=timezone.utc)
    entries = [(10.1, r.FOCUSED_GROUP), (10.15, "env:"),
               (10.16, "  FOCUSED_TESTS_JSON: " + json.dumps([r.SELECTOR] if selector is None else selector)),
               (10.17, "  NW_CI_CONTEXT: " + json.dumps({k: v for k, v in attempt.context.items()
                                                       if k not in {"tree", "event"}})),
               (10.18, "  NW_CI_FOCUSED_STARTED_MS: " + str(
                   auth_ms if auth_ms is not None else int((origin.timestamp()+1)*1000))),
               (10.2, "##[endgroup]")]
    if phases is None:
        phases = tuple((10.35+i*.6, 10.55+i*.6 if not late or i != 3 else 681, reported)
                       for i, reported in enumerate(("99.900", "14.900", "59.900", "59.900")))
    for name, (start, end, reported) in zip(LOG_PHASES, phases, strict=True):
        entries += [(start, f"START {name} remaining={reported}s"),
                    (end, f"END {name} process-tree and output retired")]
    log = "".join((origin+timedelta(seconds=when)).isoformat().replace("+00:00", "Z")+" "+line+"\r\n"
                  for when, line in entries).encode()
    return {"body": log, "job": attempt.job, "run": attempt.run, "attempt": attempt.number}


def acquisition_fixture(Clock=RehearsalClock, *, selector_case="reviewed", workflow_case="reviewed",
                        timing_source_case=None, phases=None):
    leaves = tuple(r.GitLeaf(p, "100644",
                             r.PRE_REFERENCE_WORKFLOW_BLOB if p == r.WORKFLOW and workflow_case == "reviewed"
                             else r.git_object(b"blob", p.encode()), len(p))
                   for p in (r.WORKFLOW, r.BOOTSTRAP_ACTION, r.BOOTSTRAP_SOURCE))
    # Build the miniature Git tree independently using literal expected names.
    w, a, b = leaves
    tree = lambda entries: r.git_object(b"tree", b"".join(
        mode+b" "+name+b"\0"+bytes.fromhex(sha) for mode, name, sha in entries))
    workflows = tree(((b"100644", b"pr-focused-tests.yml", w.oid),))
    windows_action = tree(((b"100644", b"action.yml", a.oid),))
    actions = tree(((b"40000", b"windows-build", windows_action),))
    github = tree(((b"40000", b"actions", actions), (b"40000", b"workflows", workflows)))
    nw01 = tree(((b"100644", b"bootstrap-windows.ps1", b.oid),))
    tools = tree(((b"40000", b"nw01", nw01),))
    main_rows = ((b"40000", b".github", github), (b"40000", b"tools", tools))
    main_tree = tree(main_rows)
    windows = r.GitLeaf("tools/ci/pr_focused/neutral_rgt1_init_windows.py", "100644",
                        "713bbf9a1e80607cc3dedf263ab4fd28c035b85e", 23367)
    owner = r.GitLeaf("tools/ci/bounded_build.py", "100644",
                      "1bd79e407782c9b113129157469d36adf409e1f7", 23886)
    if timing_source_case == "windows-replaced":
        windows = replace(windows, oid="e"*40)
    elif timing_source_case == "owner-replaced":
        owner = replace(owner, oid="e"*40)
    timing_sources = (owner,) if timing_source_case == "windows-absent" else (owner, windows)
    ci = [(b"100644", b"bounded_build.py", owner.oid)]
    if windows in timing_sources:
        ci.append((b"40000", b"pr_focused", tree((
            (b"100644", b"neutral_rgt1_init_windows.py", windows.oid),))))
    head_tools = tree(((b"40000", b"ci", tree(ci)), (b"40000", b"nw01", nw01)))
    head_rows = (main_rows[0], (b"40000", b"tools", head_tools))
    head_leaves = (*leaves, *timing_sources)
    if selector_case != "absent":
        claimed = r.SELECTOR_GIT_BLOB if selector_case == "reviewed" else "a"*40
        path = tree(((b"100644", b"nw299_rgt1_init_windows.py", claimed),))
        tests = tree(((b"40000", b"pr_focused", path),))
        head_rows = (head_rows[0], (b"40000", b"tests", tests), head_rows[1])
        head_leaves = (*head_leaves, r.GitLeaf(r.SELECTOR_FILE, "100644", claimed, 627))
    root = tree(head_rows)
    attempt = replace(A, tree=root)
    clock = Clock()
    run, job, row, now = provider(make_zip(packet()))
    if phases is not None:
        # Extend the synthetic provider's selected job window, not the
        # approved admission caps; the clock still follows artifact creation.
        origin = datetime(2026, 12, 17, 5, tzinfo=timezone.utc)
        utc = lambda seconds: (origin+timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z")
        job["steps"][2]["completed_at"] = utc(689)
        job["steps"][3].update(started_at=utc(690), completed_at=utc(691))
        job["steps"][4].update(started_at=utc(692), completed_at=utc(694))
        row["created_at"] = utc(693)
        clock.base = origin.timestamp()+700
    pull = {"number": r.PR, "state": "open",
            "head": {"sha": A.head, "ref": r.REF.removeprefix("refs/heads/"),
                     "repo": {"full_name": r.REPOSITORY}},
            "base": {"sha": A.base, "ref": "main"}}
    meta = {"pull": pull, "current_main": A.base, "head_commit": {"sha": A.head, "tree": root},
            "base_commit": {"sha": A.base, "tree": main_tree}, "head_leaves": head_leaves, "base_leaves": leaves,
            "run": run, "job": job, "artifact": row, "producer_log": producer_transcript(attempt, phases=phases),
            "source_archive_size": 1234, "source_archive_sha256": "d"*64}
    ref = r.OriginalReference(A.artifact, row["size_in_bytes"], row["digest"][7:],
                              clock.base+600, object())
    return r.Acquisitions(attempt, clock, clock.arm_expiry), clock, meta, ref


def close_fixture(gate, clock, meta, ref):
    first = gate.next_effect()
    assert first.kind == "authenticated-metadata"
    assert ("producer-job-log", A.job) in first.reads()
    assert gate.next_effect() is None
    assert gate.complete(first, meta)
    second = gate.next_effect()
    assert second.reads() == (("original-artifact-reference", A.artifact),)
    assert gate.complete(second, ref)
    final = gate.next_effect()
    assert final.reads() == (("open-pr", 299), ("main-ref", "main"))
    clock.elapsed += 1
    assert gate.complete(final, {"pull": meta["pull"], "current_main": A.base})
    assert gate.state == "ACCEPTED"


def test_two_phase_rehearsal_charges_acquisition_then_refuses_worker_launch():
    gate, clock, meta, ref = acquisition_fixture()
    clock.elapsed = 12
    close_fixture(gate, clock, meta, ref)
    host = clock.host()
    budget = gate.consume_rehearsal(host, minimum_work=150)
    assert budget.rehearsal and budget.work_end-host.monotonic == pytest.approx(166.6, abs=.00001)
    assert budget.hard_end-budget.work_end == pytest.approx(20)
    assert r.hex_id(budget.handoff_sha256, 64) and gate.state == "CONSUMED"
    assert gate.consume_rehearsal(host, minimum_work=150) is None
    with pytest.raises(r.Rejected, match="no-admitted-deadline-controlled-transport"):
        gate.launch()
    called = []
    with pytest.raises(r.Rejected, match="no-admitted-deadline-controlled-transport"):
        r.run_detached(gate.attempt, None, None, lambda *_: called.append(True), None,
                       clock=clock, handoff=budget)
    assert not called and "<private>" in repr(ref)


def test_atomic_single_use_on_two_concurrent_consumers():
    from concurrent.futures import ThreadPoolExecutor

    gate, clock, meta, ref = acquisition_fixture()
    close_fixture(gate, clock, meta, ref)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: gate.consume_rehearsal(clock.host(), minimum_work=150), range(2)))
    assert sum(row is not None for row in results) == 1 and gate.state == "CONSUMED"


@pytest.mark.parametrize("failed", [False, True])
@pytest.mark.parametrize("late", [30, 31])
def test_late_readonly_callback_is_terminal_without_inspecting_response(failed, late):
    gate, clock, _, _ = acquisition_fixture()
    request = gate.next_effect()
    clock.elapsed = late
    assert not gate.complete(request, object(), failed=failed)
    assert gate.state == "TERMINAL" and gate.terminal_cause == "acquisition-deadline"
    assert gate.next_effect() is None and gate.consume_rehearsal(clock.host(), minimum_work=150) is None


def test_app_failure_and_unknown_or_duplicate_callback_cannot_reopen():
    gate, _, meta, _ = acquisition_fixture()
    request = gate.next_effect()
    assert not gate.complete(request, failed=True)
    assert gate.terminal_cause == "acquisition-app-failed"
    assert not gate.complete(request, meta) and gate.next_effect() is None

    gate, _, meta, ref = acquisition_fixture()
    first = gate.next_effect()
    assert gate.complete(first, meta)
    current = gate.next_effect()
    assert not gate.complete(replace(current), ref)
    assert gate.terminal_cause == "foreign-or-duplicate-acquisition"
    assert not gate.complete(current, ref)

    gate, _, meta, ref = acquisition_fixture()
    first = gate.next_effect()
    assert gate.complete(first, meta)
    gate.next_effect()
    assert not gate.complete(first, ref) and gate.next_effect() is None


@pytest.mark.parametrize("field,value", [
    ("artifact", A.artifact+1), ("digest", "0"*64), ("size", 1), ("valid_until_utc", 1),
])
def test_foreign_or_expired_original_reference_cannot_issue_fresh_handoff(field, value):
    gate, _, meta, ref = acquisition_fixture()
    assert gate.complete(gate.next_effect(), meta)
    assert not gate.complete(gate.next_effect(), replace(ref, **{field: value}))
    assert gate.terminal_cause == "wrong-or-expired-original-reference"
    assert gate.next_effect() is None


def test_cross_attempt_provider_and_head_move_reject_acquisition():
    gate, _, meta, _ = acquisition_fixture()
    meta["run"]["run_attempt"] = A.number+1
    assert not gate.complete(gate.next_effect(), meta)
    assert gate.terminal_cause == "foreign-run-attempt"
    gate, _, meta, ref = acquisition_fixture()
    assert gate.complete(gate.next_effect(), meta)
    assert gate.complete(gate.next_effect(), ref)
    assert not gate.complete(gate.next_effect(), {"pull": meta["pull"], "current_main": "a"*40})
    assert gate.terminal_cause == "stale-or-foreign-candidate"


@pytest.mark.parametrize(("scenario", "reason"), [
    ("rollback", "acquisition-clock-discontinuity"),
    ("drift", "acquisition-clock-discontinuity"),
    ("host-before", "host-before-acquisition-close"),
    ("host-expired", "expired-acquisition-handoff"),
    ("short-budget", "insufficient-owned-work-budget"),
])
def test_conservative_clock_and_budget_admission(scenario, reason):
    gate, clock, meta, ref = acquisition_fixture()
    clock.elapsed = 21
    close_fixture(gate, clock, meta, ref)
    host, minimum = clock.host(), 150
    if scenario == "rollback":
        clock.elapsed = 1
    if scenario == "drift":
        clock.drift = 2
    if scenario == "host-before":
        host = clock.host(offset=-.2)
    if scenario == "host-expired":
        host = clock.host(offset=9)
    if scenario == "short-budget":
        minimum = 170
    assert gate.consume_rehearsal(host, minimum_work=minimum) is None
    assert gate.state == "TERMINAL" and gate.terminal_cause == reason


def test_opaque_reference_expiry_cannot_gain_work_and_bad_roster_cannot_block():
    gate, clock, meta, ref = acquisition_fixture()
    ref = replace(ref, valid_until_utc=clock.base+60)
    close_fixture(gate, clock, meta, ref)
    assert gate.consume_rehearsal(clock.host(), minimum_work=80) is None
    assert gate.terminal_cause == "insufficient-owned-work-budget"

    gate, _, meta, _ = acquisition_fixture()
    def not_an_admitted_roster():
        pytest.fail("unbounded iterator must not be traversed")
        yield
    meta["head_leaves"] = not_an_admitted_roster()
    assert not gate.complete(gate.next_effect(), meta)
    assert gate.terminal_cause == "wrong-acquired-tree-bound"


def test_blocked_platform_bridge_before_and_after_acquisition_has_no_effects():
    gate, clock, meta, ref = acquisition_fixture()
    request = gate.next_effect()
    gate.abandon("acquisition-timeout")
    assert not gate.complete(request, meta)
    assert gate.terminal_cause == "acquisition-timeout" and gate.next_effect() is None
    assert gate.consume_rehearsal(clock.host(), minimum_work=150) is None

    gate, clock, meta, ref = acquisition_fixture()
    close_fixture(gate, clock, meta, ref)
    with pytest.raises(r.Rejected, match="no-admitted-deadline-controlled-transport"):
        gate.launch()
    assert gate.state == "TERMINAL" and gate.consume_rehearsal(clock.host(), minimum_work=150) is None


@pytest.mark.parametrize("selector_case", ["absent", "different"])
def test_never_request_original_without_exact_reviewed_source_selector(selector_case):
    gate, _, meta, _ = acquisition_fixture(selector_case=selector_case)
    assert not gate.complete(gate.next_effect(), meta)
    assert gate.terminal_cause == "missing-reviewed-source-selector" and gate.next_effect() is None


@pytest.mark.parametrize(("case", "reason"), [
    ("placeholder", "missing-producer-log-authority"), ("wrong-job", "wrong-pre-reference-log-identity"),
    ("wrong-run", "wrong-pre-reference-log-identity"), ("wrong-attempt", "wrong-pre-reference-log-identity"),
    ("wrong-selector", "wrong-producer-log-selector"), ("mixed-selector", "wrong-producer-log-selector"),
    ("missing-clock", "missing-producer-log-authority"), ("bad-clock", "wrong-producer-log-clock"),
    ("late-retirement", "wrong-producer-retirement-clock"), ("oversize", "missing-or-unbounded-producer-log"),
    ("wrong-context", "foreign-producer-log-context"),
])
def test_never_request_original_without_actual_bounded_attempt_log(case, reason):
    gate, _, meta, _ = acquisition_fixture()
    log = meta["producer_log"]
    if case == "placeholder":
        log["body"] = b"0123456789abcdef"*4
    elif case in ("wrong-job", "wrong-run", "wrong-attempt"):
        log[case.removeprefix("wrong-")] += 1
    elif case == "wrong-selector":
        log = producer_transcript(gate.attempt, selector=["tests/other.py::test_other"])
    elif case == "mixed-selector":
        log = producer_transcript(gate.attempt, selector=[r.SELECTOR, "tests/other.py::test_other"])
    elif case == "missing-clock":
        log["body"] = b"\r\n".join(line for line in log["body"].splitlines()
                                  if b"NW_CI_FOCUSED_STARTED_MS:" not in line)
    elif case == "bad-clock":
        log = producer_transcript(gate.attempt, auth_ms="***")
    elif case == "late-retirement":
        log = producer_transcript(gate.attempt, late=True)
    elif case == "oversize":
        log["body"] = b"x"*(r.PRE_REFERENCE_LOG_LIMIT+1)
    else:
        log["body"] = log["body"].replace(b'"run_attempt": "2"', b'"run_attempt": "9"')
    meta["producer_log"] = log
    assert not gate.complete(gate.next_effect(), meta)
    assert gate.terminal_cause == reason and gate.next_effect() is None


@pytest.mark.parametrize("case", ["windows-absent", "windows-replaced", "owner-replaced"])
def test_producer_timing_cannot_be_rebound_by_unchanged_selector(case):
    gate, _, meta, _ = acquisition_fixture(timing_source_case=case)
    assert not gate.complete(gate.next_effect(), meta)
    assert gate.terminal_cause == "unreviewed-producer-timing-source"
    assert gate.next_effect() is None


SHORT_PHASES = ((11, 12, "95.000"), (30, 31, "14.000"),
                (50, 51, "59.000"), (90, 91, "59.000"))


@pytest.mark.parametrize(("index", "row", "reason"), [
    # Former nominal checks accepted these 11/6/11/11 s retirements.
    (0, (11, 22, "10.001"), "wrong-producer-retirement-clock"),
    (1, (30, 36, "5.001"), "wrong-producer-retirement-clock"),
    (2, (50, 61, "10.001"), "wrong-producer-retirement-clock"),
    (3, (90, 101, "10.001"), "wrong-producer-retirement-clock"),
    (0, (11, 12, "119.900"), "wrong-producer-work-reservation"),
    (1, (30, 31, "15.001"), "wrong-producer-work-reservation"),
    (2, (50, 51, "60.001"), "wrong-producer-work-reservation"),
    (3, (90, 91, "10.000"), None),  # a rounded value just above the launch cutoff is viable
    (3, (90, 91, "9.999"), "wrong-producer-work-reservation"),
    # Exact .3f representation: half-ms allowed, not the next microsecond.
    (3, (90, 101.000500, "11.000"), None),
    (3, (90, 101.000501, "11.000"), "wrong-producer-retirement-clock"),
])
def test_exact_reported_reservation_controls_reference_gate(index, row, reason):
    marks = list(SHORT_PHASES)
    marks[index] = row
    gate, _, meta, _ = acquisition_fixture(phases=marks)
    assert bool(gate.complete(gate.next_effect(), meta)) == (reason is None)
    if reason is None:
        assert gate.next_effect().kind == "original-artifact-reference"
    else:
        assert gate.terminal_cause == reason and gate.next_effect() is None


@pytest.mark.parametrize(("phases", "reason"), [
    # The authorization instant is at t=1, so latest hard ends are 541/561/621/681.
    (((500, 501, "41.000"), (545, 546, "15.000"), (561, 562, "60.000"),
      (621, 622, "60.000")), None),
    (((500, 501, "41.001"), (545, 546, "15.000"), (561, 562, "60.000"),
      (621, 622, "60.000")), "wrong-producer-work-reservation"),
    (((500, 501, "40.000"), (547, 548, "15.000"), (563, 564, "58.000"),
      (621, 622, "60.000")), "wrong-producer-work-reservation"),
    (((11, 12, "20.000"), (40, 41, "14.000"), (58, 59, "60.000"),
      (119, 120, "60.000")), "wrong-producer-work-reservation"), # byte form within global ceiling, not local bundle
    (((500, 501, "40.000"), (545, 546, "15.001"), (562, 563, "60.000"),
      (622, 623, "59.000")), "wrong-producer-work-reservation"),
    (((500, 501, "40.000"), (544, 545, "15.000"), (562, 563, "60.000"),
      (622, 623, "59.000")), "wrong-producer-work-reservation"),
    (((500, 501, "40.000"), (544, 545, "15.000"), (562, 563, "59.000"),
      (622, 623, "60.000")), "wrong-producer-work-reservation"),
])
def test_authorized_absolute_and_relative_successor_reservations(phases, reason):
    gate, _, meta, _ = acquisition_fixture(phases=phases)
    assert bool(gate.complete(gate.next_effect(), meta)) == (reason is None)
    if reason is None:
        assert gate.next_effect().kind == "original-artifact-reference"
    else:
        assert gate.terminal_cause == reason and gate.next_effect() is None


def test_armed_generation_timer_expires_pending_read_without_any_callback():
    gate, clock, meta, _ = acquisition_fixture()
    assert len(clock.armed) == 1 and clock.armed[0][0].monotonic_deadline == 1030
    old_signal, _ = clock.armed[0]
    pending = gate.next_effect()
    clock.advance_to(30)
    assert gate.state == "TERMINAL" and gate.terminal_cause == "acquisition-deadline"
    assert not gate.complete(pending, meta) and gate.next_effect() is None

    new, next_clock, next_meta, _ = acquisition_fixture()
    newer = new.next_effect()
    assert not new.expire(old_signal)
    assert new.state == "OPEN" and new.complete(newer, next_meta)
    current = new.next_effect()
    assert current is not None
    next_clock.elapsed = 31  # poll must check time even with a callback still pending
    assert new.next_effect() is None and new.state == "TERMINAL"
    assert not new.complete(current, None)


def test_timer_unavailable_refuses_even_the_first_effect():
    gate, clock, _, _ = acquisition_fixture()
    blocked = r.Acquisitions(gate.attempt, clock, None)
    assert blocked.next_effect() is None and blocked.terminal_cause == "acquisition-timer-unavailable"


def test_linux_sample_age_debits_remaining_time_and_stale_sample_refuses():
    gate, clock, meta, ref = acquisition_fixture()
    clock.elapsed = 21
    close_fixture(gate, clock, meta, ref)
    just_closed = clock.host()
    assert gate.consume_rehearsal(just_closed, minimum_work=157) is not None

    gate, clock, meta, ref = acquisition_fixture()
    clock.elapsed = 21
    close_fixture(gate, clock, meta, ref)
    early = clock.host()
    clock.elapsed += 1.4
    assert gate.consume_rehearsal(early, minimum_work=157) is None
    assert gate.terminal_cause == "insufficient-owned-work-budget"

    gate, clock, meta, ref = acquisition_fixture()
    clock.elapsed = 21
    close_fixture(gate, clock, meta, ref)
    early = clock.host()
    clock.elapsed += 3
    assert gate.consume_rehearsal(early, minimum_work=100) is None
    assert gate.terminal_cause == "stale-linux-clock-sample"


def test_phase_a_does_not_interpret_an_unreviewed_workflow_logs_as_stock_authority():
    gate, _, meta, _ = acquisition_fixture(workflow_case="changed")
    assert not gate.complete(gate.next_effect(), meta)
    assert gate.terminal_cause == "unreviewed-producer-log-workflow" and gate.next_effect() is None


# R6 is a same-host model: this fixture never asks for a real artifact.
def r6_fixture(*, times=(1, 2, 3), change=lambda _meta: None, original=None):
    from copy import deepcopy
    import neutral_rgt1_receive_r6_inert as model

    gate, clock, meta, _ = acquisition_fixture()
    clock.armed.clear()  # The fixture's unused R4 timer is not an R6 authority.
    raw = b"neutral R6 in-memory original"
    meta["pull"]["draft"] = True
    meta["pull"]["base"]["repo"] = {"full_name": r.REPOSITORY}
    meta["artifact"].update(size_in_bytes=len(raw), digest="sha256:" + r.sha(raw))
    source = model.Snapshot("a"*40, "b"*64, meta["source_archive_sha256"])
    closing = {"pull": deepcopy(meta["pull"]), "current_main": gate.attempt.base, "source": source}
    # Independent job-list response, not taken from the mutable job detail.
    a = gate.attempt
    jobs = model.JobPage(a.run, a.number, 1, 1, None, (deepcopy(meta["job"]),))
    change(meta)
    return (model, a, model.FixtureProvider(
        clock, meta, source, raw if original is None else original, closing, jobs=jobs, times=times), source)


def test_r6_exact_fixture_closes_once_with_original_t0_and_no_launch():
    model, attempt, fake, frozen = r6_fixture()
    receipt = model.simulate(attempt, fake, model.JournalModel(), frozen, minimum_work=140)
    assert receipt.rehearsal is True and r.hex_id(receipt.handoff_sha256, 64)
    assert (receipt.work_end, receipt.hard_end) == (1180, 1200)
    assert fake.calls == [(step, attempt.run, attempt.number, attempt.artifact) for step in (0, 1, 2)]
    def must_not_call(*_):
        raise AssertionError("an inert receipt was treated as launch authority")
    with pytest.raises(r.Rejected, match="no-admitted-deadline-controlled-transport"):
        r.run_detached(attempt, None, must_not_call, must_not_call, must_not_call,
                       clock=must_not_call, handoff=receipt)


@pytest.mark.parametrize("target,field", [("run", "run_attempt"), ("job", "run_attempt")])
def test_r6_old_or_ambiguous_attempt_cannot_request_original(target, field):
    model, attempt, fake, frozen = r6_fixture(change=lambda m: m[target].update({field: 1}))
    with pytest.raises(r.Rejected, match="foreign-(run-attempt|windows-job)|r6-foreign-attempt-job-roster"):
        model.simulate(attempt, fake, model.JournalModel(), frozen, minimum_work=140)
    assert [i[0] for i in fake.calls] == [0]


def test_r6_wrong_digest_burns_once_across_model_reopen():
    model, attempt, fake, frozen = r6_fixture(
        change=lambda m: m["artifact"].update(digest="sha256:" + "f"*64))
    journal = model.JournalModel()
    with pytest.raises(r.Rejected, match="original-bytes-differ"):
        model.simulate(attempt, fake, journal, frozen, minimum_work=140)
    assert [i[0] for i in fake.calls] == [0, 1]
    _, _, fresh_fake, _ = r6_fixture()
    with pytest.raises(r.Rejected, match="r6-attempt-consumed"):
        model.simulate(attempt, fresh_fake, journal, frozen, minimum_work=140)
    assert not fresh_fake.calls


def test_r6_racing_parents_share_one_model_reservation():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    model, attempt, first, frozen = r6_fixture()
    _, _, second, _ = r6_fixture()
    journal, barrier = model.JournalModel(), Barrier(2)

    def invoke(fake):
        barrier.wait(timeout=2)
        try:
            return model.simulate(attempt, fake, journal, frozen, minimum_work=140)
        except r.Rejected as error:
            return error.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(invoke, (first, second)))
    assert results.count("r6-attempt-consumed") == 1
    assert sum(type(result) is r.LinuxBudget and result.rehearsal is True for result in results) == 1
    assert sorted((len(first.calls), len(second.calls))) == [0, 3]


@pytest.mark.parametrize("times,work,stages", [
    ((30, 30, 30), 140, [0]), ((1, 30, 31), 140, [0, 1]),
    ((1, 2, 30), 140, [0, 1, 2]), ((1, 2, 3), 178, [0, 1]),
])
def test_r6_clock_and_remaining_budget_fail_closed(times, work, stages):
    model, attempt, fake, frozen = r6_fixture(times=times)
    with pytest.raises(r.Rejected, match="r6-budget"):
        model.simulate(attempt, fake, model.JournalModel(), frozen, minimum_work=work)
    assert [i[0] for i in fake.calls] == stages


def test_r6_missing_capability_has_no_provider_effect_and_does_not_consume():
    model, attempt, fake, frozen = r6_fixture()
    journal = model.JournalModel()
    for inputs in ((None, journal, frozen), (fake, None, frozen), (fake, journal, None)):
        with pytest.raises(r.Rejected, match="r6-no-admitted-inert-capability"):
            model.simulate(attempt, *inputs, minimum_work=140)
        assert not fake.calls
    assert model.simulate(attempt, fake, journal, frozen, minimum_work=140).rehearsal


@pytest.mark.parametrize("field,value", [
    ("source", "different reviewed roster"), ("current_main", "f"*40),
])
def test_r6_late_head_or_roster_change_cannot_close(field, value):
    model, attempt, fake, frozen = r6_fixture()
    fake.closing[field] = value
    with pytest.raises(r.Rejected, match="r6-stale-closing-snapshot|stale-or-foreign-candidate"):
        model.simulate(attempt, fake, model.JournalModel(), frozen, minimum_work=140)
    assert [i[0] for i in fake.calls] == [0, 1, 2]


def test_r6_lower_and_upper_utc_bounds_are_not_interchangeable():
    model, attempt, fake, frozen = r6_fixture(times=(0, 1, 2))
    # Lower read bound = 24.375 s: greater than reported 24 s, but
    # earlier than its conservative completion upper edge of 25 s.
    reported = datetime(2026, 12, 17, 5, 0, 24, tzinfo=timezone.utc).timestamp()
    fake.clock.base, fake.clock.error = reported + .5, .125
    with pytest.raises(r.Rejected, match="r6-boundary-time"):
        model.simulate(attempt, fake, model.JournalModel(), frozen, minimum_work=140)
    assert len(fake.calls) == 1

    model, attempt, fake, frozen = r6_fixture(change=lambda m: m["artifact"].update(
        expires_at="2026-12-17T05:01:02.025Z"))
    with pytest.raises(r.Rejected, match="r6-boundary-time"):
        model.simulate(attempt, fake, model.JournalModel(), frozen, minimum_work=140)
    assert len(fake.calls) == 2


def test_r6_first_read_lower_bound_equal_to_upload_upper_edge_passes():
    model, attempt, fake, frozen = r6_fixture(times=(0, 1, 2))
    reported = datetime(2026, 12, 17, 5, 0, 24, tzinfo=timezone.utc).timestamp()
    fake.clock.base, fake.clock.error = reported + 1.125, .125
    assert fake.clock().utc - fake.clock().error == reported + 1
    assert model.simulate(attempt, fake, model.JournalModel(), frozen, minimum_work=140).rehearsal
    assert len(fake.calls) == 3


@pytest.mark.parametrize("kind", ["absent", "missing", "duplicate", "partial", "wrong-page",
                                 "wrong-attempt-page", "wrong-attempt-job", "wrong-job"])
def test_r6_requires_one_complete_exact_attempt_job_before_original(kind):
    model, attempt, fake, frozen = r6_fixture()
    page = fake.jobs
    row, = page.rows
    fake.jobs = {
        "absent": None,
        "missing": replace(page, rows=()),
        "duplicate": replace(page, rows=(row, row)),
        "partial": replace(page, next_page=2),
        "wrong-page": replace(page, number=2),
        "wrong-attempt-page": replace(page, attempt=attempt.number-1),
        "wrong-attempt-job": replace(page, rows=({**row, "run_attempt": attempt.number-1},)),
        "wrong-job": replace(page, rows=({**row, "id": attempt.job+1},)),
    }[kind]
    with pytest.raises(r.Rejected, match="r6-(incomplete|foreign)-attempt-job-roster"):
        model.simulate(attempt, fake, model.JournalModel(), frozen, minimum_work=140)
    assert [i[0] for i in fake.calls] == [0]


@pytest.mark.parametrize("closing", [False, True])
@pytest.mark.parametrize("defect", ["foreign-base", "missing-base-repo", "float-number"])
def test_r6_binds_both_pull_endpoints_before_read_and_at_close(closing, defect):
    model, attempt, fake, frozen = r6_fixture()
    pull = (fake.closing if closing else fake.metadata)["pull"]
    if defect == "foreign-base":
        pull["base"]["repo"]["full_name"] = "elsewhere/nodewerk"
    elif defect == "missing-base-repo":
        del pull["base"]["repo"]
    else:
        pull["number"] = float(r.PR)
    journal = model.JournalModel()
    with pytest.raises(r.Rejected, match="r6-invalid-pull-authority"):
        model.simulate(attempt, fake, journal, frozen, minimum_work=140)
    assert [row[0] for row in fake.calls] == ([0, 1, 2] if closing else [0])
    with pytest.raises(r.Rejected, match="r6-attempt-consumed"):
        model.simulate(attempt, fake, journal, frozen, minimum_work=140)
