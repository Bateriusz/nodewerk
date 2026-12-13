"""Disposable bounded prepared Common witness and independent receiving.

One authenticated fresh reader, five ordinary source exports and explicit
CSMain-only observation packages; sixteen 65x49 frames. Shared schedulers own
all descendants. Runtime/NW02 preparation overlaps Graphics Tools; reader and
disjoint source workers start as soon as the immutable runtime is available.
WARP sessions are serial because they share the software adapter.
"""
from __future__ import annotations

import argparse
from functools import partial
from hashlib import sha256
import json
import math
import os
from pathlib import Path, PureWindowsPath
import shutil
import sys
from tempfile import mkdtemp
import time

ROOT=Path(__file__).resolve().parents[3]
sys.path[:0]=[str(ROOT/"tools"),str(ROOT/"tools/ci"),str(Path(__file__).parent)]
import convex_fields_reference as reference
from convex_fields_reference import need
import bunt_raster_native as native
import focused_native_setup as focused
from joint_material_native import FIXED_DXC_EXE
from linux_owned import Command, LinuxOwner
import nw03_compiler as compiler
import nwp_package as nwp
import payload
from point_shadow_native import SOURCE_SECONDS, NATIVE_SECONDS, EVIDENCE_SECONDS
import rebind_package
import runner_budget
from screen_layer_subtract_native import owned_environment, verify_reader_inputs
from solid_surface_shader_verify import SolidSurfaceReplay, shared_replay_archive

SELECTOR="tests/pr_focused/test_convex_fields_native.py::test_convex_fields_prepared_windows"
ROLE="focused-neutral-convex-prepared.v1"
EVIDENCE="convex-fields-prepared"
RECEIVE_SECONDS=600
VERSION="1.8.2407.7"


def prepared_tools(prepared):
    result={key:prepared["tools"]["files"][name] for key,name in zip(
        ("dxc","dxcompiler.dll","dxil.dll"),focused.DXC_FILES,strict=True)}
    need(result["dxc"]["sha256"]==FIXED_DXC_EXE,"foreign active DXC")
    return {**result,"nw02":prepared["nw02"]}


def admitted(raw,source,view="color"):
    model=nwp.decode_package(raw,allow_dev=False)
    roles=reference.roles(source,view)
    need(model.flags==1 and not model.stateful and model.audio_song is None
         and model.capability.profile_id==nwp.COMMON_PROFILE_ID and not model.capability.optional_profile_id
         and model.capability.toolchain_dxc_version==VERSION
         and model.capability.toolchain_identity=="dxc:"+VERSION and len(model.shaders)==3,
         "foreign source package or toolchain")
    for actual,expected in zip(model.shaders,roles,strict=True):
        need((actual.entry_point,actual.target,actual.family,actual.thread_group_x,
              actual.thread_group_y,actual.thread_group_z)==
             (expected.entry_point,expected.target,expected.family,*expected.thread_group),
             "source role descriptor differs")
    return model,roles


