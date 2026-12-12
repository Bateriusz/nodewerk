"""NW-55 immutable reader and witness transfer across isolated runners.

Only fixed roles and ordinary files are accepted. Producer and consumer
identities use the independently reconstructed plan and exact run/attempt.
Reader receipt paths are not rewritten; the local executable is explicitly
resolved from the verified bundle. Adapter LUID is machine-local.
"""
import argparse
import hashlib
import json
import lzma
import math
import os
from pathlib import Path
import re
import shutil
import stat
import struct
import subprocess
import tempfile
import time
from zipfile import BadZipFile, ZipFile
import zlib

import product_plan as pp

READER_FILES = frozenset(("receipt.json", "toolchain.json", "bootstrap-provenance.json",
                         "nodewerk-studio-preview.exe", "nw_graph_cli.exe"))
PROOF_REQUIRED = frozenset(("receipt.json", "guard.json"))
PROOF_OPTIONAL = frozenset(("native-phase-progress.jsonl", "guard-selftest.json", "cpus.json",
                            "consumer-toolchain.json"))
ROLES = ("reader", "start004", "channels15")
HEX = re.compile(r"[0-9a-f]{64}")
ID = re.compile(r"[1-9][0-9]{0,19}")
LIMIT = 256 * 1024 * 1024
MANIFEST = "nw55-payload.json"
FOLDERS = {"start004": "start004-projection-native", "channels15": "channels15-native"}
FRAMES = {"start004": 23, "channels15": 16}
SESSIONS = {"start004": 7, "channels15": 10}
ADAPTER = ("adapter_vendor_id", "adapter_device_id", "adapter_subsystem_id",
           "adapter_is_software", "driver_version", "windows_build_number")


def need(condition, reason):
    if not condition:
        raise ValueError(reason)


def object_value(value, label):
    need(type(value) is dict, "malformed " + label + ": expected JSON object")
    return value


def read(path):
    try:
        value = json.loads(path.read_bytes())
    except RecursionError as error:
        raise ValueError("JSON nesting exceeds decoder limit: " + path.name) from error
    return object_value(value, path.name)


def toolchain_digests(record):
    """Validate untrusted JSON shape before comparing exact tool identities."""
    files = object_value(object_value(record, "toolchain").get("files"), "toolchain files")
    need("dxc.exe" in files, "toolchain files missing dxc.exe")
    digests = {}
    for name, entry in files.items():
        need(isinstance(name, str) and bool(name), "invalid toolchain file name")
        digest = object_value(entry, "toolchain file").get("sha256")
        need(isinstance(digest, str) and HEX.fullmatch(digest), "invalid toolchain file digest")
        digests[name] = digest
    return digests


def sha(path):
    need(path.is_file() and not path.is_symlink(), "missing or linked payload file")
    with path.open("rb") as src:
        return hashlib.file_digest(src, "sha256").hexdigest()


def write(path, value):
    with path.open("x", encoding="utf-8") as dst:
        json.dump(value, dst, indent=2, sort_keys=True)
        dst.write("\n")


def plan():
    value = json.loads(os.environ["PLAN"])
    pp.check(value)
    return value


def identity(p, role, mode):
    need(role in ROLES and mode in ("integration", "diagnostic"), "unknown payload role or mode")
    run, attempt = (os.environ[name] for name in ("GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT"))
    need(ID.fullmatch(run) and ID.fullmatch(attempt), "invalid run identity")
    return dict(schema="nodewerk.nw55.parallel-payload.v1", role=role, mode=mode,
                repository=os.environ["GITHUB_REPOSITORY"], workflow=os.environ["GITHUB_WORKFLOW_REF"],
                source=p["revision"], tree=p["tree"], plan=p["id"], run=run, attempt=attempt)


def artifact_name(i):
    return "-".join(("nw55", i["mode"], i["role"], i["source"], i["run"], i["attempt"]))


def file_names(root):
    need(root.is_dir() and not root.is_symlink(), "missing payload directory")
    members = list(root.iterdir())
    need(all(x.is_file() and not x.is_symlink() for x in members), "foreign payload member")
    return {x.name for x in members}


def valid_names(role, names):
    return names == READER_FILES if role == "reader" else PROOF_REQUIRED <= names <= PROOF_REQUIRED | PROOF_OPTIONAL


def bind(root, p, role, mode):
    names = file_names(root) - {MANIFEST}
    need(valid_names(role, names), "unexpected payload inventory")
    return dict(identity=identity(p, role, mode), files={name: sha(root / name) for name in sorted(names)})


