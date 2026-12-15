"""Disposable neutral V12 preview observation and independent original-artifact receiver."""
from __future__ import annotations

from dataclasses import replace
from functools import partial
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from threading import local
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import theta_v12_source as source
from theta_v12_source import ARMS, EXTENT, ROOT, digest, need
import bunt_raster_native as preview
import focused_native_setup as focused
import payload
import rpt7_hierarchy_native as shared
import runner_budget
from rpt7_hierarchy_native import regular_bytes, read, save, MIB

SELECTOR = "tests/pr_focused/theta_v12.py::test_neutral_v12_preview"
ROLE = "neutral-v12-preview.v1"
EXTRA = (SELECTOR.split("::")[0],)
SESSIONS = (("hot", ("A0", "hot0"), (0,0)), ("cold", ("cold0", "cold4096"), (0,4096)))
PREP, CAPTURE, SEAL, CLEANUP = 440, 120, 20, 20
LIMITS = dict(runtime=90, reader=220, graphics=220, producer=240, replay=240, capture=CAPTURE)
SETUP = PREP + CLEANUP  # build_reader includes elapsed runtime preparation in its recorded bound.
FLAGS = ["-HV","2021","-O2","-Qstrip_reflect","-Qstrip_debug"]


def exact(directory, names):
    need({p.name for p in directory.iterdir()} == set(names), "unexpected inventory " + str(directory))


def role_record(token, role, tools, blob):
    g = role.generated
    return dict(token=token, first_id=role.shader_id, entry=g.entry_point, target=g.target, family=g.family,
                group=list(g.thread_group), hlsl_sha256=g.hlsl_sha256, dxil_sha256=digest(blob),
                flags=["-T", g.target, "-E", g.entry_point, *FLAGS],
                tools={k:tools[k]["sha256"] for k in ("dxc","dxcompiler.dll","dxil.dll")})


def expected_calls(role, phase):
    g = role.generated
    stem = f"raster-{role.shader_id}"
    compile_args = ["-T", g.target, "-E", g.entry_point, *FLAGS, "-Fo", stem+".dxil", stem+".hlsl"]
    if phase == "producer":
        return [["--version"], compile_args]
    return [compile_args, ["-dumpbin", "actual.dxil"]]


