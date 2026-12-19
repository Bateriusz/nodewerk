"""One explicit Windows SKIN compilation. No device or playback."""
from pathlib import Path
from contextlib import contextmanager
from unittest.mock import patch
from hashlib import sha256
import itertools
import os
import re
import sys
import subprocess
import threading
import time
import json
import shutil

ROOT = Path(__file__).resolve().parents[2]
NODE = "tests/pr_focused/skin_neutral_real.py::test_skin_neutral_real"
ROLE = "nw293-skin-compile-v1"
SETUP, PREPARE = 480, 240
NAMES = ("master.nwp", "a.nwp", "b.nwp")


def stock():
    sys.path[:0] = [str(ROOT / d) for d in ("tools", "tools/ci", "tests")]
    import focused_native_setup as api
    return api


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(blob):
    return sha256(blob).hexdigest()


def admission(api):
    ctx = api.focused_context(NODE)
    require(type(ctx["pr_number"]) is int and ctx["pr_number"] == 293 and ctx["repository"] == "Bateriusz/nodewerk"
            and ctx["source_ref"] == "refs/heads/work/nw44-skinned-cage-r1"
            and api.development.selectors(os.environ["FOCUSED_TESTS_JSON"]) == [NODE], "wrong input")
    return ctx



@contextmanager
def commands(compiler, verified, tools, work, command):
    import offline_shader_pack as offline
    helper, pin = verified
    require(str(helper) == tools["nw02"]["path"] and pin == tools["nw02"]["sha256"], "helper")
    # Worker owns synchronous, thread-safe bounded commands. Stock
    # hosted_build_slots controls the number of simultaneous compilations.
    labels = itertools.count()
    class Bound:
        TimeoutExpired = subprocess.TimeoutExpired
        CalledProcessError = subprocess.CalledProcessError
        def run(self, args, *, cwd=None, timeout=120, **kwargs):
            path = Path(args[0])
            role = "nw02" if path == helper else "dxc"
            record = tools[role]
            require(path.is_absolute() and path == Path(record["path"]), "unexpected executable")
            if role == "nw02":
                require(len(args)==3 and args[1]=="digest", "noncanonical helper")
            require(digest(path.read_bytes()) == record["sha256"], "changed command")
            proc = command(f"{role}-{next(labels)}", args, cwd=Path(cwd or path.parent),
                           timeout=min(timeout,work.remaining(role)))
            require(isinstance(proc.stdout,str) and isinstance(proc.stderr,str), "text streams")
            require(digest(path.read_bytes()) == record["sha256"], "changed executable")
            return proc
    runner = Bound()
    with patch.object(compiler,"subprocess",runner), patch.object(offline,"subprocess",runner):
        yield


def build(scratch, verified, tools, work, command):
    import nw03_compiler as compiler
    import nw20_composition as composition
    import nw20_whole_film as whole
    from test_nw06_raster_skin import structural_models
    root = scratch/"neutral"
    root.mkdir()
    dxc = tools["dxc"]["path"]
    with commands(compiler,verified,tools,work,command):
        # The stock fixture writes the source graphs. No structural shader
        # record or model is passed to a production compiler.
        for _ in structural_models(root):
            pass
        master = compiler.load_graph(root/"master.nwgraph")
        film = composition.read(master)
        canonical = master.semantic_identity()
        require(not canonical.is_test and re.fullmatch("sha256:v1:[0-9a-f]{64}",canonical.digest),
                "master identity")
        a,b = [digest((root/(c+".nwgraph")).read_bytes()) for c in "ab"]
        require([(c.sources,c.local_start,c.end-c.start) for c in film.clips] ==
                [({"graph":a},0,4800),({"graph":b},0,4800),({"graph":a},9600,4800)], "A/B/A")
        sources = dict(master_canonical=canonical.digest.split(":")[-1],a_raw=a,b_raw=b)
        extent = (film.width,film.height)
        require(extent == (1920,1080), "fixture extent")
        data, *_ = whole.compile_whole(master,film,whole.overlay_atlas(film,extent),
                    dxc=dxc,cache_dir=root/"cache",optimization="O2",allow_unpinned_dxc=False,
                    stage=root,render_extent=extent)
        packages = {"master.nwp":data}
        for c in "ab":
            work.remaining("child "+c)
            src, dst = root/(c+".nwgraph"),root/(c+".nwp")
            require(digest(src.read_bytes())==sources[c+"_raw"],"child input")
            compiler.compile_package(src,dst,dxc_executable=dxc,optimization="O2",
                                     allow_test_payloads=False,allow_unpinned_dxc=False)
            packages[dst.name] = dst.read_bytes()
        hashes = {k:digest(v) for k,v in packages.items()}
        children = {a:hashes["a.nwp"], b:hashes["b.nwp"]}
        require(a != b, "identical fixture children")
        clips = [[children[c.sources["graph"]],c.local_start,c.end-c.start] for c in film.clips]
        return packages,dict(sources=sources, package_sha256=hashes, clips=clips, extent=list(extent))


def validate(packages):
    import nwp_package as nwp
    import nwp_raster as raster
    import nwp_raster_skin as skin
    import offline_shader_pack as offline
    result = {}
    for name in NAMES:
        raw = packages[name]
        require(0 < len(raw) <= 32*1024**2, "package size")
        model = nwp.decode_package(raw, allow_dev=False)
        require(model.flags & 1 and model.shaders and nwp.encode_package(model)==raw, "release")
        roles = []
        for shader in model.shaders:
            info = offline.validate_dxil_container(shader.blob, allow_test_container=False,
                                                    reject_debug_reflection=True)
            require(info["shader_model"] == shader.target and not info["is_test_container"], "stage")
            if shader.family == raster.SKIN:
                roles.append((shader.entry_point, digest(shader.blob)))
        if name != "b.nwp":
            require(tuple(r[0] for r in roles) == skin.ENTRIES, "SKIN roster")
        else:
            require(not roles, "unexpected skin in B")
        result[name] = roles
        if name == "master.nwp":
            proof = raster.parse_ownership(model)
            require(len(proof.banks)==2 and len(proof.body_spans)==3, "A/B/A layout")
    return result


