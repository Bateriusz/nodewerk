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
FIXTURE = ROOT / "fixtures/release-samples/chromatic-media/orb.nwgraph"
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


def stress_source():
    """Disjoint high-HDR and thin-but-resolved media in one stock readback."""
    graph=source()
    node=graph.nodes["film"]
    p=json.loads(node.params["production"][0])
    p["media"]["volumes"]=[
        dict(id="bright",kind="tapered_annulus",center=[-1.6,0,-1],axis=[0,0,1],
             inner_radius=0,outer_radius=.48,half_height=.25,
             density=.77,absorption=0,emission=[3e17,0,0]),
        dict(id="resolved-thin",kind="tapered_annulus",center=[.85,0,-2],axis=[0,0,1],
             inner_radius=0,outer_radius=.4,half_height=.0002,
             density=1,absorption=0,emission=[0,0,5000]),
    ]
    p["effects"]["tonemap"]=dict(operator="reinhard",exposure=1,gamma=2.2)
    d=json.loads(node.params["scene"][0])
    shot=d["cameras"][0]["shots"][0]
    del shot["position_track"]
    shot["position"]=[0,0,-4]
    node.params["production"]=[json.dumps(p,sort_keys=True,separators=(",",":"))]
    node.params["scene"]=[json.dumps(d,sort_keys=True,separators=(",",":"))]
    return graph


def zero_gain_source():
    graph=stress_source()
    node=graph.nodes["film"]
    p=json.loads(node.params["production"][0])
    p["media"]["volumes"][0]["emission"]=[1e21,0,0]
    p["effects"]["bloom"]["intensity"]=1e-40
    node.params["production"]=[json.dumps(p,sort_keys=True,separators=(",",":"))]
    return graph


def signed_bloom_source():
    """A finite negative bloom arm whose raw RGB must cross zero without Reinhard."""
    graph=stress_source()
    node=graph.nodes["film"]
    p=json.loads(node.params["production"][0])
    p["media"]["volumes"][0]["emission"]=[100,0,0]
    p["effects"]["bloom"].update(radius=0,intensity=-1.)
    del p["effects"]["tonemap"]
    node.params["production"]=[json.dumps(p,sort_keys=True,separators=(",",":"))]
    return graph


def minimum_normal_gain_source(*, gain=2.8e-37):
    """Normal gain whose old gain/count intermediate flushes on baseline Common."""
    graph=stress_source()
    node=graph.nodes["film"]
    p=json.loads(node.params["production"][0])
    p["media"]["volumes"]=p["media"]["volumes"][:1]
    p["media"]["volumes"][0]["emission"]=[1e18]*3
    p["rendering"].update(miss_radiance=[0,0,0],reflection_bounces=0)
    p["effects"]["bloom"].update(radius=2,threshold=0,intensity=gain)
    p["effects"]["tonemap"].update(gamma=5)
    node.params["production"]=[json.dumps(p,sort_keys=True,separators=(",",":"))]
    return graph


def minimum_normal_mean_source(*, gain=1e37):
    """One dark halo needs multiply-first; another has only unrepresentable taps."""
    graph=minimum_normal_gain_source(gain=gain)
    node=graph.nodes["film"]
    p=json.loads(node.params["production"][0])
    p["media"]["volumes"][0]["emission"]=[3.8e-18]*3
    del p["effects"]["tonemap"]
    node.params["production"]=[json.dumps(p,sort_keys=True,separators=(",",":"))]
    return graph


def tap_boundary_source(*, immediately_normal=False):
    """Admitted red sky with a tap on either side of the binary32 normal boundary."""
    graph=minimum_normal_mean_source()
    node=graph.nodes["film"]
    p=json.loads(node.params["production"][0])
    def bits(value):
        return struct.unpack("<f",struct.pack("<I",value))[0]
    p["rendering"]["miss_radiance"]=[bits(0x22871fc0),0,0]
    p["effects"]["bloom"]["threshold"]=bits(0x2164df25-int(immediately_normal))
    node.params["production"]=[json.dumps(p,sort_keys=True,separators=(",",":"))]
    return graph