def compile_case(case,scratch,context,cutoff):
    need(case in reference.CASES,"foreign source worker")
    work=focused.guard.Deadline(cutoff,"convex source "+case)
    prepared=focused.read(scratch/"runtime.json")
    need(prepared["identity"]==context,"foreign immutable runtime predecessor")
    tools=prepared_tools(prepared)
    focused.guard.verify_tools(tools,work)
    folder=scratch/"evidence/cases"/case
    folder.mkdir()
    source=reference.sources()[case]
    graph=folder/"source.nwgraph"
    graph.write_bytes(source)
    helper=Path(tools["nw02"]["path"])
    began=time.monotonic()
    with compiler._verified_nw02_executable(helper,helper.parent,expected_hash=tools["nw02"]["sha256"]):
        work.call("ordinary source export",compiler.compile_package,graph,folder/"ordinary.nwp",
            report_path=folder/"build.json",dxc_executable=tools["dxc"]["path"],
            cache_dir=Path.cwd()/"cache",optimization="O2")
    base,roles=admitted((folder/"ordinary.nwp").read_bytes(),source)
    result={"source_sha256":sha256(source).hexdigest(),"ordinary_sha256":native.digest(folder/"ordinary.nwp"),
            "views":{},"slots":runner_budget.build_slots()}
    views=tuple(dict.fromkeys(view for _,name,view,_ in reference.ARMS if name==case))
    # Each source worker reuses its own authenticated ordinary export. A view
    # depends on that package and changes only its primary. Distinct sources
    # run in parallel in private workers/caches; no shared mutable compiler.
    for view in views:
        destination=folder/view
        destination.mkdir()
        if view=="color":
            work.call("retain unmodified ordinary color",shutil.copyfile,folder/"ordinary.nwp",destination/"scene.nwp")
        else:
            shader=reference.roles(source,view)[0]
            compiled=work.call("compile bounded observation "+view,compiler.compile_generated_shader,
                shader,destination/"main.dxil",dxc_executable=tools["dxc"]["path"],optimization="O2")
            observed=reference.diagnostic(base,compiled["blob"],shader.hlsl,view)
            (destination/"scene.nwp").write_bytes(nwp.encode_package(observed))
        model,selected=admitted((destination/"scene.nwp").read_bytes(),source,view)
        result["views"][view]={"package_sha256":native.digest(destination/"scene.nwp"),
            "programs":[dict(entry=generated.entry_point,hlsl_sha256=generated.hlsl_sha256,
                             dxil_sha256=sha256(actual.blob).hexdigest())
                        for generated,actual in zip(selected,model.shaders,strict=True)]}
    result["elapsed_seconds"]=time.monotonic()-began
    work.call("save source worker receipt",native.save,folder/"packages.json",result)
    focused.guard.verify_tools(tools,work)


def session_check(folder,session,arm,case,view,ticks,oracle,package_sha,reader):
    need(session["arm"]==arm and session["package_sha256"]==package_sha
         and session["reader_sha256"]==reader["sha256"] and session["command"][0]==reader["path"]
         and session["return_code"]==0 and session["d3d12_debug_layer_requested"] is True,
         "failed or foreign native launch")
    command=session["command"]
    need(command[1:]==["--package",command[2],"--session","--allow-software-adapter",
        "--width",str(reference.EXTENT[0]),"--height",str(reference.EXTENT[1]),"--stats-json",command[10],
        "--capture-dir",command[12],"--validation","--software-adapter-only"],"unexpected native launch options")
    expected_names={"events.json","stats.json","stderr.log",*(f"tick_{tick}.rgba32f" for tick in ticks)}
    need({p.name for p in folder.iterdir()}==expected_names,"foreign capture inventory")
    events=json.loads((folder/"events.json").read_bytes())
    need(events==session["events"] and len(events)==len(ticks)+2,"event sequence differs")
    adapter=focused.guard.adapter_identity(events[0],package_sha,"ready")
    for event,tick in zip(events[1:-1],ticks,strict=True):
        native.check_rendered(event,tick)
    need(events[-1]=={"event":"shutdown","ok":True,"fence_retired":True,"session_renders":len(ticks)},
         "native final fence not retired")
    stats=focused.read(folder/"stats.json")
    need(focused.guard.adapter_identity(stats,package_sha,None)==adapter
         and stats["fence_retired"] is True and stats["session_renders"]==stats["frames_rendered"]==len(ticks)
         and (stats["width"],stats["height"])==reference.EXTENT
         and stats["post_initialization_allocation_violation"] is False
         and native.digest(folder/"stats.json")==session["stats_sha256"],"native statistics differ")
    need(len(session["captures"])==len(ticks),"missing captured frame")
    observations={}
    for actual,tick in zip(session["captures"],ticks,strict=True):
        path=folder/f"tick_{tick}.rgba32f"
        scan=native.scan_capture(path,extent=reference.EXTENT,linear_rgb=True)
        need(PureWindowsPath(actual["file"]).name==path.name,"foreign capture path")
        scan["file"]=actual["file"]
        need(actual=={"tick":tick,**scan},"changed capture transport")
        observations[str(tick)]=reference.compare(path.read_bytes(),case,view,tick,oracle)
    need(observations==session["observations"],"producer observations differ")
    return {"adapter":adapter,"frames":observations,"retired":True}


