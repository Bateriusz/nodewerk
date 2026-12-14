"""Owned hosted Grid source-window qualification and independent receipt."""
from argparse import ArgumentParser
from functools import partial
from hashlib import sha256
import json
from math import isfinite
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import subprocess
import sys
from tempfile import mkdtemp
import time

_ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(_ROOT/relative) for relative in ("tools", "tools/ci")]

from source_inputs import FIXTURE, GEOMETRY, HERE, ROOT, compiler, inputs
import bunt_raster_native as native
from ci.native_budget import host_sample
import focused_native_setup as focused
from indexed_cage_native import _environment, verify_inputs
from linux_owned import Command, LinuxOwner
from package_proof import (ARMS, INSPECTOR, LINKED, bind_source, check_native_inspection,
                           command_log, inspector_command, need, release_package, replay_arms,
                           role_roster, verify_inspector, verify_portable_packages, windows_checkout)
import payload
from raster_shader_verify import RasterShaderReplay
import readback
import runner_budget
from solid_surface_shader_verify import SolidSurfaceReplay, shared_replay_archive

SELECTOR = "tests/focused_grid_source_window.py::test_grid_source_window"
ROLE = "focused-theta-grid-source-window-v1"
SHIPPING = "c22df9462a6ab49886e84e62dd2b2f49d07b3d81"
REF = "refs/heads/work/nw43-grid-motion-aperture"
EXTRA = (SELECTOR.split("::")[0], *(p.relative_to(ROOT).as_posix() for p in (HERE,FIXTURE,GEOMETRY)))
SOURCE_SECONDS, ARM_SECONDS, CAPTURE_SECONDS, SEAL_SECONDS, CLEANUP_SECONDS = 235,135,105,20,20
RECEIVE_SECONDS, RECEIVE_CLEANUP = 260,20
GIB = 1024**3
EXPANDED_LIMIT = 128*1024**2
SCRATCH_LIMIT = GIB
RAW_BYTES = 69304320
INPUT_CENSUS_SHA = "13a7796e8088c8dfe49ab783f686d5fe2455da638931b97bf566708fb254a4c3"
PACKAGE_SUFFIXES = (".nwp",".json",".inspect.log",".log")


def verify_checkout(scope):
    need(scope["pr_number"] == 265 and scope["source_ref"] == REF, "wrong qualification PR or branch")
    need(native.git(ROOT,"rev-parse","HEAD") == scope["source_sha"]
         and native.git(ROOT,"rev-parse","HEAD^{tree}") == scope["tree"], "wrong checked-out proof source")
    delta = native.git(ROOT,"diff","--name-only","--no-renames",SHIPPING,"HEAD").splitlines()
    root = HERE.relative_to(ROOT).as_posix()+"/"
    need(SELECTOR.split("::")[0] in delta and any(path.startswith(root) for path in delta)
         and all(path == SELECTOR.split("::")[0] or path.startswith(root) for path in delta)
         and native.git(ROOT,"merge-base",SHIPPING,"HEAD") == SHIPPING, "shipping sources changed in focused arm")


def windows_context():
    scope = focused.focused_context(SELECTOR)
    need(focused.development.selectors(os.environ["FOCUSED_TESTS_JSON"]) == [SELECTOR], "exact singleton required")
    verify_checkout(scope)
    return scope