def signed_cancellation_source():
    """Signed cancellation crosses the baseline normal boundary before exposure."""
    graph=minimum_normal_mean_source(gain=-2.)
    node=graph.nodes["film"]
    p=json.loads(node.params["production"][0])
    p["rendering"]["miss_radiance"]=[2.6e-38]*3
    p["effects"]["tonemap"]=dict(operator="reinhard",exposure=5e37,gamma=2.2)
    node.params["production"]=[json.dumps(p,sort_keys=True,separators=(",",":"))]
    return graph


def small_cell_transport_source(*, emission=1e-37):
    """The reported dark-view medium whose individual cells are below normal."""
    graph=minimum_normal_mean_source(gain=0.)
    node=graph.nodes["film"]
    p=json.loads(node.params["production"][0])
    p["media"]["volumes"][0].update(center=[-1.6,-.12,-1],emission=[emission]*3)
    p["media"]["step_m"]=.02
    p["effects"]["tonemap"]=dict(operator="reinhard",exposure=5e37,gamma=2.2)
    node.params["production"]=[json.dumps(p,sort_keys=True,separators=(",",":"))]
    return graph


def two_jitter_transport_source(*, emission=3.2e-37):
    """The actual two-ray witness: one subnormal ray, a normal combined pixel."""
    graph=small_cell_transport_source(emission=emission)
    node=graph.nodes["film"]
    p=json.loads(node.params["production"][0])
    p["media"]["volumes"][0].update(center=[-1.631,-.102,-1],outer_radius=.0395,
                                   half_height=.05,density=1.)
    node.params["production"]=[json.dumps(p,sort_keys=True,separators=(",",":"))]
    return graph


def signed_jitter_transport_source():
    """Several signed opaque/sky contributions across an emissive silhouette."""
    graph=two_jitter_transport_source()
    node=graph.nodes["film"]
    p=json.loads(node.params["production"][0])
    p["rendering"].update(samples=7,miss_radiance=[-.022,-.085,.25])
    p["media"]["volumes"][0]["emission"]=[1.6,2.,5.]
    del p["effects"]["tonemap"]
    node.params["production"]=[json.dumps(p,sort_keys=True,separators=(",",":"))]
    return graph


def three_jitter_boundary_source(*, separated=False):
    """The reported three-ray double round, or wider native geometry controls."""
    graph=two_jitter_transport_source()
    node=graph.nodes["film"]
    p=json.loads(node.params["production"][0])
    emission,=struct.unpack("<f",struct.pack("<I",0x0308fe07))
    p["rendering"]["samples"]=3
    values=[emission*.80,emission*1.35,0.] if separated else [emission]*3
    p["media"]["volumes"][0].update(outer_radius=.039,emission=values)
    node.params["production"]=[json.dumps(p,sort_keys=True,separators=(",",":"))]
    return graph


def bloom_mean_boundary_source(*, immediately_normal=False, separated=False):
    """The reported 49-tap halo, or one stable signed-channel geometry control."""
    graph=minimum_normal_mean_source(gain=1.)
    node=graph.nodes["film"]
    p=json.loads(node.params["production"][0])
    emission,=struct.unpack("<f",struct.pack("<I",0x228a8cc9+int(immediately_normal)))
    values=[emission*.85,emission*1.35,0.] if separated else [emission]*3
    p["media"]["volumes"][0]["emission"]=values
    p["effects"]["bloom"].update(radius=3,threshold=0)
    p["effects"]["tonemap"]=dict(operator="reinhard",exposure=4e37,gamma=2.2)
    node.params["production"]=[json.dumps(p,sort_keys=True,separators=(",",":"))]
    return graph