def seal(root, p, role, mode):
    record = bind(root, p, role, mode)
    write(root / MANIFEST, record)
    return pp.digest(record)


def verify(root, p, role, mode, digest):
    need(isinstance(digest, str) and HEX.fullmatch(digest), "missing producer payload digest")
    expected = bind(root, p, role, mode)
    need(read(root / MANIFEST) == expected and pp.digest(expected) == digest, "stale or modified payload")
    return expected


def output(digest):
    with open(os.environ["GITHUB_OUTPUT"], "a") as out:
        print("digest=" + digest, file=out)


def validate_reader(root, p, mode):
    info, tools = read(root / "receipt.json"), read(root / "toolchain.json")
    need(info.get("format") == "nodewerk.bunt-raster-native" and info.get("version") == 1 and
         (info.get("revision"), info.get("tree")) == (p["revision"], p["tree"]) and
         info.get("phase") in ("offline-packages", "native-capture", "independent-witness", "complete") and
         info.get("status") in ("passed", "stopped"), "reader build not eligible")
    if mode == "diagnostic":
        need(info["status"] == "passed" and info["phase"] == "complete" and
             info["frames_submitted"] == info["frames_captured"] == 30, "diagnostic Bunt prerequisite did not pass")
    reader = object_value(info.get("reader"), "reader executable receipt")
    toolchain_digests(tools)
    need(reader.get("sha256") == sha(root / "nodewerk-studio-preview.exe") and
         reader.get("observer") == "PackagePlayer.readbackPresentedOutput" and
         info["toolchain_sha256"] == sha(root / "toolchain.json") and
         tools["bootstrap_sha256"] == sha(root / "bootstrap-provenance.json"), "reader provenance differs")
    return info, tools


def stage_reader(root, bunt, cli, p, mode):
    info = read(bunt / "receipt.json")
    reader = Path(object_value(info.get("reader"), "reader executable receipt")["path"])
    need(reader.resolve() == (bunt.parent / (bunt.name + "-reader-build") /
         "nodewerk-studio-preview.exe").resolve(), "foreign reader path")
    need(cli.is_file(), "missing exact digest CLI")
    root.mkdir(parents=True, exist_ok=False)
    for name in ("receipt.json", "toolchain.json", "bootstrap-provenance.json"):
        shutil.copyfile(bunt / name, root / name)
    shutil.copyfile(reader, root / reader.name)
    shutil.copyfile(cli, root / "nw_graph_cli.exe")
    validate_reader(root, p, mode)
    return seal(root, p, "reader", mode)


def same_adapter_class(producer, consumer):
    # LUID is deliberately not copied across machines. The consumer must
    # actually observe the adapter and hold its own full identity constant.
    if not isinstance(consumer, dict) or type(consumer.get("adapter_is_software")) is not bool:
        return False
    if not all(key in consumer for key in (*ADAPTER, "adapter_luid_low", "adapter_luid_high")):
        return False
    if producer is None:
        return True  # eligible build may precede a failed Bunt draw; base job stays red
    return isinstance(producer, dict) and all(key in producer and producer[key] == consumer[key] for key in ADAPTER)


def transferred_reader(receipt_path, revision, tree, dxc):
    import bunt_raster_native as host
    p, mode = json.loads(os.environ["PLAN"]), os.environ["NW55_LANE_MODE"]
    root = receipt_path.parent
    need(receipt_path.name == "receipt.json" and (revision, tree) == (p["revision"], p["tree"]),
         "wrong transferred reader source")
    verify(root, p, "reader", mode, os.environ["NW55_READER_DIGEST"])
    info, tools = validate_reader(root, p, mode)
    local = host.toolchain(host.ROOT, Path(os.environ["RUNNER_TEMP"]) / "nw01-bootstrap-provenance.json",
                           dxc.resolve(), revision)
    need(toolchain_digests(local) == toolchain_digests(tools), "local pinned toolchain differs from producer")
    info = dict(info)
    info["producer_adapter"] = info.pop("adapter", None)
    return root / "nodewerk-studio-preview.exe", info


def api_json(endpoint):
    return json.loads(subprocess.check_output(["gh", "api", endpoint], timeout=30))


