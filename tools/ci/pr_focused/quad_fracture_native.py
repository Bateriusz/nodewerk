"""Disposable neutral ordered-quad Windows proof and independent attempt receiver."""
from argparse import ArgumentParser
from functools import partial
import json
import os
from pathlib import Path, PureWindowsPath
import shutil
import sys
from tempfile import mkdtemp
import time

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci")]

import bunt_raster_native as native
from ci.native_budget import host_sample
import focused_native_setup as focused
from indexed_cage_native import _environment, verify_inputs
from linux_owned import Command, LinuxOwner
import nw03_compiler as compiler
from nw45_point_shadow_native import require_session
import payload
import quad_fracture_readback as readback
from quad_fracture_sources import (ARMS, ARM_SHA256, EXTENT, ORDINARY, SOURCE_SHA256, TICKS, direct_lower,
                                   digest, direct_model, inputs, linked_model, need, package, recipe_bytes,
                                   replay_programs, tap_source, tapped_package, wire, wire_controls)
import runner_budget
from solid_surface_shader_verify import SolidSurfaceReplay, shared_replay_archive

SELECTOR = "tests/pr_focused/quad_fracture_check.py::test_ordered_quad_fracture_neutral_native"
ROLE = "focused-quad-fracture-neutral-v1"
EXPECTED = ROOT / "ci/pr-focused/quad-fracture/expected.json"
EXPECTED_SHA256 = "2c06126f75e3e25ada34ce396399179da03cc41fa748222832dd41ba07e12c4f"
EXTRA = (SELECTOR.split("::")[0], EXPECTED.relative_to(ROOT).as_posix(),
         EXPECTED.with_name(".gitattributes").relative_to(ROOT).as_posix(),
         *(p.relative_to(ROOT).as_posix() for p in SOURCE_SHA256))
SOURCE_SECONDS, CAPTURE_SECONDS, SEAL_SECONDS, CLEANUP_SECONDS = 90, 110, 20, 25
OWNER_SECONDS = SOURCE_SECONDS + CAPTURE_SECONDS + SEAL_SECONDS + CLEANUP_SECONDS
ALL_PACKAGES = (*ORDINARY, "direct-tap", "fallback-tap")
GiB = 1024**3


def expected_rows():
    raw = EXPECTED.read_bytes()
    need(digest(raw) == EXPECTED_SHA256, "frozen numerical expectations changed")
    return json.loads(raw)


def arm_sources(scratch):
    stage = scratch / "source"
    stage.mkdir()
    return inputs(stage)


def context():
    value = focused.focused_context(SELECTOR)
    need(focused.development.selectors(os.environ["FOCUSED_TESTS_JSON"]) == [SELECTOR], "exact singleton required")
    return value


def verify_checkout(scope):
    need(scope["pr_number"] == 261 and scope["source_ref"] == "refs/heads/work/nw42-procedural-quads",
         "foreign qualification PR or branch")


def compiler_argv(role, python, root, source, output_dir, dxc):
    return [str(python), "-B", str(root / "tools" / "nodewerkc.py"), "compile-package", str(source),
            str(output_dir / (role+".nwp")), "--dxc", str(dxc), "--optimization", "O2",
            "--cache-dir", str(output_dir / "cache")]


def role_budget(arm):
    return 30 if len(TICKS[arm]) == 2 else 25


