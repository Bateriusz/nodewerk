"""Owned focused NW-247 WARP producer and independent FHD evidence receiver."""
from __future__ import annotations

import argparse
import collections
from functools import partial
from hashlib import file_digest, sha256
import json
import math
import os
from pathlib import Path, PureWindowsPath
import queue
import shutil
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory, mkdtemp
import threading
import time
from zipfile import ZipFile
from unittest.mock import patch

HERE = Path(__file__).resolve()
ROOT = HERE.parents[3]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci")]
import bunt_raster_native as engine
import debris_retained_geometry as guard
import development
import focused_native_setup as focused
import nw03_compiler as compiler
import nwp_retained
import raster_shader_verify as raster
import runner_budget
from linux_owned import Command, LinuxOwner
from screen_layer_subtract_native import owned_environment, verify_reader_inputs
from solid_surface_shader_verify import SolidSurfaceReplay, shared_replay_archive

import nw247_grouped_init_overlay as overlay
import nw247_grouped_source as source
from nw247_grouped_source import EXTENT, NAMES, TICKS, need

SELECTOR = "tests/pr_focused/test_ci_nw247_grouped_deformation.py::test_nw247_grouped_deformation_windows"
ROLE = "focused-neutral-grouped-deformation.v1"
EVIDENCE = "nw247-grouped-deformation"
GENERATED = ("CMakeLists.txt", "package_player.h", "package_player.cpp", "nw_studio_preview_host.cpp")
EXTRA = (source.FIXTURE, *source.TEMPLATE, SELECTOR.split("::")[0], "tests/nw06_raster_package_contract.cpp")
WINDOWS, SETUP, SOURCE, CAPTURE, RETIRE = 780, 460, 180, 120, 20
LINUX, REPLAY = 600, 450
BYTES = 1920 * 1080 * 16
RAW_LIMIT = 256 * 1024**2
EVENT_LIMIT = 64*1024
STDERR_LIMIT = 2*1024**2
TAIL_LIMIT = 8192
FLAGS = ("-HV", "2021", "-O2", "-Qstrip_reflect", "-Qstrip_debug")
BEND_INTERVAL = {"pre": (), "base": ((0xc096f28d, 0x4096f28d, 0),),
                 "edit": ((0xc0a7eb04, 0x40a7eb04, 0),)}


def digest(path):
    need(path.is_file() and not path.is_symlink(), "not an ordinary file: " + path.name)
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def json_object(path):
    return focused.read(path)


def json_events(path, *, lines=False):
    need(path.is_file() and not path.is_symlink() and 0 < path.stat().st_size <= EVENT_LIMIT,
         "missing or oversized event sequence")
    raw = path.read_bytes()
    values = [json.loads(row) for row in raw.splitlines()] if lines else json.loads(raw)
    need(type(values) is list and len(values) <= 16 and all(type(row) is dict for row in values),
         "invalid event sequence")
    return values


def check_inventory(root):
    members = list(root.rglob("*"))
    need(all(not p.is_symlink() and not getattr(p, "is_junction", lambda: False)() for p in members),
         "linked evidence member")
    files = [p for p in members if p.is_file()]
    need(len(files) <= 512 and sum(p.stat().st_size for p in files) <= RAW_LIMIT,
         "grouped evidence inventory exceeds frozen bound")


def check_grouped(folder, package, expected):
    record = json_object(folder / "grouped-init.json")
    need(set(record) == {"package_sha256", "all_readbacks_completed", "buffers"} and
         record["package_sha256"] == package and record["all_readbacks_completed"] is True and
         type(record["buffers"]) is list and len(record["buffers"]) == len(expected), "wrong grouped copy receipt")
    actual = []
    previous = 0
    extended = {"submitted_fence", "completed_fence", "sha256"}
    for item, wanted in zip(record["buffers"], expected, strict=True):
        need(type(item) is dict and set(item) == set(wanted) | extended and
             all(type(item[k]) is type(v) and item[k] == v for k,v in wanted.items()),
             "readback role differs from relocated owner and resource admission")
        submitted, completed = item["submitted_fence"], item["completed_fence"]
        need(type(submitted) is int and type(completed) is int and
             previous < submitted <= completed < 2**64-1 and (previous == 0 or submitted == previous + 1),
             "missing or unordered fenced copy")
        previous = submitted
        path = folder / wanted["file"]
        need(path.stat().st_size == wanted["bytes"] and digest(path) == item["sha256"],
             "changed or partial exact readback")
        actual.append(item)
    return actual


def frame_readback(path):
    need(path.stat().st_size == BYTES, "FHD frame has the wrong extent or format")
    return digest(path)


def rendered(stdout, commands, ticks, package, adapter):
    need(commands == [{"command":"grouped-init"}, *({"command":f"render {tick}"} for tick in ticks), {"command":"quit"}],
         "wrong grouped session commands")
    need(len(stdout) == len(commands)+1 and
         guard.adapter_identity(stdout[0], package, "ready") == adapter and
         stdout[1] == {"event": "grouped-init", "ok": True},
         "missing grouped INIT or WARP ready event")
    for event,tick in zip(stdout[2:-1],ticks,strict=True):
        engine.check_rendered(event,tick)
    need(stdout[-1] == {"event":"shutdown","ok":True,"fence_retired":True,"session_renders":len(ticks)},
         "final fence did not retire")


