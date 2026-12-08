"""End-to-end source controls for the selected Common v2 material option."""
from dataclasses import replace
from hashlib import sha256
from math import dist
import copy
import json
import math
from pathlib import Path
import struct
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"tools"),str(ROOT/"tools/ci")]
import film_solid_surface as surface
import nw03_compiler as compiler
import nw13_film as film
import nw20_composition as composition
import nw20_whole_film as whole
from film_scene_table import HEADER, OBJECT
from film_wire_transform import static_bounds
from nw13_scene import euler_degrees_to_matrix, transform_point
from film_role_demand import authored_cues,known_material_markers,resolve
from release_sample_delivery import check_pattern_inventory

FIXTURE=ROOT/"fixtures/release-samples/solid-surface"
ENROLLED=FIXTURE.with_name("layered-solid-material")


def controls(*, mirror=True):
    original=(FIXTURE/"wall.nwgraph").read_text(encoding="utf-8")
    d=compiler.load_graph(FIXTURE/"wall.nwgraph")
    f=d.nodes["film"]
    p,s=(json.loads(f.params[k][0]) for k in ("production","scene"))
    p.pop("flashes")
    p["effects"]={"bloom":{"radius":0,"threshold":1,"intensity":0}}
    s["cameras"][0]["shots"][0].update(position=[0,0,7],target=[0,0,0])
    for light in s["lights"]:
        light.update(position=[-.07 if light["id"]=="left" else .07,.17,.77],range=1.1)
    s["objects"]=[
        {"id":"unchanged_shared","geometry":"panel","material":"plaster","transform":{"position":[-2.25,0,0]}},
        {"id":"selected","geometry":"panel","material":"layered","transform":(
            {"position":[.28,-.14,-.1],"scale":[-1.25,.875,.75],"rotation":[12,19,7]} if mirror else {})},
        {"id":"unrelated_stock","geometry":"panel","material":"trim","transform":{"position":[2.25,0,0]}},
    ]
    s["materials"].append(dict(s["materials"][0],id="layered"))
    p["solid_surface"]["materials"]["layered"]=copy.deepcopy(p["solid_surface"]["materials"]["plaster"])
    return original,s,p


def enable(p):
    p=copy.deepcopy(p)
    p["solid_surface"]["version"]=2
    p["solid_surface"]["materials"]["layered"]["postlight"]={
        "ground":[.5,.5,.5],
        "course":{"axes":[[-.88,0,0],[0,-1.32,0]],"phase":[.125,.375],"low":[.25]*3,"high":[.5,.4,.3],"stagger":True},
        "wash":{"axes":[[-.21,0,0],[0,-.12,0]],"phase":[.1875,.375],"low":[.5]*3,"high":[.25,.5,.5]}
    }
    return p


def child(tmp,name,t,s,p):
    lines=t.splitlines()
    for key,value in (("scene",s),("production",p)):
        i,=(i for i,line in enumerate(lines) if line.startswith(f"  param {key} "))
        lines[i]=f"  param {key} "+json.dumps(json.dumps(value,sort_keys=True,separators=(",",":")))
    path=tmp/(name+".nwgraph")
    path.write_text("\n".join(lines)+"\n",encoding="utf-8",newline="\n")
    return compiler.load_graph(path)


def admit(d):
    return film.admit_film(d,d.nodes["film"],portable_scene=True)


def rgba(d):
    o=film.FrameOracle(d,d.nodes["film"])
    directions=((0,0,-1),)*3
    observations=[]
    for x, ray in zip((-2.25,.28,2.25),directions,strict=True):
        hit=o.renderer.trace((x,-.35,3.0),ray)
        assert hit is not None
        observations.append((hit,tuple(o.renderer.shade(hit,ray))))
    return observations


def packed(d):
    (_,recipes,bounds,s,opts,_),_,_=admit(d)
    return film.packed_scene(s,recipes,bounds,opts["rendering"]["epsilon"],portable_scene=True)


