"""Disposable producer for the two changed neutral NW-45 readbacks."""
from dataclasses import replace
from functools import partial
from hashlib import sha256
import os
from pathlib import Path
import sys
import time
from unittest.mock import patch

TOOL_ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(TOOL_ROOT),str(TOOL_ROOT/"ci")]

import bunt_raster_native as native
import debris_retained_geometry as guard
import focused_native_setup as focused
import nw03_compiler as compiler
import nw20_whole_film as whole
import nw45_point_shadow_native as prior
import nwp_package as nwp
import runner_budget
from start004_projection_native import compile_windows_source

import nw45_relief_observer as observer

ROOT=observer.ROOT
ROLE="nw45-relief-neutral-pair-v1"
SELECTOR="tests/pr_focused/nw45_relief_focus.py::test_two_changed_neutral_programs_windows"
EXTRA=(observer.FIXTURE.relative_to(ROOT).as_posix(),"tests/pr_focused/nw45_relief_focus.py","tools/ci/pr_focused")
SETUP,PREPARE,CAPTURE,SEAL=480,180,180,60
TOTAL=SETUP+PREPARE+CAPTURE+SEAL
LIMIT=64*1024*1024
LOG_LIMIT=64*1024
need=observer.need


def save(path, data):
    path.write_bytes(nwp.canonical_json_bytes(data)+b"\n")


def key(shader):
    return shader.hlsl_sha256,shader.entry_point,shader.target


def phase(seconds, outer, cleanup=10):
    return runner_budget.OwnedBuilds(seconds-cleanup,120,120,cleanup,
                                     hard_end=min(outer,time.monotonic()+seconds))


def process(owner, family, label, arguments, *, directory, logs, slots, timeout=None):
    def report(data):
        if logs is None:
            sys.stdout.buffer.write(data)
            sys.stdout.buffer.flush()
        else:
            size=logs.tell()
            if size+len(data)>LOG_LIMIT:
                raise ValueError(f"{label}: bounded child log exceeded")
            logs.write(data)
    result=owner.call(label,family,[str(v) for v in arguments],cwd=directory,
              env=runner_budget.child_environment(slots),phase="build",emit=report,timeout=timeout)
    return result


def owned_arguments(owner, family, label, slots, args, *, cwd, log, **_):
    with Path(log).open("wb",buffering=0) as output:
        return process(owner,family,label+"/"+Path(log).stem,args,directory=cwd,logs=output,slots=slots)


def stage_tools(scratch, directory, context, started):
    directory.mkdir()
    work=guard.Deadline(started+SETUP-focused.CLEANUP_SECONDS,"relief shared runtime setup")
    cleanup=guard.Deadline(started+SETUP,"relief shared setup retirement")
    tools=focused.prepare_reader_runtime(directory,scratch,context,work,cleanup)
    helper=scratch/"runtime"/"nw_graph_cli.exe"
    identity={"path":str(helper),"sha256":native.digest(helper)}
    with compiler._verified_nw02_executable(helper,helper.parent,expected_hash=identity["sha256"]):
        work.remaining("verified shared graph helper")
    return tools,identity


def prepare_reader(packet):
    request=focused.read(packet)
    focused.build_reader(Path(request["out"])/"reader",Path(request["scratch"]),request["context"],
                         extra_inputs=EXTRA,expires=request["expires"],
                         prepared_runtime=tuple(request["prepared_runtime"]))