def windows_phase(name,scratch,cutoff):
    context=focused.focused_context(SELECTOR)
    work=focused.guard.Deadline(cutoff,"convex "+name)
    cleanup=focused.guard.Deadline(cutoff+EVIDENCE_SECONDS,"convex retirement")
    native._command_deadline=cutoff
    out,reader,runtime=scratch/"evidence",scratch/"evidence/reader",scratch/"runtime"
    if name=="graphics":
        focused.prepare_graphics_tools(reader,work,cleanup)
        return
    if name=="runtime":
        began=time.monotonic()
        tools=focused.prepare_reader_runtime(reader,scratch,context,work,cleanup,minimal=True)
        helper=runtime/"nw_graph_cli.exe"
        identity={"path":str(helper),"sha256":native.digest(helper)}
        with compiler._verified_nw02_executable(helper,runtime,expected_hash=identity["sha256"]):
            work.remaining("authenticate immutable NW02")
        native.save(scratch/"runtime.json",{"identity":context,"started":began,"tools":tools,"nw02":identity})
        return
    prepared=focused.read(scratch/"runtime.json")
    need(prepared["identity"]==context,"foreign runtime predecessor")
    if name=="reader":
        focused.build_reader(reader,scratch,context,extra_inputs=reference.EXTRA_INPUTS,expires=cleanup.expires,
            prepared_runtime=(prepared["started"],prepared["tools"],prepared["nw02"]))
        return
    if name=="package":
        (out/"cases").mkdir()
        oracle=work.call("freeze independent controls before native execution",reference.reference)
        (out/"oracle.json").write_bytes(reference.encoded(oracle))
        left=work.remaining("source workers")
        owner=runner_budget.OwnedBuilds(left,left,left,EVIDENCE_SECONDS,hard_end=cleanup.expires)
        def case_worker(case,slots,family):
            cwd=scratch/("source-"+case)
            cwd.mkdir()
            owner.call("convex/source/"+case,family,
                [sys.executable,"-B",__file__,"_case",case,str(scratch),str(owner.work_end)],
                cwd=cwd,env=owned_environment(cwd,slots),phase="build")
        runner_budget.run_independent_owned([
            ("convex/source/"+case,ROLE,partial(case_worker,case)) for case in reference.CASES],
            owner=owner,total=runner_budget.build_slots()).require_success()
        return
    need(name=="capture","unknown owned phase")
    bound=focused.read(reader/"setup.json")
    need(bound["identity"]==context,"foreign reader predecessor")
    focused.guard.verify_tools(bound["tools"],work)
    inputs=out/"reader-inputs"
    inputs.mkdir()
    for role in ("reader","nw02"):
        path=Path(bound["tools"][role]["path"])
        work.call("retain immutable "+role,shutil.copyfile,path,inputs/path.name)
    for header in focused.RUNTIME_HEADERS:
        work.call("retain generated header",shutil.copyfile,runtime/"shaders/generated"/header,inputs/header)
    verify_reader_inputs(inputs,bound)
    oracle=focused.read(out/"oracle.json")
    receipt={"identity":context,"reader_sha256":bound["tools"]["reader"]["sha256"],
             "oracle_sha256":native.digest(out/"oracle.json"),"sessions":[],"frames_submitted":0,
             "frames_captured":0,"frames_checked":0,"observations":{}}
    first=None
    try:
        for arm,case,view,ticks in reference.ARMS:
            folder=out/"cases"/case/view
            package=folder/"scene.nwp"
            package_sha=native.digest(package)
            measured={}
            def on_frame(tick,path):
                measured[str(tick)]=reference.compare(path.read_bytes(),case,view,tick,oracle)
                receipt["frames_checked"]+=1
            focused.guard.verify_tools(bound["tools"],work)
            observed=native.capture_session(Path(bound["tools"]["reader"]["path"]),package,ticks,folder/"capture",
                receipt,cutoff,validation=True,extent=reference.EXTENT,frame_budget=reference.FRAME_COUNT,
                on_frame=on_frame,warp_only=True,linear_rgb=True)
            observed.update(arm=arm,reader_sha256=bound["tools"]["reader"]["sha256"],observations=measured)
            receipt["observations"][arm]=session_check(folder/"capture",observed,arm,case,view,ticks,
                oracle,package_sha,bound["tools"]["reader"])
            native.save(out/"receipt.json",receipt)
        need(receipt["frames_submitted"]==receipt["frames_captured"]==receipt["frames_checked"]==reference.FRAME_COUNT,
             "incomplete native frame inventory")
        focused.guard.verify_tools(bound["tools"],work)
    except BaseException as error:
        first=error
        raise
    finally:
        # The outer owner publishes these bytes only after process-tree retirement.
        try:
            native.save(out/"receipt.json",receipt)
        except Exception as secondary:
            if first is None:
                raise
            first.add_note("partial capture receipt: "+str(secondary))


