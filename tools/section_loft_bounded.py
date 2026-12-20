"""Six bounded, ordinary Common closed-section precision captures.

A centered crop preserves the original selected FHD pixel rays by reducing
tan(FOV/2) in the same ratio as raster height. No geometry, material,
epsilon, camera pose, timeline or precision guard is changed. The original
whole-film FHD qualification remains separate.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import time

import section_loft_delivery as legacy
import nw08_editor
import nw03_compiler as compiler
from ci import engine_film, independent_builds, rebind_package, runner_budget
import production_distribution as shipping
import product_plan
from pr_focused import nw02_release_observation as shadow

ROOT = legacy.ROOT
EXTENT = (96, 54)
WIDTH, HEIGHT = EXTENT
SIZE = 16 * WIDTH * HEIGHT
X0, Y0 = (legacy.W-WIDTH)//2, (legacy.H-HEIGHT)//2
PIXELS = tuple((x-X0, y-Y0) for x,y in legacy.EDGE_PIXELS)
ROLE = product_plan.BOUNDED_LOFT_ROLE
CASES = legacy.EDGE_TICKS
COMMAND_SECONDS = 600
FRAME_SECONDS = 30
# Four cold positive compiles on the four-slot runner reached the prior
# 120-second limit together. Allow for shared-runner variation in each
# positive case within the existing aggregate deadline.
COMPILE_SECONDS = 150
NEGATIVE_COMPILE_SECONDS = 120
HELPER_RETIRE_SECONDS = 20
HELPER, HELPER_SHA, HELPER_SOURCE = (
    "NW_CI_SHARED_DIGEST_HELPER", "NW_CI_SHARED_DIGEST_SHA256", "NW_CI_SHARED_DIGEST_SOURCE")
sha = legacy.SHA
require = legacy.require


def stage_case(folder, case):
    folder.mkdir()
    original = folder / "original.nwgraph"
    shutil.copyfile(legacy.CONTROL, original)
    legacy.edge_source(original, case)
    full = legacy.oracle(original)
    doc = compiler.load_graph(original)
    root, = compiler._reachable_shader_roots(doc)
    scene = json.loads(root.params["scene"][0])
    production = json.loads(root.params["production"][0])
    rendering = production["rendering"]
    require((rendering["width"], rendering["height"]) == (legacy.W, legacy.H)
            and WIDTH * legacy.H == HEIGHT * legacy.W
            and not production.get("effects"), "unsupported source crop")
    rendering.update(width=WIDTH, height=HEIGHT)
    for camera in scene["cameras"]:
        for shot in camera["shots"]:
            projection = shot["projection"]
            projection["fov_degrees"] = math.degrees(2*math.atan(
                math.tan(math.radians(projection["fov_degrees"])/2)*HEIGHT/legacy.H))
    doc.settings.update(nw05_output_width=str(WIDTH), nw05_output_height=str(HEIGHT))
    root.params["production"] = [json.dumps(production, sort_keys=True, separators=(",",":"))]
    root.params["scene"] = [json.dumps(scene, sort_keys=True, separators=(",",":"))]
    graph = folder / "crop.nwgraph"
    graph.write_text(nw08_editor.emit_graph_text(doc), encoding="utf-8", newline="\n")
    return full, legacy.oracle(graph), graph


def reference_pixels(full, projected, case, tick):
    values = []
    for (x,y),(fx,fy) in zip(PIXELS, legacy.EDGE_PIXELS, strict=True):
        actual, depth, _ = projected.sample(tick, (x,y,x+1,y+1))
        expected, original_depth, _ = full.sample(tick, (fx,fy,fx+1,fy+1))
        require(math.isfinite(depth[0]) == math.isfinite(original_depth[0])
                and max(abs(a-b) for a,b in zip(actual,expected,strict=True)) <= .015,
                "bounded crop lost an original precision ray")
        values.append(actual)
    legacy.check_edge(values, full, case, tick)
    return values


def check_frame(raw, full, projected, case, tick):
    require(len(raw) == SIZE, "incomplete bounded Common frame")
    require(all(v[3] == 1. and all(math.isfinite(c) for c in v[:3])
                for v in struct.iter_unpack("<4f",raw)), "invalid bounded Common RGBA")
    expected = reference_pixels(full, projected, case, tick)
    actual = [struct.unpack_from("<4f",raw,16*(WIDTH*y+x)) for x,y in PIXELS]
    legacy.check_edge(actual, full, case, tick)
    require(all(max(abs(a-b) for a,b in zip(row,ref,strict=True)) <= .015
                for row,ref in zip(actual,expected,strict=True)), "Common edge mismatch to bounded oracle")
    return {"tick":tick,"capture_sha256":sha(raw),"pixels":len(PIXELS)}


def identity(plan):
    product_plan.check(plan)
    require(plan.get("section_loft_contract") is True and plan.get("section_loft_proof") is False
            and plan["jobs"][product_plan.WHOLE_FILM_JOB] is True, "bounded closed sections not selected")
    import re
    run,attempt = (os.environ[name] for name in ("GITHUB_RUN_ID","GITHUB_RUN_ATTEMPT"))
    require(all(re.fullmatch(r"[1-9][0-9]{0,19}",v) for v in (run,attempt)),
            "missing bounded source attempt")
    return {"role":ROLE,"source":plan["revision"],"tree":plan["tree"],"plan":plan["id"],
            "run":run,"attempt":attempt,"extent":list(EXTENT)}


def rebind(graph, raw, work):
    """Reconstruct the compiler-only package around validated opaque DXIL."""
    rebind_package.rebind(graph, raw, work/"independent.nwp")


def current_hosted():
    return (os.environ.get("GITHUB_ACTIONS") == "true"
            and os.environ.get("NW_CI_CURRENT_BUILD_SCHEDULE") == "true")


@contextmanager
def shared_digest(ctx, owner, remaining):
    source = ctx["source"]
    require(os.environ.get("CI_REVISION") == source, "foreign closed-section hosted source")
    runner_temp = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    require(runner_temp.is_dir() and not runner_temp.is_relative_to(ROOT.resolve()),
            "closed-section helper requires private runner scratch")
    scratch = Path(tempfile.mkdtemp(prefix="loft-nw02-", dir=runner_temp)).resolve(strict=True)
    binary = scratch / "nw02-predecessor" / "nw_graph_cli.exe"
    try:
        env = independent_builds.prepare_shared_digest_for_checkout(
            scratch, (COMPILE_SECONDS, HELPER_RETIRE_SECONDS), source, parent=owner)
        def verify_helper():
            require(set(env) == {HELPER, HELPER_SHA, HELPER_SOURCE}
                    and env[HELPER_SOURCE] == source and env[HELPER] == str(binary)
                    and shipping.HEX64.fullmatch(env[HELPER_SHA])
                    and binary.resolve(strict=True) == binary and not binary.is_symlink() and binary.is_file()
                    and sha(binary.read_bytes()) == env[HELPER_SHA],
                    "foreign or changed closed-section NW-02 helper")
        verify_helper()
        remaining(COMMAND_SECONDS)
        yield env
        verify_helper()
        remaining(COMMAND_SECONDS)
    except BaseException:
        # A failed owned subprocess may not have confirmed complete retirement.
        # Runner disposal, not this caller, is then responsible for scratch.
        print(f"Closed-section NW-02 helper work failed; retaining scratch: {scratch}", flush=True)
        raise
    else:
        shutil.rmtree(scratch)


def compile_cases(work, out, dxc, remaining, slots, *, shared=None):
    """Compile the four distinct source cases concurrently in private roots.

    No native reader/rendering runs until every package has been built.
    Each compiler subprocess gets only its assigned CPU slots and its own
    writable cache. Preserve deterministic case order and fail closed.
    """
    budgets = runner_budget.partition_slots(slots, len(CASES))
    ordered = list(CASES)
    # Graph editing and CPU-oracle construction stay in the coordinator.
    # Only external compiler processes run concurrently; no shared Python
    # graph/digest global state is mutated by workers.
    staged = {case:stage_case(work/case,case) for case in ordered}
    def compile_one(case, budget):
        print(f"START closed-section compile {case} slots={budget}", flush=True)
        full, projected, graph = staged[case]
        package = out/f"{case}.nwp"
        log = work/case/"compile.log"
        env = runner_budget.child_environment(budget)
        if shared is not None:
            env.update(shared)
        with log.open("w", encoding="utf-8") as stream:
            try:
                subprocess.run([sys.executable,str(ROOT/"tools/nodewerkc.py"),"compile-package",str(graph),str(package),
                                "--dxc",str(dxc),"--cache-dir",str(work/case/"cache")],
                               cwd=ROOT,check=True,timeout=remaining(COMPILE_SECONDS),
                               env=env,stdout=stream,stderr=subprocess.STDOUT)
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
                stream.flush()
                print(log.read_text(encoding="utf-8",errors="replace"),flush=True)
                raise
        require(package.is_file() and package.stat().st_size>0,"missing compiled closed-section package")
        print(f"END closed-section compile {case}", flush=True)
        return full,projected,graph,package
    results = {}
    # At most one case per allocated partition in a wave; no oversubscription
    # even when the runner reports only 1, 2 or 3 slots.
    with ThreadPoolExecutor(max_workers=len(budgets)) as pool:
        for i in range(0,len(ordered),len(budgets)):
            wave = ordered[i:i+len(budgets)]
            futures = {case:pool.submit(compile_one,case,budget) for case,budget in zip(wave,budgets)}
            for case in wave:
                results[case] = futures[case].result()
    return results


def build(out,reader,dxc,plan,*,shadow_token=""):
    ctx=identity(plan)
    require(sys.platform=="win32","bounded native closed sections require Windows")
    reader,dxc=reader.resolve(strict=True),dxc.resolve(strict=True)
    require(reader.is_file() and dxc.is_file(),"missing bounded native tool")
    out=out.absolute()
    require(out.resolve()==out and not out.exists(),"bounded output must be new")
    out.mkdir(parents=True)
    start=time.monotonic()
    deadline=start+COMMAND_SECONDS
    owner=(runner_budget.OwnedBuilds(COMMAND_SECONDS, FRAME_SECONDS, COMPILE_SECONDS, HELPER_RETIRE_SECONDS,
                                     clock=time.monotonic, hard_end=deadline) if current_hosted() else None)
    def remaining(limit):
        budget=min(limit,(owner.work_end if owner is not None else deadline)-time.monotonic())
        require(budget>0,"bounded closed-section deadline")
        return budget
    receipt={**ctx,"reader_sha256":sha(reader.read_bytes()),"dxc_sha256":sha(dxc.read_bytes()),"cases":{}}
    observation = shadow.observe_windows(plan, shadow_token, owner)
    if observation is not None:
        receipt[shadow.FIELD] = observation
    custody = shared_digest(ctx, owner, remaining) if owner is not None else nullcontext()
    with tempfile.TemporaryDirectory(prefix="loft-crop-") as raw_work, custody as shared:
        work=Path(raw_work).resolve()
        slots=runner_budget.hosted_build_slots()
        receipt["compile_cpu_slots"]=slots
        receipt["compile_workers"]=len(runner_budget.partition_slots(slots,len(CASES)))
        started=time.monotonic()
        compiled=compile_cases(work,out,dxc,remaining,slots,shared=shared)
        receipt["compile_seconds"]=round(time.monotonic()-started,6)
        started=time.monotonic()
        for case,ticks in CASES.items():
            print(f"START closed-section capture {case}",flush=True)
            full,projected,graph,package=compiled[case]
            package_raw=package.read_bytes()
            rows=[]
            for tick in ticks:
                cap=work/f"{case}-{tick}"
                frame,stats=legacy.native_frame(reader,package,tick,cap,extent=EXTENT,
                                               timeout=remaining(FRAME_SECONDS),raw_stats=True)
                observed=engine_film.common_capture_contract(stats,package_raw,EXTENT)
                info=check_frame(frame,full,projected,case,tick)
                (out/f"{case}-{tick}.rgba32f").write_bytes(frame)
                (out/f"{case}-{tick}.json").write_text(json.dumps(stats,sort_keys=True,allow_nan=False),encoding="utf-8")
                rows.append({**info,"observation":observed})
                print(f"END closed-section {case}/{tick}",flush=True)
            receipt["cases"][case]={"source_sha256":sha(graph.read_bytes()),"package_sha256":sha(package_raw),"frames":rows}
        receipt["capture_seconds"]=round(time.monotonic()-started,6)
        # Actual compiler negative: reject an unrepresentable station before
        # publishing any package. The full historic negative suite remains.
        parent,rejected=legacy.rejected_source(work,"long-slope")
        child=parent.parent/legacy.CONTROL.name
        denied=work/"denied.nwp"
        options = {}
        if shared is not None:
            options["env"] = runner_budget.child_environment(1)
            options["env"].update(shared)
        result=subprocess.run([sys.executable,str(ROOT/"tools/nodewerkc.py"),"compile-package",str(child),str(denied),
                               "--dxc",str(dxc)],cwd=ROOT,capture_output=True,timeout=remaining(NEGATIVE_COMPILE_SECONDS),
                               **options)
        require(result.returncode!=0 and not denied.exists() and
                b"section precision exceeds" in result.stdout+result.stderr,"invalid section precision admitted")
        receipt["negative"]=rejected
    require(sha(reader.read_bytes())==receipt["reader_sha256"] and sha(dxc.read_bytes())==receipt["dxc_sha256"],
            "bounded tool changed during proof")
    remaining(COMMAND_SECONDS)
    receipt["elapsed_seconds"]=round(time.monotonic()-start,6)
    (out/"receipt.json").write_text(json.dumps(receipt,sort_keys=True,allow_nan=False),encoding="utf-8")
    print(f"PASS bounded closed sections: {sum(len(t) for t in CASES.values())} frames",flush=True)
    if observation is not None:
        shadow.bind_completed_proof(observation)


def verify(out,plan,*,shadow_token=""):
    ctx=identity(plan)
    receipt=shipping.object_json((out/"receipt.json").read_bytes())
    require(all(receipt.get(k)==v for k,v in ctx.items()) and set(receipt["cases"])==set(CASES)
            and 0<receipt["elapsed_seconds"]<=COMMAND_SECONDS,"foreign or incomplete bounded receipt")
    require(all(shipping.HEX64.fullmatch(receipt[k]) for k in ("reader_sha256","dxc_sha256")),
            "invalid bounded tool identity")
    expected={"receipt.json","ci-payload.json"}
    with tempfile.TemporaryDirectory(prefix="loft-verify-") as raw_work:
        work=Path(raw_work).resolve()
        for case,ticks in CASES.items():
            full,projected,graph=stage_case(work/case,case)
            expected.add(f"{case}.nwp")
            package=legacy._load(out/f"{case}.nwp",16*1024**2)
            rebind(graph,package,graph.parent)
            rows=[]
            for tick in ticks:
                raw_name,stats_name=f"{case}-{tick}.rgba32f",f"{case}-{tick}.json"
                expected.update((raw_name,stats_name))
                frame=legacy._load(out/raw_name,SIZE)
                stats=shipping.object_json(legacy._load(out/stats_name,131072))
                rows.append({**check_frame(frame,full,projected,case,tick),
                             "observation":engine_film.common_capture_contract(stats,package,EXTENT)})
            require(receipt["cases"][case]=={"source_sha256":sha(graph.read_bytes()),
                    "package_sha256":sha(package),"frames":rows},"bounded evidence differs")
        _,rejected=legacy.rejected_source(work,"long-slope")
        require(receipt["negative"]==rejected,"wrong bounded precision rejection")
    require({p.name for p in out.iterdir()}==expected,"unexpected bounded evidence member")
    print("Independently verified six bounded neutral closed-section captures.",flush=True)
    shadow.receive_linux(plan, shadow_token, present=shadow.FIELD in receipt, claim=receipt.get(shadow.FIELD))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode",choices=("build","verify"))
    parser.add_argument("directory",type=Path)
    parser.add_argument("--reader",type=Path)
    parser.add_argument("--dxc",type=Path)
    args=parser.parse_args()
    shadow_token=shadow.take_token()
    plan=json.loads(os.environ["PLAN"])
    if args.mode=="build":
        if args.reader is None or args.dxc is None:parser.error("build requires --reader and --dxc")
        build(args.directory,args.reader,args.dxc,plan,shadow_token=shadow_token)
    else:
        verify(args.directory,plan,shadow_token=shadow_token)


if __name__=="__main__":
    main()