def unpack_archive(path, root, role):
    """Decode only authenticated bytes; normalize expected ZIP parser failures.

    Do not swallow arbitrary AttributeError/RuntimeError from proof code.
    The caller publishes this temporary directory only after verification.
    """
    try:
        with ZipFile(path) as z:
            members = z.infolist()
            names = {m.filename for m in members}
            need(len(names) == len(members) and MANIFEST in names and valid_names(role, names - {MANIFEST}) and
                 sum(m.file_size for m in members) <= LIMIT and all(not m.is_dir() and not
                     stat.S_ISLNK(m.external_attr >> 16) and not m.flag_bits & 1 for m in members),
                 "unsafe or foreign archive inventory")
            root.mkdir(exist_ok=False)
            for m in members:
                with z.open(m) as src, (root / m.filename).open("xb") as dst:
                    shutil.copyfileobj(src, dst)
    except (BadZipFile, NotImplementedError, zlib.error, lzma.LZMAError, EOFError, struct.error) as error:
        raise ValueError("invalid or unsupported ZIP archive: " + type(error).__name__) from error


def fetch(root, p, role, mode, owner, identifier, archive, digest):
    from wait_oracle import Api
    i = identity(p, role, mode)
    need(ID.fullmatch(identifier or "") and HEX.fullmatch(archive or "") and HEX.fullmatch(digest or ""),
         "missing immutable producer outputs")
    # Verify an exact current-attempt named upload, not a mutable artifact name.
    jobs = Api(i["repository"], os.environ["GH_TOKEN"], time.monotonic() + 45).jobs(int(i["run"]), int(i["attempt"]))
    need(type(jobs) is list and all(type(j) is dict and isinstance(j.get("name"), str) for j in jobs),
         "malformed attempt job inventory")
    owners = [j for j in jobs if j["name"].split(" / ")[-1] == owner and
              j.get("run_id") == int(i["run"]) and j.get("run_attempt") == int(i["attempt"])]
    need(len(owners) == 1 and owners[0].get("status") == "completed", "missing exact-attempt producer")
    marker = "Attest NW55 " + role + " " + " ".join((i["run"], i["attempt"], identifier, archive, digest))
    steps = owners[0].get("steps", [])
    need(type(steps) is list and all(type(s) is dict for s in steps), "malformed producer steps")
    need(sum(s.get("name") == marker and s.get("conclusion") == "success" for s in steps) == 1,
         "producer upload attestation absent")
    meta = object_value(api_json(f"repos/{i['repository']}/actions/artifacts/{identifier}"), "artifact metadata")
    need(meta.get("id") == int(identifier) and meta.get("name") == artifact_name(i) and
         meta.get("expired") is False and meta.get("digest") == "sha256:" + archive and
         object_value(meta.get("workflow_run"), "artifact run identity").get("id") == int(i["run"]) and
         type(meta.get("size_in_bytes")) is int and 0 < meta["size_in_bytes"] <= LIMIT,
         "foreign, expired or modified archive")
    root.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root.parent) as temp:
        path = Path(temp) / "payload.zip"
        with path.open("xb") as out:
            subprocess.run(["gh", "api", f"repos/{i['repository']}/actions/artifacts/{identifier}/zip"],
                           stdout=out, check=True, timeout=90)
        need(path.stat().st_size <= LIMIT and sha(path) == archive, "archive digest differs")
        staged = Path(temp) / "decoded"
        unpack_archive(path, staged, role)
        verify(staged, p, role, mode, digest)
        if role == "reader":
            validate_reader(staged, p, mode)
        need(not root.exists() and not root.is_symlink(), "payload destination already exists")
        staged.rename(root)


def stage_proof(root, work, p, role, mode):
    root.mkdir(parents=True, exist_ok=False)
    folder = work / FOLDERS[role]
    shutil.copyfile(folder / "receipt.json", root / "receipt.json")
    shutil.copyfile(work / (role + "-guard.json"), root / "guard.json")
    for name, path in (("native-phase-progress.jsonl", folder / "native-phase-progress.jsonl"),
                       ("guard-selftest.json", work / "guard-selftest.json"),
                       ("cpus.json", work / "cpus.json"),
                       ("consumer-toolchain.json", work / "consumer-toolchain.json")):
        if path.is_file():
            shutil.copyfile(path, root / name)
    return seal(root, p, role, mode)