def capture_session(reader, package, name, directory, observed, work, cleanup):
    directory.mkdir()
    ticks = TICKS[name]
    sha = digest(package)
    record = observed["package"]
    need(sha == record["sha256"], "foreign Windows package")
    args = [str(reader), "--package", str(package), "--session", "--allow-software-adapter",
            "--software-adapter-only", "--validation", "--width", "1920", "--height", "1080",
            "--stats-json", str(directory/"stats.json"), "--capture-dir", str(directory),
            "--grouped-package-sha256", sha]
    events, commands, captures = [], [], []
    pending = queue.Queue(maxsize=32)
    with (directory/"stdout.jsonl").open("xb", buffering=0) as stdout, \
         (directory/"stderr.log").open("xb", buffering=0) as stderr, \
         (directory/"commands.jsonl").open("xb", buffering=0) as journal:
        proc = subprocess.Popen(args,cwd=reader.parent,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE)
        stderr_failed = threading.Event()
        stderr_tail = bytearray()

        def pump():
            try:
                retained = 0
                for _ in range(16):
                    line = proc.stdout.readline(EVENT_LIMIT+1)
                    if not line:
                        pending.put(None)
                        return
                    retained += len(line)
                    need(retained <= EVENT_LIMIT,"cumulative reader stdout exceeds evidence bound")
                    stdout.write(line)
                    pending.put(json.loads(line))
                pending.put(ValueError("unexpected extra reader output"))
            except (OSError, ValueError) as error:
                pending.put(error)

        def pump_stderr():
            retained = 0
            try:
                for chunk in iter(lambda: proc.stderr.read1(4096),b""):
                    stderr_tail.extend(chunk)
                    del stderr_tail[:-TAIL_LIMIT]
                    available = max(0,STDERR_LIMIT-retained)
                    taken = min(len(chunk),available)
                    if taken:
                        stderr.write(chunk[:taken])
                        retained += taken
                    if taken != len(chunk) and not stderr_failed.is_set():
                        stderr_failed.set()
                        pending.put(ValueError("cumulative reader stderr exceeds evidence bound"))
            except OSError as error:
                stderr_failed.set()
                pending.put(error)

        thread = threading.Thread(target=pump, daemon=True)
        logs = threading.Thread(target=pump_stderr,daemon=True)
        thread.start()
        logs.start()

        def event():
            row = pending.get(timeout=work.remaining("reader stdout"))
            need(type(row) is dict, "missing or malformed reader event: " + str(row))
            events.append(row)
            return row

        def send(command):
            work.remaining(command)
            row = {"command": command}
            journal.write(json.dumps(row).encode("ascii")+b"\n")
            commands.append(row)
            proc.stdin.write((command+"\n").encode("ascii"))
            proc.stdin.flush()

        try:
            ready = event()
            if ready.get("event") == "init-failed":
                code = ready.get("exit_code")
                need(type(code) is int and code != 0, "malformed reader initialization failure")
                raise ValueError(f"native reader initialization failed before WARP ready (exit={code})")
            adapter = guard.adapter_identity(ready, sha, "ready")
            need(observed["adapter"] in (None, adapter), "WARP identity changed between sessions")
            observed["adapter"] = adapter
            send("grouped-init")
            need(event() == {"event":"grouped-init","ok":True}, "grouped INIT copy stopped")
            buffers = work.call("verify INIT manifest and readbacks", check_grouped, directory, sha, record["geometry"])
            for tick in ticks:
                send(f"render {tick}")
                engine.check_rendered(event(),tick)
                path = directory / f"tick_{tick}.rgba32f"
                captures.append({"tick":tick,"sha256":work.call("hash exact FHD readback",frame_readback,path)})
            send("quit")
            event()
            rendered(events,commands,ticks,sha,adapter)
            need(proc.wait(timeout=work.remaining("reader process exit")) == 0, "reader quit failed")
            logs.join(timeout=work.remaining("stderr EOF"))
            need(not logs.is_alive() and not stderr_failed.is_set(),"reader stderr did not retire inside its evidence bound")
            need(pending.get(timeout=work.remaining("stdout EOF")) is None and pending.empty(), "extra reader events")
        finally:
            guard.cleanup_process(proc,cleanup,{},tree=True)
            errors = sys.exc_info()[1]
            try:
                logs.join(timeout=max(0.,min(1.,cleanup.expires-time.monotonic())))
                if stderr_failed.is_set():
                    (directory/"stderr-tail.log").write_bytes(stderr_tail)
                engine.save(directory/"events.json",events)
            except OSError as save_failure:
                if errors is None:
                    raise
                errors.add_note(str(save_failure))
    stats = json_object(directory/"stats.json")
    check_stats(stats, sha, ticks, adapter)
    need(digest(package) == sha and digest(reader) == observed["reader_sha256"], "native inputs changed")
    return dict(command=args, package_sha256=sha, reader_sha256=observed["reader_sha256"], return_code=0,
                buffers=buffers, captures=captures, stats_sha256=digest(directory/"stats.json"),
                events=events, commands=commands)


def check_stats(stats, package, ticks, adapter):
    need(stats["package_sha256"] == package and (stats["width"],stats["height"]) == EXTENT and
         stats["fence_retired"] is True and stats["session_renders"] == stats["frames_rendered"] == len(ticks) and
         stats["post_initialization_allocation_violation"] is False and
         all(stats.get(k) == v for k,v in adapter.items()), "reader statistics/adapter/final fence do not agree")