# Exact accumulated significand bits (without sign), exponent, integer count.
# Exercise both unsigned word carries and the exact binary32 tie under live
# Common arithmetic. These seed sums are independent of ray hit geometry.
MEAN_BOUNDARY_CASES=(
    ("sol-exact-below",0xbfffff,-125,3),
    ("sol-normal-neighbor",0xc00000,-125,3),
    ("sol-normal-above",0xc00001,-125,3),
    ("even-tie",0xffffff,-126,2),
    ("even-tie-predecessor",0xfffffe,-126,2),
    ("wide-count-below",0xfffffd,-95,0xfffffffe),
    ("wide-count-normal",0x800000,-94,0xfffffffe),
    ("wide-count-borrow-tie",0xffffff,-96,0x80000000),
    ("wide-count-borrow-predecessor",0xfffffe,-96,0x80000000),
    ("normal-below-shift-window",0xffffff,-128,3),
    ("normal-above-shift-window",0x92345c,-90,0xfffffffe),
    ("zero-with-positive-exponent",0,-90,7),
)


# Canonical signed tap sums, count, gain, expected magnitude bits. Native
# checks both the sign of the sum and the sign of the gain independently.
BLOOM_BOUNDARY_CASES=(
    ("49-predecessor",0x0343ffff,49,0x3f800000,0),
    ("49-normal",0x03440000,49,0x3f800000,0x00800000),
    ("49-small-gain-predecessor",0x03c3ffff,49,0x3f000000,0),
    ("49-small-gain-normal",0x03c40000,49,0x3f000000,0x00800000),
    ("49-large-gain-predecessor",0x02c3ffff,49,0x40000000,0),
    ("49-large-gain-normal",0x02c40000,49,0x40000000,0x00800000),
    ("49-mean-first-large-gain",0x03440000,49,0x40000000,0x01000000),
    ("16-gain-first-tie",0x01ffffff,16,0x40000000,0x00800000),
    ("count-one",0x00800000,1,0x3f800000,0x00800000),
)


def exact_mean(m,e,count):
    from fractions import Fraction
    return Fraction(m,count)*Fraction(2)**(e-23)


def exact_mean_band(value):
    """Independent rational oracle, using distances to binary32 neighbors."""
    from fractions import Fraction
    minimum=Fraction(2)**-126
    half=Fraction(2)**-150
    if value+half<minimum:
        return 0
    return 1 if abs(value-minimum)<=half else 2


def mean_boundary_source(source):
    """Instrument the stock final pass only, to inject fixed nonconstant sums."""
    marker="    int2 corner=int2(group.xy)*int2(GROUP_X,GROUP_Y)-BLOOM_RADIUS;"
    if (source.count(marker)!=1 or source.count("float3 mediaMeanRGB(")!=1
            or source.count("precise float mediaBloomCorrection(")!=1
            or "#define MEDIA_OPTICAL_BLOOM 1" not in source or "#define FILM_CAPTURE_DEPTH 0" not in source):
        raise ValueError("mean-boundary proof expected the ordinary opted-in Common shader")
    values=",".join(f"uint3(0x{(0x3f800000|(m&0x7fffff)) if m else 0:08x}u,{(e+127)&0xffffffff}u,{n}u)"
                    for _,m,e,n in MEAN_BOUNDARY_CASES)
    bloom=",".join(f"uint3(0x{value:08x}u,{n}u,0x{gain:08x}u)" for _,value,n,gain,_ in BLOOM_BOUNDARY_CASES)
    return source[:source.index(marker)]+f"""
    if(pixel.x>=FRAME_WIDTH || pixel.y>=FRAME_HEIGHT) return;
    const uint3 cases[{len(MEAN_BOUNDARY_CASES)}]={{{values}}};
    float3 rgb=0;
    if(pixel.y==0u && pixel.x<{len(MEAN_BOUNDARY_CASES)}u) {{
        uint3 seed=cases[pixel.x];
        float m=asfloat(seed.x);
        MediaWideRGB total=mediaWideRGB(0);
        total.channel[0].m=m;total.channel[0].e=int(seed.y)-127;
        total.channel[1].m=-m;total.channel[1].e=int(seed.y)-127;
        rgb=mediaMeanRGB(total,seed.z);
    }}
    if(pixel.y==1u && pixel.x<{len(BLOOM_BOUNDARY_CASES)}u) {{
        const uint3 bloomCases[{len(BLOOM_BOUNDARY_CASES)}]={{{bloom}}};
        uint3 seed=bloomCases[pixel.x];
        float sum=asfloat(seed.x),gain=asfloat(seed.z);
        rgb=float3(mediaBloomCorrection(sum,seed.y,gain),
                   mediaBloomCorrection(-sum,seed.y,gain),
                   mediaBloomCorrection(sum,seed.y,-gain));
    }}
    outputImage.Store4((pixel.x+FRAME_WIDTH*pixel.y)*16,asuint(float4(rgb,1)));
}}
"""


