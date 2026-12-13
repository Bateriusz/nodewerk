"""Run the selected matched retained geometry observation and seal its evidence."""
from dataclasses import replace
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import queue
import re
import struct
import subprocess
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import debris_retained_geometry_reference as ref
from debris_retained_geometry_reference import require
import nw03_compiler as compiler
import nwp_package as nwp
import nwp_retained

PAIR_SECONDS, ARM_SECONDS, CLEANUP_SECONDS = 300, 150, 10
INIT_DISPATCHES = {100: (1, 1, 1), 116: (5, 1, 1), 601: (2, 1, 1)}
FRAME_DISPATCHES = {602: (1, 1, 1), 603: (6, 4, 1)}
ADAPTER_FIELDS = ("adapter_vendor_id", "adapter_device_id", "adapter_subsystem_id", "adapter_luid_low",
                  "adapter_luid_high", "adapter_is_software", "driver_version", "windows_build_number")


def digest(data):
    return sha256(data).hexdigest()


def encoded(value):
    return (json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


class Deadline:
    def __init__(self, expires, prefix):
        self.expires = expires
        self.prefix = prefix
        self.operation = "enter"

    def remaining(self, operation):
        self.operation = operation
        left = self.expires - time.monotonic()
        require(left > 0, f"{self.prefix} deadline expired at {operation}")
        return left

    def call(self, operation, task, *args, **kwargs):
        self.remaining(operation)
        result = task(*args, **kwargs)
        self.remaining(operation)
        return result

    def read(self, path):
        return self.call(f"read {path.name}", path.read_bytes)

    def write(self, path, data):
        self.call(f"write {path.name}", path.write_bytes, data)


def stage_receipt(path, receipt):
    payload = encoded(receipt)
    path.write_bytes(payload)
    return digest(payload)


def install_receipt(staged, destination):
    os.replace(staged, destination)


def save_failure(path, receipt):
    staged = path.with_name("." + path.name + ".failed")
    try:
        stage_receipt(staged, receipt)
        install_receipt(staged, path)
    finally:
        staged.unlink(missing_ok=True)


def seal(path, receipt, deadline):
    """Publish success only when staging and atomic installation finish in time."""
    staged = path.with_name("." + path.name + ".pending")
    installing = False
    try:
        receipt_sha = deadline.call(f"stage {path.name}", stage_receipt, staged, receipt)
        deadline.remaining(f"install {path.name}")
        installing = True
        install_receipt(staged, path)
        deadline.remaining(f"install {path.name}")
        return receipt_sha
    except Exception:
        # Also invalidate success if replacement installed the file before an
        # error was reported by the filesystem or the returning time check.
        for obsolete in (staged, path) if installing else (staged,):
            try:
                obsolete.unlink(missing_ok=True)
            except OSError as cleanup_error:
                receipt.setdefault("secondary_errors", []).append(str(cleanup_error))
        raise


def adapter_identity(event, package_sha, expected_event):
    require(event.get("event") == expected_event and event.get("package_sha256") == package_sha and
            event.get("adapter_identity_queried") is True and
            all(key in event for key in ADAPTER_FIELDS), "missing queried adapter/package identity")
    adapter = {key: event[key] for key in ADAPTER_FIELDS}
    require(adapter["adapter_vendor_id"] == 0x1414 and adapter["adapter_device_id"] == 0x008C and
            adapter["adapter_is_software"] is True and
            all(type(adapter[key]) is int for key in ADAPTER_FIELDS[:5]) and
            (adapter["adapter_luid_low"] or adapter["adapter_luid_high"]) and
            type(adapter["windows_build_number"]) is int and adapter["windows_build_number"] > 0 and
            isinstance(adapter["driver_version"], str) and
            bool(re.fullmatch(r"\d+\.\d+\.\d+\.\d+", adapter["driver_version"])) and
            adapter["driver_version"] != "0.0.0.0", "selected adapter is not queried Windows WARP")
    return adapter


def admitted_package(raw, mode):
    model = nwp.decode_package(raw, allow_dev=False)
    proof = nwp_retained.parse_ownership(model)
    bank, = proof.banks
    require(bank.version == 2 and (bank.width, bank.height) == ref.EXTENT and
            len(proof.body_spans) == 1 and not model.audio_song and
            not any(op.opcode == "frame.select_cue" for op in model.frame),
            "ordinary package is not the neutral standalone RDL2 bank")
    for phase, ops, expected in (("init", model.initialization, INIT_DISPATCHES),
                                 ("frame", model.frame, FRAME_DISPATCHES)):
        actual = [(op.operands[3].value, tuple(arg.value for arg in op.operands[:3]))
                  for op in ops if op.opcode == phase + ".dispatch" and op.operands[3].value in expected]
        require(actual == list(expected.items()), f"{phase} dispatch dimensions or order differ: {actual}")
    roles = [(p.parameter_id, *struct.unpack_from("<3I", p.value, 8))
             for p in model.parameters if p.type == nwp_retained.RECIPE_TYPE]
    expected_roles = [(i, role, ordinal, bank.table)
                      for i, role, ordinal in ((150, 1, 0), (151, 1, 1), (152, 2, 0))]
    require(roles == (expected_roles if mode == "recipe" else []), "neutral raw-role inventory differs")
    names = {"producer_vertices", "producer_indices", "receiver_vertices", "receiver_indices", "attributes", "poses"}
    capacities = [(r.name, r.size_bytes) for r in model.resources if r.resource_id in bank.resources and r.name in names]
    expected_capacities = [("producer_vertices", 1152), ("producer_indices", 144), ("producer_vertices", 9216),
                           ("producer_indices", 1152), ("receiver_vertices", 1536), ("receiver_indices", 288),
                           ("attributes", 64), ("poses", 128)]
    require(sorted(capacities) == sorted(expected_capacities), "neutral fixed capture capacities differ")
    return model, {"table": bank.table, "extent": ref.EXTENT, "raw_roles": roles,
                   "init_dispatches": INIT_DISPATCHES, "frame_dispatches": FRAME_DISPATCHES,
                   "capture_capacities": capacities}


def malformed_controls(model):
    """Require independent raw index, adjacency and owner failures before INIT."""
    receiver = next(p for p in model.parameters if p.type == nwp_retained.RECIPE_TYPE and p.parameter_id == 152)
    face = struct.unpack_from("<I", receiver.value, 32 + 8*10)[0]
    neighbors = struct.unpack_from("<I", receiver.value, 32 + 8*12)[0]
    controls = {}
    for name, offset, word in (("face_index", face + 4, 0xFFFFFFFF), ("normal_csr", neighbors, 1),
                               ("recipe_owner", 16, 1)):
        payload = bytearray(receiver.value)
        struct.pack_into("<I", payload, offset, word)
        mutant = replace(model, parameters=[replace(p, value=bytes(payload)) if p == receiver else p
                                           for p in model.parameters])
        failures = nwp.validate_package_model(mutant)
        require(any(d["code"] == "package_retained_schedule" for d in failures), f"{name} mutant entered INIT")
        controls[name] = next(d["message"] for d in failures if d["code"] == "package_retained_schedule")
    return controls


def verify_calibration(folder, expected, deadline=None):
    read = deadline.read if deadline is not None else Path.read_bytes
    sealed = read(folder / "receipt.json")
    calibration = json.loads(sealed)
    require(digest(sealed) == expected["calibration_sha256"] and calibration["status"] == "pass" and
            calibration["mode"] == "literal" and calibration["frames_captured"] == len(ref.TICKS) and
            calibration["frames_checked"] == len(ref.TICKS) and calibration["capture_bytes"] == 97008 and
            calibration["bindings"] == expected["bindings"] and calibration["adapter"] == expected["adapter"] and
            calibration["source_sha256"] == digest(read(folder / "source.nwgraph")) and
            calibration["oracle_sha256"] == digest(read(folder / "oracle.json")) and
            calibration["package_sha256"] == digest(read(folder / "geometry.nwp")),
            "literal calibration receipt, source, oracle, tools or output changed")
    return calibration


def compile_child(request_path):
    """Run the normal compiler CLI in this bounded child using the admitted helper."""
    import nodewerkc

    request = json.loads(request_path.read_bytes())
    folder = request_path.parent
    tools = request["tools"]
    helper = Path(tools["nw02"]["path"])
    dxc = Path(tools["dxc"]["path"])
    source = folder / "source.nwgraph"
    require(request["mode"] in ("literal", "recipe"), "unknown neutral compile mode")
    require(digest(source.read_bytes()) == request["source_sha256"], "neutral compile source changed")
    verify_tools(tools)
    if request["mode"] == "recipe":
        literal = folder.parent / "literal"
        require(request["calibration"]["bindings"]["tools"] == tools,
                "recipe compiler tools differ from the literal calibration")
        verify_calibration(literal, request["calibration"])
        require(digest((folder / "oracle.json").read_bytes()) == request["oracle_sha256"] and
                (folder / "oracle.json").read_bytes() == (literal / "oracle.json").read_bytes() and
                source.read_bytes() == (literal / "source.nwgraph").read_bytes().replace(
                    b"nw.render.retained_passes@2.0.0", b"nw.render.retained_passes@8.0.0", 1),
                "recipe admission differs from the completed literal source or oracle")
    result = None
    try:
        with compiler._verified_nw02_executable(helper, helper.parent, expected_hash=tools["nw02"]["sha256"]):
            result = nodewerkc.main(["compile-package", str(source), str(folder / "geometry.nwp"),
                                      "--dxc", str(dxc), "--report", str(folder / "build.json"),
                                      "--cache-dir", str(folder.parent / "shader-cache")])
    except Exception as exc:
        if not result:
            raise
        print(f"retained geometry: secondary compiler identity error: {exc}", file=sys.stderr, flush=True)
    finally:
        first_error = sys.exc_info()[0] is not None or bool(result)
        try:
            verify_tools(tools)
        except Exception as exc:
            if not first_error:
                raise
            print(f"retained geometry: secondary tool recheck error: {exc}", file=sys.stderr, flush=True)
    return result


def cleanup_process(proc, deadline, receipt, *, tree=False):
    if proc is None:
        return
    started = time.monotonic()
    deadline = Deadline(min(started + CLEANUP_SECONDS, deadline.expires), deadline.prefix)
    if proc.poll() is not None:
        return
    try:
        if tree and os.name == "nt" and time.monotonic() < deadline.expires:
            # The compile child can own a DXC or NW-02 child. Terminate the
            # process tree within the original cleanup allowance.
            deadline.call("terminate compile process tree", subprocess.run,
                          ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                          capture_output=True, timeout=deadline.remaining("terminate compile process tree"), check=True)
        else:
            proc.kill()
        proc.wait(timeout=deadline.remaining("retire failed process"))
        deadline.remaining("retire failed process")
    except Exception as exc:
        receipt.setdefault("secondary_errors", []).append(f"cleanup: {exc}")
        if proc.poll() is None:
            try:
                proc.kill()
            except OSError as kill_error:
                receipt["secondary_errors"].append(f"cleanup: {kill_error}")
    finally:
        receipt.setdefault("cleanup", []).append({"process": "compiler" if tree else "preview",
                                                  "elapsed_seconds": time.monotonic() - started,
                                                  "return_code": proc.poll()})


def compile_package(folder, deadline, cleanup, receipt):
    process = None
    argv = [sys.executable, str(Path(__file__).resolve()), "--compile-arm", str(folder / "compile-request.json")]
    receipt["compile_command"] = argv
    with (folder / "compiler.log").open("w", encoding="utf-8") as log:
        try:
            deadline.remaining("launch ordinary compiler")
            process = subprocess.Popen(argv, cwd=ref.ROOT, stdout=log, stderr=subprocess.STDOUT)
            receipt["builds_started"] = 1
            require(process.wait(timeout=deadline.remaining("finish ordinary compiler")) == 0,
                    "ordinary compile-package failed; see compiler.log")
            deadline.remaining("finish ordinary compiler")
        finally:
            cleanup_process(process, cleanup, receipt, tree=True)


def capture_geometry(folder, tools, reference, record, stage, cleanup, matching_adapter):
    reader = Path(tools["reader"]["path"])
    stats_path = folder / "stats.json"
    argv = [str(reader), "--package", str(folder / "geometry.nwp"), "--session", "--validation",
            "--allow-software-adapter", "--observe-retained-geometry", "--width", str(ref.EXTENT[0]),
            "--height", str(ref.EXTENT[1]), "--stats-json", str(stats_path), "--capture-dir", str(folder)]
    record.update(reader_command=argv, events=[], init_roles={}, captures=[])
    pending = queue.Queue()
    process = None
    deadline = stage("ready and INIT readback", 60)
    with (folder / "stderr.log").open("w", encoding="utf-8") as errors:
        try:
            deadline.remaining("launch stock preview reader")
            process = subprocess.Popen(argv, cwd=reader.parent, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                       stderr=errors, text=True, encoding="utf-8")
            record["sessions_started"] = 1

            def pump():
                try:
                    for line in process.stdout:
                        pending.put(line)
                finally:
                    pending.put(None)

            thread = threading.Thread(target=pump, daemon=True)
            deadline.call("start native event reader", thread.start)

            def event(operation):
                try:
                    text = deadline.call(operation, pending.get, timeout=deadline.remaining(operation))
                except queue.Empty as exc:
                    raise ValueError(f"retained geometry: native deadline expired at {operation}") from exc
                require(text is not None, f"preview exited at {operation}")
                record.setdefault("event_lines", []).append(text)
                row = json.loads(text)
                require(isinstance(row, dict), f"invalid native event at {operation}")
                record["events"].append(row)
                return row

            def send(command, *, frame_request=False):
                def write():
                    process.stdin.write(command + "\n")
                    process.stdin.flush()
                    if frame_request:
                        record["frames_submitted"] += 1
                deadline.call(f"send {command}", write)

            package_sha = record["package_sha256"]
            adapter = adapter_identity(event("ready"), package_sha, "ready")
            record["adapter"] = adapter
            require(matching_adapter is None or adapter == matching_adapter, "adapter differs from literal calibration")
            send("retained-init")
            require(event("retained INIT") == {"event": "retained-init", "ok": True}, "native retained INIT readback failed")
            for name in ref.INIT_FILES:
                data = deadline.read(folder / name)
                role = {"bytes": len(data), "sha256": digest(data), "checked": False}
                record["init_roles"][name] = role
                deadline.call(f"compare {name}", ref.compare_init, name, data, reference)
                role["checked"] = True
            deadline.remaining("finish INIT comparisons")
            first = None
            for i, tick in enumerate(ref.TICKS):
                deadline = stage(f"frame {i} tick {tick}", 10)
                send(f"render {tick}", frame_request=True)
                row = event(f"rendered tick {tick}")
                require(row == {"event": "rendered", "ok": True, "tick": tick,
                                "capture": True, "stats": True, "exit_code": 0}, f"native frame failed: {row}")
                image_file = f"frame_{i}_tick_{tick}.rgba32f"
                image = deadline.read(folder / f"tick_{tick}.rgba32f")
                deadline.write(folder / image_file, image)
                pose_file = f"pose_{i}.bin"
                pose = deadline.read(folder / pose_file)
                capture = {"tick": tick, "pose": pose_file, "pose_bytes": len(pose),
                           "pose_sha256": digest(pose), "image": image_file, "image_bytes": len(image),
                           "image_sha256": digest(image), "checked": False}
                record["captures"].append(capture)
                record["frames_captured"] += 1
                deadline.call(f"compare pose {i}", ref.compare_pose, pose, reference["frames"][i])
                deadline.call(f"compare presented image {i}", check_image, image)
                stats = deadline.read(stats_path)
                observed = json.loads(stats)
                require(adapter_identity(observed, package_sha, None) == adapter and
                        observed.get("fence_retired") is True and observed.get("session_renders") == i + 1 and
                        observed.get("frames_rendered") == i + 1 and
                        (observed.get("width"), observed.get("height")) == ref.EXTENT and
                        observed.get("post_initialization_allocation_violation") is False,
                        "frame stats disagree with the retired session or WARP identity")
                stats_file = f"frame_{i}_stats.json"
                deadline.write(folder / stats_file, stats)
                if i == 0:
                    first = pose, image
                elif i == len(ref.TICKS) - 1:
                    require(first == (pose, image), "tick-zero return differs in pose or presented output bytes")
                capture.update(stats=stats_file, stats_sha256=digest(stats), adapter=adapter, checked=True)
                record["frames_checked"] += 1
                deadline.remaining("finish frame evidence")
            deadline = stage("normal shutdown", 10)
            send("quit")
            require(event("shutdown") == {"event": "shutdown", "ok": True, "fence_retired": True,
                                           "session_renders": len(ref.TICKS)}, "native shutdown failed to retire fences")
            require(process.wait(timeout=deadline.remaining("retire preview host")) == 0, "native shutdown returned failure")
            deadline.call("join preview event reader", thread.join, timeout=deadline.remaining("join preview event reader"))
            require(deadline.call("check EOF", pending.get, timeout=deadline.remaining("check EOF")) is None and pending.empty(),
                    "unexpected trailing native event")
        finally:
            cleanup_process(process, cleanup, record)


def check_image(image):
    require(len(image) == ref.IMAGE_BYTES, "presented image extent differs")
    require(all(math.isfinite(v) and 0 <= v <= 1 for (v,) in struct.iter_unpack("<f", image)),
            "presented capture has nonfinite or out-of-range channels")


def current_tools(args, reader, receipt, deadline):
    toolchain = json.loads(deadline.read(args.output / "toolchain.json"))
    authenticated = receipt["hosted_reader_binding"]
    helper = deadline.call("reopen established NW-02 helper", compiler._ensure_nw02_digest_binary)
    require(helper is not None, "ordinary stock compilation did not establish the NW-02 source helper")
    paths = {"dxc": args.dxc.resolve(), "reader": reader, "nw02": helper.resolve()}
    tools = {role: {"path": str(path), "sha256": digest(deadline.read(path))} for role, path in paths.items()}
    require(tools["dxc"] == toolchain["files"]["dxc.exe"] and
            tools["reader"]["sha256"] == authenticated["reader_sha256"],
            "neutral tools differ from authenticated stock reader/compiler")
    return tools


def verify_tools(tools, deadline=None):
    read = deadline.read if deadline is not None else Path.read_bytes
    for role, tool in tools.items():
        require(digest(read(Path(tool["path"]))) == tool["sha256"], f"{role} changed during observation")


def _matched_schedules(literal, recipe):
    legacy, _ = admitted_package(literal, "literal")
    sidecars = {p.parameter_id for p in recipe.parameters if p.type == nwp_retained.RECIPE_TYPE}

    def touches_sidecar(op):
        return any(a.type == "resource_ref" and a.value in sidecars for a in op.operands)

    require(recipe.frame == legacy.frame and
            [op for op in recipe.initialization if not touches_sidecar(op)] == legacy.initialization and
            [r for r in recipe.resources if r.resource_id not in sidecars] == legacy.resources and
            [p for p in recipe.parameters if p.parameter_id not in sidecars] == legacy.parameters,
            "neutral pair differs outside the selected geometry storage")


def _run_arm(mode, folder, args, pair_deadline, pair, calibration):
    started = time.monotonic()
    cap = min(started + ARM_SECONDS, pair_deadline.expires)
    arm_deadline = Deadline(cap, mode)
    arm_deadline.remaining("start arm")
    record = {"mode": mode, "status": "fail", "builds_started": 0, "sessions_started": 0,
              "frames_submitted": 0, "frames_captured": 0, "frames_checked": 0, "stages": [], "capture_bytes": 0}
    pair["arms"][mode] = record
    phase = arm_deadline
    phase_started = started
    cleanup_deadline = Deadline(cap, mode + " cleanup")

    def close_stage(*, failed=False):
        if record["stages"] and "elapsed_seconds" not in record["stages"][-1]:
            row = record["stages"][-1]
            row["elapsed_seconds"] = time.monotonic() - phase_started
            if pair.get("live_progress"):
                disposition = "FAIL" if failed else "END"
                print(f"{disposition} retained geometry {mode}: {row['name']} "
                      f"({row['elapsed_seconds']:.3f}s)", flush=True)

    def stage(name, seconds):
        nonlocal phase, phase_started
        phase.remaining("leave " + phase.prefix)
        close_stage()
        phase_started = time.monotonic()
        phase = Deadline(min(cap - CLEANUP_SECONDS, phase_started + seconds), mode + " " + name)
        record["stages"].append({"name": name, "limit_seconds": seconds})
        phase.remaining("begin " + name)
        if pair.get("live_progress"):
            print(f"START retained geometry {mode}: {name} (maximum {seconds}s)", flush=True)
        return phase

    receipt_path = folder / "receipt.json"
    try:
        setup = stage("setup and source admission", 30)
        setup.call("create arm output", folder.mkdir)
        tools = pair.get("tools")
        if mode == "literal" and tools is None:
            stock = pair["stock"]
            tools = current_tools(args, pair["reader_path"], stock, setup)
            pair["tools"] = tools
            pair["bindings"] = {"engine_revision": stock["engine_revision"], "engine_tree": stock["engine_tree"],
                                "stock_source_sha256": stock["source_sha256"],
                                "reader_build_receipt_sha256": stock["hosted_reader_binding"]["receipt_sha256"],
                                "bootstrap_sha256": digest(setup.read(args.output / "bootstrap-provenance.json")),
                                "toolchain_sha256": digest(setup.read(args.output / "toolchain.json")),
                                "tools": tools}
        if mode == "recipe":
            setup.call("authenticate literal calibration for compile", verify_calibration,
                       folder.parent / "literal", calibration, setup)
            verify_tools(tools, setup)
        record["bindings"] = pair["bindings"]
        document = setup.call("project frozen neutral source", ref.neutral_document)
        source = setup.call("form ordinary neutral source", ref.source_text, document, mode)
        if mode == "literal":
            reference = setup.call("freeze independent source oracle", ref.make_reference, document)
            oracle = setup.call("serialize independent source oracle", encoded, reference)
        else:
            oracle = setup.read(folder.parent / "literal" / "oracle.json")
            reference = setup.call("reopen literal source oracle", json.loads, oracle)
        record.update(source_sha256=digest(source), oracle_sha256=digest(oracle), fixture_sha256=ref.FIXTURE_SHA256)
        if calibration is not None:
            record["calibration_sha256"] = calibration["calibration_sha256"]
        setup.write(folder / "source.nwgraph", source)
        setup.write(folder / "oracle.json", oracle)
        request = {"mode": mode, "tools": tools, "calibration": calibration,
                   "source_sha256": record["source_sha256"], "oracle_sha256": record["oracle_sha256"]}
        setup.write(folder / "compile-request.json", encoded(request))
        compile_package(folder, setup, cleanup_deadline, record)
        build_report = setup.read(folder / "build.json")
        source_graph = json.loads(build_report)["source_graph"]
        source_digest = source_graph["canonical_semantic_digest"]
        require(source_graph["semantic_digest_test_identity"] is False and
                bool(re.fullmatch(r"(?:sha256:v1:)?[0-9a-f]{64}", source_digest)),
                "compile report lacks authoritative C++ NW-02 source identity")
        raw = setup.read(folder / "geometry.nwp")
        model, schedule = setup.call("admit neutral INIT and FRAME ownership/dispatch", admitted_package, raw, mode)
        record.update(package_sha256=digest(raw), build_report_sha256=digest(build_report),
                      source_semantic_digest=source_digest, schedule=schedule)
        if mode == "recipe":
            setup.call("compare literal and recipe schedules", _matched_schedules,
                       setup.read(folder.parent / "literal" / "geometry.nwp"), model)
            record["package_negative_controls"] = setup.call("reject malformed pre-INIT controls", malformed_controls, model)
        verify_tools(tools, setup)
        capture_geometry(folder, tools, reference, record, stage, cleanup_deadline,
                         None if calibration is None else calibration["adapter"])
        verify_tools(tools, phase)
        require(digest(phase.read(folder / "geometry.nwp")) == record["package_sha256"] and
                digest(phase.read(folder / "source.nwgraph")) == record["source_sha256"] and
                digest(phase.read(folder / "oracle.json")) == record["oracle_sha256"],
                "neutral inputs changed during native observation")
        phase.remaining("finish native input recheck")
        close_stage()
        record["capture_bytes"] = capture_bytes(record)
        require(record["capture_bytes"] == 97008 and record["frames_checked"] == 4,
                "neutral observation did not retain all 97,008 bytes and four frames")
        phase = arm_deadline
        record.update(status="pass", elapsed_before_seal_seconds=time.monotonic() - started)
        record["receipt_sha256"] = seal(receipt_path, record, arm_deadline)
        record["elapsed_seconds"] = time.monotonic() - started
        return record
    except Exception as exc:
        close_stage(failed=True)
        record.update(status="fail", capture_bytes=capture_bytes(record), elapsed_seconds=time.monotonic() - started,
                      failure={"mode": mode, "stage": phase.prefix, "operation": phase.operation, "message": str(exc)})
        if folder.is_dir():
            try:
                save_failure(receipt_path, record)
            except Exception as write_error:
                record.setdefault("secondary_errors", []).append(f"arm failure receipt: {write_error}")
        raise


def capture_bytes(record):
    return (sum(role["bytes"] for role in record.get("init_roles", {}).values()) +
            sum(frame["pose_bytes"] + frame["image_bytes"] for frame in record.get("captures", ())))


def _pair_counts(observation, pair, started):
    arms = pair["arms"]
    observation.update(arms=arms, arms_started=len(arms),
                       builds_started=sum(a["builds_started"] for a in arms.values()),
                       sessions_started=sum(a["sessions_started"] for a in arms.values()),
                       frames_submitted=sum(a["frames_submitted"] for a in arms.values()),
                       frames_captured=sum(a["frames_captured"] for a in arms.values()),
                       frames_checked=sum(a["frames_checked"] for a in arms.values()),
                       capture_bytes=sum(a["capture_bytes"] for a in arms.values()),
                       bindings=pair.get("bindings"), elapsed_before_seal_seconds=time.monotonic() - started)


def run_pair(args, reader, out, receipt, *, observed_binding=None):
    started = time.monotonic()
    pair_deadline = Deadline(started + PAIR_SECONDS, "geometry pair")
    pair = {"arms": {}, "stock": receipt, "reader_path": reader}
    if observed_binding is not None:
        pair.update(bindings=observed_binding, tools=observed_binding["tools"], live_progress=True)
    observation = {"status": "fail", "deadline_seconds": PAIR_SECONDS, "arms_started": 0}
    receipt["geometry_pair"] = observation
    path = out / "observation.json"
    try:
        literal_path = out / "literal"
        literal = _run_arm("literal", literal_path, args, pair_deadline, pair, None)
        pair_deadline.remaining("start literal-to-recipe handoff")
        calibration = {"calibration_sha256": literal["receipt_sha256"],
                       "bindings": literal["bindings"], "adapter": literal["adapter"]}
        pair_deadline.call("check completed literal calibration", verify_calibration,
                           literal_path, calibration, pair_deadline)
        observation["calibration_sha256"] = calibration["calibration_sha256"]
        pair_deadline.remaining("allow recipe arm start after literal seal")
        _run_arm("recipe", out / "recipe", args, pair_deadline, pair, calibration)
        _pair_counts(observation, pair, started)
        require((observation["builds_started"], observation["sessions_started"], observation["frames_captured"],
                 observation["capture_bytes"]) == (2, 2, 8, 194016), "matched neutral observation inventory differs")
        observation["status"] = receipt["status"] = "pass"
        seal(path, receipt, pair_deadline)
    except Exception as exc:
        _pair_counts(observation, pair, started)
        failing_arm = next((a["failure"] for a in pair["arms"].values() if "failure" in a), None)
        observation.update(status="fail", elapsed_seconds=time.monotonic() - started,
                           failure=failing_arm or {"mode": "pair", "stage": "geometry pair",
                                                   "operation": pair_deadline.operation, "message": str(exc)})
        receipt.update(status="fail", failure=str(exc))
        try:
            save_failure(path, receipt)
        except Exception as write_error:
            observation.setdefault("secondary_errors", []).append(f"enclosing failure receipt: {write_error}")
            print(f"retained geometry: enclosing failure receipt: {write_error}", file=sys.stderr, flush=True)
        raise
    finally:
        print(json.dumps({"geometry_pair_status": observation["status"], "arms_started": observation["arms_started"],
                          "elapsed_seconds_including_terminal_publication": time.monotonic() - started}), flush=True)


if __name__ == "__main__":
    require(len(sys.argv) == 3 and sys.argv[1] == "--compile-arm", "expected the private bounded compile invocation")
    sys.exit(compile_child(Path(sys.argv[2])))
