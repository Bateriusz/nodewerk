"""Reproduce the neutral editable media fixture's image, depth and work evidence."""
from copy import deepcopy
from dataclasses import asdict
from hashlib import sha256
import json
import math
from pathlib import Path
import struct
import time

import film_media
import nw03_compiler as compiler
import nw13_film as film

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "fixtures/release-samples/chromatic-transit/orb.nwgraph"
SIZE = (96,54)
TICKS = (0,6000,11999)
# Deliberately include close-up reflection, annuli and negative space.
PROBES = {"sky":(4,4), "center":(48,27), "foreground":(34,33),
          "far-wing":(63,25), "overlap":(54,34), "off-axis":(52,30)}
MEDIA_ABS_TOL = .02  # Same as established CPU/Common radiance proof.


def source():
    scene=compiler.load_graph(FIXTURE)
    node=scene.nodes["film"]
    p=json.loads(node.params["production"][0])
    p["rendering"].update(zip(("width","height"),SIZE,strict=True))
    node.params["production"]=[json.dumps(p,sort_keys=True,separators=(",",":"))]
    scene.settings.update(dict(zip(("nw05_output_width","nw05_output_height"),map(str,SIZE),strict=True)))
    return scene


def _pixel(image,x,y):
    i=4*(y*SIZE[0]+x)
    return image[i:i+4]


def compare_cpu(graph):
    wet=film.FrameOracle(graph,graph.nodes["film"])
    dry_doc=deepcopy(graph)
    root=dry_doc.nodes["film"]
    p=json.loads(root.params["production"][0])
    del p["media"]
    root.params["production"]=[json.dumps(p)]
    dry=film.FrameOracle(dry_doc,root)
    result=[]
    for tick in TICKS:
        work=film_media.Work()
        a,z,_=wet.sample(tick,media_work=work)
        b,z_base,_=dry.sample(tick)
        if z!=z_base or not 0<work.intersecting_rays<work.rays or work.steps<=work.occupied_segments:
            raise ValueError("the reference did not preserve opaque depth or exercise skip and sampling")
        probes={}
        for name,(x,y) in PROBES.items():
            va,vb=_pixel(a,x,y),_pixel(b,x,y)
            probes[name]={"xy":[x,y],"media_rgb":va[:3],"plain_rgb":vb[:3],
                          "opaque_first_depth":z[y*SIZE[0]+x] if math.isfinite(z[y*SIZE[0]+x]) else None}
        if (probes["sky"]["media_rgb"]!=probes["sky"]["plain_rgb"] or
                max(abs(a-b) for a,b in zip(probes["foreground"]["media_rgb"],
                    probes["foreground"]["plain_rgb"],strict=True))<.25 or
                probes["off-axis"]["opaque_first_depth"] is None):
            raise ValueError("the media proof lost its observable miss, emission or opaque controls")
        result.append((a,b,{"tick":tick,"work":asdict(work),"probes":probes}))
    return result


def native(root,template,dxc):
    """Use the existing pinned Common executable, D3D12 software allowed."""
    import nw13_artifact_measure as measure
    from nw13_evidence import smoke_observation
    import nwp_package
    import nw08_editor

    root.mkdir()
    graph=source()
    path=root/"bounded-media.nwgraph"
    path.write_text(nw08_editor.emit_graph_text(graph),encoding="utf-8",newline="\n")
    # Read saved source again: native export and independent CPU reference
    # consume the same ordinary bytes, not a harness-specific shader.
    graph=compiler.load_graph(path)
    c=compare_cpu(graph)
    setup=time.perf_counter()
    exported=measure._export(path,root/"export",root/"build",template,dxc)
    export_time=time.perf_counter()-setup
    a=exported.artifacts[nwp_package.COMMON_PROFILE_ID]
    exe=(root/"export"/a.executable_name).resolve()
    pipeline=[(i,op.operands[3].value) for i,op in enumerate(a.package.frame) if op.opcode=="frame.dispatch"]
    report=[]
    for (_,_,expected),tick in zip(c,TICKS,strict=True):
        target=root/f"tick-{tick:06d}.rgba32f"
        obs=smoke_observation(str(exe),["--tick",str(tick),"--headless","--allow-software-adapter",
             "--gpu-stage-profile","--film-capture",str(target.resolve())],timeout=90,failure_trace=True)
        if obs["status"]!="pass":
            raise ValueError(f"native media readback failed at tick {tick}: {obs}")
        raw,_=measure._read_capture(target,SIZE)
        profiles=obs["gpu_stage_profile"]
        if len(profiles)!=1 or profiles[0]["render_tick"]!=tick or [
                (s["instruction"],s["shader"]) for s in profiles[0]["stages"] if s["kind"]=="dispatch"]!=pipeline:
            raise ValueError("headless media GPU timestamps do not match the compiled dispatch")
        for label,p in expected["probes"].items():
            x,y=p["xy"]
            observed=struct.unpack_from("<4f",raw,16*(y*SIZE[0]+x))
            delta=max(abs(x-y) for x,y in zip(observed,(*p["media_rgb"],1.),strict=True))
            if not all(map(math.isfinite,observed)) or delta>MEDIA_ABS_TOL:
                raise ValueError(f"native media probe {label}/{tick} differs by {delta}: {observed} vs {p}")
            p.update(actual_rgba32f=observed,max_abs_delta=delta)
        expected.update(capture_sha256=sha256(raw).hexdigest(),
                        gpu_frame_ms=profiles[0]["total"]["ms"])
        report.append(expected)
    if len({r["capture_sha256"] for r in report})!=len(TICKS):
        raise ValueError("the native render did not change across camera/advection ticks")
    return {"scope":"Pinned real headless Common D3D12, software allowed. No physical RTX, live presentation or cadence claim.",
            "raster":SIZE,"export_wall_s":export_time,"input_sha256":sha256(path.read_bytes()).hexdigest(),
            "standalone_sha256":sha256(exe.read_bytes()).hexdigest(),"package_sha256":sha256(a.package_bytes).hexdigest(),
            "frames":report}