def native_mean_boundary(root,template,dxc,*,build):
    """Exercise the emitted helper with exact signed sums in native D3D12."""
    import nw13_artifact_measure as measure
    from nwp_package import COMMON_PROFILE_ID
    import nw08_editor
    from unittest.mock import patch

    root.mkdir()
    path=root/"mean-boundary.nwgraph"
    path.write_text(nw08_editor.emit_graph_text(bloom_mean_boundary_source()),encoding="utf-8",newline="\n")
    emit=film.emit
    generated=set()
    def proof_emit(*args,**kwargs):
        shader=mean_boundary_source(emit(*args,**kwargs))
        generated.add(sha256(shader.encode("utf-8")).hexdigest())
        return shader
    with patch.object(film,"emit",proof_emit):
        export=measure._export(path,root/"export",build,template,dxc)
    a=export.artifacts[COMMON_PROFILE_ID]
    exe=root/"export"/a.executable_name
    capture=measure._capture(exe,root,SIZE,tick=0)
    if not generated or capture["status"]!="pass":
        raise ValueError("native mean-boundary proof failed to emit or execute")
    raw,_=measure._read_capture(root/capture["capture"],SIZE)
    observed={}
    for x,(name,m,e,n) in enumerate(MEAN_BOUNDARY_CASES):
        exact=exact_mean(m,e,n)
        band=exact_mean_band(exact)
        rgba=struct.unpack_from("<4I",raw,x*16)
        # Ordinary-normal division can approximate and convert a very
        # large uint count to binary32. Allow four ULPs for that case only;
        # zero, exact FLT_MIN, sign and opacity are unconditional bit checks.
        nearest,=struct.unpack("<I",struct.pack("<f",float(exact)))
        r,g=rgba[:2]
        same_sign_pair=(g==(r|0x80000000))
        if ((band==0 and (r,g)!=(0,0)) or
                (band==1 and (r,g)!=(0x00800000,0x80800000)) or
                (band==2 and (r<0x00800000 or abs(r-nearest)>4 or not same_sign_pair)) or
                rgba[2:]!=(0,0x3f800000)):
            raise ValueError(f"{name}: incorrect native mean for exact {exact}: {rgba}")
        observed[name]=dict(significand=m,exponent=e,count=n,normal_band=band,rgba_bits=rgba)
    bloom={}
    for x,(name,value,n,gain,expected) in enumerate(BLOOM_BOUNDARY_CASES):
        rgba=struct.unpack_from("<4I",raw,16*(SIZE[0]+x))
        negative=expected|0x80000000 if expected else 0
        if rgba!=(expected,negative,negative,0x3f800000):
            raise ValueError(f"{name}: incorrect native bloom integer mean for {value:#x}/{n}: {rgba}")
        bloom[name]=dict(sum_bits=value,count=n,gain_bits=gain,rgba_bits=rgba)
    return {"scope":"Instrumented stock Common mean helper on real headless D3D12; not physical RTX.",
            "executable_sha256":sha256(exe.read_bytes()).hexdigest(),
            "package_sha256":sha256(a.package_bytes).hexdigest(),
            "instrumented_source_sha256":sorted(generated),
            "capture_sha256":capture["capture_sha256"],"cases":observed,"bloom_cases":bloom}