def build_reader(stage, scratch, context, prepared, expires):
    cmake_source = scratch / "diagnostic-cmake"
    overlay.stage_cmake(ROOT, cmake_source)
    ordinary = engine.build_reader

    def specialized(repo, runtime, out, identity, *, build_slots, run):
        def private_run(command, **kwargs):
            command = list(command)
            if command[:3] == ["cmake","-S",repo/"src/studio"]:
                command[2] = cmake_source
            return run(command, **kwargs)
        return ordinary(repo,runtime,out,identity,build_slots=build_slots,run=private_run)

    with patch.object(engine, "build_reader", specialized):
        bound, _ = focused.build_reader(stage/"reader", scratch, context, extra_inputs=EXTRA,
            setup_seconds=SETUP+RETIRE, expires=expires,
            prepared_runtime=(prepared["started"],prepared["tools"],prepared["nw02"]))
    observer = stage / "observer"
    observer.mkdir()
    reader = Path(bound["tools"]["reader"]["path"])
    shutil.copyfile(cmake_source/"CMakeLists.txt",observer/"CMakeLists.txt")
    for name in GENERATED[1:]:
        shutil.copyfile(reader.parent/"generated/nw08-authoring-runtime"/name,observer/name)


def windows_phase(phase, scratch, cutoff):
    context = focused.focused_context(SELECTOR)
    work = guard.Deadline(cutoff, "NW-247 " + phase)
    cleanup = guard.Deadline(cutoff+RETIRE,"NW-247 retirement")
    stage, runtime = scratch/"evidence", scratch/"runtime"
    directory = stage/"reader"
    if phase == "graphics":
        focused.prepare_graphics_tools(directory,work,cleanup)
        return
    if phase == "runtime":
        began = time.monotonic()
        tools = focused.prepare_reader_runtime(directory,scratch,context,work,cleanup,minimal=True)
        helper = runtime/"nw_graph_cli.exe"
        identity = dict(path=str(helper),sha256=digest(helper))
        with compiler._verified_nw02_executable(helper,runtime,expected_hash=identity["sha256"]):
            work.remaining("NW02 custody")
        engine.save(scratch/"runtime.json",dict(identity=context,started=began,tools=tools,nw02=identity))
        return
    prepared = json_object(scratch/"runtime.json")
    need(prepared["identity"] == context, "foreign runtime predecessor")
    if phase == "reader":
        build_reader(stage,scratch,context,prepared,cleanup.expires)
        return
    if phase == "packages":
        dx = prepared["tools"]["files"]
        tools = dict(nw02=prepared["nw02"],dxc=dx["dxc.exe"],**{dll:dx[dll] for dll in focused.DXC_FILES[1:]})
        focused.recorded_tools({"tools":tools},prepared["tools"],reader_required=False)
        guard.verify_tools(tools,work)
        helper = tools["nw02"]
        env = {**os.environ,"NW_CI_SHARED_DIGEST_HELPER":helper["path"],
               "NW_CI_SHARED_DIGEST_SHA256":helper["sha256"],"NW_CI_SHARED_DIGEST_SOURCE":context["source_sha"]}
        source.stage(ROOT,stage/"source")
        packages = stage/"packages"
        packages.mkdir()
        for name in NAMES:
            focused.setup_command(work,cleanup,[sys.executable,"-B",ROOT/"tools/nodewerkc.py","compile-package",
                stage/"source"/(name+".nwgraph"),packages/(name+".nwp"),"--dxc",tools["dxc"]["path"],
                "--cache-dir",scratch/"package-cache","--report",packages/(name+".json")],cwd=Path.cwd(),
                log=packages/(name+".log"),env=env,timeout=SOURCE)
        with compiler._verified_nw02_executable(Path(helper["path"]),runtime,expected_hash=helper["sha256"]):
            packages = work.call("bind four ordinary packages",source.bind_packages,stage/"source",packages)
        engine.save(stage/"packages.json", {k:{key:v[key] for key in ("sha256","graph_sha256","geometry")}
                                            for k,v in packages.items()})
        guard.verify_tools(tools,work)
        return
    need(phase == "capture", "unknown owned Windows phase")
    bound = json_object(directory/"setup.json")
    need(bound["identity"] == context, "foreign reader predecessor")
    guard.verify_tools(bound["tools"],work)
    inputs = stage/"reader-inputs"
    inputs.mkdir()
    for key in ("reader","nw02"):
        path = Path(bound["tools"][key]["path"])
        work.call("keep exact reader input",shutil.copyfile,path,inputs/path.name)
    for name in focused.RUNTIME_HEADERS:
        work.call("keep exact generated header",shutil.copyfile,runtime/"shaders/generated"/name,inputs/name)
    verify_reader_inputs(inputs,bound)
    (stage/"captures").mkdir()
    receipt = dict(identity=context,adapter=None,reader_sha256=bound["tools"]["reader"]["sha256"],sessions={})
    packages = json_object(stage/"packages.json")
    reader = Path(bound["tools"]["reader"]["path"])
    for name in NAMES:
        observed = dict(adapter=receipt["adapter"],reader_sha256=receipt["reader_sha256"],package=packages[name])
        receipt["sessions"][name] = capture_session(reader,stage/"packages"/(name+".nwp"),name,
            stage/"captures"/name,observed,work,cleanup)
        receipt["adapter"] = observed["adapter"]
    guard.verify_tools(bound["tools"],work)
    engine.save(stage/"receipt.json",receipt)