def test_postlight_shipping_source_changes_only_selected_radiance_and_not_scene(tmp_path):
    original,s,p=controls()
    legacy=child(tmp_path,"legacy",original,s,p)
    layered=child(tmp_path,"layered",original,s,enable(p))
    assert packed(layered)==packed(legacy)
    before,after=rgba(legacy),rgba(layered)
    assert [h.object_id for h,_ in before]==["unchanged_shared","selected","unrelated_stock"]
    assert [h for h,_ in before]==[h for h,_ in after]
    assert before[0]==after[0] and before[2]==after[2]
    assert before[1][1]!=after[1][1]
    # Prove the positive uses a lit receiver, not an emissive-only fallback.
    dark=copy.deepcopy(s);dark["lights"]=[]
    assert rgba(child(tmp_path,"dark",original,dark,enable(p)))[1][1]!=after[1][1]
    src=film.emit(layered,layered.nodes["film"],entry_point="CSMain")
    reference=film.emit(legacy,legacy.nodes["film"],entry_point="CSMain")
    assert surface.MARKER in reference and surface.POSTLIGHT_MARKER not in reference
    assert surface.POSTLIGHT_MARKER in src and surface.MARKER not in src
    assert "if(postSelected) return color*postlightFactor" in src and "postlightNormalOK(shadingNormal)" in src


def test_v2_nonconsumer_moving_light_and_hdr_fail_before_common_lowering(tmp_path):
    original,s,p=controls()
    p2=enable(p)
    # A track crosses the stock-only panel half-way; initial position is safe.
    moved=copy.deepcopy(s)
    light=moved["lights"][0]
    light["position_track"]={"channel":"transform.position","value_type":"vec3","keys":[
        {"tick":0,"value":light["position"]},{"tick":1100,"value":[-2.25,.15,.77]},
        {"tick":2200,"value":light["position"]}]}
    admit(child(tmp_path,"stock",original,moved,p))
    with pytest.raises(ValueError,match=r"nonconsumer normal not certified.*unchanged_shared"):
        admit(child(tmp_path,"unsupported",original,moved,p2))
    hot=copy.deepcopy(s);hot["lights"]=[]
    p2["effects"]["bloom"]["intensity"]=1.0
    config=p2["solid_surface"]["materials"]["layered"]["postlight"]
    config["ground"]=[1.0]*3
    for layer in ("course","wash"):
        config[layer]["low"]=config[layer]["high"]=[1.0]*3
    h=hot["materials"][-1]
    h["emission"]=[4e18]*3
    admit(child(tmp_path,"hdr-finite",original,hot,p2))
    h["emission"]=[1e19]*3
    admit(child(tmp_path,"hdr-stock",original,hot,p))
    with pytest.raises(ValueError,match=r"Common: cannot certify bloom tap"):
        admit(child(tmp_path,"hdr-overflow",original,hot,p2))

    # A full-turn decimal canonicalizes to the identity, but the standalone
    # table and CPU renderer still trace against their legacy libm inverse.
    original,s,p=controls(mirror=False)
    original=original.replace("param half_extents 1 1 0.25","param half_extents 0.1 0.5 3")
    # The legacy sine/cosine values are host quantities. Start with the
    # reported witness, but derive the face from actual legacy rotation
    # rather than hard-coding the sign or its glibc last bits.
    turns=next((360*2**k for k in (51,52,53,54,55)
                if abs(euler_degrees_to_matrix((0,360*2**k,0))[0][2])>.45),None)
    assert turns is not None, "no divergent full-turn witness on this host"
    s["objects"]=[
        {"id":"legacy_wide","geometry":"panel","material":"trim",
         "transform":{"rotation":[0,turns,0]}},
        {"id":"selected","geometry":"panel","material":"layered","transform":{"position":[-5,0,0]}},
    ]
    del p["solid_surface"]["materials"]["plaster"]
    dark=child(tmp_path,"legacy-dark",original,dict(s,lights=[]),p)
    unlit=film.FrameOracle(dark,dark.nodes["film"]).renderer
    legacy=unlit._objects_at(0)[0]
    face=transform_point(legacy.world,(.1,0,2.5))
    normal=tuple(row[0] for row in legacy.world[:3])
    pos=tuple(x+.05*n for x,n in zip(face,normal,strict=True))
    origin=tuple(x+.2*n for x,n in zip(face,normal,strict=True))
    ray=tuple(-x for x in normal)
    s["lights"]=[dict(s["lights"][0],position=list(pos),range=.1)]
    lit=child(tmp_path,"legacy-lit",original,s,p)
    renderer=film.FrameOracle(lit,lit.nodes["film"]).renderer
    hit=renderer.trace(origin,ray)
    assert hit is not None and hit.object_id=="legacy_wide" and dist(hit.position,pos)<.1
    assert renderer.shade(hit,ray)!=unlit.shade(hit,ray)
    for portable in (False,True):
        generated,errors=compiler.lower_to_fused_hlsl(lit,portable_scene=portable)
        assert len(generated)==1 and not errors
        (_,recipes,bounds,sc,opts,_),_,_=film.admit_film(lit,lit.nodes["film"],portable_scene=portable)
        blob=film.packed_scene(sc,recipes,bounds,opts["rendering"]["epsilon"],portable_scene=portable)
        flat=OBJECT.unpack_from(blob,HEADER.unpack_from(blob)[7])[-16:]
        inv=tuple(flat[i:i+4] for i in range(0,16,4))
        lo,hi=static_bounds((bounds["panel"].minimum,bounds["panel"].maximum),inv)
        if portable:
            assert max(lo[0]-pos[0],pos[0]-hi[0])>.75
        else:
            assert all(a<=v<=b for a,v,b in zip(lo,pos,hi,strict=True))
    opt=child(tmp_path,"legacy-unsafe-v2",original,s,enable(p))
    with pytest.raises(ValueError,match=r"Common: nonconsumer normal not certified.*legacy_wide"):
        film.FrameOracle(opt,opt.nodes["film"])
    for portable,consumer in ((False,"Common"),(True,"CPU")):
        generated,errors=compiler.lower_to_fused_hlsl(opt,portable_scene=portable)
        assert not generated and f"{consumer}: nonconsumer normal not certified" in errors[0]["message"]
        assert "legacy_wide" in errors[0]["message"]
    away=copy.deepcopy(s)
    away["lights"][0]["position"]=[8,0,0]
    safe=child(tmp_path,"legacy-safe-v2",original,away,enable(p))
    for portable in (False,True):
        generated,errors=compiler.lower_to_fused_hlsl(safe,portable_scene=portable)
        assert len(generated)==1 and not errors