def compile_union(scratch, phase, prepared, work):
    """Two private source lowerings. The independent replay never reads producer artifacts."""
    import nw03_compiler as compiler
    from start004_projection_native import compile_windows_source, dumped_role

    stage = scratch / "evidence"
    tools = shared.compiler_tools(prepared)
    dxc = tools["dxc"]["path"]
    ledger, _, unique = source.inventory()
    save(stage / (phase+".json"), ledger)
    version = shared.VERSION
    need(version in prepared["tools"]["dxc_banner"], "compiler version")
    base = scratch / ("worker-"+phase)
    dest = stage / "expected" if phase == "replay" else scratch / "producer"
    dest.mkdir()
    active = local()

    def before_call(args, cwd):
        # Normalize only the checked private dump path. Each pair belongs to exactly
        # one worker/key, so an extra probe, missing compile or cross-key dump fails.
        need(Path(args[0]) == Path(dxc), "unexpected compiler")
        argv = [str(x) for x in args[1:]]
        if argv == ["--version"]:
            need(cwd is None, "foreign version working directory")
        else:
            need(Path(cwd) == active.folder, "foreign compiler working directory")
            if argv[0] == "-dumpbin":
                need(argv[1:] == [str(active.folder/"actual.dxil")], "wrong dump input")
                argv[1] = "actual.dxil"
        active.calls.append(argv)
        need(active.calls == active.expected[:len(active.calls)], "unexpected DXC argv")

    def translate(token, role, slots):
        work.remaining("start "+token)
        began = time.monotonic()
        g = role.generated
        active.folder = folder = base / token
        active.expected = expected_calls(role, phase)
        active.calls = []
        stem = f"raster-{role.shader_id}"
        # Each translation runs under an enclosing owned Windows process. Disjoint paths
        # and child budgets are local to the task, even when keys compile concurrently.
        if phase == "producer":
            folder.mkdir()
            result = compiler.compile_generated_shader(g, folder / (stem+".dxil"), dxc_executable=dxc)
            blob = result["blob"]
            info = role_record(token, role, tools, blob)
            need(not result["is_test_container"] and result["measured_dxc_version"] == version
                 and result["dxc_flags"] == info["flags"] and result["hlsl_sha256"] == g.hlsl_sha256,
                 "noncanonical producer")
        else:
            def run(args, *, cwd, log):
                before_call(args, cwd)
                preview.command(args, cwd=cwd, log=log, timeout=30, env=runner_budget.child_environment(slots))

            blob = compile_windows_source(g, stem, folder, dxc, run=run)
            ir = dumped_role(g, blob, folder, dxc, run=run)
            dump = (folder/"dump.txt").read_bytes().replace(b"\r\n", b"\n").split(b"\n",1)[1]
            (dest/(token+".ll")).write_bytes(dump)
            info = dict(role_record(token, role, tools, blob), ir=digest(ir))
        (dest/(token+".dxil")).write_bytes(blob)
        need(active.calls == active.expected, "incomplete DXC pair")
        info["calls"] = active.calls
        info["seconds"] = time.monotonic()-began
        work.remaining("finish "+token)
        return info

    def producer_call(args, **kw):
        # The stock producer invokes a version query and a translation for each key.
        before_call(args, kw.get("cwd"))
        result = subprocess.run(args, **kw, timeout=min(30, work.remaining("DXC")),
                                env=runner_budget.child_environment(1))
        if result.returncode:
            raise ValueError(f"{args} exited {result.returncode} " + (result.stderr+result.stdout)[-4096:])
        if args[1] == "--version":
            need((result.stdout+"\n"+result.stderr).strip() == prepared["tools"]["dxc_banner"], "banner drift")
        return result

    jobs = [(phase+"/"+token, partial(translate, token, role)) for token,role in unique.values()]
    if phase == "producer":
        # Isolate observation to the two stock DXC call sites in this private worker.
        # Runner measurements and independent worker processes use ordinary subprocess.
        import offline_shader_pack as pack
        observed = SimpleNamespace(run=producer_call)
        with patch.object(compiler, "subprocess", observed), patch.object(pack, "subprocess", observed):
            results = runner_budget.run_independent(jobs)
    else:
        results = runner_budget.run_independent(jobs)
    save(stage/(phase+"-roles.json"), {"rows":results})
    if phase == "producer":
        def export(arm, slots):
            private = scratch / ("export-"+arm)
            private.mkdir()
            preview.command([sys.executable, "-B", __file__, arm, scratch, work.expires], cwd=private,
                            timeout=60, env=shared.environment(private,slots), log=stage/(arm+".log"))
        runner_budget.run_independent([(arm,partial(export,arm)) for arm in ARMS])


def export_arm(scratch, arm, prepared):
    """Ordinary authored package. Only already translated, exact, immutable hits are available."""
    import nw03_compiler as compiler
    stage = scratch/"evidence"
    tools = shared.compiler_tools(prepared)
    helper = Path(tools["nw02"]["path"])
    ledger, _, unique = source.inventory()
    need(ledger == read(stage/"producer.json"), "producer source changed")
    rows = {r["token"]:r for r in read(stage/"producer-roles.json")["rows"]}
    folder = stage / arm
    folder.mkdir()
    graph = folder/"source.nwgraph"
    graph.write_bytes(source.graph(arm))
    requests = []

    def hit(g, path, *, dxc_executable, optimization, allow_unpinned_dxc, allow_test_payloads):
        token, role = unique[source.key(g)]
        info = rows[token]
        blob = regular_bytes(scratch/"producer"/(token+".dxil"), MIB)
        expected = role_record(token, role, tools, blob)
        need(info == dict(expected, seconds=info["seconds"], calls=expected_calls(role,"producer")) and optimization == "O2"
             and not allow_unpinned_dxc and not allow_test_payloads and Path(dxc_executable) == Path(tools["dxc"]["path"])
             and path.name == f"raster-{role.shader_id}.dxil", "unverified shader request")
        requests.append(token)
        return dict(blob=blob, measured_dxc_version=shared.VERSION)

    with compiler._verified_nw02_executable(helper, helper.parent, expected_hash=tools["nw02"]["sha256"]), \
         patch.object(compiler, "compile_generated_shader", hit):
        compiler.compile_package(graph, folder/"scene.nwp", dxc_executable=tools["dxc"]["path"],
                                 report_path=folder/"build.json")
    expected = list(dict.fromkeys(r["key"] for r in ledger["arms"][arm]["slots"]))
    need(requests == expected and len(requests) == 53, "ordinary compile requests")
    save(folder/"requests.json", {"tokens":requests})