def produce():
    context = focused.focused_context(SELECTOR)
    need(development.selectors(os.environ["FOCUSED_TESTS_JSON"]) == [SELECTOR], "need one focused selector")
    out = ROOT/"build/pr-focused/evidence"/EVIDENCE
    out.mkdir(parents=True)
    scratch = Path(mkdtemp(prefix=EVIDENCE+"-",dir=os.environ["RUNNER_TEMP"])).resolve()
    need(not scratch.is_relative_to(ROOT) and shutil.disk_usage(scratch).free >= 1024**3,
         "one GiB of private scratch must be available")
    (scratch/"evidence/reader").mkdir(parents=True)
    owner = runner_budget.OwnedBuilds(WINDOWS,SETUP,SETUP,RETIRE)
    started = time.monotonic()
    setup_end = min(started+SETUP,owner.work_end-CAPTURE)
    timing = {}

    def run(name, slots, family, *, cutoff):
        began = time.monotonic()
        remaining = cutoff-began
        need(remaining > 0, "deadline before " + name)
        working = scratch/(name+"-worker")
        working.mkdir()
        group = runner_budget.OwnedBuilds(remaining,remaining,remaining,RETIRE,hard_end=owner.hard_end)
        group.call("nw247/" + name,family,[sys.executable,"-B",HERE,"_windows",name,str(scratch),str(group.work_end)],
                   cwd=working,env=owned_environment(working,slots),phase="build")
        timing[name] = dict(seconds=time.monotonic()-began,slots=slots,start=began-started)

    def dependencies(slots, family):
        run("runtime",slots,family,cutoff=setup_end)

        def child(name, allocated, _):
            cutoff = setup_end if name == "reader" else min(time.monotonic()+SOURCE,owner.work_end-CAPTURE)
            run(name,allocated,family,cutoff=cutoff)
        runner_budget.run_independent_owned(
            [(name,ROLE,partial(child,name)) for name in ("reader","packages")],owner=owner,total=slots).require_success()

    phase = "setup and packages"
    try:
        slots = runner_budget.hosted_build_slots()
        runner_budget.run_independent_owned([
            ("dependencies",ROLE,dependencies),("graphics",ROLE,partial(run,"graphics",cutoff=setup_end))
        ],owner=owner,total=slots).require_success()
        phase = "exclusive Windows WARP capture"
        run("capture",1,owner.family(),cutoff=min(time.monotonic()+CAPTURE,owner.work_end))
        phase = "evidence seal"
        stage = scratch/"evidence"
        receipt = json_object(stage/"receipt.json")
        receipt.update(timing=timing,cpu_slots=slots)
        engine.save(stage/"receipt.json",receipt)
        seal = guard.Deadline(min(owner.hard_end,time.monotonic()+RETIRE),"NW-247 evidence seal")
        seal.call("validate evidence inventory",check_inventory,stage)
        seal.call("copy retired evidence",shutil.copytree,stage,out,dirs_exist_ok=True)
        seal.call("remove retired private scratch",shutil.rmtree,scratch)
        focused.seal(out,ROLE,context,seal)
    except BaseException as error:
        try:
            stop = guard.Deadline(owner.hard_end,"NW-247 stop receipt")
            stop.call("record first cause",guard.save_failure,out/"stopped.json",
                      dict(status="stopped",phase=phase,reason=str(error)))
            # Preserve bounded evidence already made by the retired child.
            partial_evidence = scratch/"evidence"
            for member in sorted(partial_evidence.rglob("*")):
                if member.is_file() and not member.is_symlink() and member.suffix in (".log",".json",".jsonl"):
                    if member.stat().st_size > 2*1024**2:
                        continue
                    destination = out/"stopped-evidence"/member.relative_to(partial_evidence)
                    destination.parent.mkdir(parents=True,exist_ok=True)
                    stop.call("retain first-failure evidence",shutil.copyfile,member,destination)
        except BaseException as secondary:
            error.add_note("stopped evidence: "+str(secondary))
        raise


def frame_cmp(base, edit, linked):
    left, shifted = (763,748), (1055,680)

    def pixel(path, xy):
        with path.open("rb") as f:
            f.seek(16*(1920*xy[1]+xy[0]))
            raw = f.read(16)
        value = struct.unpack("<4f",raw)
        need(all(math.isfinite(c) and 0 <= c <= 1 for c in value) and value[3] == 1, "invalid ROI RGBA")
        return raw, value

    def visible(value):
        return max(round(255*c) for c in value[:3]) >= 1

    orig, changed = pixel(base,left), pixel(edit,left)
    need(orig[0] == struct.pack("<4f",0,0,0,1) and visible(changed[1]) and orig[0] != changed[0],
         "clear-to-strip FHD ROI did not respond")
    before, after = pixel(base,shifted), pixel(edit,shifted)
    need(visible(before[1]) and before[0] == after[0], "rotated-grid stable FHD ROI changed")
    a,b,a2 = linked
    need(same_bytes(base,a) and same_bytes(edit,b) and same_bytes(a,a2), "direct/linked FHD or A/B/A restoration differs")
    return dict(changed=dict(pixel=list(left),before=list(orig[1]),after=list(changed[1])),
                stable=dict(pixel=list(shifted),rgba=list(before[1])), exact_linked=True)


def same_bytes(a,b):
    if a.stat().st_size != b.stat().st_size:
        return False
    with a.open("rb") as left, b.open("rb") as right:
        for x in iter(lambda:left.read(1024**2),b""):
            if x != right.read(1024**2):
                return False
        return not right.read(1)