def test_v2_rejects_bad_authored_numbers_and_unreviewed_routes(tmp_path):
    original,s,p=controls()
    p2=enable(p)
    d=child(tmp_path,"source",original,s,p2)
    raw=d.nodes["film"].params["production"][0]
    for malformed in ("1e-500", "1.0000000000000000000001", "1e9999"):
        with pytest.raises(ValueError):
            film.parse_production(raw.replace('ground":[0.5','ground":['+malformed))
    # Both JSON spellings of these rational integers describe one value.
    # The binary64 shortcut hits the midpoint for midpoint + 1 and picks
    # the even lower float; the direct decimal-to-binary32 policy must not.
    midpoint=18014399583223808
    for value,word in ((midpoint-1,0x5a800000),(midpoint,0x5a800000),
                       (midpoint+1,0x5a800001),(-midpoint-1,0xda800001)):
        for token in (str(value),f"{value}.0",f"{value}e0"):
            changed=raw.replace('"phase":[0.125,0.375]',f'"phase":[{token},0.375]')
            changed=changed.replace('"axes":[[-0.88,0,0]',f'"axes":[[{token},0,0]')
            parsed=film.parse_production(changed)
            typed=surface.postlight_bindings(parsed["solid_surface"],("layered","plaster"),{"layered","plaster"})
            field=typed["layered"].course
            assert tuple(struct.unpack("<I",struct.pack("<f",x))[0] for x in (field.phase[0],field.axes[0][0]))==(word,word)
    for token in ("2","2.0","2e0","1.0000000000000000001"):
        with pytest.raises(ValueError,match=r"linear RGB in"):
            film.parse_production(raw.replace('ground":[0.5',f'ground":[{token}'))

    for document,marker in ((child(tmp_path,"stock-target",original,s,p),surface.MARKER),
                            (d,surface.POSTLIGHT_MARKER)):
        for entry in ("CSMain","FilmPrepare","FilmRefit"):
            options=dict(entry_point=entry,portable_scene=True)
            generated,diagnostics=compiler.lower_to_fused_hlsl(document,target="cs_6_0",**options)
            assert not diagnostics and len(generated)==1 and marker in generated[0].hlsl
            assert generated[0].hlsl==film.emit(document,document.nodes["film"],**options)
            generated,diagnostics=compiler.lower_to_fused_hlsl(document,target="cs_6_5",**options)
            assert not generated and [(x["code"],x["message"]) for x in diagnostics]==[
                ("invalid_film","solid-surface fields require the Common cs_6_0 film target")]
    inline=tmp_path/"must-not-be-created"
    with pytest.raises(ValueError,match=r"not inline DXR"):
        film.compile_inline_ray_payload(d,inline,tmp_path/"nonexistent.dxc")
    assert not inline.exists()
    with pytest.raises(ValueError,match=r"not DLSS/DLAA reconstruction"):
        film.emit_reconstruction(d,d.nodes["film"],entry_point="CSMain",portable_scene=True)
    reflected=copy.deepcopy(p2);reflected["rendering"]["reflection_bounces"]=1
    with pytest.raises(ValueError,match="requires ordinary Common"):
        admit(child(tmp_path,"reflection",original,s,reflected))
    directional=copy.deepcopy(s);directional["lights"][0]["type"]="directional"
    with pytest.raises(ValueError,match="requires ordinary Common"):
        admit(child(tmp_path,"directional",original,directional,p2))
    del p2["solid_surface"]["materials"]["layered"]["postlight"]
    with pytest.raises(ValueError,match="at least one reachable postlight"):
        admit(child(tmp_path,"no-live-layer",original,s,p2))


