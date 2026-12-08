"""End-to-end source controls for the selected Common v2 material option."""
from dataclasses import replace
from hashlib import sha256
import copy
import json
from pathlib import Path
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"tools"),str(ROOT/"tools/ci")]
import film_solid_surface as surface
import nw03_compiler as compiler
import nw13_film as film
import nw20_composition as composition
import nw20_whole_film as whole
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


def test_v2_rejects_bad_authored_numbers_and_unreviewed_routes(tmp_path):
    original,s,p=controls()
    p2=enable(p)
    d=child(tmp_path,"source",original,s,p2)
    raw=d.nodes["film"].params["production"][0]
    for malformed in ("1e-500", "1.0000000000000000000001", "1e9999"):
        with pytest.raises(ValueError):
            film.parse_production(raw.replace('ground":[0.5','ground":['+malformed))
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