def verify_session(folder,name,expected_receipt,package,reader_sha,adapter):
    ticks = TICKS[name]
    stdout = json_events(folder/"stdout.jsonl",lines=True)
    commands = json_events(folder/"commands.jsonl",lines=True)
    need(stdout == json_events(folder/"events.json") == expected_receipt["events"] and
         commands == expected_receipt["commands"], "structured/stdout/command receipt differs")
    rendered(stdout,commands,ticks,package["sha256"],adapter)
    need(expected_receipt["return_code"] == 0 and expected_receipt["reader_sha256"] == reader_sha and
         expected_receipt["package_sha256"] == package["sha256"], "foreign reader/package or stopped session")
    buffers = check_grouped(folder,package["sha256"],package["geometry"])
    need(buffers == expected_receipt["buffers"], "geometry manifest custody differs")
    names = {"groups":"grouped-init.json","stats":"stats.json","stdout":"stdout.jsonl","stderr":"stderr.log",
             "events":"events.json","commands":"commands.jsonl"}
    expected = set(names.values()) | {r["file"] for r in buffers}
    captures = []
    for tick in ticks:
        path = folder/f"tick_{tick}.rgba32f"
        expected.add(path.name)
        captures.append(dict(tick=tick,sha256=frame_readback(path)))
        # Full-frame checks are streamed by the independent receiver.
        with path.open("rb") as frame:
            for slab in iter(lambda: frame.read(1024**2), b""):
                need(all(a == 1.0 and 0 <= r <= 1 and 0 <= g <= 1 and 0 <= b <= 1
                         for r,g,b,a in struct.iter_unpack("<4f",slab)), "nonfinite or invalid FHD capture pixel")
    need(captures == expected_receipt["captures"] and {p.name for p in folder.iterdir()} == expected,
         "exact frame or session inventory differs")
    actual_stats = folder/"stats.json"
    check_stats(json_object(actual_stats),package["sha256"],ticks,adapter)
    need(digest(actual_stats) == expected_receipt["stats_sha256"], "statistics digest differs")
    argv = expected_receipt["command"]
    output = PureWindowsPath(argv[14])
    need(len(argv) == 17 and output.name == name and output.parent.name == "captures" and
         PureWindowsPath(argv[0]).name == "nodewerk-studio-preview.exe" and
         PureWindowsPath(argv[2]) == output.parent.parent/"packages"/(name+".nwp") and
         argv[1] == "--package" and argv[3:13] == ["--session","--allow-software-adapter","--software-adapter-only",
             "--validation","--width","1920","--height","1080","--stats-json",str(output/"stats.json")] and
         argv[13] == "--capture-dir" and argv[15:] == ["--grouped-package-sha256",package["sha256"]],
         "ordinary private reader invocation does not match the accepted session")
    return buffers


def angle(a,b):
    av = tuple(v/math.hypot(*a) for v in a)
    bv = tuple(v/math.hypot(*b) for v in b)
    cross = tuple(av[j]*bv[k]-av[k]*bv[j] for j,k in ((1,2),(2,0),(0,1)))
    return math.degrees(math.atan2(math.hypot(*cross),sum(x*y for x,y in zip(av,bv,strict=True))))


def verify_geometry(evidence,packages,buffers,reference):
    from nw06_retained_geometry_wire import DEFORMED_TYPE
    from nwp_retained_geometry_recipe import decode
    need(set(reference) == set(source.SCENES), "foreign independent geometry modes")
    raw_modes = {}
    stats = {}
    for name in NAMES:
        folder = evidence/"captures"/name
        model = packages[name]["model"]
        ownership = nwp_retained.parse_ownership(model)
        stats[name] = []
        for i,bank in enumerate(ownership.banks):
            selected = [r for r in buffers[name] if r["owner"] == bank.table]
            vertices,indices,*arguments = [(folder/r["file"]).read_bytes() for r in selected]
            need(indices == struct.pack("<1284I",*range(1284)) and
                 all(data == source.expected_args(row) for data,row in zip(arguments,selected[2:],strict=True)),
                 "exact native index bytes or draw arguments differ")
            if name == "linked":
                mode = ("base","edit")[i]
                need((vertices,indices,arguments) == raw_modes[mode], "linked/direct exact geometry differs")
                continue
            raw_modes[name] = (vertices,indices,arguments)
            sidecars = [decode(p, static_group=True) for p in model.parameters if p.type == DEFORMED_TYPE]
            first = 0
            for rgr in sidecars:
                table = rgr.tables
                role = rgr.ordinal
                placements = reference[name][role]
                need(len(placements) == len(table["Placement"]), "frozen independent placement count differs")
                alias = {}
                errors = dict(position=0.0, source=0.0, uv=0.0, angle=0.0, length=0.0)
                coverage = [set() for _ in placements]
                if role == 0:
                    intervals = tuple(table["Extra"][step[3]] for step in table["Step"] if step[0] == 6)
                    need(intervals == BEND_INTERVAL[name],"independent measured Bend extent bits differ")
                for index,(placement,face) in enumerate(table["TriangleFace"]):
                    start,count,_ = table["FaceIndex"][face]
                    need(count == 4, "non-quad in creased box closure")
                    for lane,key_index in enumerate(table["TriangleCorners"][index]):
                        key = table["Corner"][start+key_index]
                        pick = ",".join(map(str,key))
                        original = placements[placement][pick]
                        coverage[placement].add(pick)
                        start_byte = (first+3*index+lane)*32
                        record = vertices[start_byte:start_byte+32]
                        need(alias.setdefault((placement,key),record) == record, "repeated crease-side alias differs")
                        values = struct.unpack("<8f",record)
                        need(all(math.isfinite(x) for x in values), "nonfinite emitted vertex")
                        p,n,uv = values[:3],values[3:6],values[6:]
                        expected,compatible,normal,uv_want = original
                        normative = max(abs(x-y) for x,y in zip(p,expected,strict=True))
                        if role == 1 and placement == 1:
                            need(normative <= 4e-6,"rotated placement exceeds normative device position bound")
                        errors["position"] = max(errors["position"],normative)
                        diff = max(abs(x-y) for x,y in zip(p,compatible,strict=True))
                        need(diff <= (6e-5 if role == 0 else (4e-6,1.2e-5)[placement]), "source position error exceeds gate")
                        errors["source"] = max(errors["source"],diff)
                        errors["uv"] = max(errors["uv"],*(abs(x-y) for x,y in zip(uv,uv_want,strict=True)))
                        length = math.hypot(*n)
                        need(abs(length-1.0) <= 2e-6, "corner normal raw length exceeds gate")
                        errors["length"] = max(errors["length"],abs(length-1))
                        errors["angle"] = max(errors["angle"],angle(n,normal))
                need(errors["uv"] <= 4e-6 and errors["angle"] <= .01 and
                     all(keys == set(want) for keys,want in zip(coverage,placements,strict=True)),
                     "exact alias coverage or numeric bound differs")
                stats[name].append(errors)
                first += 3*len(table["TriangleFace"])
            need(first == 1284,"incomplete emitted geometry coverage")
    unchanged = lambda buffer: [buffer[i+24:i+32] for i in range(0,len(buffer),32)]
    need(unchanged(raw_modes["pre"][0]) == unchanged(raw_modes["base"][0]) == unchanged(raw_modes["edit"][0]),
         "deformation unexpectedly changed UV allocation bits")
    need(len({entry[0] for entry in raw_modes.values()}) == 3, "before, complete and edit geometry lacks discrimination")
    return stats