def receive_sources(stage, tools):
    """Regenerate the two source programs. No compiler or helper binary invocation."""
    import nw06_retained as retained
    import nwp_package as wire
    import nwp_retained
    from channels15_group_shader_roles import dumped_program
    from start004_projection_native import require_role_bytes

    ledger, programs, unique = source.inventory()
    need(read(stage/"producer.json") == read(stage/"replay.json") == ledger, "source preflight differs")
    directory = stage/"expected"
    exact(directory, [token+s for token,_ in unique.values() for s in (".dxil",".ll")])
    checked = {}
    for pair,left,right in zip(unique.values(),read(stage/"producer-roles.json")["rows"],read(stage/"replay-roles.json")["rows"],strict=True):
        token, role = pair
        blob = regular_bytes(directory/(token+".dxil"),MIB)
        ir = dumped_program(role.generated, blob, regular_bytes(directory/(token+".ll"),8*MIB))
        row = role_record(token, role, tools, blob)
        need(left == dict(row, seconds=left["seconds"], calls=expected_calls(role,"producer"))
             and right == dict(row, seconds=right["seconds"], calls=expected_calls(role,"replay"), ir=digest(ir))
             and all(0 < r["seconds"] <= 240 for r in (left,right)), "producer/replay key mismatch")
        checked[token] = blob
    models, ledger_by_arm = {}, {}
    for arm, (info, materialized, leaf) in programs.items():
        folder = stage/arm
        exact(folder, ("source.nwgraph","scene.nwp","build.json","requests.json"))
        raw = regular_bytes(folder/"scene.nwp",16*MIB)
        build = read(folder/"build.json")
        graph = build["source_graph"]
        need(regular_bytes(folder/"source.nwgraph",MIB) == source.graph(arm)
             and build["package"] == dict(size_bytes=len(raw), sha256=digest(raw), release=True)
             and graph["semantic_digest"] == info["ir"] and graph["semantic_digest_test_identity"] is False
             and re.fullmatch("sha256:v1:[0-9a-f]{64}",graph["canonical_semantic_digest"]), "source or package identity")
        model = models[arm] = wire.decode_package(raw, allow_dev=False)
        need(source.resource_ownership(model) == info["ownership"], "decoded resource ownership")
        bank, = nwp_retained.parse_ownership(model).banks
        need(bank.version == 12 and len(bank.rows) == 12 and model.flags == 1
             and model.capability.profile_id == wire.COMMON_PROFILE_ID and not model.capability.optional_profile_id,
             "V12 Common ownership")
        rows = []
        for slot, delivered, reported in zip(info["slots"], model.shaders, build["fixture"]["shaders"], strict=True):
            require_role_bytes(checked[slot["key"]], delivered.blob)
            actual = delivered.to_dict()
            need(all(reported[k] == actual[k] for k in
                ("shader_id","entry_point","target","family","root_signature_id","thread_group","blob_size","blob_sha256"))
                and reported["hlsl_sha256"] == slot["hlsl_sha256"] and reported["measured_dxc_version"] == shared.VERSION,
                "shader report differs from actual bytes")
            rows.append(dict(reported,blob=delivered.blob))
        need(read(folder/"requests.json")["tokens"] == list(dict.fromkeys(row["key"] for row in info["slots"])),
             "export requests differ")
        rebuilt = retained.build_package(materialized, rows, EXTENT, semantic_digest=info["ir"], allow_test_payloads=False)
        need(wire.encode_package(rebuilt) == raw, "ordinary package differs from source reconstruction")
        ledger_by_arm[arm] = dict(sha256=digest(raw), frame=[i.opcode for i in model.frame])
    a,b = models.values()
    need(a.capability.requirements_digest == b.capability.requirements_digest == wire.COMMON_REQUIREMENTS_DIGEST
         and a.resources == b.resources and a.root_signatures == b.root_signatures
         and a.initialization == b.initialization and a.frame == b.frame, "edit changed topology or schedule")
    params = [(x,y) for x,y in zip(a.parameters,b.parameters,strict=True) if x != y]
    (x,y), = params
    need(x.type == "retained_image_program_v1" and x == replace(y,value=x.value)
         and x.value[-8:-4] == b"\xff"*4 and y.value == x.value[:-8]+bytes((0,0,0,255))+x.value[-4:],
         "edit changed unrelated parameters")
    changed = [(x,y) for x,y in zip(a.shaders,b.shaders,strict=True) if x != y]
    (x,y), = changed
    need(x.entry_point == source.SEED and x == replace(y,blob=x.blob), "change outside sole seed")
    # Same-stage donors attack both a changed key and a reused A/B key.
    args = [s for s in b.shaders if s.entry_point == "RetainedV12ArgsCS"]
    for donor, recipient in ((x,y), (args[0],args[1])):
        changed = replace(b,shaders=[replace(s,blob=donor.blob) if s == recipient else s for s in b.shaders])
        admitted = wire.decode_package(wire.encode_package(changed),allow_dev=False)
        substituted, = (s for s in admitted.shaders if s.shader_id == recipient.shader_id)
        need(substituted.blob == donor.blob, "substitution did not survive resealing")
        try:
            require_role_bytes(recipient.blob,substituted.blob)
        except ValueError:
            continue
        raise ValueError("foreign donor admitted")
    return ledger_by_arm