def allocation(cpu, available, total):
    need(type(cpu) is int and cpu >= 1 and type(available) is int and type(total) is int
         and 4*GIB <= available <= total, "RAM measurement cannot cover controller and one source arm")
    return dict(cpu=cpu,available=available,total=total,slots=min(cpu,2,(available-2*GIB)//(2*GIB)))


def tree_bytes(path):
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def staged_inputs(folder, *, write=False):
    if write:
        inputs(folder)
    raw = (HERE/"input-census.json").read_bytes()
    need(sha256(raw).hexdigest() == INPUT_CENSUS_SHA, "frozen source input census changed")
    census = json.loads(raw)
    need({p.name for p in folder.iterdir()} == {name+".nwgraph" for name in ARMS}
         | {"analytic-child.nwgraph","grid-child.nwgraph","neutral-clock.song.json"}, "foreign source members")
    sources = {arm: folder/(arm+".nwgraph") for arm in ARMS}
    for arm,path in sources.items():
        expected = census[arm]
        need(native.digest(path) == expected["source"], "foreign exact graph: " + arm)
        if arm in LINKED:
            child = folder/(arm.removesuffix("-linked")+"-child.nwgraph")
            need(native.digest(child) == expected["child"]
                 and native.digest(folder/"neutral-clock.song.json") == expected["score"], "foreign child/score source")
    return sources


def check_compile_workers(arm, log):
    if arm in LINKED:
        expected = 157 if arm == "grid-linked" else 29
        need(re.findall(r"(?m)^Whole-film DXC allocation: workers=(\d+) unique=(\d+)$",log) == [("1",str(expected))],
             "actual linked DXC owner is not one worker: " + arm)


def compiler_argv(arm, root, source, output, dxc, python):
    args = [str(python),"-B",str(root/"tools/nodewerkc.py")]
    args += ["export",str(source),str(output),"--render-profile","1080p"] if arm in LINKED else [
        "compile-package",str(source),str(output)]
    return [*args,"--dxc",str(dxc),"--optimization","O2","--cache-dir",str(output.parent/"cache")]


def setup(scratch, evidence, scope, work, cleanup):
    bound, _ = focused.build_reader(evidence/"reader",scratch,scope,extra_inputs=EXTRA,expires=cleanup.expires)
    checkout = work.call("bind stock build source and commands",windows_checkout,evidence/"reader",bound,scope)
    need(PureWindowsPath(ROOT) == checkout == PureWindowsPath(os.environ["GITHUB_WORKSPACE"]),
         "actual hosted checkout does not own the reader configure paths")
    folder = evidence/"inspector"
    folder.mkdir()
    runtime = scratch/"runtime"
    started = time.monotonic()
    focused.setup_command(work,cleanup,inspector_command(runtime,bound["slots"]),cwd=ROOT,log=folder/"build.log")
    inspector = runtime/INSPECTOR
    work.call("retain stock package inspector",shutil.copyfile,inspector,folder/INSPECTOR)
    work.call("bind stock inspector to build inputs",native.save,folder/"tool.json",{
        "identity":scope,"path":str(inspector),"sha256":native.digest(inspector),"retired":True,
        "build_seconds":time.monotonic()-started,"reader_setup_sha256":native.digest(evidence/"reader/setup.json")})
    work.call("verify stock inspector build",verify_inspector,folder,bound,scope)


def export_arm(arm, scratch, evidence, scope, work, cleanup, bound):
    started = time.monotonic()
    source = work.call("bind shared frozen arm source",staged_inputs,scratch/"sources")[arm]
    tools = bound["tools"]
    helper = tools["nw02"]
    env = {**os.environ,"NW_CI_SHARED_DIGEST_HELPER":helper["path"],"NW_CI_SHARED_DIGEST_SHA256":helper["sha256"],
           "NW_CI_SHARED_DIGEST_SOURCE":scope["source_sha"]}
    cwd = Path.cwd()
    artifact = cwd/(arm+".nwp")
    folder = evidence/"packages"
    argv = compiler_argv(arm,ROOT,source,artifact,tools["dxc"]["path"],sys.executable)
    need(sys.platform == "win32" and env.get("GITHUB_ACTIONS") == "true" and runner_budget.build_slots() == 1,
         "source writer requires one actual hosted compiler slot")
    compile_log = folder/(arm+".log")
    focused.setup_command(work,cleanup,argv,cwd=cwd,log=compile_log,timeout=ARM_SECONDS,env=env)
    check_compile_workers(arm,command_log(compile_log)[1])
    raw = artifact.read_bytes()
    model = work.call("read original released bytes",release_package,raw,arm)
    with compiler._verified_nw02_executable(Path(helper["path"]),scratch,expected_hash=helper["sha256"]):
        roles = work.call("rebind selected ordinary source",bind_source,arm,source,model)
    retained = folder/artifact.name
    work.call("retain original released bytes",shutil.copyfile,artifact,retained)
    inspector = verify_inspector(evidence/"inspector",bound,scope)
    focused.guard.verify_tools({"inspector":{key:inspector[key] for key in ("path","sha256")}},work)
    inspect_argv = [inspector["path"],"inspect",str(retained)]
    need(retained.read_bytes() == raw, "copied package differs before Windows CPU reader")
    inspect_log = folder/(arm+".inspect.log")
    focused.setup_command(work,cleanup,inspect_argv,cwd=cwd,log=inspect_log,timeout=20)
    work.call("bind original bytes to native inspector",check_native_inspection,inspect_log,raw,model,inspect_argv)
    need(retained.read_bytes() == raw, "native inspector changed original package bytes")
    work.call("seal source arm receipt",native.save,folder/(arm+".json"),{
        "source_sha256":native.digest(source),"package_sha256":sha256(raw).hexdigest(),
        "elapsed_seconds":time.monotonic()-started,"compiler_retired":True,"slots":runner_budget.build_slots(),
        "checkout":str(ROOT),"python":sys.executable,"argv":argv,"roles":role_roster(roles),
        "inspector":{"argv":inspect_argv,"sha256":inspector["sha256"],"retired":True,"exit_code":0}})


def capture(scratch, evidence, scope, work, bound):
    tools = bound["tools"]
    readers = evidence/"reader-inputs"
    readers.mkdir()
    for key in ("reader","nw02"):
        path = Path(tools[key]["path"])
        work.call("retain stock setup input",shutil.copyfile,path,readers/path.name)
    for name in focused.RUNTIME_HEADERS:
        work.call("retain stock generated header",shutil.copyfile,scratch/"runtime/shaders/generated"/name,readers/name)
    work.call("check stock readback input files",verify_inputs,readers,bound)
    paths = {arm:evidence/"packages"/(arm+".nwp") for arm in ARMS}
    fingerprints = {arm:native.digest(path) for arm,path in paths.items()}
    for arm,digest in fingerprints.items():
        row = focused.read(evidence/"packages"/(arm+".json"))
        need(row["package_sha256"] == digest and row["compiler_retired"] is True
             and row["inspector"]["exit_code"] == 0 and row["inspector"]["retired"] is True,
             "capture would use an unauthenticated producer: " + arm)
    frames = evidence/"frames"
    frames.mkdir()
    receipt = {"identity":scope,"status":"capturing","reader_sha256":tools["reader"]["sha256"],"packages":fingerprints,
               "sessions":[],"frames_submitted":0,"frames_captured":0,"session_times":{}}
    start = time.monotonic()
    absolute = min(work.expires,start+CAPTURE_SECONDS)
    receipt["capture_window_seconds"] = absolute-start
    try:
        for arm,ticks in readback.TICKS.items():
            begin = time.monotonic()
            cutoff = min(absolute,begin+readback.SESSION_LIMITS[arm])
            need(begin < cutoff, "absolute capture window exhausted before " + arm)
            native.capture_session(Path(tools["reader"]["path"]),paths[arm],ticks,frames/arm,receipt,cutoff,
                                   validation=True,extent=readback.extent(arm),frame_budget=readback.FRAMES,
                                   warp_only=True,linear_rgb=True)
            receipt["session_times"][arm] = [begin-start,cutoff-start,time.monotonic()-start]
        observed = work.call("derive frozen geometric observations",readback.expected_rows,staged_inputs(scratch/"sources"))
        receipt["observations"] = work.call("compare ordinary captured color",readback.observations,frames,observed)
        receipt["status"] = "captured"
    except BaseException as exc:
        receipt.update(status="stopped",reason=str(exc))
        raise
    finally:
        native.save(evidence/"receipt.json",receipt)


def windows_worker(phase, scratch, cutoff):
    scope = windows_context()
    evidence = scratch/"evidence"
    work = focused.guard.Deadline(cutoff,"Grid " + phase)
    cleanup = focused.guard.Deadline(cutoff+CLEANUP_SECONDS,"Grid retire " + phase)
    native._command_deadline = cutoff
    if phase == "reader":
        setup(scratch,evidence,scope,work,cleanup)
        return
    bound = focused.read(evidence/"reader/setup.json")
    need(bound["identity"] == scope,"foreign reader predecessor")
    focused.guard.verify_tools(bound["tools"],work)
    if phase == "prepare":
        work.call("stage exact known ordinary inputs",staged_inputs,scratch/"sources",write=True)
    elif phase in ARMS:
        export_arm(phase,scratch,evidence,scope,work,cleanup,bound)
    else:
        need(phase == "capture","unknown natural proof phase")
        capture(scratch,evidence,scope,work,bound)


def produce():
    scope = windows_context()
    out = ROOT/"build/pr-focused/evidence/grid-source-window"
    out.mkdir(parents=True,exist_ok=False)
    scratch = Path(mkdtemp(prefix="grid-source-window-",dir=os.environ["RUNNER_TEMP"])).resolve()
    need(not scratch.is_relative_to(ROOT),"proof scratch overlaps checkout")
    stage = scratch/"evidence"
    (stage/"packages").mkdir(parents=True)

    def launch(owner, phase, slots, family, cutoff):
        cwd = scratch/("worker-"+phase)
        cwd.mkdir()
        left = cutoff-time.monotonic()
        need(left > 0,"phase expired before launch: " + phase)
        argv = [sys.executable,"-B",__file__,"_windows",phase,str(scratch),str(cutoff)]
        owner.call("grid/"+phase,family,argv,cwd=cwd,env=_environment(cwd,slots),phase="build",timeout=left)

    phase = "reader"
    setup_limit = focused.SETUP_SECONDS-focused.CLEANUP_SECONDS
    owner = runner_budget.OwnedBuilds(setup_limit,setup_limit,setup_limit,focused.CLEANUP_SECONDS)
    try:
        started = time.monotonic()
        launch(owner,phase,runner_budget.hosted_build_slots(),owner.family(),owner.work_end)
        timings = {"setup_seconds":time.monotonic()-started}
        span = SOURCE_SECONDS+CAPTURE_SECONDS+SEAL_SECONDS
        owner = runner_budget.OwnedBuilds(span,span,span,CLEANUP_SECONDS)
        phase = "source"
        started = time.monotonic()
        host = host_sample()
        alloc = allocation(runner_budget.build_slots(),host.ram_available_bytes,host.ram_total_bytes)
        cutoff = min(started+SOURCE_SECONDS,owner.work_end-CAPTURE_SECONDS-SEAL_SECONDS)
        launch(owner,"prepare",1,owner.family(),cutoff)

        def compile_arm(arm, slots, family):
            arm_cutoff = min(cutoff,time.monotonic()+ARM_SECONDS)
            launch(owner,arm,slots,family,arm_cutoff)

        tasks = [("grid/"+arm,ROLE,partial(compile_arm,arm)) for arm in ARMS]
        runner_budget.run_independent_owned(tasks,owner=owner,max_workers=2,total=alloc["slots"]).require_success()
        timings["source_seconds"] = time.monotonic()-started
        need(tree_bytes(stage)+RAW_BYTES < EXPANDED_LIMIT and tree_bytes(scratch)+RAW_BYTES <= SCRATCH_LIMIT,
             "inspected package and readback bytes exceed proof resource limits")
        phase = "capture"
        started = time.monotonic()
        cutoff = min(started+CAPTURE_SECONDS,owner.work_end-SEAL_SECONDS)
        launch(owner,phase,1,owner.family(),cutoff)
        timings["capture_seconds"] = time.monotonic()-started
        phase = "seal"
        terminal = focused.guard.Deadline(min(time.monotonic()+SEAL_SECONDS,owner.work_end),"Grid proof seal")
        receipt = terminal.call("read stock capture receipt",focused.read,stage/"receipt.json")
        need(receipt["status"] == "captured" and tree_bytes(stage) < EXPANDED_LIMIT
             and tree_bytes(scratch) <= SCRATCH_LIMIT,"cannot seal partial or oversized result")
        sealed = dict(receipt,status="passed",allocation=alloc,**timings)
        verify_producer_receipt(sealed,focused.read(stage/"reader/setup.json"),scope)
        terminal.call("bind producer budget",native.save,stage/"receipt.json",sealed)
        terminal.call("retain checked observations",shutil.copytree,stage,out,dirs_exist_ok=True)
        terminal.call("retire private scratch",shutil.rmtree,scratch)
        terminal.call("seal exact focused evidence",focused.seal,out,ROLE,scope,terminal)
        need(terminal.call("account sealed observations",tree_bytes,out) <= EXPANDED_LIMIT,"oversized sealed observations")
    except BaseException as exc:
        focused.command_notice(f"FAIL Grid source-window {phase}: {exc}")
        stop = focused.guard.Deadline(min(owner.hard_end,time.monotonic()+CLEANUP_SECONDS),"Grid failed proof custody")
        try:
            (out/payload.FILE).unlink(missing_ok=True)
            stop.call("preserve first causal status",native.save,out/"failure.json",
                      {"status":"stopped","phase":phase,"reason":str(exc),"scratch":str(scratch)})
            if stage.is_dir() and tree_bytes(stage) <= EXPANDED_LIMIT:
                stop.call("retain bounded partial outputs",shutil.copytree,stage,out,dirs_exist_ok=True)
        except Exception as secondary:
            exc.add_note("partial evidence recovery: " + str(secondary))
        raise


def verify_exports(evidence, bound, inspector, sources, receipt, deadline, checkout):
    producer = PureWindowsPath(inspector["path"]).parent.parent
    package_dir = evidence/"packages"
    models = {}
    source_roles = {}
    python = None
    for arm,source in sources.items():
        path = package_dir/(arm+".nwp")
        raw = path.read_bytes()
        model = deadline.call("decode original " + arm,release_package,raw,arm)
        roles = deadline.call("source-check exact bank " + arm,bind_source,arm,source,model)
        row = focused.read(package_dir/(arm+".json"))
        if python is None:
            python = PureWindowsPath(row["python"])
            need(python.is_absolute() and python.name.casefold() == "python.exe" and not producer.is_relative_to(checkout),
                 "unexpected Windows Python or private work path")
        compiler_output = producer/("worker-"+arm)/(arm+".nwp")
        expected = compiler_argv(arm,checkout,producer/"sources"/source.name,compiler_output,
                                 bound["tools"]["dxc"]["path"],python)
        argv, transcript = command_log(package_dir/(arm+".log"))
        check_compile_workers(arm,transcript)
        inspect_args = [inspector["path"],"inspect",str(producer/"evidence/packages"/path.name)]
        need(row["checkout"] == str(checkout) and row["python"] == str(python) and row["argv"] == argv == expected
             and row["source_sha256"] == native.digest(source) and row["package_sha256"] == receipt["packages"][arm] == sha256(raw).hexdigest()
             and row["compiler_retired"] is True and type(row["slots"]) is int and row["slots"] == 1
             and type(row["elapsed_seconds"]) in (int,float) and 0 < row["elapsed_seconds"] <= ARM_SECONDS
             and row["roles"] == role_roster(roles),"foreign ordinary compile or source role receipt: " + arm)
        native_receipt = row["inspector"]
        need(native_receipt == {"argv":inspect_args,"sha256":inspector["sha256"],"retired":True,"exit_code":0}
             and type(native_receipt["exit_code"]) is int,"foreign native inspector invocation")
        deadline.call("verify stock inspect JSON and leak scan",check_native_inspection,
                      package_dir/(arm+".inspect.log"),raw,model,inspect_args)
        models[arm], source_roles[arm] = model, roles
    return models,source_roles


def source_free_reader(packages, scratch, deadline):
    """Use the production SDK helper inventory in a clean Python process."""
    from nw13_physical_film import HELPERS
    reader = scratch/"sdk"
    reader.mkdir()
    need(not {"nw03_compiler.py","nw06_retained_motion.py","nw06_retained_scalar_curve.py"} & set(HELPERS),
         "ordinary SDK receipt leaked source authoring")
    for module in HELPERS:
        shutil.copyfile(ROOT/"tools"/module,reader/str(module))
    code = """
import importlib.util, pathlib, sys
sys.path.insert(0,str(pathlib.Path.cwd()))
for name in ('nw03_compiler','nw06_retained_motion','nw06_retained_scalar_curve'):
    if importlib.util.find_spec(name) is not None:
        raise ValueError('source-free read imported authoring modules')
import nwp_package,nwp_retained
for package in map(pathlib.Path,sys.argv[1:]):
    raw=package.read_bytes()
    model=nwp_package.decode_package(raw,allow_dev=False)
    versions=[row.version for row in nwp_retained.parse_ownership(model).banks]
    if nwp_package.encode_package(model)!=raw or versions!=[8 if package.stem=='finite-far' else 9]:
        raise ValueError('source-free SDK byte or retained bank identity')
"""
    result = subprocess.run([sys.executable,"-I","-B","-c",code,*(str(packages/(name+".nwp")) for name in ARMS)],
                            cwd=reader,capture_output=True,timeout=min(20,deadline.remaining("source-free Python")),check=False)
    need(result.returncode == 0,f"source-free Python failed: {result.stderr[-2048:]!r}")
    return {name:native.digest(packages/(name+".nwp")) for name in ARMS}


def verify_producer_receipt(receipt, bound, scope):
    need(receipt["identity"] == scope and receipt["status"] == "passed"
         and receipt["reader_sha256"] == bound["tools"]["reader"]["sha256"],"foreign capture producer")
    for key,cap in (("setup_seconds",480),("source_seconds",SOURCE_SECONDS),("capture_seconds",CAPTURE_SECONDS)):
        value = receipt[key]
        need(type(value) in (float,int) and isfinite(value) and 0 < value <= cap,"invalid " + key)
    alloc = receipt["allocation"]
    need(alloc == allocation(alloc["cpu"],alloc["available"],alloc["total"])
         and type(alloc["slots"]) is int,"foreign source contention or RAM allocation")
    need(set(receipt["packages"]) == set(ARMS) and set(receipt["session_times"]) == set(readback.TICKS),
         "foreign source or capture arm inventory")


def receive_worker(evidence, focused_receipt, expected, archive, scratch, cutoff):
    from negative_controls import invalid_sources, portable_wire_checks, shader_donors

    deadline = focused.guard.Deadline(cutoff,"Grid independent reception")
    keys = {"repository","run_id","run_attempt","source_sha","head_sha","base_sha","pr_number","source_ref","tree","observed_main"}
    need(set(expected) == keys and re.fullmatch(r"[a-f0-9]{40}",expected["observed_main"]),
         "independently observed current main and exact selected attempt identity required")
    expected_scope = {key:value for key,value in expected.items() if key != "observed_main"}
    scope = deadline.call("authenticate selected attempt",focused.receive,evidence,focused_receipt,ROLE,SELECTOR,expected_scope)
    verify_checkout(scope)
    selected = focused.read(focused_receipt)
    need(selected["requested"] == selected["collected"] == [SELECTOR] and set(selected["results"]) == {SELECTOR}
         and {p.name for p in evidence.iterdir()} == {payload.FILE,"receipt.json","packages","frames","reader","reader-inputs","inspector"}
         and {p.name for p in (evidence/"packages").iterdir()} == {a+s for a in ARMS for s in PACKAGE_SUFFIXES}
         and tree_bytes(evidence) <= EXPANDED_LIMIT,"foreign focused source or evidence membership")
    sources = deadline.call("materialize immutable source independently",staged_inputs,scratch/"sources",write=True)
    bound, _ = deadline.call("authenticate stock Windows reader and source objects",focused.verify_setup,
                             evidence/"reader",scope,extra_inputs=EXTRA)
    deadline.call("verify retained stock native executable bytes",verify_inputs,evidence/"reader-inputs",bound)
    checkout = deadline.call("authenticate exact Windows checkout and build commands",windows_checkout,
                             evidence/"reader",bound,scope)
    inspector = deadline.call("authenticate stock Windows inspector build",verify_inspector,evidence/"inspector",bound,scope)
    receipt = focused.read(evidence/"receipt.json")
    verify_producer_receipt(receipt,bound,scope)
    portable = deadline.call("roundtrip original Windows bytes in portable C++",verify_portable_packages,evidence/"packages",scratch,deadline)
    sdk = deadline.call("roundtrip original bytes in source-free SDK",source_free_reader,evidence/"packages",scratch,deadline)
    helper_root = scratch/"native-graph"
    helper_root.mkdir()
    helper = helper_root/"nw_graph_cli"
    cxx = shutil.which("c++") or shutil.which("clang++")
    need(cxx is not None,"independent C++20 author identity tool unavailable")

    def run_graph(label, argv, *, cwd, timeout):
        return subprocess.run(argv,cwd=cwd,timeout=min(timeout,deadline.remaining(label)),capture_output=True,check=False)

    graph_build = [cxx,"-std=c++20","-O1",*map(str,compiler._nw02_digest_sources()),"-o",str(helper)]
    result = run_graph("build independent NW-02 canonical identity",graph_build,cwd=helper_root,timeout=60)
    need(result.returncode == 0 and helper.is_file(),f"could not build portable graph identity tool: {result.stderr[-2048:]!r}")
    with compiler._verified_nw02_executable(helper,helper_root,command=run_graph):
        models,roles = verify_exports(evidence,bound,inspector,sources,receipt,deadline,checkout)
        source_negatives = deadline.call("exercise invalid editable inputs",invalid_sources,sources["analytic"])
        wire_negatives = deadline.call("reject alternate packet ownership in CPU readers",portable_wire_checks,
                                       models,sources,scratch,deadline)
    deadline.call("verify stock Windows session identities and complete retirement",readback.verify_sessions,
                  evidence/"frames",receipt,bound,models,capture_limit=CAPTURE_SECONDS)
    observed = deadline.call("derive frozen geometric observations",readback.expected_rows,sources)
    comparisons = deadline.call("validate independent raw color samples",readback.observations,evidence/"frames",observed)
    need(comparisons == receipt["observations"],"producer observations disagree with original capture bytes")
    with shared_replay_archive(scratch/"pinned-dxc.tar.gz",owned_group=True), SolidSurfaceReplay(archive=archive,expires=cutoff) as tooling:
        replay = RasterShaderReplay(tooling)
        shaders = replay_arms(models,roles,replay)
        shader_negatives = shader_donors(models,roles,replay)
    deadline.call("seal exact independent receipt",native.save,scratch/"result.json",dict(status="passed",identity=scope,
                  observed_main=expected["observed_main"],packages=receipt["packages"],observations=comparisons,
                  stock_inspector=inspector["sha256"],portable_cpp=portable,source_free_python=sdk,native_graph=native.digest(helper),
                  adapter=receipt["adapter"],shader_replay=shaders,negatives=source_negatives+wire_negatives+shader_negatives))


def receive(evidence, receipt, expected, archive, output):
    output.mkdir(exist_ok=False,parents=True)
    scratch = Path(mkdtemp(prefix="grid-source-window-receive-")).resolve()
    need(not scratch.is_relative_to(ROOT),"private independent receipt work overlaps source")
    owner = LinuxOwner(RECEIVE_SECONDS,RECEIVE_CLEANUP)
    argv = [sys.executable,"-B",__file__,"_receive",str(evidence),str(receipt),str(expected),
            str(archive),str(scratch),str(owner.work_end)]
    started = time.monotonic()
    state = {"status":"stopped","scratch":str(scratch)}
    try:
        owner.run([Command("Grid source window receiver",argv,scratch,_environment(scratch,1),RECEIVE_SECONDS)],workers=1)
        terminal = focused.guard.Deadline(owner.hard_end,"retire independent Grid receiver")
        terminal.call("retain independently verified result",shutil.copyfile,scratch/"result.json",output/"result.json")
        terminal.call("retire independent receiver scratch",shutil.rmtree,scratch)
        state = {"status":"passed","owners_retired":True,"result_sha256":native.digest(output/"result.json")}
    except BaseException as exc:
        state["reason"] = str(exc)
        raise
    finally:
        native.save(output/"owner.json",dict(state,elapsed_seconds=time.monotonic()-started))


def main():
    parser = ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode",required=True)
    win = modes.add_parser("_windows")
    win.add_argument("phase",choices=("reader","prepare",*ARMS,"capture"))
    win.add_argument("scratch",type=Path)
    win.add_argument("cutoff",type=float)
    for mode in ("verify","_receive"):
        linux = modes.add_parser(mode)
        for name in ("evidence","receipt","expected","archive","output"):
            linux.add_argument(name,type=lambda p:Path(p).resolve())
        if mode == "_receive":
            linux.add_argument("cutoff",type=float)
    args = parser.parse_args()
    if args.mode == "_windows":
        windows_worker(args.phase,args.scratch,args.cutoff)
    elif args.mode == "verify":
        receive(args.evidence,args.receipt,args.expected,args.archive,args.output)
    else:
        import resource
        resource.setrlimit(resource.RLIMIT_AS,(4*GIB,4*GIB))
        receive_worker(args.evidence,args.receipt,focused.read(args.expected),args.archive,args.output,args.cutoff)


if __name__ == "__main__":
    main()