def high_background_transport_source():
    """The transmitted fraction is subnormal, but its HDR product is not."""
    graph=minimum_normal_mean_source(gain=0.)
    node=graph.nodes["film"]
    p=json.loads(node.params["production"][0])
    p["media"]["volumes"][0].update(absorption=342.,emission=[0,0,0])
    p["media"]["step_m"]=.02
    p["rendering"]["miss_radiance"]=[1e37,0,0]
    node.params["production"]=[json.dumps(p,sort_keys=True,separators=(",",":"))]
    return graph


STRESS_PROBES={"sky":(4,4),"finite-reinhard":(74,27),"resolved-thin":(15,27)}
SIGNED_BLOOM_PROBES={"sky":(4,4),"signed-linear-bloom":(74,27)}
SMALL_GAIN_PROBES={"sky":(4,4),"off-volume-halo":(88,34)}
SMALL_MEAN_PROBES={"off-volume-halo":(88,34),"subnormal-taps":(92,30)}
TAP_BOUNDARY_PROBES={"red-sky-boundary":(10,45)}
CANCELLATION_PROBES={"cancelled-before-exposure":(88,34),"normal-residual":(90,32)}
TRANSPORT_PROBES={"integrated-cell-energy":(81,29)}
BLOOM_MEAN_PROBES={"dark-halo-mean":(89,34)}
TRANSMISSION_PROBES={"recoverable-transmitted-background":(81,29)}


def _pixel(image,x,y):
    i=4*(y*SIZE[0]+x)
    return image[i:i+4]


def compare_cpu(graph,ticks=TICKS,points=None):
    wet=film.FrameOracle(graph,graph.nodes["film"])
    dry_doc=deepcopy(graph)
    root=dry_doc.nodes["film"]
    p=json.loads(root.params["production"][0])
    del p["media"]
    root.params["production"]=[json.dumps(p)]
    dry=film.FrameOracle(dry_doc,root)
    result=[]
    for tick in ticks:
        work=film_media.Work()
        a,z,_=wet.sample(tick,media_work=work)
        b,z_base,_=dry.sample(tick)
        if z!=z_base or not 0<work.intersecting_rays<work.rays or work.steps<=work.occupied_segments:
            raise ValueError("the reference did not preserve opaque depth or exercise skip and sampling")
        probes={}
        for name,(x,y) in (PROBES if points is None else points).items():
            va,vb=_pixel(a,x,y),_pixel(b,x,y)
            probes[name]={"xy":[x,y],"media_rgba":va,"plain_rgba":vb,
                          "opaque_first_depth":z[y*SIZE[0]+x] if math.isfinite(z[y*SIZE[0]+x]) else None}
        # Compare the dry legacy binary64 sky with the new optical binary32
        # input/output. This tight analytical sanity bound only allows the
        # authored miss/optical rounding, not a measurable glow contribution.
        if points is None and (any(abs(m-d)>1e-8 for m,d in zip(probes["sky"]["media_rgba"][:3],
                probes["sky"]["plain_rgba"][:3],strict=True)) or
                max(abs(a-b) for a,b in zip(probes["foreground"]["media_rgba"][:3],
                    probes["foreground"]["plain_rgba"][:3],strict=True))<.25 or
                probes["off-axis"]["opaque_first_depth"] is None):
            raise ValueError("the media proof lost its observable miss, emission or opaque controls")
        result.append((a,b,{"tick":tick,"work":asdict(work),"probes":probes}))
    return result


def _compare_rgba(expected, observed, label):
    delta=max(abs(x-y) for x,y in zip(observed,expected,strict=True))
    if (not all(map(math.isfinite,(*observed,*expected))) or delta>MEDIA_ABS_TOL
            or observed[3]!=expected[3]):
        raise ValueError(f"native media probe {label} differs by {delta}: {observed} vs {expected}")
    return delta