def copy_closed(stage,out,deadline):
    """Copy only a previously retired, bounded ordinary file tree."""
    need(stage.is_dir() and not stage.is_symlink() and not getattr(stage,"is_junction",lambda:False)(),
         "closed evidence root is unavailable")
    pending=[stage];files=[];count=total=0
    while pending:
        directory=pending.pop()
        deadline.remaining("inventory retired evidence")
        with os.scandir(directory) as entries:
            for entry in entries:
                count+=1
                need(count<=2048,"retired evidence exceeds its file/count cap")
                path=Path(entry.path)
                need(not path.is_symlink() and not getattr(path,"is_junction",lambda:False)(),
                     "retired evidence contains a linked member")
                if entry.is_dir(follow_symlinks=False):
                    pending.append(path)
                else:
                    need(entry.is_file(follow_symlinks=False),"retired evidence contains a nonordinary file")
                    size=entry.stat(follow_symlinks=False).st_size
                    total+=size
                    need(size<=64*1024**2 and total<=512*1024**2,"retired evidence exceeds its closed byte cap")
                    files.append(path)
    if stage!=out:
        for path in files:
            target=out/path.relative_to(stage)
            target.parent.mkdir(parents=True,exist_ok=True)
            deadline.call("copy retired "+path.name,shutil.copyfile,path,target)
    return len(files)


def retain_stopped(stage,out,record,commands,deadline):
    """Preserve first-failure bytes only after all outer trees have retired."""
    safe=all(row["safe_to_release"] is True for row in commands)
    record.update(commands=commands,mutable_processes_retired=safe,accepted=False)
    # Never leave a partial success-looking seal, including a seal-stage fault.
    (out/payload.FILE).unlink(missing_ok=True)
    if safe:
        if not stage.exists():
            stage=out
        record["retained_files"]=copy_closed(stage,out,deadline)
        partial=out/"receipt.json"
        if partial.is_file():
            record["partial_observation"]=focused.read(partial)
        (out/payload.FILE).unlink(missing_ok=True)
    else:
        record["evidence_state"]="quarantined: at least one command has unconfirmed process-tree retirement"
    focused.guard.save_failure(out/"receipt.json",record)