def verify_observer(stage,bound,scratch):
    generated = scratch/"generated"
    cmake = scratch/"cmake"
    overlay.generate(ROOT,generated)
    overlay.stage_cmake(ROOT,cmake)
    need({p.name for p in (stage/"observer").iterdir()} == set(GENERATED),"foreign generated observer inventory")
    for name in GENERATED:
        expected = (cmake if name == "CMakeLists.txt" else generated)/name
        need(same_bytes(expected,stage/"observer"/name),"reader input differs from checked generator: "+name)
    reader = PureWindowsPath(bound["tools"]["reader"]["path"])
    configure = json.loads((stage/"reader/reader-configure.log").read_bytes().splitlines()[0])
    expected = ["cmake","-S",str(reader.parent.parent/"diagnostic-cmake"),"-B",str(reader.parent),
                "-G","Ninja","-DCMAKE_BUILD_TYPE=Debug","-DNW_BUILD_PROFILE=dev"]
    need(len(configure) == 12 and configure[:9] == expected and
         configure[10].startswith("-DNW_STUDIO_ROOT="),"private native reader configure differs")
    root = PureWindowsPath(configure[10].split("=",1)[1])
    need(configure[9] == "-DCMAKE_TOOLCHAIN_FILE="+str(root/"cmake/toolchains/clang-cl-x64.cmake") and
         configure[11] == "-DNW_STUDIO_RUNTIME_BUILD_DIR="+str(reader.parent.parent/"runtime"),
         "private reader toolchain or installed headers differ")
    build = json.loads((stage/"reader/reader-build.log").read_bytes().splitlines()[0])
    need(build == list(map(str,engine.reader_build_command(reader.parent,bound["slots"]))),"private reader build invocation differs")


def stage_replay(packages, scratch, compiler_identity):
    occurrences, roles = [], {}
    folder = scratch/"shader-assets"
    folder.mkdir()
    for name in NAMES:
        record = packages[name]
        for i,(actual,generated) in enumerate(zip(record["model"].shaders,record["generated"],strict=True)):
            data = generated.hlsl.encode()
            role = dict(entry=generated.entry_point,target=generated.target,group=list(generated.thread_group),
                        family=generated.family)
            slot = dict(role=role, flags=FLAGS, hlsl_sha256=sha256(data).hexdigest(),compiler=compiler_identity)
            key = sha256(json.dumps(slot,sort_keys=True).encode()).hexdigest()
            raw = actual.blob
            seal = sha256(raw).hexdigest()
            if key not in roles:
                work = folder/key
                work.mkdir()
                (work/"code.hlsl").write_bytes(data)
                roles[key] = dict(slot, sealed=[])
            entry = roles[key]
            if seal not in entry["sealed"]:
                (folder/key/(seal+".dxil")).write_bytes(raw)
                entry["sealed"].append(seal)
            occurrences.append(dict(package=name,shader=actual.shader_id,slot=i,key=key,digest=seal))
    need(len(occurrences) == 191 and len({(r["package"],r["shader"],r["slot"]) for r in occurrences}) == 191,
         "exact shader role matrix coverage differs")
    engine.save(scratch/"shader-matrix.json",dict(roles=roles,occurrences=occurrences))
    return roles,occurrences


def replay_worker(request_path, assets, archive, cache, result, cutoff):
    roles = json_object(request_path)
    checked = {}
    with shared_replay_archive(cache,owned_group=True), SolidSurfaceReplay(
         archive=archive,expires=cutoff) as tools:
        tools._setup()
        private = tools.work
        checker = raster.RasterShaderReplay(tools)
        for index,(key,item) in enumerate(sorted(roles.items())):
            tools.work = private/key
            tools.work.mkdir()
            code = (assets/key/"code.hlsl").read_bytes()
            need(sha256(code).hexdigest() == item["hlsl_sha256"] and tuple(item["flags"]) == FLAGS,
                 "mutable worker source or flags")
            fields = item["role"]
            entry,target,group,family = (fields[k] for k in ("entry","target","group","family"))
            checked[key] = {}
            for seal in item["sealed"]:
                blob = (assets/key/(seal+".dxil")).read_bytes()
                need(sha256(blob).hexdigest() == seal, "sealed program bytes differ")
                checked[key][seal] = checker.verify(hlsl=code.decode("utf8"),slot=index,actual_dxil=blob,
                    entry_point=entry,target=target,thread_group=group,family=family)
        metrics = tools.metrics()
    engine.save(result,dict(checked=checked,metrics=metrics))