def _native_arm(root,template,dxc,graph,*,build,ticks,points=None,soak=0):
    """Use the existing pinned Common executable, D3D12 software allowed."""
    import nw13_artifact_measure as measure
    from nw13_evidence import smoke_observation
    import nwp_package
    import nw08_editor

    root.mkdir()
    path=root/"bounded-media.nwgraph"
    path.write_text(nw08_editor.emit_graph_text(graph),encoding="utf-8",newline="\n")
    # Read saved source again: native export and independent CPU reference
    # consume the same ordinary bytes, not a harness-specific shader.
    graph=compiler.load_graph(path)
    c=compare_cpu(graph,ticks=ticks,points=points)
    setup=time.perf_counter()
    exported=measure._export(path,root/"export",build,template,dxc)
    export_time=time.perf_counter()-setup
    a=exported.artifacts[nwp_package.COMMON_PROFILE_ID]
    exe=(root/"export"/a.executable_name).resolve()
    pipeline=[(i,op.operands[3].value) for i,op in enumerate(a.package.frame) if op.opcode=="frame.dispatch"]
    report=[]
    for (_,_,expected),tick in zip(c,ticks,strict=True):
        target=root/f"tick-{tick:06d}.rgba32f"
        obs=smoke_observation(str(exe),["--tick",str(tick),"--headless","--allow-software-adapter",
             "--gpu-stage-profile","--film-capture",str(target.resolve())],timeout=90,failure_trace=True)
        if obs["status"]!="pass":
            raise ValueError(f"native media readback failed at tick {tick}: {obs}")
        # _read_capture validates finiteness of every RGBA word, not only
        # of the highlighted HDR and thin-volume witness pixels below.
        raw,_=measure._read_capture(target,SIZE)
        profiles=obs["gpu_stage_profile"]
        if len(profiles)!=1 or profiles[0]["render_tick"]!=tick or [
                (s["instruction"],s["shader"]) for s in profiles[0]["stages"] if s["kind"]=="dispatch"]!=pipeline:
            raise ValueError("headless media GPU timestamps do not match the compiled dispatch")
        for label,p in expected["probes"].items():
            x,y=p["xy"]
            observed=struct.unpack_from("<4f",raw,16*(y*SIZE[0]+x))
            delta=_compare_rgba(p["media_rgba"],observed,f"{label}/{tick}")
            p.update(actual_rgba32f=observed,max_abs_delta=delta)
        expected.update(capture_sha256=sha256(raw).hexdigest(),
                        gpu_frame_ms=profiles[0]["total"]["ms"])
        report.append(expected)
    if len({r["capture_sha256"] for r in report})!=len(ticks):
        raise ValueError("the native render did not change across camera/advection ticks")
    result={"raster":SIZE,"export_wall_s":export_time,"input_sha256":sha256(path.read_bytes()).hexdigest(),
            "standalone_sha256":sha256(exe.read_bytes()).hexdigest(),"package_sha256":sha256(a.package_bytes).hexdigest(),
            "frames":report}
    if soak:
        target=root/"steady-soak.rgba32f"
        args=["--headless","--allow-software-adapter","--gpu-stage-profile","--film-capture",str(target.resolve())]
        args+=["--gpu-stage-tick",str(ticks[0])]*soak
        observation=smoke_observation(str(exe),args,timeout=120,failure_trace=True)
        profiles=observation.get("gpu_stage_profile",[])
        if (observation["status"]!="pass" or len(profiles)!=soak
                or any([(s["instruction"],s["shader"]) for s in row["stages"] if s["kind"]=="dispatch"]!=pipeline
                       for row in profiles)):
            raise ValueError(f"native media soak did not retire the complete expected dispatch inventory: {observation}")
        raw,_=measure._read_capture(target,SIZE)
        digest=sha256(raw).hexdigest()
        if digest!=report[0]["capture_sha256"]:
            raise ValueError("the last steady media frame differs from the cold reference")
        result["steady_soak"]=dict(tick=ticks[0],frames=soak,capture_sha256=digest,
                                   per_frame_gpu_ms=[g["total"]["ms"] for g in profiles])
    return result