def check_completed_timing(receipt, guard, role):
    """Independent receipt predicate; no dependency on optional trace availability."""
    from nw55_phase_budget import CHANNELS15_PHASE_SECONDS, PHASES
    need(role in FRAMES, "unknown timing role")
    caps = dict.fromkeys(PHASES, 360) if role == "start004" else CHANNELS15_PHASE_SECONDS
    cleanup = 30 if role == "start004" else 20
    spent = receipt.get("phase_elapsed_seconds")
    work = receipt.get("elapsed_work_seconds")
    elapsed = receipt.get("elapsed_seconds")
    outer = guard.get("elapsed_seconds")

    def finite(value):
        # Check the numeric range before float conversion (untrusted JSON may
        # contain an integer too large for math.isfinite).
        return type(value) in (int, float) and 0 <= value <= 1140 and math.isfinite(value)

    need(type(spent) is dict and set(spent) == set(caps) and
         all(finite(spent[k]) and 0 <= spent[k] < cap for k, cap in caps.items()),
         "missing, invalid or exhausted actual phase timing")
    need(finite(work) and 0 <= work < 1080 and math.fsum(spent.values()) <= work + 1e-6,
         "inconsistent or exhausted actual work timing")
    # Guard elapsed is rounded to microseconds. Tolerance is for clock/rounding
    # consistency only, never for admission at an exclusive cutoff.
    need(finite(elapsed) and work <= elapsed < 1080 + cleanup and
         finite(outer) and elapsed <= outer + 1e-6 and 0 <= outer < 1140,
         "inconsistent or exhausted publication/containment timing")


def check_proof(root, reader, p, role, mode, reader_digest):
    import nw55_measurement as measurement
    from nw55_phase_budget import CHANNELS15_PHASE_SECONDS
    info, tools = validate_reader(reader, p, mode)
    r, guard = read(root / "receipt.json"), read(root / "guard.json")
    producer_digests = toolchain_digests(tools)
    i = identity(p, role, mode)
    expected_format = ("nodewerk.start004-projection-native.phase-budgets.v2" if role == "start004"
                       else "nodewerk.multipart-raster-witness.phase-budgets.v3")
    receipt_key = "shared_reader_receipt_sha256" if role == "start004" else "reader_receipt_sha256"
    need(r["format"] == expected_format and r["lane_mode"] == mode and r["integration_qualification"] is False and
         (r["revision"], r["tree"], r["plan_id"], r["run_id"], r["run_attempt"]) ==
         (i["source"], i["tree"], i["plan"], i["run"], i["attempt"]) and
         r["reader_bundle_sha256"] == reader_digest and r[receipt_key] == sha(reader / "receipt.json") and
         r["reader_sha256"] == info["reader"]["sha256"] and r["dxc_sha256"] == producer_digests["dxc.exe"] and
         r["status"] == "passed" and r["phase"] == "complete" and
         r["frames_submitted"] == r["frames_captured"] == FRAMES[role] and len(r["sessions"]) == SESSIONS[role] and
         r.get("producer_adapter") == info.get("adapter") and same_adapter_class(info.get("adapter"), r["adapter"]),
         "witness receipt does not establish exact-source complete proof")
    if role == "start004":
        need(r["work_seconds"] == 1080 and r["measurement_phase_seconds"] == 360 and
             r["offline_frame_wait_ms"] == 5000 and r["cleanup_seconds"] == 30, "start004 budget differs")
    else:
        need(r["budget_seconds"] == {"total": 1100, "work": 1080,
                                      "phase_seconds": CHANNELS15_PHASE_SECONDS, "cleanup_reserve": 20} and
             r["toolchain_sha256"] == info["toolchain_sha256"], "channels15 budget or toolchain differs")
    check_completed_timing(r, guard, role)
    need(guard["role"] == role and guard["status"] == "passed" and guard["primary"] is None and
         guard["cleanup_fault"] is None and guard["assigned"] is True and
         guard["bootstrap_handle_closed"] is True and guard["child_exit_code"] == 0 and
         type(guard["active_after_cleanup"]) is int and guard["active_after_cleanup"] == 0 and
         (guard["source"], guard["run_id"], guard["run_attempt"]) == (i["source"], i["run"], i["attempt"]) and
         guard["hard_seconds"] == 1140 and guard["cleanup_reserve_seconds"] == 10 and
         guard["evidence_sha256"]["receipt.json"] == sha(root / "receipt.json") and
         guard["evidence_sha256"]["native-phase-progress.jsonl"] ==
         (sha(root / "native-phase-progress.jsonl") if (root / "native-phase-progress.jsonl").exists() else None),
         "guard did not establish bounded proof and retirement")
    consumer = read(root / "consumer-toolchain.json")
    need(toolchain_digests(consumer) == producer_digests, "consumer toolchain proof differs from producer")
    selftest = read(root / "guard-selftest.json")
    need(selftest["status"] == "passed" and selftest["role"] == "guard-self-test" and
         (selftest["source"], selftest["run_id"], selftest["run_attempt"]) ==
         (i["source"], i["run"], i["attempt"]), "missing exact local Windows guard control")
    measurement.receipt_inventory(r, role)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("stage-reader", "fetch", "stage-proof", "check-proof", "rollup"))
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--mode", choices=("integration", "diagnostic"), required=True)
    parser.add_argument("--role", choices=ROLES)
    parser.add_argument("--bunt", type=Path)
    parser.add_argument("--cli", type=Path)
    parser.add_argument("--work", type=Path)
    parser.add_argument("--reader", type=Path)
    parser.add_argument("--owner")
    parser.add_argument("--id")
    parser.add_argument("--archive")
    parser.add_argument("--digest")
    args = parser.parse_args()
    p, mode = plan(), args.mode
    if args.command == "stage-reader":
        output(stage_reader(args.root, args.bunt, args.cli, p, mode))
    elif args.command == "fetch":
        fetch(args.root, p, args.role, mode, args.owner, args.id, args.archive, args.digest)
    elif args.command == "stage-proof":
        output(stage_proof(args.root, args.work, p, args.role, mode))
    elif args.command == "check-proof":
        check_proof(args.root, args.reader, p, args.role, mode, os.environ["NW55_READER_DIGEST"])
    else:
        rollup(args.root, p, mode)