def compiler_slots(cpu, available, total):
    need(type(cpu) is int and cpu >= 1 and type(available) is int and type(total) is int
         and 4*GiB <= available <= total, "detected RAM cannot cover the controller and one compiler arm")
    return min(2, cpu, (available-2*GiB)//(2*GiB))


def check_allocation(row):
    need(set(row) == {"effective_cpu_slots", "available_bytes", "total_bytes", "build_slots"},
         "foreign compiler capacity receipt")
    expected = compiler_slots(row["effective_cpu_slots"], row["available_bytes"], row["total_bytes"])
    need(type(row["build_slots"]) is int and row["build_slots"] == expected, "compiler allocation exceeds its measured capacity")


def source_worker(phase, scratch, cutoff, bound, tools, evidence, work):
    started = time.monotonic()
    work.call("verify active pinned tools", focused.guard.verify_tools, tools, work)
    sources = arm_sources(scratch / ("worker-" + phase))
    out = Path.cwd()
    helper = tools["nw02"]
    env = {**os.environ, "NW_CI_SHARED_DIGEST_HELPER": helper["path"],
           "NW_CI_SHARED_DIGEST_SHA256": helper["sha256"],
           "NW_CI_SHARED_DIGEST_SOURCE": bound["identity"]["source_sha"]}
    root = Path(helper["path"]).parent
    cleanup = focused.guard.Deadline(cutoff + CLEANUP_SECONDS, "quad compile retirement")
    args = compiler_argv(phase, Path(sys.executable), ROOT, sources[phase], out, tools["dxc"]["path"])
    folder = evidence / "packages"
    focused.setup_command(work, cleanup, args, cwd=out, env=env, log=folder / (phase+".log"), timeout=65)
    original_path = out / (phase+".nwp")
    model = work.call("admit ordinary package", package, original_path)
    with compiler._verified_nw02_executable(Path(helper["path"]), root, expected_hash=helper["sha256"]):
        if phase == "linked":
            baseline = recipe_bytes(direct_lower(sources["direct"])[4])
            generated, demands = work.call("bind ordinary linked package", linked_model, sources[phase], model, baseline)
            roles = [{ "entry": entry, "hlsl_sha256": generated[slot-1].hlsl_sha256, "slot": slot}
                     for slot,entry in demands]
        else:
            generated = work.call("bind ordinary primary", direct_model, sources[phase], model)
            roles = [{"entry": r.entry_point, "hlsl_sha256": r.hlsl_sha256, "slot": i}
                     for i,r in enumerate(generated,1)]
            tap = tap_source(generated[0])
            compiled = work.call("compile the selected tap only", compiler.compile_generated_shader, tap, out/"tap.dxil",
                                 dxc_executable=tools["dxc"]["path"], optimization="O2")
            raw = wire.encode_package(tapped_package(model, compiled["blob"]))
            tap_path = folder / (phase+"-tap.nwp")
            work.call("retain tapped package", tap_path.write_bytes, raw)
            work.call("validate tapped package", package, tap_path)
            native.save(folder / (phase+"-tap.json"),
                        {"base_sha256": native.digest(original_path), "package_sha256": digest(raw),
                         "hlsl_sha256": tap.hlsl_sha256, "dxil_sha256": digest(compiled["blob"]), "slot": 1})
    work.call("retain ordinary package", shutil.copyfile, original_path, folder / original_path.name)
    work.call("seal compile receipt", native.save, folder / (phase+".json"),
              {"argv": args, "source_sha256": native.digest(sources[phase]), "roles": roles,
               "package_sha256": native.digest(original_path), "compiler_retired": True,
               "slots": runner_budget.build_slots(), "elapsed_seconds": time.monotonic()-started})


def capture_worker(scratch, bound, tools, evidence, work):
    work.call("verify active stock reader tools", focused.guard.verify_tools, tools, work)
    retained = evidence / "reader-inputs"
    retained.mkdir()
    for key in ("reader", "nw02"):
        p = Path(tools[key]["path"])
        work.call("retain reader input", shutil.copyfile, p, retained / p.name)
    for name in focused.RUNTIME_HEADERS:
        work.call("retain reader header", shutil.copyfile, scratch / "runtime/shaders/generated" / name, retained/name)
    verify_inputs(retained, bound)
    # Authenticate frozen values and source inputs before any Windows session.
    helper = tools["nw02"]
    graph_reader = Path(helper["path"])
    with compiler._verified_nw02_executable(graph_reader, graph_reader.parent, expected_hash=helper["sha256"]):
        sources = work.call("authenticate neutral capture inputs", arm_sources, scratch / "worker-capture")
        expected = work.call("read frozen capture expectations", expected_rows)
        scene_bytes = work.call("lower typed capture conditions",
                                lambda: {name: direct_lower(sources[name])[4] for name in ("direct","fallback")})
    frames = evidence / "frames"
    frames.mkdir()
    pkg_dir = evidence / "packages"
    reader = Path(tools["reader"]["path"])
    hashes = {name: native.digest(pkg_dir/(name+".nwp")) for name in ALL_PACKAGES}
    receipt = {"identity":bound["identity"], "status":"capturing", "reader_sha256":native.digest(reader),
               "sessions":[], "frames_submitted":0, "frames_captured":0, "arm_seconds":{},
               "first_checked_seconds":{}, "packages":hashes, "source_root":str(ROOT)}
    checks = {}
    try:
        for name in ARMS:
            start = time.monotonic()

            def observed(tick, file):
                mode = name.removesuffix("-tap")
                reference = expected[mode][str(tick)]
                if name.endswith("-tap"):
                    checks[f"{mode}/{tick}"] = readback.compare_frame(
                        frames/mode/file.name,file,scene_bytes[mode],reference,tick,mode=="fallback")
                else:
                    readback.ordinary_pixels(file,reference)
                if tick == TICKS[name][0]:
                    receipt["first_checked_seconds"][name] = time.monotonic()-start

            focused.command_notice("START neutral quad WARP " + name)
            arm_end = min(work.expires,start+role_budget(name))
            native.capture_session(reader,pkg_dir/(name+".nwp"),TICKS[name],frames/name,receipt,
                                   arm_end,extent=EXTENT,validation=True,warp_only=True,linear_rgb=True,
                                   frame_budget=6,on_frame=observed)
            receipt["arm_seconds"][name] = time.monotonic()-start
            focused.command_notice(f"END neutral quad WARP {name} elapsed={receipt['arm_seconds'][name]:.3f}s")
        receipt["checks"] = checks
        receipt["status"] = "captured"
    except BaseException as exc:
        receipt.update(status="stopped",reason=str(exc))
        raise
    finally:
        native.save(evidence / "receipt.json", receipt)


def worker(phase, scratch, cutoff):
    scope = context()
    verify_checkout(scope)
    evidence = scratch / "evidence"
    work = focused.guard.Deadline(cutoff, "neutral quad " + phase)
    native._command_deadline = cutoff
    if phase == "reader":
        focused.build_reader(evidence/"reader",scratch,scope,extra_inputs=EXTRA,expires=cutoff+focused.CLEANUP_SECONDS)
        return
    bound = focused.read(evidence/"reader/setup.json")
    need(bound["identity"] == scope,"foreign attempt reader predecessor")
    if phase in ORDINARY:
        source_worker(phase,scratch,cutoff,bound,bound["tools"],evidence,work)
    else:
        need(phase == "capture", "unknown neutral proof phase")
        capture_worker(scratch,bound,bound["tools"],evidence,work)


def produce():
    scope = context()
    verify_checkout(scope)
    expected_rows()
    out = ROOT / "build/pr-focused/evidence/quad-fracture"
    out.mkdir(parents=True,exist_ok=False)
    scratch = Path(mkdtemp(prefix="quad-fracture-focused-",dir=os.environ["RUNNER_TEMP"])).resolve()
    need(not scratch.is_relative_to(ROOT),"proof work must live outside source")
    stage = scratch/"evidence"
    (stage/"packages").mkdir(parents=True)

    def launch(owner, phase, slots, family, cutoff):
        cwd = scratch/("worker-"+phase)
        cwd.mkdir()
        seconds = cutoff-time.monotonic()
        need(seconds>0, "phase expired before launch")
        args = [sys.executable,"-B",__file__,"_windows",phase,str(scratch),str(cutoff)]
        owner.call("quad-fracture/"+phase,family,args,cwd=cwd,env=_environment(cwd,slots),
                   phase="build",timeout=seconds)

    phase = "reader"
    setup_cleanup = focused.CLEANUP_SECONDS
    setup_work = focused.SETUP_SECONDS-setup_cleanup
    owner = runner_budget.OwnedBuilds(setup_work,setup_work,setup_work,setup_cleanup)
    try:
        start = time.monotonic()
        launch(owner,phase,runner_budget.hosted_build_slots(),owner.family(),owner.work_end)
        timings = {"setup_seconds":time.monotonic()-start}
        work_seconds = OWNER_SECONDS-CLEANUP_SECONDS
        owner = runner_budget.OwnedBuilds(work_seconds,work_seconds,work_seconds,CLEANUP_SECONDS)
        phase = "source"
        start = time.monotonic()
        host = host_sample()
        cpu = runner_budget.build_slots()
        slots = compiler_slots(cpu,host.ram_available_bytes,host.ram_total_bytes)
        allocation = {"effective_cpu_slots":cpu,"build_slots":slots,
                      "available_bytes":host.ram_available_bytes,"total_bytes":host.ram_total_bytes}
        focused.command_notice("Neutral compile allocation " + json.dumps(allocation,sort_keys=True))
        cutoff = min(start+SOURCE_SECONDS,owner.work_end-SEAL_SECONDS)

        def compile_arm(name, slots, family):
            command_end = min(cutoff,time.monotonic()+65)
            phase_owner = runner_budget.OwnedBuilds(65,65,65,CLEANUP_SECONDS,hard_end=command_end+CLEANUP_SECONDS)
            launch(phase_owner,name,slots,family,command_end)

        tasks = [("quad-fracture/"+name,ROLE,partial(compile_arm,name)) for name in ORDINARY]
        runner_budget.run_independent_owned(tasks,owner=owner,max_workers=2,total=slots).require_success()
        timings["source_seconds"] = time.monotonic()-start
        phase = "capture"
        start = time.monotonic()
        cutoff = min(start+CAPTURE_SECONDS,owner.work_end-SEAL_SECONDS)
        capture_owner = runner_budget.OwnedBuilds(CAPTURE_SECONDS,CAPTURE_SECONDS,CAPTURE_SECONDS,CLEANUP_SECONDS,
                                                hard_end=cutoff+CLEANUP_SECONDS)
        launch(capture_owner,phase,1,capture_owner.family(),cutoff)
        timings["capture_seconds"] = time.monotonic()-start
        phase = "seal"
        start = time.monotonic()
        terminal = focused.guard.Deadline(min(start+SEAL_SECONDS,owner.work_end),"quad-fracture seal")
        receipt = terminal.call("read checked capture receipt",focused.read,stage/"receipt.json")
        need(receipt["status"] == "captured", "cannot seal a partial capture")
        terminal.call("record producer", native.save, stage/"receipt.json",
                      dict(receipt,status="passed",allocation=allocation,**timings))
        terminal.call("retain producer output",shutil.copytree,stage,out,dirs_exist_ok=True)
        terminal.call("retire scratch",shutil.rmtree,scratch)
        terminal.call("seal exact attempt",focused.seal,out,ROLE,scope,terminal)
        focused.command_notice(f"END neutral quad seal elapsed={time.monotonic()-start:.3f}s")
    except BaseException as exc:
        focused.command_notice(f"FAIL neutral quad {phase} reason={exc}")
        stop = focused.guard.Deadline(min(owner.hard_end,time.monotonic()+CLEANUP_SECONDS),"quad-fracture failure custody")
        try:
            (out/payload.FILE).unlink(missing_ok=True)
            stop.call("retain first failure",native.save,out/"failure.json",
                      {"status":"stopped","phase":phase,"reason":str(exc),"scratch":str(scratch)})
            if stage.is_dir():
                stop.call("retain partial result",shutil.copytree,stage,out,dirs_exist_ok=True)
        except Exception as secondary:
            exc.add_note("partial evidence recovery: "+str(secondary))
        raise


def check_sessions(receipt, bound, frames):
    need(receipt["frames_submitted"] == receipt["frames_captured"] == 6 and
         len(receipt["sessions"]) == len(ARMS) and {p.name for p in frames.iterdir()} == set(ARMS),
         "foreign Windows capture inventory")
    reader = PureWindowsPath(bound["tools"]["reader"]["path"])
    need(reader.is_absolute() and reader.name=="nodewerk-studio-preview.exe" and
         reader.parent.name=="reader-evidence-reader-build","foreign authenticated reader invocation path")
    evidence = reader.parent.parent/"evidence"
    for name,session in zip(ARMS,receipt["sessions"],strict=True):
        folder = evidence/"frames"/name
        name_path = evidence/"packages"/(name+".nwp")
        filenames = tuple(f"tick_{tick}.rgba32f" for tick in TICKS[name])
        argv = [str(reader),"--package",str(name_path),"--session","--allow-software-adapter",
                "--width",str(EXTENT[0]),"--height",str(EXTENT[1]),"--stats-json",str(folder/"stats.json"),
                "--capture-dir",str(folder),"--validation","--software-adapter-only"]
        need(session["command"]==argv and "offline_frame_wait_ms" not in session and
             [c["file"] for c in session["captures"]]==[str(folder/path) for path in filenames],
             "foreign absolute reader/session path: "+name)
        elapsed = receipt["arm_seconds"][name]
        first = receipt["first_checked_seconds"][name]
        need(type(elapsed) in (float,int) and type(first) in (float,int) and 0<first<=elapsed<=role_budget(name),
             "invalid capture service time: "+name)
        hashed = receipt["packages"][name]
        require_session(frames/name,session,original=hashed,final=hashed,extent=EXTENT,ticks=TICKS[name],
                        filenames=filenames,adapter=receipt["adapter"],linear_rgb=True)


def check_source_records(evidence, bound, receipt, paths, models):
    directory = evidence/"packages"
    names = {name+suffix for name in ORDINARY for suffix in (".log",".json",".nwp")}
    names |= {name+suffix for name in ("direct-tap","fallback-tap") for suffix in (".json",".nwp")}
    need({p.name for p in directory.iterdir()} == names, "foreign native package partition")
    need({name:native.digest(directory/(name+".nwp")) for name in ALL_PACKAGES}==receipt["packages"],
         "native package inventory differs from the invocation")
    work = PureWindowsPath(bound["tools"]["reader"]["path"]).parent.parent
    source_root = PureWindowsPath(receipt["source_root"])
    need(source_root.is_absolute() and source_root.drive, "producer checkout path missing")
    recipe = recipe_bytes(direct_lower(paths["direct"])[4])
    for name in ORDINARY:
        row = focused.read(directory/(name+".json"))
        log = (directory/(name+".log")).read_text(encoding="utf-8",errors="strict")
        output = work/("worker-"+name)
        expected_source = (source_root/"fixtures/nw13/quad-fracture/neutral.nwgraph" if name=="direct" else
                           output/"source"/("fallback.nwgraph" if name=="fallback" else "neutral-film.nwgraph"))
        python = PureWindowsPath(row["argv"][0])
        need(python.is_absolute() and python.name.lower()=="python.exe" and
             row["argv"]==compiler_argv(name,python,source_root,expected_source,output,bound["tools"]["dxc"]["path"])
             and json.loads(log.splitlines()[0])==row["argv"],"foreign ordinary compiler invocation")
        need(row["source_sha256"]==ARM_SHA256[name] and row["package_sha256"]==receipt["packages"][name]
             and row["compiler_retired"] is True and row["slots"]==1 and 0<row["elapsed_seconds"]<=65,
             "foreign ordinary compiler receipt")
        if name=="linked":
            shaders,roles=linked_model(paths[name],models[name],recipe)
        else:
            shaders=direct_model(paths[name],models[name])
            roles=tuple((i,s.entry_point) for i,s in enumerate(shaders,1))
            tap = models[name+"-tap"]
            need(tapped_package(models[name],tap.shaders[0].blob)==tap, "diagnostic package shape differs")
            need(focused.read(directory/(name+"-tap.json"))==
                 {"base_sha256":receipt["packages"][name],"package_sha256":receipt["packages"][name+"-tap"],
                  "hlsl_sha256":tap_source(shaders[0]).hlsl_sha256,"dxil_sha256":digest(tap.shaders[0].blob),"slot":1},
                 "foreign tap source role")
        need(row["roles"]==[{"entry":entry,"hlsl_sha256":shaders[slot-1].hlsl_sha256,"slot":slot}
                            for slot,entry in roles],"foreign ordinary source role receipt")


def receive_worker(evidence, focused_receipt, expected, archive, scratch, cutoff):
    deadline = focused.guard.Deadline(cutoff,"independent neutral quad reception")
    keys = {"repository","run_id","run_attempt","source_sha","head_sha","base_sha","pr_number","source_ref"}
    need(set(expected)==keys,"complete expected focused identity required")
    scope = deadline.call("authenticate selected attempt",focused.receive,evidence,focused_receipt,ROLE,SELECTOR,expected)
    verify_checkout(scope)
    selection = focused.read(focused_receipt)
    need(selection["requested"]==selection["collected"]==[SELECTOR] and set(selection["results"])=={SELECTOR}
         and {p.name for p in evidence.iterdir()}=={payload.FILE,"receipt.json","packages","frames","reader","reader-inputs"},
         "unexpected focused evidence selection")
    bound,_ = deadline.call("authenticate exact stock reader setup",focused.verify_setup,evidence/"reader",scope,extra_inputs=EXTRA)
    deadline.call("verify actual stock tool inputs",verify_inputs,evidence/"reader-inputs",bound)
    receipt = focused.read(evidence/"receipt.json")
    need(receipt["identity"]==scope and receipt["status"]=="passed" and
         receipt["reader_sha256"]==bound["tools"]["reader"]["sha256"] and
         0<receipt["setup_seconds"]<=focused.SETUP_SECONDS and 0<receipt["source_seconds"]<=SOURCE_SECONDS
         and 0<receipt["capture_seconds"]<=CAPTURE_SECONDS, "producer owner timing or identity differs")
    check_allocation(receipt["allocation"])
    paths = deadline.call("reconstruct source closure",arm_sources,scratch)
    models = {name:package(evidence/"packages"/(name+".nwp")) for name in ALL_PACKAGES}
    deadline.call("independently bind ordinary and tap sources",check_source_records,evidence,bound,receipt,paths,models)
    deadline.call("verify absolute commands and successful terminal fence",check_sessions,receipt,bound,evidence/"frames")
    expected = expected_rows()
    readback.verify_oracle(expected,deadline.call("independently reconstruct numerical inputs",readback.oracle,paths))
    checks = deadline.call("independently validate selected native readbacks",readback.compare,evidence/"frames",paths,expected)
    need(checks==receipt["checks"],"producer readback facts differ")
    with shared_replay_archive(scratch/"pinned-dxc.tar.gz",owned_group=True):
        roles = replay_programs(paths,models,lambda: SolidSurfaceReplay(archive=archive,expires=cutoff))
    wire_stage = scratch/"wire"
    wire_stage.mkdir()
    wire_checks = deadline.call("check observed packages in both readers",wire_controls,models,wire_stage)
    deadline.call("record independent result",native.save,scratch/"result.json",
                  {"status":"passed","identity":scope,"packages":receipt["packages"],"checks":checks,"roles":roles,
                   "wire_controls":wire_checks,"adapter":receipt["adapter"],"arm_seconds":receipt["arm_seconds"]})


def receive(evidence, receipt, expected, archive, output):
    output.mkdir(exist_ok=False,parents=True)
    scratch = Path(mkdtemp(prefix="quad-fracture-receive-")).resolve()
    need(not scratch.is_relative_to(ROOT),"receiver must work outside source")
    owner = LinuxOwner(180,20)
    argv = [sys.executable,"-B",__file__,"_receive",str(evidence),str(receipt),str(expected),
            str(archive),str(scratch),str(owner.work_end)]
    started = time.monotonic()
    state = {"status":"stopped","scratch":str(scratch)}
    try:
        owner.run([Command("neutral-quad-independent-receiver",argv,scratch,_environment(scratch,1),180)],workers=1)
        terminal = focused.guard.Deadline(owner.hard_end,"retire independent neutral receiver")
        terminal.call("retain independently verified result",shutil.copyfile,scratch/"result.json",output/"result.json")
        terminal.call("retire receiver scratch",shutil.rmtree,scratch)
        state = {"status":"passed","owners_retired":True,"result_sha256":native.digest(output/"result.json")}
    except BaseException as exc:
        state["reason"] = str(exc)
        raise
    finally:
        native.save(output/"owner.json",dict(state,elapsed_seconds=time.monotonic()-started))


def main():
    parser = ArgumentParser(description=__doc__)
    roles = parser.add_subparsers(dest="mode",required=True)
    hosted = roles.add_parser("_windows")
    hosted.add_argument("phase",choices=("reader",*ORDINARY,"capture"))
    hosted.add_argument("scratch",type=Path)
    hosted.add_argument("cutoff",type=float)
    for name in ("verify","_receive"):
        receiver = roles.add_parser(name)
        for arg in ("evidence","receipt","expected","archive","output"):
            receiver.add_argument(arg,type=lambda s:Path(s).resolve())
        if name=="_receive":
            receiver.add_argument("cutoff",type=float)
    args = parser.parse_args()
    if args.mode=="_windows":
        worker(args.phase,args.scratch,args.cutoff)
    elif args.mode=="verify":
        receive(args.evidence,args.receipt,args.expected,args.archive,args.output)
    else:
        import resource
        resource.setrlimit(resource.RLIMIT_AS,(4*GiB,4*GiB))
        receive_worker(args.evidence,args.receipt,focused.read(args.expected),args.archive,args.output,args.cutoff)


if __name__ == "__main__":
    main()