def produce():
    context=focused.focused_context(SELECTOR)
    need(focused.development.selectors(os.environ["FOCUSED_TESTS_JSON"])==[SELECTOR],"select exactly the native singleton")
    out=ROOT/"build/pr-focused/evidence"/EVIDENCE
    need(not out.exists(),"fresh evidence root required")
    out.mkdir(parents=True)
    scratch=Path(mkdtemp(prefix=EVIDENCE+"-",dir=os.environ["RUNNER_TEMP"])).resolve()
    need(not scratch.is_relative_to(ROOT),"private roots must be outside checkout")
    (scratch/"evidence/reader").mkdir(parents=True)
    setup=focused.SETUP_SECONDS-focused.CLEANUP_SECONDS
    owner=runner_budget.OwnedBuilds(setup+SOURCE_SECONDS+NATIVE_SECONDS,setup,setup,EVIDENCE_SECONDS)
    started=time.monotonic();timing={};commands=[]
    def run(name,slots,family,cutoff):
        cwd=scratch/(name+"-worker");cwd.mkdir()
        began=time.monotonic();need(cutoff>began,"phase expired before launch")
        window=runner_budget.OwnedBuilds(cutoff-began,cutoff-began,cutoff-began,EVIDENCE_SECONDS,hard_end=owner.hard_end)
        command=dict(phase=name,safe_to_release=False)
        commands.append(command)
        try:
            result=window.call("convex/"+name,family,
                [sys.executable,"-B",__file__,"_windows",name,str(scratch),str(window.work_end)],
                cwd=cwd,env=owned_environment(cwd,slots),phase="build")
            command.update(safe_to_release=result.safe_to_release,status=result.status,returncode=result.returncode)
        except runner_budget.BoundedCommandFailure as error:
            result=error.result
            command.update(safe_to_release=result.safe_to_release,status=result.status,returncode=result.returncode,
                failure=str(error),stdout_tail=result.tail[-8192:].decode("utf-8","replace"),
                stderr_tail=result.stderr_tail[-8192:].decode("utf-8","replace"))
            raise
        timing[name]={"start_seconds":began-started,"elapsed_seconds":time.monotonic()-began,"slots":slots}
    def runtime_tree(slots,family):
        run("runtime",slots,family,min(time.monotonic()+setup,owner.work_end-NATIVE_SECONDS))
        def child(name,limit,allocated,_local_family):
            # Slot division is nested; actual descendants retain the outer
            # cancellation family so a failed graphics sibling retires them.
            run(name,allocated,family,min(time.monotonic()+limit,owner.work_end-NATIVE_SECONDS))
        runner_budget.run_independent_owned([
            ("convex/"+name,ROLE,partial(child,name,limit))
            for name,limit in (("reader",setup),("package",SOURCE_SECONDS))],owner=owner,total=slots).require_success()
    phase="owned source/setup"
    try:
        total=runner_budget.hosted_build_slots()
        runner_budget.run_independent_owned([
            ("convex/runtime-tree",ROLE,runtime_tree),
            ("convex/graphics",ROLE,partial(run,"graphics",cutoff=min(time.monotonic()+setup,owner.work_end-NATIVE_SECONDS)))
        ],owner=owner,total=total).require_success()
        phase="exclusive WARP observations"
        run("capture",1,owner.family(),min(time.monotonic()+NATIVE_SECONDS,owner.work_end))
        phase="seal retired evidence"
        stage=scratch/"evidence"
        receipt=focused.read(stage/"receipt.json")
        need(all(row["safe_to_release"] is True for row in commands),"successful tree retirement unconfirmed")
        receipt.update(status="observed",timing=timing,cpu_slots=total,commands=commands)
        native.save(stage/"receipt.json",receipt)
        terminal=focused.guard.Deadline(min(owner.hard_end,time.monotonic()+EVIDENCE_SECONDS),"convex seal")
        copy_closed(stage,out,terminal)
        terminal.call("remove retired private scratch",shutil.rmtree,scratch)
        focused.seal(out,ROLE,context,terminal)
    except BaseException as first:
        failure=dict(status="stopped",identity=context,phase=phase,reason=str(first),accepted=False)
        try:
            terminal=focused.guard.Deadline(min(owner.hard_end,time.monotonic()+EVIDENCE_SECONDS),"convex failure retention")
            retain_stopped(scratch/"evidence",out,failure,commands,terminal)
        except Exception as secondary:
            first.add_note("failure retention: "+str(secondary))
            failure.update(retention_failure=str(secondary))
            try:
                (out/payload.FILE).unlink(missing_ok=True)
                focused.guard.save_failure(out/"receipt.json",failure)
            except Exception as last:
                first.add_note("failure marker: "+str(last))
        raise