def check_reload_counts(record, *, hot, prefix=""):
    fields = ("reused_resources", "recreated_resources", "executed_init_dispatches", "skipped_init_dispatches")
    observed = tuple(record[prefix+field] for field in fields)
    expected = (36, 8, 34, 0) if hot else (0, 0, 0, 0)
    need(all(type(value) is int for value in observed) and observed == expected,
         f"resource/INIT reload counts {observed}, expected {expected}")


def frame_stats(path, label, packages, adapter, number):
    stats = read(path)
    package = packages["A" if label == "A0" else "B"]
    need(focused.guard.adapter_identity(stats, package["sha256"], None) == adapter
         and stats["fence_retired"] is True and stats["session_renders"] == stats["frames_rendered"] == number
         and stats["frames_presented"] == 0 and (stats["width"],stats["height"]) == EXTENT
         and stats["post_initialization_allocation_violation"] is False
         and stats["frame_instructions"] == package["frame"], "stats or executed frame")
    check_reload_counts(stats, hot=label == "hot0", prefix="authoring_")


def observe(stage, bound, work):
    tools = bound["tools"]
    focused.guard.verify_tools(tools, work)
    packages = receive_sources(stage, tools)
    report = dict(status="stopped", frames_submitted=0, frames_captured=0, sessions=[], packages=packages,
                  measurements={}, session_seconds={})
    frames = {}
    try:
        for name, labels, ticks in SESSIONS:
            folder = stage/name
            started = time.monotonic()
            limit = min(work.expires, started+60)
            hot = name == "hot"
            arm = "A" if hot else "B"
            print("START serial WARP",name,flush=True)

            def accept(tick, file):
                index = len(report["sessions"][-1]["captures"])-1
                label = labels[index]
                need(tick == ticks[index], "unexpected frame tick")
                stats = folder/(label+".json")
                shutil.copyfile(folder/"stats.json",stats)
                if label == "hot0":
                    check_reload_counts(report["sessions"][-1]["reload"], hot=True)
                frame_stats(stats, label, packages, report["adapter"], index+1)
                report["measurements"][label] = source.observe(frames,label,regular_bytes(file,65536))
                save(stage/"capture.json",report)
                need(time.monotonic() < limit, "frame exceeded session")
                print("END frame",label,flush=True)

            row = preview.capture_session(Path(tools["reader"]["path"]),stage/arm/"scene.nwp",
                ticks, folder, report, limit, validation=True, extent=EXTENT, warp_only=True, frame_budget=4,
                record_stdout=True, observe_native_failure=True, on_frame=accept,
                reload_after_first=(stage/"B/scene.nwp",34) if hot else None)
            for item in row["captures"]:
                item["file"] = Path(item["file"]).relative_to(stage).as_posix()
            report["session_seconds"][name] = time.monotonic()-started
            need(time.monotonic() < limit, "session exceeded allowance")
            print("END retired WARP",name,report["session_seconds"][name],flush=True)
        focused.guard.verify_tools(tools, work)
        verify_captures(stage, report, packages, tools)
        work.remaining("capture verification")
        report["status"] = "passed"
    except BaseException as exc:
        report["first_failure"] = str(exc)
        raise
    finally:
        save(stage/"capture.json",report)