def mixed(tmp_path):
    original,s,p=controls()
    v2=enable(p)
    child(tmp_path,"stock",original,s,p)
    child(tmp_path,"v2",original,s,v2)
    v2["solid_surface"]["materials"]["layered"]["postlight"]["wash"]["phase"][0]+=.125
    child(tmp_path,"stale-factor",original,s,v2)
    old=(FIXTURE/"solid-surface.nwgraph").read_text(encoding="utf-8")
    for a,b in (("tread.nwgraph","stock.nwgraph"),("tread-color.nwgraph","v2.nwgraph"),
                ("tread-bump.nwgraph","stale-factor.nwgraph"),("tread-neutral.nwgraph","stock.nwgraph"),
                ("wall.nwgraph","v2.nwgraph")):
        old=old.replace(a,b)
    path=tmp_path/"mixed.nwgraph";path.write_text(old,encoding="utf-8",newline="\n")
    (tmp_path/"step.song.json").write_bytes((FIXTURE/"step.song.json").read_bytes())
    return path


def test_v2_source_demands_all_roles_for_each_cue_and_rejects_marker_loss(tmp_path):
    reference=mixed(tmp_path)
    source=ENROLLED/"layered-solid-material.nwgraph"
    assert reference.read_bytes()==source.read_bytes()
    for name in ("stock.nwgraph","v2.nwgraph","stale-factor.nwgraph","step.song.json"):
        assert (tmp_path/name).read_bytes()==(ENROLLED/name).read_bytes()
    d=compiler.load_graph(source); f=composition.read(d); extent=(1920,1080)
    _,params,_,frame,_,shaders,_=whole.lower_program(d,f,whole.overlay_atlas(f,extent),extent)
    cues=tuple(authored_cues(f)); known=known_material_markers()
    demands=resolve(frame,shaders,cues,known_markers=known)
    assert [(c.features[0].version,c.features[0].marker) for c in cues]==[
        (1,surface.MARKER),(2,surface.POSTLIGHT_MARKER),(2,surface.POSTLIGHT_MARKER),
        (1,surface.MARKER),(2,surface.POSTLIGHT_MARKER)]
    assert [tuple(x.entry for x in demands if x.cue==i) for i in range(5)]==[
        ("CSMain",),("FilmPrepare","FilmRefit","CSMain"),("FilmPrepare","FilmRefit","CSMain"),
        ("CSMain",),("FilmPrepare","FilmRefit","CSMain")]
    assert cues[1].features==cues[4].features and cues[1].features!=cues[2].features
    assert len({sha256(p.value).digest() for p in params if p.type=="film_scene_v1"})==1
    metadata=[{"cue":d.cue,"entry":d.entry} for d in demands]
    assert check_pattern_inventory(cues,metadata)
    with pytest.raises(ValueError,match="incorrect source-selected cue/role"):
        check_pattern_inventory(cues,metadata[:-1])
    with pytest.raises(ValueError,match="source-selected replay metadata is missing"):
        check_pattern_inventory(cues,[{"slot":1}])
    stock=tuple(c for c in cues if c.features[0].version==1)
    assert not check_pattern_inventory(stock,[{"slot":1}])
    for entry in ("FilmPrepare","FilmRefit","CSMain"):
        role=next(d for d in demands if d.cue==4 and d.entry==entry)
        old=shaders[role.slot-1]
        mutant=list(shaders)
        mutant[role.slot-1]=replace(old,hlsl=old.hlsl.replace(surface.POSTLIGHT_MARKER,"// no v2 marker"))
        with pytest.raises(ValueError,match="role .*wrong feature markers"):
            resolve(frame,mutant,cues,known_markers=known)
    _check_fixed_native_evidence_contract()