def receive_worker(evidence,focused_receipt,expected,scratch,archive,cutoff):
    work=focused.guard.Deadline(cutoff,"independent convex receiver")
    context=focused.receive(evidence,focused_receipt,ROLE,SELECTOR,expected)
    run=focused.read(focused_receipt)
    need(run["requested"]==run["collected"]==[SELECTOR],"not the exact selected singleton")
    bound,_=focused.verify_setup(evidence/"reader",context,extra_inputs=reference.EXTRA_INPUTS)
    verify_reader_inputs(evidence/"reader-inputs",bound)
    need({p.name for p in evidence.iterdir()}=={payload.FILE,"reader","reader-inputs","cases","oracle.json","receipt.json"},
         "foreign evidence members")
    need({p.name for p in (evidence/"cases").iterdir()}==set(reference.CASES),"foreign source case inventory")
    oracle=work.call("reconstruct independent source controls",reference.reference)
    need((evidence/"oracle.json").read_bytes()==reference.encoded(oracle),"foreign source oracle")
    report=focused.read(evidence/"receipt.json")
    need(report["status"]=="observed" and report["identity"]==context
         and report["reader_sha256"]==bound["tools"]["reader"]["sha256"]
         and report["oracle_sha256"]==native.digest(evidence/"oracle.json")
         and report["frames_submitted"]==report["frames_captured"]==report["frames_checked"]==reference.FRAME_COUNT
         and len(report["sessions"])==len(reference.ARMS),"incomplete or foreign observation")
    need(set(report["timing"])=={"runtime","reader","graphics","package","capture"}
         and type(report["cpu_slots"]) is int and report["cpu_slots"]>0,"missing bounded phase timings")
    need(len(report["commands"])==5 and {row["phase"] for row in report["commands"]}==set(report["timing"])
         and all(row==dict(phase=row["phase"],safe_to_release=True,status="succeeded",returncode=0)
                 for row in report["commands"]),"owned producer process tree was not retired")
    for name,row in report["timing"].items():
        maximum=SOURCE_SECONDS if name=="package" else NATIVE_SECONDS if name=="capture" else focused.SETUP_SECONDS
        need(set(row)=={"start_seconds","elapsed_seconds","slots"}
             and all(type(row[k]) in (int,float) and math.isfinite(row[k]) and row[k]>=0 for k in ("start_seconds","elapsed_seconds"))
             and 0<row["elapsed_seconds"]<=maximum and type(row["slots"]) is int and 1<=row["slots"]<=report["cpu_slots"],
             "unbounded owned phase "+name)
    sources=reference.sources();bases={};programs={};checks={};cache={}
    with shared_replay_archive(scratch/"dxc.tar.gz",owned_group=True), SolidSurfaceReplay(
            archive=Path(archive) if archive else None,expires=cutoff) as replay:
        for case in reference.CASES:
            folder=evidence/"cases"/case
            source=(folder/"source.nwgraph").read_bytes()
            need(source==sources[case],"changed authored neutral source")
            raw=(folder/"ordinary.nwp").read_bytes()
            base,base_roles=admitted(raw,source)
            # Reconstruct the ordinary editable-source package before any
            # observation substitution; every parameter/command stays bound.
            work.call("independent ordinary package reconstruction",rebind_package.rebind,
                folder/"source.nwgraph",raw,scratch/(case+".nwp"))
            bases[case]=base
            for actual,generated in zip(base.shaders,base_roles,strict=True):
                key=(generated.hlsl_sha256,generated.entry_point,sha256(actual.blob).hexdigest())
                if key not in cache:
                    cache[key]=replay.verify(hlsl=generated.hlsl,slot=len(cache),actual_dxil=actual.blob,
                                             entry_point=generated.entry_point)
            declared=focused.read(folder/"packages.json")
            views=tuple(dict.fromkeys(view for _,name,view,_ in reference.ARMS if name==case))
            need({p.name for p in folder.iterdir()}=={"source.nwgraph","ordinary.nwp","build.json","packages.json",*views},
                 "foreign source worker files")
            need(declared["source_sha256"]==sha256(source).hexdigest() and declared["ordinary_sha256"]==sha256(raw).hexdigest()
                 and set(declared["views"])==set(views) and 0<declared["elapsed_seconds"]<=SOURCE_SECONDS
                 and type(declared["slots"]) is int and 1<=declared["slots"]<=report["timing"]["package"]["slots"],
                 "source worker identity/timing differs")
            for view in views:
                destination=folder/view
                wanted={"scene.nwp","capture"}|({"main.hlsl","main.dxil"} if view!="color" else set())
                need({p.name for p in destination.iterdir()}==wanted,"foreign view files")
                model,roles=admitted((destination/"scene.nwp").read_bytes(),source,view)
                if view=="color":
                    need((destination/"scene.nwp").read_bytes()==raw,"ordinary color package modified")
                else:
                    primary=roles[0]
                    need((destination/"main.hlsl").read_text()==primary.hlsl
                         and (destination/"main.dxil").read_bytes()==model.shaders[0].blob,"foreign observation source/blob")
                    reconstructed=reference.diagnostic(base,model.shaders[0].blob,primary.hlsl,view)
                    need(nwp.encode_package(reconstructed)==(destination/"scene.nwp").read_bytes(),
                         "observation changed ordinary data, helpers, schedule or identity")
                rows=[]
                for actual,generated in zip(model.shaders,roles,strict=True):
                    key=(generated.hlsl_sha256,generated.entry_point,sha256(actual.blob).hexdigest())
                    if key not in cache:
                        cache[key]=replay.verify(hlsl=generated.hlsl,slot=len(cache),actual_dxil=actual.blob,
                                                 entry_point=generated.entry_point)
                    rows.append(dict(entry=generated.entry_point,hlsl_sha256=generated.hlsl_sha256,
                                     dxil_sha256=sha256(actual.blob).hexdigest(),**cache[key]))
                entry=declared["views"][view]
                need(entry=={"package_sha256":native.digest(destination/"scene.nwp"),
                    "programs":[{k:row[k] for k in ("entry","hlsl_sha256","dxil_sha256")} for row in rows]},
                    "source worker program inventory differs")
                programs[case+"-"+view]=rows
        for session,(arm,case,view,ticks) in zip(report["sessions"],reference.ARMS,strict=True):
            folder=evidence/"cases"/case/view
            checks[arm]=session_check(folder/"capture",session,arm,case,view,ticks,oracle,
                native.digest(folder/"scene.nwp"),bound["tools"]["reader"])
            need(checks[arm]["adapter"]==report["adapter"],"adapter changed across source/view arms")
        need(checks==report["observations"],"aggregate observation differs")
        result=dict(identity=context,status="observed",frames=reference.FRAME_COUNT,observations=checks,
            programs=programs,distinct_program_byte_pairs=len(cache),tooling=replay.metrics(),timing=report["timing"],
            reader_sha256=report["reader_sha256"],oracle_sha256=report["oracle_sha256"])
    work.call("save independent result",native.save,scratch/"result.json",result)