def verify_captures(stage, report, packages, tools):
    need(report["frames_submitted"] == report["frames_captured"] == 4 and report["packages"] == packages,
         "unexpected capture count or package hash")
    adapter,frames,measurements = report["adapter"],{},{}
    for (name,labels,ticks), row in zip(SESSIONS,report["sessions"],strict=True):
        folder = stage/name
        hot = name == "hot"
        arm = "A" if hot else "B"
        start = packages[arm]["sha256"]
        filenames = ("before-edit.rgba32f","tick_0.rgba32f") if hot else ("tick_0.rgba32f","tick_4096.rgba32f")
        exact(folder, ("events.json","stats.json","stdout.jsonl","stderr.log",*filenames,*(l+".json" for l in labels)))
        events = [json.loads(line) for line in regular_bytes(folder/"stdout.jsonl",65536).splitlines()]
        command = row["command"]
        need(events == row["events"] == json.loads(regular_bytes(folder/"events.json",65536))
             and focused.guard.adapter_identity(events[0],start,"ready") == adapter
             and row["package_sha256"] == start and row["return_code"] == 0
             and row["d3d12_debug_layer_requested"] is True and 0 < report["session_seconds"][name] <= 60
             and command[0] == tools["reader"]["path"] and command[1] == "--package"
             and command[2].replace(chr(92),"/").endswith("/"+arm+"/scene.nwp")
             and command[3:10] == ["--session","--allow-software-adapter","--width","64","--height","64","--stats-json"]
             and command[11] == "--capture-dir" and command[13:] == ["--validation","--software-adapter-only","--observe-native-failure"],
             "preview command or WARP event identity")
        rendered = events[1:-1]
        if hot:
            reload = rendered.pop(1)
            need(reload == row["reload"] and reload["event"] == "reload" and reload["ok"] is True
                 and reload["exit_code"] == 0 and reload["package_sha256"] == packages["B"]["sha256"]
                 and reload["requires_device_recreation"] is False, "reload replay")
            check_reload_counts(reload, hot=True)
        else:
            need("reload" not in row, "unexpected second reload")
        need(events[-1] == dict(event="shutdown",ok=True,fence_retired=True,session_renders=2)
             and preview.digest(folder/"stats.json") == row["stats_sha256"] == preview.digest(folder/(labels[-1]+".json")),
             "retirement and statistics custody")
        for number, (tick,label,file,event,info) in enumerate(zip(ticks,labels,filenames,rendered,row["captures"],strict=True),1):
            preview.check_rendered(event,tick)
            frame_stats(folder/(label+".json"), label, packages, adapter, number)
            path = folder/file
            observed = preview.scan_capture(path,extent=EXTENT)
            need(info == dict(observed, file=name+"/"+file, tick=tick), "capture metadata differs")
            measurements[label] = source.observe(frames,label,regular_bytes(path,65536))
    need(sum(map(len,frames.values())) == 262144 and measurements == report["measurements"], "original pixel evidence")


