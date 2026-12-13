"""One 160x90 Common swatch session and independent stock Release reader binding.

The verdict caller must supply the digest issued by the separate successful
reader preparation step, not a digest reported by the swatch capture.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time

import nw45_rounded_rect_native as native

import production_distribution as shipping
import product_plan
from whole_film_proof import EXE_LIMIT, PACKAGE_LIMIT, windows_imports

ROOT = native.ROOT
ROLE = "neutral-rounded-rect-swatches.v1"
JOB = "windows-native-proofs"
FIXTURE = "fixtures/nw13/neutral-rounded-rect-swatches.nwgraph"
GRAPH = "swatches.nwgraph"
PACKAGE = "input.nwp"
FRAME = "tick_0.rgba32f"
INTERVALS = "swatch-intervals.json"
RECEIPT = "receipt.json"
READER_ROLE = "neutral-rounded-rect-stock-release-reader.v1"
ATTESTATION = "reader-attestation.json"
READER_RECORD = "reader-build.json"
READER = native.stock.READER
STOCK_OUTPUTS = (READER, *native.stock.DERIVED)
TOOLS = {"CMAKE_CXX_COMPILER", "CMAKE_LINKER", "CMAKE_MAKE_PROGRAM", "cmake",
         "dxc.exe", "dxcompiler.dll", "dxil.dll"}
SESSION_FILES = ("events.jsonl", "stderr.txt", "stats.json", FRAME, "presented.png")
LIMITS = {GRAPH: 65536, PACKAGE: PACKAGE_LIMIT, FRAME: native.FRAME_BYTES, INTERVALS: 65536,
          RECEIPT: 65536, ATTESTATION: 65536, "presented.png": native.FRAME_BYTES,
          **{name: native.LOG_LIMIT for name in ("events.jsonl", "stderr.txt", "stats.json")},
          **{"reader/" + name: EXE_LIMIT if name == READER else PACKAGE_LIMIT for name in STOCK_OUTPUTS}}
need = native.need


def context(plan):
    source, tree, plan_id = (plan.get(key, "") for key in ("revision", "tree", "id"))
    need(plan.get("neutral_rounded_rect_swatches") is True and
         plan["jobs"].get(JOB) is True and plan.get("hosted_render_policy") == "bounded-v1" and
         plan.get("verification_policy") == product_plan.HOSTED_VERIFICATION_POLICY and
         plan.get("delivery") == "none" and plan.get("nw45_rounded_rect_proof") is False,
         "source plan does not select the current neutral swatch role")
    need(all(re.fullmatch(r"[a-f0-9]{40}", value) for value in (source, tree)) and
         re.fullmatch(r"[a-f0-9]{64}", plan_id) and
         source == native.rs.git(ROOT, "rev-parse", "HEAD").decode().strip() and
         tree == native.rs.git(ROOT, "rev-parse", "HEAD^{tree}").decode().strip(),
         "swatch proof does not match the exact planned checkout")
    run, attempt, repo = (os.environ.get(name, "") for name in (
        "GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT", "GITHUB_REPOSITORY"))
    need(all(re.fullmatch(r"[1-9][0-9]{0,19}", value) for value in (run, attempt)) and
         re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo), "invalid swatch repository or attempt")
    return {"role": ROLE, "job": JOB, "source": source, "tree": tree, "plan": plan_id,
            "run": run, "attempt": attempt, "repository": repo}


def source_and_intervals(source):
    raw = native.rs.git(ROOT, "show", f"{source}:{FIXTURE}")
    need(0 < len(raw) <= LIMITS[GRAPH] and (ROOT / FIXTURE).read_bytes() == raw,
         "tracked standalone swatch differs from the exact selected source")
    # Stagger is a control for the predecessor quartic, not a feature of the
    # neutral graph. The sixteen fixed anchor v values do not cross its
    # stagger branch. Preserve the exact old and zero-row separation anyway.
    return raw, native.intervals(raw, {"stagger": True})


def inventory(folder):
    folder = shipping.ordinary_root(folder)
    for path in folder.rglob("*"):
        label = path.relative_to(folder).as_posix()
        if path.is_dir() and not path.is_symlink() and not getattr(path, "is_junction", lambda: False)():
            need(label in {"reader", "reader/overlay", "reader/generated"}, "unexpected swatch directory")
        else:
            need(label in LIMITS and path.is_file() and not path.is_symlink() and
                 path.stat().st_size <= LIMITS[label], "missing, linked or unbounded swatch member")
    files = shipping.inventory(folder, excluded=(RECEIPT,))
    need(set(files) == set(LIMITS) - {RECEIPT}, "unexpected swatch payload inventory")
    return files


def read(folder, name):
    return native.read_bounded(shipping.members.member(folder, name), LIMITS[name])


def dxc_identities(dxc):
    need(dxc.name.lower() == "dxc.exe", "swatch compiler must be the pinned DXC executable")
    files = {name: native.identity(dxc if name == "dxc.exe" else dxc.with_name(name))
             for name in ("dxc.exe", "dxcompiler.dll", "dxil.dll")}
    need(files["dxc.exe"]["sha256"] == native.stock.FIXED_DXC_EXE, "swatch DXC executable is not pinned")
    return files


def proof_reader(folder, record, source, work):
    fields = {"source_closure", "build_elapsed_ms", "build_profile", "outputs", "toolchain",
              "retained_inventory", "configuration", "inbox_imports"}
    need(type(record) is dict and set(record) == fields and
         record["build_profile"] == "release" and record["configuration"] == native.stock.BUILD_SETTINGS and
         native.stock._integer(record["build_elapsed_ms"], 0, 2**32-1) and
         record["source_closure"] == native.stock.reader_sources(ROOT, source),
         "swatch reader is not the selected stock Release build")
    names = {name: "reader/" + name for name in STOCK_OUTPUTS}
    inputs = {name: read(folder, path) for name, path in names.items()}
    outputs = {name: {"bytes": len(raw), "sha256": native.digest(raw)} for name, raw in inputs.items()}
    need(all(v["bytes"] > 0 for v in outputs.values()) and
         record["outputs"] == outputs and record["retained_inventory"] == {names[n]: v for n, v in outputs.items()} and
         record["inbox_imports"] == windows_imports(folder / names[READER]),
         "swatch Release reader or its inputs differ from the bound outputs")
    native.stock._verify_fixed_headers(ROOT, source, inputs)
    native.stock._verify_overlay(ROOT, source, inputs, work / "overlay")

    tools = record["toolchain"]
    need(type(tools) is dict and type(tools.get("binary_identities")) is dict
         and set(tools["binary_identities"]) == TOOLS, "incomplete swatch reader tool identities")
    need(all(type(v) is dict and set(v) == {"bytes", "sha256"} and
             native.stock._integer(v["bytes"], 1, 2**31 - 1) and native.stock._sha(v["sha256"])
             for v in tools["binary_identities"].values()), "invalid swatch tool identity")
    native.toolchain.verify(tools)
    pins = native.rs.load(native.rs.git(ROOT, "show", f"{source}:benchmarks/toolchain-manifest.v1.json"))
    required = pins["pinned_dependencies"]
    need(all(tools[name] == required[name] for name in ("windows_sdk_version", "cmake_version", "ninja_version")) and
         tools["msvc_version"] == pins["selected_toolchain"]["compiler_version"] and
         tools["dxc_version"] == tools["measured_dxc_version"] and
         tools["binary_identities"]["dxc.exe"]["sha256"] == native.stock.FIXED_DXC_EXE,
         "swatch stock Release toolchain differs from the pinned setup")
    return outputs[READER], tools


def reader_attestation(expected, record, reader, dxc):
    return {**expected, "role": READER_ROLE, "profile": "release", "reader": reader, "dxc": dxc,
            "reader_build_sha256": native.digest(shipping.encode(record))}


def require_reader_attestation(raw, expected_digest, expected, record, reader, dxc):
    need(native.stock._sha(expected_digest) and native.digest(raw) == expected_digest,
         "swatch reader attestation differs from the prior successful Release preparation output")
    actual = shipping.object_json(raw)
    need(all(actual.get(key) == value for key, value in {**expected, "role": READER_ROLE}.items()),
         "swatch reader attestation belongs to a foreign role/source/attempt")
    need(raw == shipping.encode(reader_attestation(expected, record, reader, dxc)),
         "swatch capture does not use the separately attested stock Release reader/toolchain")


def fresh_roots(folder, scratch):
    folder, scratch = folder.absolute(), scratch.absolute()
    need(folder.resolve() == folder and scratch.resolve() == scratch and
         not folder.exists() and not scratch.exists() and
         not folder.is_relative_to(scratch) and not scratch.is_relative_to(folder),
         "swatch build requires disjoint fresh ordinary roots")
    folder.mkdir()
    scratch.mkdir()
    return folder, scratch


def require_windows_owner():
    need(sys.platform == "win32" and os.environ.get("GITHUB_JOB") == JOB,
         "neutral swatches require the actual Windows native-proofs owner")


def prepare_reader(folder, scratch, dxc, plan):
    expected = context(plan)
    require_windows_owner()
    folder, scratch = fresh_roots(folder, scratch)
    dxc = dxc.resolve(strict=True)
    tools = dxc_identities(dxc)
    print("NW45 neutral swatches: build exact stock Release reader", flush=True)
    # No compatible Release reader currently exists in this owner. The
    # raster-base transferable reader is Debug and cannot enter this role.
    _, record = native.build_reader(expected["source"], dxc, scratch)
    native.retain_isolated_reader(folder, scratch, record)
    reader = folder / "reader" / READER
    record["configuration"] = native.stock.BUILD_SETTINGS
    record["inbox_imports"] = windows_imports(reader)
    reader_id, _ = proof_reader(folder, record, expected["source"], scratch)
    need(native.identity(reader) == reader_id and dxc_identities(dxc) == tools,
         "stock Release reader or DXC changed during preparation")
    shipping.write_new(folder, READER_RECORD, shipping.encode(record))
    raw = shipping.encode(reader_attestation(expected, record, reader_id, tools))
    shipping.write_new(folder, ATTESTATION, raw)
    print("NW45 neutral swatches: independently bound stock Release reader", flush=True)
    return native.digest(raw)


def session_result(folder, work, rows, package_sha):
    lines = read(folder, "events.jsonl").splitlines()
    need(len(lines) == 3, "swatch proof must contain exactly one complete session")
    ready, rendered, shutdown = map(native.rs.load, lines)
    adapter = native.adapter_from(ready, package_sha)
    need(native.encode(rendered) == native.encode(
        {"event": "rendered", "ok": True, "tick": 0, "capture": True, "stats": True, "exit_code": 0}) and
        native.encode(shutdown) == native.encode(
        {"event": "shutdown", "ok": True, "fence_retired": True, "session_renders": 1}),
        "swatch render or fence retirement is missing")
    stats = shipping.object_json(read(folder, "stats.json"))
    expected = dict(adapter, adapter_identity_queried=True, fence_retired=True,
                    package_sha256=package_sha, session_renders=1, width=native.WIDTH, height=native.HEIGHT)
    need(set(expected) <= set(stats) and native.encode({k: stats[k] for k in expected}) == native.encode(expected),
         "swatch stats disagree with the actual protocol, package or adapter")
    # The historic pixel routine writes a PNG. Feed it a fresh private copy,
    # never let the independent verifier mutate the artifact.
    (work / FRAME).write_bytes(read(folder, FRAME))
    frame = native.capture_frame(work, 0, rows)
    # The PNG is ancillary only. Validate identity without requiring equal
    # libz output across Windows and Linux; raw finite RGB/alpha/ROIs were
    # independently rechecked above.
    frame["png_sha256"] = native.digest(read(folder, "presented.png"))
    return adapter, frame


def build(folder, scratch, dxc, plan, reader_dir, expected_reader_attestation):
    expected = context(plan)
    require_windows_owner()
    folder, scratch = fresh_roots(folder, scratch)
    reader_dir = shipping.ordinary_root(reader_dir)
    need(not any(a.is_relative_to(b) or b.is_relative_to(a) for a, b in
                 ((reader_dir, folder), (reader_dir, scratch))), "prepared reader storage must be disjoint")
    source = expected["source"]
    dxc = dxc.resolve(strict=True)
    tools = dxc_identities(dxc)
    raw_attestation = read(reader_dir, ATTESTATION)
    record = shipping.object_json(native.read_bounded(
        shipping.members.member(reader_dir, READER_RECORD), LIMITS[RECEIPT]))
    # Copy only the expected members, then reopen and authenticate the exact
    # staged bytes that will be launched. This never recompiles the reader.
    for name in STOCK_OUTPUTS:
        path = "reader/" + name
        shipping.write_new(folder, path, read(reader_dir, path))
    reader = folder / "reader" / READER
    reader_id, measured = proof_reader(folder, record, source, scratch)
    require_reader_attestation(raw_attestation, expected_reader_attestation, expected, record, reader_id, tools)
    need(tools == {name: measured["binary_identities"][name] for name in tools},
         "current DXC differs from the earlier stock Release preparation")
    shipping.write_new(folder, ATTESTATION, raw_attestation)

    raw, rows = source_and_intervals(source)
    (folder / GRAPH).write_bytes(raw)
    (folder / INTERVALS).write_text(native.encode(rows)+"\n", encoding="utf-8", newline="\n")
    print("NW45 neutral swatches: compile and replay Common package", flush=True)
    graph, package = folder / GRAPH, folder / PACKAGE
    replay = native.prepare_package(graph, package, dxc, scratch / "package")
    arm = {"package": native.identity(package)}
    need(native.identity(reader) == reader_id, "swatch Release reader changed before launch")
    print("NW45 neutral swatches: capture 16 panels in one retired session", flush=True)
    native.capture_session(reader, package, folder, 0, rows, None, time.monotonic() + native.HOST_SECONDS, arm)
    need(native.identity(reader) == reader_id and dxc_identities(dxc) == tools and
         arm["process_exit"] == 0 and not arm["log_errors"], "swatch reader, tools or session changed")
    payload = {**expected, "reader": record, "observed_reader": reader_id, "dxc": tools,
               "replay": replay, "session": arm, "files": inventory(folder)}
    raw_receipt = shipping.encode(payload)
    shipping.write_new(folder, RECEIPT, raw_receipt)
    print("NW45 neutral swatches: bounded Release evidence sealed", flush=True)
    return native.digest(raw_receipt)


def verify(folder, plan, expected_digest, expected_reader_attestation):
    expected = context(plan)
    folder = shipping.ordinary_root(folder)
    files = inventory(folder)
    raw = read(folder, RECEIPT)
    need(native.digest(raw) == expected_digest, "swatch receipt differs from the producer output")
    receipt = shipping.object_json(raw)
    fields = {"reader", "observed_reader", "dxc", "replay", "session", "files"}
    need(set(receipt) == {*expected, *fields} and all(receipt[k] == v for k, v in expected.items()) and
         receipt["files"] == files, "swatch evidence differs from the exact role/source/attempt inventory")
    graph, rows = source_and_intervals(expected["source"])
    need(read(folder, GRAPH) == graph and read(folder, INTERVALS) == (native.encode(rows)+"\n").encode(),
         "swatch graph or rational interval/discriminator table differs from trusted source")
    with tempfile.TemporaryDirectory(prefix="neutral-swatches-verify-") as raw_work:
        work = shipping.owned_scratch_root(raw_work)
        reader, tools = proof_reader(folder, receipt["reader"], expected["source"], work)
        need(receipt["observed_reader"] == reader and
             receipt["dxc"] == {name: tools["binary_identities"][name] for name in
                                ("dxc.exe", "dxcompiler.dll", "dxil.dll")},
             "swatch capture or DXC does not bind the exact stock Release reader/toolchain")
        require_reader_attestation(read(folder, ATTESTATION), expected_reader_attestation, expected,
                                   receipt["reader"], reader, receipt["dxc"])
        package = read(folder, PACKAGE)
        replay = native.replay_package(package, folder / GRAPH, None, work / "replay",
                                       expected_dxc_version=tools["measured_dxc_version"])
        need(receipt["replay"] == replay, "swatch package/compiler replay differs from trusted source")
        adapter, frame = session_result(folder, work, rows, native.digest(package))
        session = receipt["session"]
        observed = {name: native.identity(folder / name) for name in SESSION_FILES}
        need(type(session) is dict and set(session) ==
             {"package", "adapter", "frame", "elapsed_ms", "process_exit", "log_errors", "observed_files"} and
             session["package"] == native.identity(folder / PACKAGE) and session["adapter"] == adapter and
             session["frame"] == frame and session["observed_files"] == observed and
             type(session["process_exit"]) is int and session["process_exit"] == 0 and session["log_errors"] == [] and
             native.stock._integer(session["elapsed_ms"], 0, (native.HOST_SECONDS + native.CLEANUP_SECONDS) * 1000),
             "swatch session receipt differs from independent rational/pixel/protocol checks")
    return {**expected, "status": "verified", "arm": "swatches", "frames": 1, "tested_roi_pixels": 144}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for mode in ("prepare-reader", "build", "verify"):
        command = commands.add_parser(mode)
        command.add_argument("--directory", type=Path, required=True)
        if mode in ("prepare-reader", "build"):
            command.add_argument("--scratch", type=Path, required=True)
            command.add_argument("--dxc", type=Path, required=True)
        if mode == "build":
            command.add_argument("--reader-directory", type=Path, required=True)
        if mode in ("build", "verify"):
            command.add_argument("--expected-reader-attestation", required=True)
        if mode == "verify":
            command.add_argument("--expected-receipt", required=True)
    args = parser.parse_args()
    plan = json.loads(os.environ["PLAN"])
    product_plan.check(plan)
    if args.command == "verify":
        print(native.encode(verify(args.directory, plan, args.expected_receipt,
                                  args.expected_reader_attestation)), flush=True)
        return
    if args.command == "prepare-reader":
        digest = prepare_reader(args.directory, args.scratch, args.dxc, plan)
    else:
        digest = build(args.directory, args.scratch, args.dxc, plan,
                       args.reader_directory, args.expected_reader_attestation)
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as outputs:
        print("digest=" + digest, file=outputs)


if __name__ == "__main__":
    main()