def receive(evidence,receipt,expected,archive=None):
    scratch=Path(mkdtemp(prefix=EVIDENCE+"-receive-")).resolve()
    need(not scratch.is_relative_to(ROOT),"receiver needs private external scratch")
    owner=LinuxOwner(RECEIVE_SECONDS,EVIDENCE_SECONDS)
    argv=[sys.executable,"-B",__file__,"_receive",str(evidence.resolve(strict=True)),str(receipt.resolve(strict=True)),
          json.dumps(expected),str(scratch),str(archive.resolve(strict=True)) if archive else "",str(owner.work_end)]
    owner.run([Command(ROLE,argv,scratch,owned_environment(scratch,1),RECEIVE_SECONDS)],workers=1)
    result=focused.read(scratch/"result.json")
    shutil.rmtree(scratch)
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    modes=parser.add_subparsers(dest="mode",required=True)
    windows=modes.add_parser("_windows")
    windows.add_argument("phase",choices=("runtime","graphics","reader","package","capture"))
    for mode in (windows,modes.add_parser("_case")):
        if mode is not windows:
            mode.add_argument("case",choices=reference.CASES)
        mode.add_argument("scratch",type=Path);mode.add_argument("cutoff",type=float)
    worker=modes.add_parser("_receive")
    worker.add_argument("evidence",type=Path);worker.add_argument("receipt",type=Path)
    worker.add_argument("expected",type=json.loads);worker.add_argument("scratch",type=Path)
    worker.add_argument("archive");worker.add_argument("cutoff",type=float)
    verify=modes.add_parser("verify")
    verify.add_argument("evidence",type=Path);verify.add_argument("receipt",type=Path)
    verify.add_argument("--archive",type=Path)
    for key in ("repository","run","attempt","source","base","ref"):
        verify.add_argument("--"+key,required=True)
    verify.add_argument("--pr",required=True,type=int)
    args=parser.parse_args()
    if args.mode=="_windows":
        windows_phase(args.phase,args.scratch,args.cutoff)
    elif args.mode=="_case":
        compile_case(args.case,args.scratch,focused.focused_context(SELECTOR),args.cutoff)
    elif args.mode=="_receive":
        receive_worker(args.evidence,args.receipt,args.expected,args.scratch,args.archive,args.cutoff)
    else:
        expected=dict(repository=args.repository,run_id=args.run,run_attempt=args.attempt,source_sha=args.source,
                      base_sha=args.base,source_ref=args.ref,pr_number=args.pr)
        print(json.dumps(receive(args.evidence,args.receipt,expected,args.archive),indent=2,sort_keys=True))


if __name__=="__main__":
    main()