def worker(name, scratch, cutoff):
    ctx = focused.focused_context(SELECTOR)
    preview._command_deadline = cutoff
    work = focused.guard.Deadline(cutoff, name)
    cleanup = focused.guard.Deadline(cutoff+CLEANUP, name+" retirement")
    stage = scratch/"evidence"
    reader = stage/"reader"
    if name == "runtime":
        import nw03_compiler as compiler
        began = time.monotonic()
        tools = focused.prepare_reader_runtime(reader,scratch,ctx,work,cleanup,minimal=True)
        helper = scratch/"runtime/nw_graph_cli.exe"
        identity = dict(path=str(helper),sha256=preview.digest(helper))
        with compiler._verified_nw02_executable(helper,helper.parent,expected_hash=identity["sha256"]):
            work.remaining("private canonical graph helper")
        save(scratch/"runtime.json",dict(identity=ctx,started=began,tools=tools,nw02=identity))
        return
    if name == "graphics":
        focused.prepare_graphics_tools(reader,work,cleanup)
        return
    prepared = read(scratch/"runtime.json")
    need(prepared["identity"] == ctx,"wrong runtime predecessor")
    tools = shared.compiler_tools(prepared)
    focused.guard.verify_tools(tools,work)
    if name == "reader":
        focused.build_reader(reader,scratch,ctx,extra_inputs=EXTRA,setup_seconds=SETUP,expires=cutoff+CLEANUP,
                             prepared_runtime=(prepared["started"],prepared["tools"],prepared["nw02"]))
    elif name in ("producer","replay"):
        compile_union(scratch,name,prepared,work)
    elif name in ARMS:
        export_arm(scratch,name,prepared)
    elif name == "capture":
        bound,kit = focused.verify_setup(reader,ctx,extra_inputs=EXTRA,setup_seconds=SETUP)
        need(kit == prepared["tools"] and all(bound["tools"][k] == v for k,v in tools.items()),"foreign setup")
        observe(stage,bound,work)
    else:
        raise ValueError("unexpected worker")
    focused.guard.verify_tools(tools,work)