def native(root,template,dxc):
    root.mkdir()
    shared=root/"build"
    normal=_native_arm(root/"motion",template,dxc,source(),build=shared,ticks=TICKS)
    stress=_native_arm(root/"precision",template,dxc,stress_source(),build=shared,ticks=(0,),points=STRESS_PROBES)
    canonical=_native_arm(root/"canonical-zero-gain",template,dxc,zero_gain_source(),build=shared,
                          ticks=(0,),points=STRESS_PROBES)
    signed=_native_arm(root/"signed-bloom-no-tone",template,dxc,signed_bloom_source(),build=shared,
                       ticks=(0,),points=SIGNED_BLOOM_PROBES)
    small=_native_arm(root/"small-normal-bloom-gain",template,dxc,minimum_normal_gain_source(),
                      build=shared,ticks=(0,),points=SMALL_GAIN_PROBES)
    tiny=_native_arm(root/"small-mean-large-normal-gain",template,dxc,minimum_normal_mean_source(),
                     build=shared,ticks=(0,),points=SMALL_MEAN_PROBES)
    cutoff=_native_arm(root/"luma-tap-below",template,dxc,tap_boundary_source(),build=shared,ticks=(0,),
                       points=TAP_BOUNDARY_PROBES)
    normal_cutoff=_native_arm(root/"luma-tap-above",template,dxc,tap_boundary_source(immediately_normal=True),
                              build=shared,ticks=(0,),points=TAP_BOUNDARY_PROBES)
    cancel=_native_arm(root/"signed-cancellation",template,dxc,signed_cancellation_source(),build=shared,ticks=(0,),
                       points=CANCELLATION_PROBES)
    weak_cells=_native_arm(root/"subnormal-cell-energy",template,dxc,small_cell_transport_source(),
                           build=shared,ticks=(0,),points=TRANSPORT_PROBES)
    normal_cells=_native_arm(root/"normal-cell-energy",template,dxc,small_cell_transport_source(emission=1e-35),
                             build=shared,ticks=(0,),points=TRANSPORT_PROBES)
    transmitted=_native_arm(root/"low-transmittance-hdr",template,dxc,high_background_transport_source(),
                             build=shared,ticks=(0,),points=TRANSMISSION_PROBES)
    mixed_rays=_native_arm(root/"mixed-subnormal-rays",template,dxc,two_jitter_transport_source(),
                           build=shared,ticks=(0,),points=TRANSPORT_PROBES,soak=16)
    below_rays=_native_arm(root/"subnormal-pixel-mean",template,dxc,two_jitter_transport_source(emission=1.6e-37),
                           build=shared,ticks=(0,),points=TRANSPORT_PROBES)
    signed_rays=_native_arm(root/"signed-seven-rays",template,dxc,signed_jitter_transport_source(),
                           build=shared,ticks=(0,),points=TRANSPORT_PROBES)
    threshold_rays=_native_arm(root/"three-jitter-mean-controls",template,dxc,three_jitter_boundary_source(separated=True),
                               build=shared,ticks=(0,),points=TRANSPORT_PROBES)
    bloom_mean=_native_arm(root/"bloom-mean-geometry",template,dxc,bloom_mean_boundary_source(separated=True),
                           build=shared,ticks=(0,),points=BLOOM_MEAN_PROBES)
    mean_exact=native_mean_boundary(root/"exact-mean-boundary",template,dxc,build=shared)
    probes=stress["frames"][0]["probes"]
    if (probes["finite-reinhard"]["actual_rgba32f"][0]<.999 or
            probes["resolved-thin"]["actual_rgba32f"][2]-probes["resolved-thin"]["plain_rgba"][2]<.2 or
            abs(probes["sky"]["actual_rgba32f"][0]-probes["sky"]["plain_rgba"][0])>1e-5):
        raise ValueError("native precision fixture lost the high-HDR, thin or dry witness")
    if canonical["frames"][0]["probes"]["finite-reinhard"]["actual_rgba32f"][0]<.999:
        raise ValueError("canonical disabled bloom did not preserve the unclipped HDR witness before tone mapping")
    signed_red=signed["frames"][0]["probes"]["signed-linear-bloom"]["actual_rgba32f"][0]
    if signed_red>=-.5:
        raise ValueError("the signed bloom witness did not preserve negative raw radiance")
    halo=small["frames"][0]["probes"]["off-volume-halo"]
    if min(halo["actual_rgba32f"][:3])<=.1 or max(map(abs,halo["plain_rgba"][:3]))>=.01:
        raise ValueError("the normal-gain witness lost its visible halo on an otherwise dark pixel")
    probes=tiny["frames"][0]["probes"]
    if (min(probes["off-volume-halo"]["actual_rgba32f"][:3])<=.07
            or max(map(abs,probes["subnormal-taps"]["actual_rgba32f"][:3]))>1e-6):
        raise ValueError("the small-mean witness lost recoverable bloom or revived expired taps")
    def read(witness,probe):
        return witness["frames"][0]["probes"][probe]["actual_rgba32f"][:3]
    if (max(map(abs,read(cutoff,"red-sky-boundary")))>1e-10
            or read(normal_cutoff,"red-sky-boundary")[0]<.09
            or read(cancel,"cancelled-before-exposure")!=(0.,0.,0.)
            or min(read(cancel,"normal-residual"))<.55
            or max(read(cancel,"normal-residual"))>=.75):
        raise ValueError("the native optical contract did not preserve the binary32 boundary/control pairs")
    if (min(read(weak_cells,"integrated-cell-energy"))<.7
            or min(read(normal_cells,"integrated-cell-energy"))<.95
            or not .055<read(transmitted,"recoverable-transmitted-background")[0]<.16):
        raise ValueError("the native transport lost a recoverable cell integral or HDR transmission")
    signed_mean=read(signed_rays,"integrated-cell-energy")
    if (min(read(mixed_rays,"integrated-cell-energy"))<.60
            or read(below_rays,"integrated-cell-energy")!=(0.,0.,0.)
            or not (signed_mean[0]>.005 and signed_mean[1]<-.01 and signed_mean[2]>.33)):
        raise ValueError("the native sample reducer lost the mixed, below-normal or signed mean control")
    r,g,b=read(threshold_rays,"integrated-cell-energy")
    if (r,b)!=(0.,0.) or g<.60:
        raise ValueError("the ordinary authored three-ray boundary controls diverged")
    r,g,b=read(bloom_mean,"dark-halo-mean")
    if (r,b)!=(0.,0.) or g<.62:
        raise ValueError("the ordinary bloom mean lost separated below- and above-normal halo controls")
    return {"scope":"Pinned real headless Common D3D12, software allowed. No physical RTX, live presentation or cadence claim.",
            **normal,"precision_and_hdr":stress,"canonical_zero_gain":canonical,"signed_linear_bloom":signed,
            "small_normal_bloom_gain":small,"small_mean_normal_bloom_gain":tiny,
            "luma_tap_below_normal":cutoff,"luma_tap_above_normal":normal_cutoff,"reinhard_signed_cancellation":cancel,
            "subnormal_cell_energy":weak_cells,"normal_cell_energy":normal_cells,"low_transmittance_hdr":transmitted,
            "mixed_subnormal_rays":mixed_rays,"subnormal_pixel_mean":below_rays,"signed_seven_rays":signed_rays,
            "three_jitter_controls":threshold_rays,"exact_mean_boundary":mean_exact,"bloom_mean_geometry":bloom_mean}
