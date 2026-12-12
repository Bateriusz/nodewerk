"""Six bounded, ordinary Common closed-section precision captures.

A centered crop preserves the original selected FHD pixel rays by reducing
tan(FOV/2) in the same ratio as raster height. No geometry, material,
epsilon, camera pose, timeline or precision guard is changed. The original
whole-film FHD qualification remains separate.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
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
from unittest.mock import patch

import section_loft_delivery as legacy
import nw08_editor
import nw03_compiler as compiler
import nwp_package as nwp
from ci import engine_film, runner_budget
import production_distribution as shipping
import product_plan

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
COMPILE_SECONDS = 120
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
    model = nwp.decode_package(raw,allow_dev=False)
    require(model.capability.profile_id == nwp.COMMON_PROFILE_ID and not model.capability.optional_profile_id
            and not model.stateful and model.audio_song is None, "bounded closed-section Common package required")
    version = shipping.pinned_dxc_version(model.capability)
    used = []
    def retain(shader,destination,**_):
        matches = [s for s in model.shaders if s.entry_point==shader.entry_point and s.target==shader.target]
        require(len(matches)==1,"missing/ambiguous bounded shader role")
        record, = matches
        require((record.family,record.thread_group_x,record.thread_group_y,record.thread_group_z)
                ==(shader.family,*shader.thread_group),"bounded shader role descriptor differs")
        validation=compiler.validate_dxil_container(record.blob,allow_test_container=False,reject_debug_reflection=True)
        require(not validation.get("is_test_container"),"test DXIL in bounded package")
        used.append(record.shader_id)
        Path(destination).write_bytes(record.blob)
        return {"blob":record.blob,"validation":validation,"measured_dxc_version":version,
                "dxc_executable":"retained-validated-dxil","hlsl_sha256":shader.hlsl_sha256,"is_test_container":False}
    expected = work/"independent.nwp"
    with patch.object(compiler,"resolve_dxc",return_value="retained-validated-dxil"), \
         patch.object(compiler,"query_dxc_version",return_value=version), \
         patch.object(compiler,"compile_generated_shader",side_effect=retain):
        compiler.compile_package(graph,expected,dxc_executable="retained-validated-dxil",optimization="O2")
    require(sorted(used)==sorted(s.shader_id for s in model.shaders) and expected.read_bytes()==raw,
            "bounded package differs from independently lowered source")


def compile_cases(work, out, dxc, remaining, slots):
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
        with log.open("w", encoding="utf-8") as stream:
            try:
                subprocess.run([sys.executable,str(ROOT/"tools/nodewerkc.py"),"compile-package",str(graph),str(package),
                                "--dxc",str(dxc),"--cache-dir",str(work/case/"cache")],
                               cwd=ROOT,check=True,timeout=remaining(COMPILE_SECONDS),
                               env=runner_budget.child_environment(budget),stdout=stream,stderr=subprocess.STDOUT)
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


def build(out,reader,dxc,plan):
    ctx=identity(plan)
    require(sys.platform=="win32","bounded native closed sections require Windows")
    reader,dxc=reader.resolve(strict=True),dxc.resolve(strict=True)
    require(reader.is_file() and dxc.is_file(),"missing bounded native tool")
    out=out.absolute()
    require(out.resolve()==out and not out.exists(),"bounded output must be new")
    out.mkdir(parents=True)
    start=time.monotonic()
    def remaining(limit):
        budget=min(limit,COMMAND_SECONDS-(time.monotonic()-start))
        require(budget>0,"bounded closed-section deadline")
        return budget
    receipt={**ctx,"reader_sha256":sha(reader.read_bytes()),"dxc_sha256":sha(dxc.read_bytes()),"cases":{}}
    with tempfile.TemporaryDirectory(prefix="loft-crop-") as raw_work:
        work=Path(raw_work).resolve()
        slots=runner_budget.hosted_build_slots()
        receipt["compile_cpu_slots"]=slots
        receipt["compile_workers"]=len(runner_budget.partition_slots(slots,len(CASES)))
        started=time.monotonic()
        compiled=compile_cases(work,out,dxc,remaining,slots)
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
        result=subprocess.run([sys.executable,str(ROOT/"tools/nodewerkc.py"),"compile-package",str(child),str(denied),
                               "--dxc",str(dxc)],cwd=ROOT,capture_output=True,timeout=remaining(COMPILE_SECONDS))
        require(result.returncode!=0 and not denied.exists() and
                b"section precision exceeds" in result.stdout+result.stderr,"invalid section precision admitted")
        receipt["negative"]=rejected
    require(sha(reader.read_bytes())==receipt["reader_sha256"] and sha(dxc.read_bytes())==receipt["dxc_sha256"],
            "bounded tool changed during proof")
    remaining(COMMAND_SECONDS)
    receipt["elapsed_seconds"]=round(time.monotonic()-start,6)
    (out/"receipt.json").write_text(json.dumps(receipt,sort_keys=True,allow_nan=False),encoding="utf-8")
    print(f"PASS bounded closed sections: {sum(len(t) for t in CASES.values())} frames",flush=True)


def verify(out,plan):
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


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode",choices=("build","verify"))
    parser.add_argument("directory",type=Path)
    parser.add_argument("--reader",type=Path)
    parser.add_argument("--dxc",type=Path)
    args=parser.parse_args()
    plan=json.loads(os.environ["PLAN"])
    if args.mode=="build":
        if args.reader is None or args.dxc is None:parser.error("build requires --reader and --dxc")
        build(args.directory,args.reader,args.dxc,plan)
    else:
        verify(args.directory,plan)


if __name__=="__main__":
    main()