def produce():
    began = time.monotonic()
    ctx = focused.focused_context(SELECTOR)
    need(focused.development.selectors(os.environ["FOCUSED_TESTS_JSON"]) == [SELECTOR], "select only V12")
    elapsed, _ = shared.private_seconds(os.environ["NW_CI_FOCUSED_STARTED_MS"],time.time())
    work = min(PREP+CAPTURE+SEAL,980-elapsed)
    cutoff = began+work
    owner = runner_budget.OwnedBuilds(work,PREP,PREP,CLEANUP,hard_end=cutoff+CLEANUP)
    out = ROOT/"build/pr-focused/evidence/theta-v12"
    need(not out.exists() and out.resolve().is_relative_to(ROOT),"fresh evidence directory")
    out.mkdir(parents=True)
    scratch = Path(tempfile.mkdtemp(prefix="neutral-v12-",dir=os.environ["RUNNER_TEMP"])).resolve()
    need(not scratch.is_relative_to(ROOT),"scratch under checkout")
    stage = scratch/"evidence"
    (stage/"reader").mkdir(parents=True)
    (stage/"owners").mkdir()
    owners,host = {},{}
    prepare_end = cutoff-CAPTURE-SEAL

    def execute(name,slots,family):
        private = scratch/("worker-"+name)
        private.mkdir()
        start = time.monotonic()
        end = min(cutoff-SEAL if name == "capture" else prepare_end, start+LIMITS[name])
        command = [sys.executable,"-B",str(Path(__file__).resolve()),name,str(scratch),str(end)]
        record = owners[name] = dict(start=start,limit=end,slots=slots,command=command,safe=False)
        result = None
        try:
            window = shared.phase_owner(end,owner.hard_end)
            with (stage/"owners"/(name+".log")).open("xb",buffering=0) as log:
                def retain(chunk):
                    need(log.tell()+len(chunk) <= 8*MIB and log.write(chunk)==len(chunk),"owner log bound")
                result = window.call("v12/"+name,family,command,cwd=private,phase="build",
                                     env=shared.environment(private,slots),emit=retain)
        except runner_budget.BoundedCommandFailure as exc:
            result = exc.result
            raise
        finally:
            record["end"] = time.monotonic()
            if result is not None:
                record.update(safe=result.safe_to_release,tree_empty=result.tree_empty,retired=result.output_retired,
                              status=result.status,exit=result.returncode,cleanup=list(result.cleanup_faults),
                              first=result.primary.detail if result.primary else None)
            save(stage/"owners"/(name+".json"),record)

    try:
        # The minimal Ninja invocation uses the full measured pool. After its verified
        # handoff, the four independent processes share the new host allocation.
        slots,host["runtime"] = shared.allocation()
        execute("runtime",slots,owner.family())
        shared.quota(scratch,retained=False)
        slots,host["prepare"] = shared.allocation()
        tasks = [("v12/"+k,ROLE,partial(execute,k)) for k in ("reader","producer","replay","graphics")]
        runner_budget.run_independent_owned(tasks,owner=owner,total=slots).require_success()
        need(time.monotonic() < prepare_end, "preparation exhausted capture reserve")
        shared.quota(scratch,retained=False)
        shared.quota(stage,retained=True)
        _,host["capture"] = shared.allocation()
        execute("capture",1,owner.family())
        seal_start = time.monotonic()
        terminal = focused.guard.Deadline(min(seal_start+SEAL,cutoff),"evidence seal")
        shared.quota(scratch,retained=False)
        terminal.call("copy retired evidence",shared.copy_retired,stage,out)
        receipt = dict(identity=ctx,status="passed",start=began,cutoff=cutoff,elapsed_at_entry=elapsed,
                       seconds=work,owners=owners,host=host,limits=LIMITS,seal_start=seal_start,
                       seal_deadline=terminal.expires)
        terminal.call("remove retired scratch",shutil.rmtree,scratch)
        receipt["work_before_seal"] = time.monotonic()-began
        save(out/"receipt.json",receipt)
        focused.seal(out,ROLE,ctx,terminal)
        terminal.call("check final evidence allowance", shared.quota, out, retained=True)
        print("END neutral V12 seal seconds",time.monotonic()-seal_start,flush=True)
    except BaseException as first:
        failure = dict(identity=ctx,status="stopped",first=str(first),owners=owners,scratch=str(scratch))
        try:
            if stage.exists() and owners and all(row["safe"] for row in owners.values()):
                shared.copy_retired(stage,out)
            (out/payload.FILE).unlink(missing_ok=True)
            focused.guard.save_failure(out/"failure.json",failure)
        except BaseException as secondary:
            first.add_note("V12 failure custody "+str(secondary))
        raise