def rollup(root, p, mode):
    import nw55_measurement as measurement
    needs = json.loads(os.environ["NW55_NEEDS"])
    base = "windows-native-raster-base" if mode == "integration" else "nw55-native-measurement"
    selected = list(FRAMES) if mode == "diagnostic" else [role for role in FRAMES if p["jobs"]["windows-native-" + role]]
    report = dict(mode=mode, source=p["revision"], tree=p["tree"], plan=p["id"],
                  integration_qualification=False, witnesses={},
                  other_required_failures={name: needs.get(name, {}).get("result", "missing")
                      for name, required in p["jobs"].items()
                      if mode == "integration" and required is True and
                      name not in {"windows-native-" + role for role in selected} and
                      needs.get(name, {}).get("result") != "success"})
    root.mkdir(parents=True, exist_ok=False)
    reader = root / "reader"
    outputs = needs.get(base, {}).get("outputs", {})
    reader_digest = outputs.get("reader_sha", "")
    try:
        fetch(reader, p, "reader", mode, base, outputs.get("reader_id", ""),
              outputs.get("reader_archive", ""), reader_digest)
        report["reader"] = ("verified" if needs.get(base, {}).get("result") == "success"
                            else "producer-not-success")
    except (OSError, KeyError, TypeError, ValueError, subprocess.SubprocessError) as error:
        report["reader"] = "missing-or-invalid"
        report["reader_error"] = str(error)
    for role in selected:
        owner = "windows-native-" + role if mode == "integration" else "nw55-" + role
        entry = needs.get(owner, {})
        out = entry.get("outputs", {})
        result = report["witnesses"][role] = dict(job=entry.get("result", "missing"), proof=False, trace_complete=False)
        try:
            path = root / role
            fetch(path, p, role, mode, owner, out.get("proof_id", ""), out.get("proof_archive", ""),
                  out.get("proof_sha", ""))
            try:
                result["trace"] = measurement.trace_summary(path / "native-phase-progress.jsonl", role, split=True)
                result["trace_complete"] = result["trace"]["complete_inventory"]
            except (OSError, KeyError, TypeError, ValueError):
                result["trace"] = {"drained": False, "reason": "missing-or-invalid"}
            # Authenticate the archive before retaining even a stopped receipt;
            # a malformed receipt must not suppress the independent trace.
            observed, guard = read(path / "receipt.json"), read(path / "guard.json")
            result["observed"] = dict(status=observed.get("status"), phase=observed.get("phase"),
                                      frames=observed.get("frames_captured"), guard=guard.get("status"),
                                      guard_primary=guard.get("primary"))
            check_proof(path, reader, p, role, mode, reader_digest)
            result["proof"] = entry.get("result") == "success" and report["reader"] == "verified"
            if not result["proof"]:
                result["error"] = "required producer or witness did not succeed"
        except (OSError, KeyError, TypeError, ValueError, subprocess.SubprocessError) as error:
            result["error"] = str(error)
    report["complete"] = (report.get("reader") == "verified" and
                          all(r["proof"] and (mode == "integration" or r["trace_complete"])
                              for r in report["witnesses"].values()))
    write(root / "summary.json", report)
    print("NW55 parallel rollup:", json.dumps(report, sort_keys=True), flush=True)
    need(report["complete"], "missing, failed or incomplete selected parallel witness")


if __name__ == "__main__":
    main()