def _check_fixed_native_evidence_contract():
    """Portable controls validate the receipt/oracle, not a GPU execution."""
    import layered_material_native as native

    results={}
    for arm,name in enumerate(("stock","v2","stale-factor")):
        d=compiler.load_graph(ENROLLED/(name+".nwgraph"))
        oracle=film.FrameOracle(d,d.nodes["film"])
        for t in (800,1200):
            results[arm,t]=tuple(oracle.sample(t,(x,y,x+1,y+1))[:2] for x,y in native.POINTS)
    samples=bytearray()
    for twin in (False,True):
        for tick in (*native.SEQUENCE,*native.FRESH):
            local=tick%2400
            for index,(rgb,depth) in enumerate(results[native.arm(tick),local]):
                assert (math.isinf(depth[0]) if index==3 else math.isfinite(depth[0]))
                fourth=1.0 if not twin else 1e20 if index==3 else depth[0]
                samples.extend(struct.pack("<4f",*rgb[:3],fourth))
    assert native.check_samples(bytes(samples))["sample_bytes"]==896
    mutate=lambda pos,bits:bytes(samples[:pos])+struct.pack("<I",bits)+bytes(samples[pos+4:])
    twin_first=(len(native.SEQUENCE)+1)*len(native.POINTS)*16
    with pytest.raises(ValueError,match="finite hit depth"):
        native.check_samples(mutate(twin_first+12,native.OPAQUE))
    with pytest.raises(ValueError,match="nonfinite"):
        native.check_samples(mutate(0,0x7fc00000))
    with pytest.raises(ValueError,match="wrong layered miss"):
        native.check_samples(mutate(twin_first+3*16+12,native.OPAQUE))
    at=(len(native.SEQUENCE))*len(native.POINTS)*16
    before=struct.unpack_from("<I",samples,at)[0]
    with pytest.raises(ValueError,match="same-tick fresh"):
        native.check_samples(mutate(at,before^1))

    identity={key:0 for key in native.stock.ADAPTER}
    identity.update(adapter_is_software=False,driver_version="test",windows_build_number=1)
    digests=("a"*64,"a"*64,"b"*64,"b"*64)
    def session(ticks,digest):
        info={**identity,"adapter_identity_queried":True,"package_sha256":digest}
        stats={**info,"fence_retired":True,"session_renders":len(ticks),
               "width":native.EXTENT[0],"height":native.EXTENT[1]}
        rendered=[{"event":"rendered","ok":True,"tick":t,"capture":True,"stats":True,"exit_code":0} for t in ticks]
        return {"elapsed_ms":1,"events":[{"event":"ready",**info},*rendered,
                {"event":"shutdown","ok":True,"fence_retired":True,"session_renders":len(ticks)}],"stats":stats}
    sessions=[session(ticks,d) for (ticks,_),d in zip(native.SESSIONS,digests,strict=True)]
    assert native.sessions_proof(sessions,*digests[1:3])==identity
    altered=copy.deepcopy(sessions)
    altered[2]["stats"]["adapter_luid_low"]=altered[2]["events"][0]["adapter_luid_low"]=1
    with pytest.raises(ValueError,match="adapter changed"):
        native.sessions_proof(altered,*digests[1:3])
    altered=copy.deepcopy(sessions)
    altered[-1]["events"][-1]["fence_retired"]=False
    with pytest.raises(ValueError,match="retirement"):
        native.sessions_proof(altered,*digests[1:3])
    altered=copy.deepcopy(sessions)
    altered[2]["events"][1]["tick"]+=1
    with pytest.raises(ValueError,match="render/readback"):
        native.sessions_proof(altered,*digests[1:3])