def replay(roles, occurrences, scratch, archive, owner, final_cutoff):
    start = time.monotonic()
    cutoff = min(start+REPLAY,final_cutoff)
    slots = runner_budget.build_slots()
    memory = runner_budget.linux_available_memory()
    workers = runner_budget.production_verifier_workers(slots,memory,len(roles))
    quota = max(1,slots//workers)
    batches = [dict() for _ in range(workers)]
    for i,(key,value) in enumerate(sorted(roles.items())):
        batches[i%workers][key] = value
    commands = []
    for i,batch in enumerate(batches):
        directory = scratch/f"worker-{i}"
        directory.mkdir()
        request,result = directory/"request.json",directory/"result.json"
        engine.save(request,batch)
        commands.append(Command(f"nw247/shader-replay/{i}",
            [sys.executable,"-B",str(HERE),"_replay",str(request),str(scratch/"shader-assets"),str(archive),
             str(scratch/"pinned-archive.tar.gz"),str(result),str(cutoff)],directory,owned_environment(directory,quota),
             REPLAY,partial(json_object,result),cutoff))
    answers = owner.run(commands,workers=workers)
    expected = {(entry["key"],entry["digest"]) for entry in occurrences}
    found = {}
    compiles = 0
    peak = 0
    for answer in answers:
        for key,pairs in answer["checked"].items():
            for seal,item in pairs.items():
                need((key,seal) not in found and item["windows_dxil_sha256"] == seal,"overlapping sealed program results")
                found[key,seal] = item
        compiles += answer["metrics"]["distinct_compiles"]
        peak = max(peak,answer["metrics"]["peak_single_tool_rss_kib"])
    need(set(found) == expected and compiles == len(roles), "no one-to-one aggregate replay coverage")
    return dict(binding_count=len(occurrences),exact_keys=compiles,sealed_programs=len(found),
                cpu_slots=slots,available_bytes=memory,workers=workers,max_child_kib=peak,
                seconds=time.monotonic()-start)


def verify_artifact(artifact, expected_sha, focus, evidence):
    need(artifact.stat().st_size <= RAW_LIMIT and digest(artifact) == expected_sha,
         "original focused artifact ZIP digest differs")
    prefix = "evidence/"+EVIDENCE+"/"
    with ZipFile(artifact) as original:
        infos = original.infolist()
        need(sum(x.file_size for x in infos) <= RAW_LIMIT and len(infos) <= 1024,
             "original artifact exceeds size or member limit")
        seen = set()
        for item in infos:
            name = item.filename.rstrip("/")
            pieces = name.split("/")
            need(all(p and p not in (".","..") for p in pieces) and "\\" not in name and
                 ":" not in name and name.casefold() not in seen and
                 (item.external_attr >> 16) & 0o170000 in (0,0o40000,0o100000),
                 "unsafe or aliased artifact member")
            seen.add(name.casefold())
        selected = {x.filename:x for x in infos if not x.is_dir() and
                    (x.filename == "focused-receipt.json" or x.filename.startswith(prefix))}
        extracted = {prefix+p.relative_to(evidence).as_posix():p for p in evidence.rglob("*") if p.is_file()}
        extracted["focused-receipt.json"] = focus
        need(set(selected) == set(extracted),"extract differs from authentic payload membership")
        for name,path in extracted.items():
            need(selected[name].file_size == path.stat().st_size,"wrong extracted member size")
            with original.open(selected[name]) as stream:
                need(file_digest(stream,"sha256").hexdigest() == digest(path),"extracted member differs: "+name)


def receive(evidence, focus, expected, reference_path, reference_digest, archive, artifact, artifact_digest):
    start = time.monotonic()
    owner = LinuxOwner(LINUX,RETIRE)
    custody_cutoff = min(start+90,owner.work_end)
    custody = guard.Deadline(custody_cutoff,"NW-247 Linux custody")
    expected_keys = {"repository","source_sha","tree","head_sha","base_sha","pr_number","run_id","run_attempt","source_ref"}
    need(set(expected) == expected_keys,"operator must supply every exact public source/run identity")
    custody.call("verify bounded extract inventory",check_inventory,evidence)
    custody.call("verify original artifact archive and exact extracted members",verify_artifact,artifact,artifact_digest,focus,evidence)
    context = custody.call("check focused artifact custody",focused.receive,evidence,focus,ROLE,SELECTOR,expected)
    expected_files = {"reader","reader-inputs","observer","source","packages","captures","packages.json","receipt.json",
                      "ci-payload.json"}
    need({p.name for p in evidence.iterdir()} == expected_files,"grouped proof artifact root differs")
    bound, tools = custody.call("verify exact tracked source and reader setup",focused.verify_setup,evidence/"reader",
                                context,extra_inputs=EXTRA,setup_seconds=SETUP+RETIRE)
    verify_reader_inputs(evidence/"reader-inputs",bound)
    with TemporaryDirectory(prefix="nw247-receive-") as temp:
        scratch = Path(temp).resolve()
        verify_observer(evidence,bound,scratch)
        source.check_sources(ROOT,evidence/"source",scratch/"expected-source")
        cxx = compiler._nw02_digest_compiler()
        need(cxx is not None,"missing independent C++ compiler")
        graph, layout = scratch/"graph", scratch/"package-check"
        graph.mkdir()
        layout.mkdir()
        helper, reader = graph/"nw_graph_cli", layout/"decode-nwp"
        graph_env, env = owned_environment(graph,1), owned_environment(layout,1)
        slots, memory = runner_budget.build_slots(), runner_budget.linux_available_memory()
        workers = min(2,runner_budget.production_verifier_workers(slots,memory,2))
        # The two C++ tools consume only immutable source. Each gets its own
        # worker group, one CPU slot, and a private output and temporary root.
        owner.run([
            Command("nw247/graph-compiler",[str(cxx),"-std=c++20","-O1",
                *map(str,compiler._nw02_digest_sources()),"-o",str(helper)],graph,graph_env,90,
                deadline=custody_cutoff),
            Command("nw247/cpp-package-reader",[str(cxx),"-std=c++20","-O1","-Werror=shadow","-I",
                str(ROOT/"src"),str(ROOT/"tests/nw06_raster_package_contract.cpp"),str(ROOT/"src/package/nwp_format.cpp"),
                str(ROOT/"src/player/resource_plan.cpp"),"-o",str(reader)],layout,env,90,deadline=custody_cutoff),
        ],workers=workers)
        with compiler._verified_nw02_executable(helper,graph,expected_hash=digest(helper)):
            packages = custody.call("bind complete ordinary source/package matrix",source.bind_packages,
                                    evidence/"source",evidence/"packages")
        ids = {"archive_sha256":digest(archive),"windows":[bound["tools"][name]["sha256"] for name in
               ("dxc","dxcompiler.dll","dxil.dll")],"version":source.VERSION}
        roles,occurrences = custody.call("freeze all exact replay jobs",stage_replay,packages,scratch,ids)
        replay_cutoff = owner.work_end-60
        for name in NAMES:
            child = layout/(name+".nwp")
            package = evidence/"packages"/(name+".nwp")
            owner.run([Command("nw247/cpp-roundtrip-"+name,[str(reader),str(package),str(child),"roundtrip"],layout,
                      env,20,deadline=custody_cutoff)],workers=1)
            need(same_bytes(child,package),"public C++ package round trip differs: "+name)
        require_reference(reference_path,reference_digest)
        replay_metrics = replay(roles,occurrences,scratch,archive,owner,replay_cutoff)
        aggregate = guard.Deadline(min(time.monotonic()+60,owner.work_end),"NW-247 Linux aggregation")
        windows = json_object(evidence/"receipt.json")
        exported = json_object(evidence/"packages.json")
        need(windows["identity"] == context and windows["reader_sha256"] == bound["tools"]["reader"]["sha256"] and
             windows["timing"].keys() == {"runtime","reader","graphics","packages","capture"} and
             set(windows["sessions"]) == set(NAMES) and set(exported) == set(NAMES),"foreign Windows receipt")
        limits = dict(runtime=SETUP,reader=SETUP,graphics=SETUP,packages=SOURCE,capture=CAPTURE)
        for phase,record in windows["timing"].items():
            need(0 < record["seconds"] <= limits[phase] and record["slots"] >= 1 and record["start"] >= 0 and
                 record["start"]+record["seconds"] <= WINDOWS,"Windows phase exceeded its frozen owner window")
        grouped = {}
        need(set(p.name for p in (evidence/"captures").iterdir()) == set(NAMES),"wrong session folder inventory")
        for name in NAMES:
            need(exported[name] == {k:packages[name][k] for k in ("sha256","graph_sha256","geometry")},
                 "ordinary export package receipt differs")
            grouped[name] = aggregate.call("verify session "+name,verify_session,evidence/"captures"/name,name,
                                           windows["sessions"][name],packages[name],windows["reader_sha256"],windows["adapter"])
        need(sum(len(row) for row in grouped.values()) == 50 and
             sum(x["bytes"] for row in grouped.values() for x in row) == 231920,"wrong grouped geometry inventory")
        metrics = verify_geometry(evidence,packages,grouped,json.loads(reference_path.read_bytes()))
        capture = evidence/"captures"
        roi = frame_cmp(capture/"base/tick_0.rgba32f",capture/"edit/tick_0.rgba32f",
                        [capture/"linked"/f"tick_{tick}.rgba32f" for tick in TICKS["linked"]])
        aggregate.remaining("seal facts")
        need(time.monotonic() < owner.work_end,"whole Linux receiver deadline exhausted")
    return dict(identity=context,success=True,adapter=windows["adapter"],numeric=metrics,roi=roi,replay=replay_metrics,
                sessions=4,frames=6,owners=5,buffers=50,seconds=time.monotonic()-start)


def require_reference(path, expected_digest):
    need(path.is_file() and not path.is_symlink() and 0 < path.stat().st_size <= 4*1024**2 and
         digest(path) == expected_digest,"foreign frozen numeric reference")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode",required=True)
    windows = modes.add_parser("_windows")
    windows.add_argument("phase")
    windows.add_argument("folder",type=Path)
    windows.add_argument("cutoff",type=float)
    worker = modes.add_parser("_replay")
    for name in ("request","assets","archive","cache","result"):
        worker.add_argument(name,type=Path)
    worker.add_argument("cutoff",type=float)
    receive_args = modes.add_parser("receive")
    for name in ("evidence","focused_receipt","reference","archive","result","artifact"):
        receive_args.add_argument("--"+name.replace("_","-"),type=Path,required=True)
    receive_args.add_argument("--expected",type=json.loads,required=True)
    receive_args.add_argument("--reference-digest",required=True)
    receive_args.add_argument("--artifact-digest",required=True)
    args = parser.parse_args()
    if args.mode == "_windows":
        windows_phase(args.phase,args.folder,args.cutoff)
    elif args.mode == "_replay":
        replay_worker(args.request,args.assets,args.archive,args.cache,args.result,args.cutoff)
    else:
        need(not args.result.exists(),"receiver result cannot replace an earlier outcome")
        outcome = receive(args.evidence,args.focused_receipt,args.expected,args.reference,args.reference_digest,args.archive,
                          args.artifact,args.artifact_digest)
        engine.save(args.result,outcome)
        print(json.dumps(outcome,sort_keys=True),flush=True)


if __name__ == "__main__":
    main()