def receive(stage, receipt_path, expected):
    """Call under the independent bounded receiver, after checking the original Actions artifact."""
    need(set(expected) == {"repository","source_sha","source_ref","base_sha","tree","pr_number","run_id","run_attempt"},
         "external focused identity required")
    shared.quota(stage,retained=True)
    ctx = focused.receive(stage,receipt_path,ROLE,SELECTOR,expected)
    top = read(receipt_path)
    need(top["requested"] == top["collected"] == [SELECTOR] and top["collection_skips"] == []
         and set(top["results"]) == {SELECTOR}, "foreign selectors or incomplete collection")
    exact(stage, ("reader","A","B","A.log","B.log","expected","owners","producer.json","replay.json",
                  "producer-roles.json","replay-roles.json","hot","cold","capture.json","receipt.json",payload.FILE))
    exact(stage/"owners",[name+suffix for name in LIMITS for suffix in (".log",".json")])
    proof = read(stage/"receipt.json")
    need(proof["identity"] == ctx and proof["status"] == "passed" and proof["limits"] == LIMITS
         and set(proof["owners"]) == set(LIMITS) and 0 < proof["work_before_seal"] <= proof["seconds"]
         and proof["seconds"] == min(PREP+CAPTURE+SEAL,980-proof["elapsed_at_entry"])
         and 300 <= proof["seconds"] <= PREP+CAPTURE+SEAL
         and proof["cutoff"] == proof["start"]+proof["seconds"]
         and proof["seal_deadline"] == min(proof["seal_start"]+SEAL, proof["cutoff"])
         and proof["owners"]["capture"]["end"] <= proof["seal_start"]
         <= proof["start"]+proof["work_before_seal"] <= proof["seal_deadline"], "owner deadlines")
    for phase in ("runtime","prepare","capture"):
        admission = proof["host"][phase]
        slots = admission["selected_slots"]
        need(type(slots) is int and 1 <= slots <= admission["ordinary_slots"]
             and admission["host_headroom_bytes"] == admission["bytes_per_slot"] == 2*shared.GIB
             and admission["host"]["ram_available_bytes"] >= (slots+1)*2*shared.GIB, "host memory admission")
    for name,row in proof["owners"].items():
        cap = proof["cutoff"] - SEAL - (0 if name == "capture" else CAPTURE)
        need(row == read(stage/"owners"/(name+".json")) and row["status"] == "succeeded"
             and row["exit"] == 0 and row["tree_empty"] is True and row["retired"] is True
             and row["first"] is None and not row["cleanup"] and row["safe"] is True
             and row["command"][3] == name and float(row["command"][-1]) == row["limit"]
             and type(row["slots"]) is int and row["slots"] >= 1
             and proof["start"] <= row["start"] < row["end"] <= cap
             and row["limit"] == min(cap,row["start"]+LIMITS[name]), "owner record "+name)
    owners = proof["owners"]
    prep = [owners[key] for key in ("reader","producer","replay","graphics")]
    for item in prep:
        concurrent = sum(r["slots"] for r in prep if r["start"] <= item["start"] < r["end"])
        need(concurrent <= proof["host"]["prepare"]["selected_slots"]
             and owners["runtime"]["end"] <= item["start"] < item["end"] <= owners["capture"]["start"],
             "worker overlap or allocation")
    bound, _ = focused.verify_setup(stage/"reader",ctx,extra_inputs=EXTRA,setup_seconds=SETUP)
    need(owners["capture"]["slots"] == 1 and owners["reader"]["slots"] == bound["slots"]
         and owners["runtime"]["slots"] == proof["host"]["runtime"]["selected_slots"], "worker slots")
    packages = receive_sources(stage,bound["tools"])
    captures = read(stage/"capture.json")
    need(captures["status"] == "passed", "incomplete WARP observation")
    verify_captures(stage,captures,packages,bound["tools"])
    return dict(identity=ctx,packages=packages,observations=captures["measurements"],
                arm_slots=62, version_probes=54, translated=54, independent_replay=54, dumps=54,
                witness_dxc_invocations=216, compared=124, resources=44, uploaded=list(source.UPLOADS),
                reused_resources=36, recreated_resources=8, requires_device_recreation=False,
                reload_executed=34, reload_skipped=0, capture_bytes=262144,
                receiver_compiles=0, receiver_frames=0)


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "receive":
        result = receive(Path(sys.argv[2]),Path(sys.argv[3]),json.loads(sys.argv[4]))
        print(json.dumps(result,sort_keys=True,allow_nan=False))
    else:
        need(len(sys.argv) == 4 and sys.argv[1] in (*LIMITS,*ARMS), "expected owned phase or independent receipt")
        worker(sys.argv[1],Path(sys.argv[2]),float(sys.argv[3]))