def prepare_programs(packet):
    request=focused.read(packet)
    out=Path(request["out"])/"programs"
    out.mkdir()
    defer=request["prepared_runtime"]
    dxc=Path(defer[1]["files"]["dxc.exe"]["path"])
    helper=defer[2]
    cutoff=min(request["expires"],time.monotonic()+PREPARE)
    owner=phase(PREPARE,cutoff)
    active={"nw02":helper,"dxc":defer[1]["files"]["dxc.exe"],
            **{name:defer[1]["files"][name] for name in focused.DXC_FILES[1:]}}
    tool_work=guard.Deadline(owner.work_end,"NW-45 exact observer compile tool custody")
    guard.verify_tools(active,tool_work)
    scratch=Path(request["scratch"])/"compile"
    scratch.mkdir()
    with compiler._verified_nw02_executable(Path(helper["path"]),Path(helper["path"]).parent,
                                           expected_hash=helper["sha256"]):
        need(request["context"]["selector"]==SELECTOR,"unknown neutral producer")
        programs=observer.build_lowerings(out)
        unique={key(shader):shader for _,_,_,lower in programs.values() for shader in lower[5]}
        need(len(unique)==5,"ordinary/diagnostic case no longer has its exact DXC owner count")
        tasks=[]
        for i,(identity,shader) in enumerate(unique.items()):
            label="relief-shader-"+str(i)
            def compile_owned(slots,family,*,label=label,shader=shader):
                actual=compile_windows_source(shader,"program",scratch/label,dxc,
                    run=partial(owned_arguments,owner,family,label,slots))
                return actual
            tasks.append((label,"relief-programs",compile_owned))
        launched=runner_budget.run_independent_owned(tasks,owner=owner)
        try:
            compiled=launched.require_success()
        except Exception as error:
            failures=[arm for arm in launched.arms if arm.status=="failed" and arm.fault is not None]
            if failures:
                first=min(failures,key=lambda arm:arm.fault.observed_at)
                log=scratch/first.name/"compile.log"
                try:
                    if log.is_file():
                        with log.open("rb") as stream:
                            (out/"first-compile-failure.log").write_bytes(stream.read(LOG_LIMIT))
                except OSError as retained_failure:
                    error.add_note(f"unable to retain first compiler log: {retained_failure}")
            raise
        cache_dir=scratch/"admitted-whole-cache"
        cache=compiler.ShaderCache(cache_dir)
        version=compiler.query_dxc_version(str(dxc))
        for (code,entry,target),blob in zip(unique,compiled,strict=True):
            meta={"whole_film_shader_cache":1,"dxc":version,"optimization":"O2","hlsl":code,
                  "entry":entry,"target":target}
            stamp=sha256(nwp.canonical_json_bytes(meta)).hexdigest()
            cache.store(stamp,blob,meta)
        models=[]
        for arm,(document,program,atlas,lower) in programs.items():
            stats={}
            stage=scratch/arm
            stage.mkdir()
            # The inputs are the stock immediate lowering and the one
            # reviewed CSMain substitution. The unchanged package encoder
            # independently checks the read-only product shader cache.
            with patch.object(whole,"lower_program",return_value=lower):
                blob,_,_,_=whole.compile_whole(document,program,atlas,dxc=str(dxc),cache_dir=cache_dir,
                    optimization="O2",allow_unpinned_dxc=False,stage=stage,stats=stats,
                    render_extent=observer.EXTENT,observer=True)
            need(stats=={"shader_cache_hits":4,"shader_dxil_compiles":0,"unique_shader_sources":4},
                 "stock observer was not assembled from the exact owned roles")
            model=prior.verify_observer(blob,document,program,atlas,lower)
            models.append(model)
            (out/arm/"scene.nwp").write_bytes(blob)
            save(out/arm/"roles.json",program_identity(model,lower))
            need(time.monotonic()<owner.work_end,"observer assembly exceeded the preparation deadline")
        require_pair(*models)
    guard.verify_tools(active,tool_work)


def require_pair(ordinary, strip):
    prior.compare_packages(ordinary,strip)
    a,b=ordinary.capability,strip.capability
    need(a==replace(b,compiler_fingerprint=a.compiler_fingerprint,profile_fingerprint=a.profile_fingerprint)
         and a.compiler_fingerprint!=b.compiler_fingerprint,
         "changed capability requirements or identical source fingerprints")


def program_identity(model, lower):
    return [dict(slot=i,entry=shader.entry_point,hlsl_sha256=shader.hlsl_sha256,
                 dxil_sha256=observer.digest(binary.blob))
            for i,(shader,binary) in enumerate(zip(lower[5],model.shaders,strict=True),1)]


def capture_programs(directory, bound, total, receipt):
    limit=min(time.monotonic()+CAPTURE,total-SEAL)
    for count,arm in enumerate(observer.ENSEMBLE,1):
        folder=directory/arm
        tick=0
        begin=time.monotonic()
        end=min(begin+50,limit-10)
        print(f"START NW-45 {arm} tick={tick} remaining={end-begin:.3f}s",flush=True)
        need(end>begin,"capture owner expired before session launch")
        native.capture_session(Path(bound["tools"]["reader"]["path"]),folder/"scene.nwp",[tick],
                               folder/"capture",receipt,end,extent=observer.EXTENT,frame_budget=2,
                               validation=True,warp_only=True,linear_rgb=True)
        need(receipt["frames_submitted"]==receipt["frames_captured"]==len(receipt["sessions"])==count,
             "incomplete neutral session")
        capture=folder/"capture"
        need(all((capture/name).stat().st_size<=LOG_LIMIT for name in ("stderr.log","events.json","stats.json")),
             "reader log exceeded the arm budget")
        package=native.digest(folder/"scene.nwp")
        prior.require_session(capture,receipt["sessions"][-1],original=package,final=package,
                              extent=observer.EXTENT,ticks=(tick,),filenames=("tick_0.rgba32f",),
                              adapter=receipt["adapter"],linear_rgb=True)
        need(time.monotonic()<end,"neutral session exceeded its deadline")
        print(f"END NW-45 {arm} elapsed={time.monotonic()-begin:.3f}s",flush=True)
    return receipt