def worker(packet):
    api = stock()
    ctx = admission(api)
    request = api.read(packet)
    require(request["context"] == ctx, "request")
    start = request["start"]
    scratch = packet.parent
    setup = scratch / "setup"
    setup.mkdir()
    work = api.guard.Deadline(start+SETUP-20, "setup")
    cleanup = api.guard.Deadline(start+SETUP, "retirement")
    tools = api.prepare_reader_runtime(setup,scratch,ctx,work,cleanup,minimal=True)
    helper = scratch/"runtime"/"nw_graph_cli.exe"
    active = {name:tools["files"][name] for name in api.DXC_FILES}
    active["dxc"] = active.pop("dxc.exe")
    active["nw02"] = dict(path=str(helper),sha256=api.native.digest(helper))
    api.guard.verify_tools(active,work)
    work.remaining("setup complete")
    end = min(start+SETUP+PREPARE-20,time.monotonic()+PREPARE-20)
    marker = scratch/"phase.tmp"
    marker.write_text(str(end),encoding="ascii")
    marker.rename(scratch/"prepare.end")
    work = api.guard.Deadline(end,"SKIN compilation")

    def command(label,args,*,cwd,timeout):
        print("START",label,flush=True)
        proc = subprocess.run(args,cwd=cwd,timeout=min(timeout,work.remaining(label)),
                              capture_output=True,text=True,errors="replace",check=False)
        print("END",label,proc.returncode,flush=True)
        if proc.returncode:
            print(proc.stderr[-2000:],flush=True)
        return proc

    with api.compiler._verified_nw02_executable(helper,helper.parent,
            expected_hash=active["nw02"]["sha256"],command=command) as verified:
        packages, facts = build(scratch,verified,active,work,command)
    roles = validate(packages)
    api.guard.verify_tools(active,work)
    for name in NAMES:
        (scratch/name).write_bytes(packages[name])
    (scratch/"verified.json").write_text(json.dumps(dict(identity=ctx,tools=active,
            dxc=tools["dxc_banner"],sdk=tools["windows_sdk_version"],facts=facts,roles=roles)),encoding="utf-8")
    work.remaining("worker complete")


def supervise(stop, family, marker, setup_end, prepare):
    # Cancel the enclosing Windows Job even when a nested probe stops returning.
    try:
        cutoff = setup_end
        preparing = False
        while not stop.is_set():
            if not preparing and marker.exists():
                end = float(marker.read_text(encoding="ascii"))
                if not 0 < end <= setup_end + prepare:
                    raise ValueError("invalid phase cutoff")
                cutoff = end
                preparing = True
            left = cutoff - time.monotonic()
            if left <= 0:
                family.fail("packages", "phase-timeout", "prepare" if preparing else "setup")
                return
            stop.wait(min(.05, left))
    except BaseException as exc:
        family.fail("packages", "phase-monitor", str(exc))



def produce(tmp_path):
    api = stock()
    runner_budget = api.runner_budget
    ctx = admission(api)
    scratch = tmp_path.resolve()/"skin"
    scratch.mkdir()
    start = time.monotonic()
    packet = scratch/"request.json"
    packet.write_text(json.dumps(dict(context=ctx,start=start)),encoding="utf-8")
    limit = SETUP + PREPARE
    owner = runner_budget.OwnedBuilds(limit-20,120,limit-20,20,hard_end=start+limit)

    def launch(slots, family):
        stop = threading.Event()
        monitor = threading.Thread(target=supervise, args=(
            stop, family, scratch / "prepare.end", start + SETUP - 20, PREPARE))
        monitor.start()
        try:
            return owner.call("packages", family, [sys.executable, "-IB", str(Path(__file__).resolve()),
                               "packages", str(packet)], cwd=ROOT, env=runner_budget.child_environment(slots),
                               phase="build", emit=lambda data: print(data.decode(errors="replace"),end="",flush=True))
        finally:
            stop.set()
            monitor.join(timeout=1)
            require(not monitor.is_alive(), "phase monitor did not retire")

    runner_budget.run_independent_owned(
        [("packages", "skin-packages", launch)], owner=owner).require_success()

    seal = api.guard.Deadline(min(time.monotonic()+60,start+limit+60),"seal")
    result = api.read(scratch/"verified.json")
    require(result["identity"]==ctx,"stale worker")
    api.guard.verify_tools(result["tools"],seal)
    parent = ROOT/"build/pr-focused"
    stage = parent/".skin-compile"
    stage.mkdir(parents=True)
    for name in NAMES:
        seal.call("copy",shutil.copyfile,scratch/name,stage/name)
        require(api.native.digest(stage/name)==result["facts"]["package_sha256"][name],"changed")
    api.guard.seal(stage/"receipt.json",result,seal)
    api.seal(stage,ROLE,ctx,seal)
    dest = parent/"evidence"/ROLE
    dest.parent.mkdir(exist_ok=True)
    seal.remaining("publish")
    stage.rename(dest)
    try:
        seal.remaining("published")
    except BaseException:
        dest.rename(stage)
        raise


def test_skin_neutral_real(tmp_path,capsys):
    with capsys.disabled():
        produce(tmp_path)


if __name__ == "__main__":
    if len(sys.argv)!=3 or sys.argv[1]!="packages":
        raise SystemExit("expected packages")
    worker(Path(sys.argv[2]))