def prepare_fixture(out, tmp_path, context, started):
    scratch=tmp_path/"native"
    scratch.mkdir()
    prepared=stage_tools(scratch,out/"reader",context,started)
    packets=tmp_path/"owners"
    packets.mkdir()
    args=dict(out=str(out),scratch=str(scratch),context=context,prepared_runtime=(started,*prepared))
    setup_end=started+SETUP
    programs_end=setup_end+PREPARE
    shared=runner_budget.OwnedBuilds(max(1,programs_end-time.monotonic()-20),120,
                                   max(1,programs_end-time.monotonic()-20),20,hard_end=programs_end)
    tasks=[]
    for name,cutoff in (("reader",setup_end),("programs",programs_end)):
        request=packets/(name+".json")
        save(request,dict(args,expires=cutoff))
        def dispatch(slots,family,*,name=name,request=request):
            return process(shared,family,name,[sys.executable,Path(__file__),name,request],
                           directory=ROOT,logs=None,slots=slots,timeout=PREPARE if name=="programs" else None)
        tasks.append((name,"relief-"+name,dispatch))
    runner_budget.run_independent_owned(tasks,owner=shared).require_success()
    bound,_=focused.verify_setup(out/"reader",context,extra_inputs=EXTRA)
    return bound


def produce(tmp_path):
    started=time.monotonic()
    total=started+TOTAL
    context=focused.focused_context(SELECTOR)
    need(focused.development.selectors(os.environ["FOCUSED_TESTS_JSON"])==[SELECTOR],
         "select exactly this reviewed producer")
    out=ROOT/"build/pr-focused/evidence/nw45-relief-neutral-pair"
    out.mkdir(parents=True)
    report={"identity":context,"status":"failed"}
    try:
        bound=prepare_fixture(out,tmp_path,context,started)
        work=guard.Deadline(min(time.monotonic()+CAPTURE,total-SEAL),"NW-45 neutral pair")
        guard.verify_tools(bound["tools"],work)
        sessions=report["sessions"]=dict(sessions=[],frames_submitted=0,frames_captured=0)
        capture_programs(out/"programs",bound,total,sessions)
        seal=guard.Deadline(min(time.monotonic()+SEAL,total),"NW-45 seal and tool identity")
        guard.verify_tools(bound["tools"],seal)
        report.update(status="captured",sessions=sessions,
                      reader_sha256=bound["tools"]["reader"]["sha256"])
        guard.seal(out/"receipt.json",report,seal)
        focused.seal(out,ROLE,context,seal)
    except Exception as error:
        report.update(status="failed",error=str(error))
        guard.save_failure(out/"receipt.json",report)
        raise


if __name__=="__main__":
    if len(sys.argv)==3 and sys.argv[1] in ("reader","programs"):
        (prepare_reader if sys.argv[1]=="reader" else prepare_programs)(Path(sys.argv[2]))
    else:
        raise SystemExit("expected the owned reader/programs request")

# Offline ABI discriminator only. Never dispatch these arms via produce().
def abi_oracle(words):
    """Three raw uint outputs, using original global lane indices."""
    if len(words) != 25 or any(type(w) is not int or not 0 <= w < 2**32 for w in words):
        raise ValueError("expected 25 unsigned 32-bit words")
    result = [0, 0, 0]
    for lane, word in enumerate(words):
        for channel in range(3):
            term = (word * (2 * (lane + channel) + 1) + 5 * lane + channel) % 2**32
            result[channel] ^= ((term << lane) | (term >> (32 - lane))) % 2**32
    return tuple(result)


def abi_source(*, narrow, scalar):
    """Emit one detached CSMain. Only the call shape changes across arms."""
    if type(narrow) is not bool or type(scalar) is not bool:
        raise ValueError("select narrow and scalar explicitly")
    groups = ((0, 9), (9, 17), (17, 25)) if narrow else ((0, 25),)
    lines = ["Buffer<uint> src : register(t0);", "RWBuffer<uint> dst : register(u0);"]
    body = ["[numthreads(1,1,1)] void CSMain() {", "  uint3 result = uint3(0,0,0);"]
    for first, stop in groups:
        params = ", ".join(f"uint w{i}" for i in range(first, stop))
        args = ", ".join(f"src[{i}]" for i in range(first, stop))
        if not scalar:
            params += ", out uint x, out uint y, out uint z"
            body.append("  { uint x, y, z;")
            body.append(f"    mix{first}({args}, x, y, z);")
            body.append("    result ^= uint3(x,y,z); }")
            lines.append(f"[noinline] void mix{first}({params}) {{")
        for s, component in enumerate("xyz"):
            if scalar:
                name = f"mix{first}_{s}"
                lines.append(f"[noinline] uint {name}({params}) {{")
                body.append(f"  result.{component} ^= {name}({args});")
            terms = []
            for i in range(first, stop):
                var = f"a{i}_{s}"
                lines.append(f"  uint {var} = w{i} * {2*i+2*s+1}u + {5*i+s}u;")
                terms.append(f"(({var} << {i}) | ({var} >> {32-i}))" if i else var)
            lines.append("  " + ("return " if scalar else component + " = ") + " ^ ".join(terms) + ";")
            if scalar:
                lines.append("}")
        if not scalar:
            lines.append("}")
    body.extend(["  dst[0] = result.x; dst[1] = result.y; dst[2] = result.z;", "}"])
    return "\n".join(lines + body) + "\n"


def require_abi_readback(words, raw):
    """Accept only the complete little-endian uint triple from a retired arm."""
    import struct
    expected = struct.pack("<3I", *abi_oracle(words))
    if type(raw) is not bytes or raw != expected:
        raise ValueError("neutral ABI raw word mismatch")
