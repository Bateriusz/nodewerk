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
from types import SimpleNamespace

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
ROOM=ROOT/"fixtures/nw13/solid-postlight-room.nwgraph"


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


def test_v2_lit_stock_motion_and_hdr_use_conditional_bound(tmp_path):
    original,s,p=controls()
    p2=enable(p)
    # A track reaches the unchanged panel halfway. Its full light term now
    # belongs to the conditional envelope instead of forcing lamp exclusion.
    moved=copy.deepcopy(s)
    light=moved["lights"][0]
    light["position_track"]={"channel":"transform.position","value_type":"vec3","keys":[
        {"tick":0,"value":light["position"]},{"tick":1100,"value":[-2.25,.15,.77]},
        {"tick":2200,"value":light["position"]}]}
    admit(child(tmp_path,"stock",original,moved,p))
    admit(child(tmp_path,"lit-stock",original,moved,p2))
    animated=copy.deepcopy(moved)
    animated["objects"][-1]["tracks"]=[{"channel":"transform.position","value_type":"vec3","keys":[
        {"tick":0,"value":[2.25,0,0]},{"tick":2200,"value":[2.5,0,0]}]}]
    with pytest.raises(ValueError,match=r"conditional direct-light scope excludes animated stock receiver 'unrelated_stock'"):
        admit(child(tmp_path,"animated-stock",original,animated,p2))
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
    # These real consumer transforms disagree, as established above. A
    # canonical slab is not evidence that the actual stock receiver is unlit.
    # Both now count its light under their independent operand domains.
    opt=child(tmp_path,"legacy-lit-v2",original,s,enable(p))
    oracle=film.FrameOracle(opt,opt.nodes["film"])
    assert oracle.renderer.trace(origin,ray)==hit
    assert oracle.renderer.shade(hit,ray)==renderer.shade(hit,ray)
    for portable in (False,True):
        generated,errors=compiler.lower_to_fused_hlsl(opt,portable_scene=portable)
        assert len(generated)==1 and not errors
    away=copy.deepcopy(s)
    away["lights"][0]["position"]=[8,0,0]
    safe=child(tmp_path,"legacy-safe-v2",original,away,enable(p))
    for portable in (False,True):
        generated,errors=compiler.lower_to_fused_hlsl(safe,portable_scene=portable)
        assert len(generated)==1 and not errors


def test_v2_real_room_uses_matched_clone_and_preserves_lit_stock_receivers(tmp_path):
    # Exact child of #120 8d41f961; only the north clone/rebind and postlight
    # option differ. This is a product admission/CPU control, not a native run.
    assert sha256(ROOM.read_bytes()).hexdigest()=="3f0046694fe0e6444b3510ec944d5e7dfa025acb988ca5720ff664400553c44e"
    original=ROOM.read_text(encoding="utf-8")
    candidate=compiler.load_graph(ROOM)
    s,p=(json.loads(candidate.nodes["film"].params[k][0]) for k in ("scene","production"))
    assert len(s["objects"])==200 and len(s["lights"])==6 and p["effects"]["bloom"]["radius"]==1
    baseline=copy.deepcopy(p)
    baseline["solid_surface"]["version"]=1
    del baseline["solid_surface"]["materials"]["brick_terminal_north"]["postlight"]
    matched=child(tmp_path,"matched-v1",original,s,baseline)
    assert sha256((tmp_path/"matched-v1.nwgraph").read_bytes()).hexdigest()=="818ed67aa262e02a3c4062476102f0ff91c168a28ea2ac05c5f8e227910b1a79"
    stock_s=copy.deepcopy(s);stock_p=copy.deepcopy(baseline)
    stock_s["materials"]=[m for m in stock_s["materials"] if m["id"]!="brick_terminal_north"]
    del stock_p["solid_surface"]["materials"]["brick_terminal_north"]
    for obj in stock_s["objects"]:
        if obj["id"]=="north_terminal_masonry":
            obj["material"]="brick"
    stock=child(tmp_path,"stock-room",original,stock_s,stock_p)
    admit(stock)
    unchanged=[obj for obj in s["objects"] if obj["material"]=="brick"]
    assert len(unchanged)==7
    assert all(obj in stock_s["objects"] for obj in unchanged)
    assert packed(candidate)==packed(matched)
    assert sha256(packed(candidate)).hexdigest()=="db1f74017cdc62378373bc814e49eb743ade3c63138d602fc2638936897018be"
    before=film.FrameOracle(matched,matched.nodes["film"]).renderer
    after=film.FrameOracle(candidate,candidate.nodes["film"]).renderer
    dark_s=copy.deepcopy(s);dark_s["lights"]=[]
    dark=child(tmp_path,"room-dark-control",original,dark_s,baseline)
    unlit=film.FrameOracle(dark,dark.nodes["film"]).renderer
    ray=(0,0,-1)
    for object_id,origin in (("north_terminal_masonry",(-23,5.83,-7)),
                             ("north_stair_wall_0",(5.7,-5,-5)),
                             ("outer_es07_shell",(-23,6.6,-5))):
        a,b=(r.trace(origin,ray) for r in (before,after))
        assert a==b and a is not None and a.object_id==object_id
        old,new=(tuple(r.shade(a,ray)) for r in (before,after))
        assert all(map(math.isfinite,old+new))
        if object_id!="north_terminal_masonry":
            assert old!=tuple(unlit.shade(a,ray)), "stock receiver must have actual lamp contribution"
        assert (old!=new)==(object_id=="north_terminal_masonry")
    source=film.emit(candidate,candidate.nodes["film"],entry_point="CSMain")
    assert "else halfRay=normalize(toward-ray);" in source
    assert "if (cosine<=0) continue;" in source


def test_conditional_admission_does_not_prove_legacy_zero_normal_domain(tmp_path):
    original,s,p=controls(mirror=False)
    original=original.replace("param half_extents 1 1 0.25","param half_extents 1 1 0.0009765625")
    original=original.replace("setting nw05_output_width 1920","setting nw05_output_width 1").replace("setting nw05_output_height 1080","setting nw05_output_height 1")
    s["objects"]=[{"id":"zero_stencil","geometry":"panel","material":"trim"},
                  {"id":"selected","geometry":"panel","material":"layered","transform":{"position":[3,0,0]}}]
    p["solid_surface"]["materials"].pop("plaster")
    p["rendering"].update(width=1,height=1,epsilon=1/512,shadows=False)
    shot=s["cameras"][0]["shots"][0]
    shot.update(position=[0,0,.1],target=[0,0,0])
    shot["projection"].update(near=.1,aspect=1)
    stock=child(tmp_path,"zero-stock",original,s,p)
    candidate=child(tmp_path,"zero-v2",original,s,enable(p))
    admit(stock);admit(candidate)
    cpu=film.FrameOracle(candidate,candidate.nodes["film"])
    hit=cpu.renderer.trace((0,0,0),(0,0,-1))
    assert hit is not None and hit.object_id=="zero_stencil" and hit.position==(0.,0.,0.)
    assert hit.normal==(0.,0.,0.)  # symmetric finite stencil at the box center
    assert not surface.normal_ok(hit.normal)
    assert all(map(math.isfinite,cpu.renderer.shade(hit,(0,0,-1))))
    # This proves CPU's defined zero exit only. The Common branch still
    # normalizes a zero geometric stencil and has no ordinary-stock guard.
    # Its positive-normal squared-length premise is not established by
    # either stock or v2 admission, and this test does not execute Common.
    source=film.emit(candidate,candidate.nodes["film"],entry_point="CSMain")
    assert "hit.normal=normalize(mul(normal,(float3x3)pose.inverse));" in source
    assert "if (postSelected&&(!postlightNormalOK(hit.normal)" in source
    assert "else halfRay=normalize(toward-ray);" in source
    for normal in ((0.,0.,0.),(math.nan,0.,0.)):
        selected=replace(hit,object_id="selected",material="layered",normal=normal)
        assert all(map(math.isfinite,cpu.renderer.shade(selected,(0,0,-1))))


def test_real_room_studio_ablations_save_reopen_and_link_ordinary_roles(tmp_path):
    import nw08_editor as editor

    source=compiler.load_graph(ROOM)
    original=json.loads(source.nodes["film"].params["production"][0])
    variants={name:copy.deepcopy(original) for name in ("matched","course","wash","bump","candidate")}
    variants["matched"]["solid_surface"]["version"]=1
    del variants["matched"]["solid_surface"]["materials"]["brick_terminal_north"]["postlight"]
    for name in ("course","wash"):
        variants[name]["solid_surface"]["materials"]["brick_terminal_north"]["postlight"][name]["phase"][0]+=.125
    variants["bump"]["solid_surface"]["materials"]["brick_terminal_north"]["bump"]["height"]=0.
    original_scene=packed(source)
    observations={}
    for name,options in variants.items():
        session=editor.GraphEditorSession.open(ROOM)
        update=session.set_parameter("film","production",[json.dumps(options,sort_keys=True,separators=(",",":"))])
        assert update.valid
        path=tmp_path/(name+".nwgraph")
        session.save(path)
        reopened=editor.GraphEditorSession.open(path)
        assert reopened.semantic_digest==update.semantic_digest
        doc=compiler.load_graph(path)
        assert doc.nodes["film"].params["scene"]==source.nodes["film"].params["scene"]
        assert packed(doc)==original_scene
        renderer=film.FrameOracle(doc,doc.nodes["film"]).renderer
        observations[name]=[]
        for expected,origin in (("north_terminal_masonry",(-26,4.2,-7)),
                                ("north_stair_wall_0",(5.7,-5,-5)),
                                ("outer_es07_shell",(-23,6.6,-5))):
            hit=renderer.trace(origin,(0,0,-1))
            assert hit is not None and hit.object_id==expected
            rgb=tuple(renderer.shade(hit,(0,0,-1)))
            assert all(map(math.isfinite,rgb))
            observations[name].append((hit,rgb))
    for name in ("matched","course","wash","bump"):
        assert [hit for hit,_ in observations[name]]==[hit for hit,_ in observations["candidate"]]
        assert observations[name][0][1]!=observations["candidate"][0][1]
        assert observations[name][1:]==observations["candidate"][1:]

    # Real reopened children traverse the ordinary linked film path, with
    # the complete source clock, resource and role schedule. No native run.
    lines=(ENROLLED/"layered-solid-material.nwgraph").read_text(encoding="utf-8").splitlines()
    names=iter(variants)
    for i,line in enumerate(lines):
        if line.startswith("  param production "):
            lines[i]='  param production "'+next(names)+'.nwgraph"'
    parent=tmp_path/"room-controls.nwgraph"
    parent.write_text("\n".join(lines)+"\n",encoding="utf-8",newline="\n")
    (tmp_path/"step.song.json").write_bytes((ENROLLED/"step.song.json").read_bytes())
    doc=compiler.load_graph(parent);movie=composition.read(doc);extent=(1920,1080)
    _,params,_,frame,_,shaders,_=whole.lower_program(doc,movie,whole.overlay_atlas(movie,extent),extent)
    cues=tuple(authored_cues(movie))
    demands=resolve(frame,shaders,cues,known_markers=known_material_markers())
    assert [(d.cue,d.entry) for d in demands]==[(0,"CSMain"),
        *((i,role) for i in range(1,5) for role in ("FilmPrepare","FilmRefit","CSMain"))]
    assert all(p.value==original_scene for p in params if p.type=="film_scene_v1")
    assert len({cue.child_digest for cue in cues})==5
    # A same-layout source binding to another cue still fails the existing
    # role resolver; matching marker spelling alone cannot authorize it.
    changed=list(frame)
    index=next(i for i,op in enumerate(frame) if op.opcode=="frame.set_descriptor_table"
               and tuple(v.value for v in op.operands)==(2,"cbv_srv_uav",17))
    op=changed[index]
    changed[index]=replace(op,operands=op.operands[:-1]+(replace(op.operands[-1],value=18),))
    with pytest.raises(ValueError,match="wrong scene resource"):
        resolve(changed,shaders,cues,known_markers=known_material_markers())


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


def test_v2_source_demands_all_roles_for_each_cue_and_rejects_marker_loss(tmp_path,monkeypatch,capsys):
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
    _check_layered_compositor_opt_in(monkeypatch)
    _check_required_joint_precedes_layered(tmp_path,monkeypatch,capsys)
    _check_shared_capture_deadline(tmp_path,monkeypatch)
    _check_reader_checkout_release_is_not_child_exit(tmp_path,monkeypatch)
    _check_observation_roundtrips(tmp_path,monkeypatch)


def _native_session(native,ticks,digest):
    identity={key:0 for key in native.stock.ADAPTER}
    identity.update(adapter_is_software=False,driver_version="test",windows_build_number=1)
    info={**identity,"adapter_identity_queried":True,"package_sha256":digest}
    stats={**info,"fence_retired":True,"session_renders":len(ticks),
           "width":native.EXTENT[0],"height":native.EXTENT[1]}
    rendered=[{"event":"rendered","ok":True,"tick":t,"capture":True,"stats":True,"exit_code":0} for t in ticks]
    return {"events":[{"event":"ready",**info},*rendered,
            {"event":"shutdown","ok":True,"fence_retired":True,"session_renders":len(ticks)}],"stats":stats},identity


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

    digests=("a"*64,"a"*64,"b"*64,"b"*64)
    sessions=[{**_native_session(native,ticks,d)[0],"elapsed_ms":1}
              for (ticks,_),d in zip(native.SESSIONS,digests,strict=True)]
    _,identity=_native_session(native,native.FRESH,digests[0])
    elapsed=4_000_001
    assert native.sessions_proof(sessions,*digests[1:3],elapsed)==identity
    for invalid in (3_999_999,360_000_000_001,True,360_000.0):
        with pytest.raises(ValueError,match="wrong layered end-to-end capture time"):
            native.sessions_proof(sessions,*digests[1:3],invalid)
    altered=copy.deepcopy(sessions)
    altered[2]["stats"]["adapter_luid_low"]=altered[2]["events"][0]["adapter_luid_low"]=1
    with pytest.raises(ValueError,match="adapter changed"):
        native.sessions_proof(altered,*digests[1:3],elapsed)
    altered=copy.deepcopy(sessions)
    altered[-1]["events"][-1]["fence_retired"]=False
    with pytest.raises(ValueError,match="retirement"):
        native.sessions_proof(altered,*digests[1:3],elapsed)
    altered=copy.deepcopy(sessions)
    altered[2]["events"][1]["tick"]+=1
    with pytest.raises(ValueError,match="render/readback"):
        native.sessions_proof(altered,*digests[1:3],elapsed)


def _check_layered_compositor_opt_in(monkeypatch):
    import film_shader_roles as roles
    import layered_material_native as native
    import solid_surface_shader_verify as strict

    replay=strict.SolidSurfaceReplay()
    assert roles.ENTRIES==frozenset(("CSMain","FilmPrepare","FilmRefit",
        "FilmGlareGrab","FilmGlareDownsample","FilmGlareThreshold",
        "FilmGlareX0","FilmGlareY0","FilmGlareX1","FilmGlareY1","FilmGlareComposite"))
    with pytest.raises(ValueError,match="unsupported Common film entry"):
        replay.verify(hlsl="fixture HLSL",slot=16,actual_dxil=b"",entry_point="FilmCompose")
    assert not replay.tool_ready and replay.compile_count==0
    with pytest.raises(ValueError,match="unexpected part count"):
        replay.verify_layered_compositor(hlsl="fixture HLSL",slot=16,actual_dxil=b"")
    assert not replay.tool_ready
    lines=[b"; NumThreads=(8,8,1)",b"define void @FilmCompose() {",
           b'!1 = !{void ()* @FilmCompose, !"FilmCompose", null, !2, !3}']
    roles.validate_entry(lines,"FilmCompose",layered_compositor=True)
    with pytest.raises(ValueError,match="multiple Common film entries"):
        roles.validate_entry([*lines,b"define void @CSMain() {"],"FilmCompose",layered_compositor=True)

    def verify_fixed(**kw):
        assert kw=={"hlsl":"derived HLSL","slot":16,"actual_dxil":b"sealed compositor"}
        return "fixed"
    with monkeypatch.context() as m:
        m.setattr(replay,"verify_layered_compositor",verify_fixed)
        m.setattr(replay,"verify",lambda **kw:pytest.fail("layered proof opened generic replay authority"))
        origin=SimpleNamespace(overlay=SimpleNamespace(hlsl="derived HLSL"),compose=16,
                               model=SimpleNamespace(shaders=[None]*15+[SimpleNamespace(blob=b"sealed compositor")]))
        assert native.check_overlay(origin,replay)=="fixed"


def _check_required_joint_precedes_layered(tmp_path,monkeypatch,capsys):
    from zipfile import BadZipFile
    import layered_material_native as native
    import release_sample_delivery as delivery
    import solid_surface_shader_verify as strict
    rs=native.rs
    slugs=(rs.JOINT_FIXTURE,rs.POSTLIGHT_FIXTURE,rs.SCREEN_LAYERS_FIXTURE)
    out=tmp_path/"mixed-release";out.mkdir()
    for slug in slugs:
        (out/(slug+"-fhd.zip")).write_bytes(b"ordinary")
    (out/"ci-payload.json").write_text("{}")
    archive=out/native.PROOF_FILE
    ident=dict(source="1"*40,qualified_merge="2"*40,attempt=1,source_tree="3"*40,qualified_tree="3"*40)
    frozen={"zip_sha256":"a"*64,"exe_sha256":"b"*64,"package_sha256":"c"*64}
    twin=b"diagnostic twin"
    files={name:b"fixed member" for name in (native.stock.READER,*native.stock.DERIVED,native.ALPHA,native.SAMPLES)}
    files[native.TWIN]=twin
    raw=b"ordinary NWP"
    sessions=[{**_native_session(native,ticks,native.sha(raw if i<2 else twin))[0],"elapsed_ms":1}
              for i,(ticks,_) in enumerate(native.SESSIONS)]
    _,adapter=_native_session(native,native.FRESH,native.sha(raw))
    result={**native._base(ident),"outcome":"passed","ordinary":frozen,"reader":{},
            "twin_sha256":native.sha(twin),"adapter":adapter,"sessions":sessions,"capture_elapsed_ns":4_000_000}
    seen=[]
    def individual(_root,slug,_target,*args,**kwargs):
        seen.append(slug)
        return ("ordinary",slug)
    def joint_check(*a):
        seen.append("joint native")
        return {"outcome":"passed"}
    def replay_fail(*a):
        seen.append("layered replay")
        raise ValueError("sealed FilmCompose differs")
    plan={"release_samples":{slug:{} for slug in slugs}}
    with monkeypatch.context() as m:
        m.setattr(delivery,"identity",lambda *a:ident)
        m.setattr(delivery,"toolchain",lambda *a:{})
        m.setattr(strict,"SolidSurfaceReplay",lambda:__import__("contextlib").nullcontext(None))
        m.setattr(delivery,"verify_one",individual)
        m.setattr(delivery,"stage_sources",lambda *a:None)
        m.setattr(delivery,"freeze_joint",lambda *a,**kw:(frozen,raw,{}))
        m.setattr(native.stock,"verify",joint_check)
        m.setattr(native,"trust",lambda *a:None)
        m.setattr(native,"ordinary",lambda *a:(frozen,raw))
        m.setattr(native,"subject",lambda *a:"narrow source")
        m.setattr(native.nwp,"decode_package",lambda *a,**kw:SimpleNamespace(history=()))
        m.setattr(native,"replay_twin",replay_fail)
        cases=(("missing",ValueError,"missing selected layered proof"),
               ("malformed",BadZipFile,"File is not a zip file"),
               ("wrong attempt",ValueError,"run, attempt, source"),
               ("strict replay failure",ValueError,"sealed FilmCompose differs"),
               ("typed no-go",None,None),
               ("typed stock exit",None,None),
               ("observed stock exit",None,None),
               ("wrong tree observed exit",ValueError,"requires equal trees"),
               ("unknown stock exit",ValueError,"malformed layered diagnostic failure"),
               ("foreign stage stock exit",ValueError,"malformed layered diagnostic failure"),
               ("malformed stock exit",ValueError,"invalid layered capture arm or Windows process exit"))
        for case,error,reason in cases:
            archive.unlink(missing_ok=True)
            seen.clear()
            if case=="malformed":
                archive.write_bytes(b"not an archive")
            if case=="wrong attempt":
                native._write(archive,{**result,"identity":{**ident,"attempt":2}},files)
            if case=="strict replay failure":
                native._write(archive,result,files)
            if case=="typed no-go":
                native._write(archive,{**native._base(ident),"outcome":"failed","stage":native.STAGES[3],
                                       "ordinary":frozen,"failure":"TimeoutExpired"},{})
            if case in {"typed stock exit","unknown stock exit","foreign stage stock exit","malformed stock exit"}:
                body={**native._base(ident),"outcome":"failed","stage":native.STAGES[3],
                      "ordinary":frozen,"failure":"CalledProcessError"}
                if case!="unknown stock exit":
                    body["process"]={"arm":"twin-sequence","exit_code":42}
                if case=="foreign stage stock exit":
                    body["stage"]=native.STAGES[2]
                if case=="malformed stock exit":
                    body["process"]["exit_code"]=True
                native._write(archive,body,{})
            if case in {"observed stock exit","wrong tree observed exit"}:
                if case=="wrong tree observed exit":
                    ident.update(qualified_tree="4"*40)
                native._write(archive,{**native._base(ident),"outcome":"failed","stage":native.STAGES[3],
                                       "ordinary":frozen,"failure":"CalledProcessError",
                                       "process":{"arm":"ordinary-sequence","exit_code":51},
                                       "observation":native._blank_observation(native.sha(raw),"unavailable")},{})
            if error is None:
                delivery.run("verify",plan,ROOT,out,layered_native=True)
            else:
                with pytest.raises(error,match=reason):
                    delivery.run("verify",plan,ROOT,out,layered_native=True)
            order=[*sorted(slugs),"joint native"]
            if case=="strict replay failure":
                order+=["layered replay"]
            assert seen==order
            ident.update(qualified_tree=ident["source_tree"])
            stdout=capsys.readouterr().out
            assert 'Joint Windows headless RGBA: {"outcome": "passed"}' in stdout
            assert ('"outcome": "no-go"' in stdout)==(case in {"typed no-go","typed stock exit","observed stock exit"})
            if case=="typed stock exit":
                assert '"process": {"arm": "twin-sequence", "exit_code": 42}' in stdout


def test_layered_native_request_preserves_default_and_opt_in_dispatch(tmp_path,monkeypatch,capsys):
    """Record dispatcher boundaries; these are not Windows execution receipts."""
    from contextlib import nullcontext
    import layered_material_native as native
    import release_sample_delivery as delivery
    import solid_surface_shader_verify as strict

    rs=native.rs
    slugs=(rs.JOINT_FIXTURE,rs.POSTLIGHT_FIXTURE,rs.SCREEN_LAYERS_FIXTURE)
    plan={"release_samples":{slug:{} for slug in slugs}}
    ident={"source":"1"*40,"qualified_merge":"1"*40}
    cfg={"test_dispatch_config":True}
    replay=SimpleNamespace(compile_count=0)
    seen=[]
    requested=False

    def package(_root,sdk,slug,target,actual_ident,out,work,dxc):
        assert actual_ident==ident and sdk==ROOT and target==plan["release_samples"][slug]
        seen.append(("package",slug))
        (out/(slug+"-fhd.zip")).write_bytes(b"ordinary dispatch placeholder")

    def ordinary(_root,slug,_target,actual_ident,archive,work,config,*,replay=None):
        assert actual_ident==ident and config==cfg and archive.name==slug+"-fhd.zip"
        assert archive.read_bytes()==b"ordinary dispatch placeholder"
        seen.append(("ordinary",slug,replay))
        return ("verified ordinary",slug)

    def freeze(*args,**kwargs):
        seen.append(("joint freeze",))
        if "verified" in kwargs:
            assert kwargs["verified"]==("verified ordinary",rs.JOINT_FIXTURE)
        return "frozen","raw","anchor"

    def joint_produce(_root,sdk,actual_ident,config,out,work,freeze_input,*,dxc):
        seen.append(("joint produce",))
        assert freeze_input(work/"joint-freeze",sdk)==("frozen","raw","anchor")
        (out/native.stock.PROOF_FILE).write_bytes(b"joint dispatch placeholder")

    def layered_produce(_root,sdk,actual_ident,config,out,work,archive,freeze_input,*,dxc):
        assert requested, "default build must not enter the layered collector"
        seen.append(("layered produce",))
        assert freeze_input(work/"layered-freeze")==("verified ordinary",rs.POSTLIGHT_FIXTURE)
        (out/native.PROOF_FILE).write_bytes(b"layered dispatch placeholder")

    def joint_verify(*args):
        seen.append(("joint verify",))
        return {"outcome":"passed"}

    def layered_verify(*args):
        assert requested, "default verification must not enter the layered verifier"
        assert args[4]==("verified ordinary",rs.POSTLIGHT_FIXTURE) and args[-1] is replay
        seen.append(("layered verify",))
        return {"outcome":"no-go"}  # a requested failure is not a native PASS

    dxc=tmp_path/"dispatch-only-dxc.exe";dxc.write_bytes(b"not executed")
    with monkeypatch.context() as m:
        # Replace this module's OS boundary, not the process-wide pathlib OS.
        m.setattr(delivery,"os",SimpleNamespace(name="nt"))
        m.setattr(delivery,"identity",lambda *args:ident)
        m.setattr(delivery,"toolchain",lambda *args:cfg)
        def git(_root,*args):
            assert args==("rev-parse","HEAD")
            return (ident["source"]+"\n").encode()
        m.setattr(rs,"git",git)
        m.setattr(delivery,"package_one",package)
        m.setattr(delivery,"verify_one",ordinary)
        m.setattr(delivery,"freeze_joint",freeze)
        m.setattr(delivery,"stage_sources",lambda *args:None)
        m.setattr(strict,"SolidSurfaceReplay",lambda:nullcontext(replay))
        m.setattr(native.stock,"produce",joint_produce)
        m.setattr(native.stock,"verify",joint_verify)
        m.setattr(native,"produce",layered_produce)
        m.setattr(native,"verify",layered_verify)

        for requested in (False,True):
            out=tmp_path/("requested" if requested else "ordinary")
            seen.clear()
            if requested:
                delivery.run("build",plan,ROOT,out,dxc,layered_native=True)
            else:
                delivery.run("build",plan,ROOT,out,dxc)
            assert seen[:len(slugs)]==[("package",slug) for slug in sorted(slugs)]
            assert ("joint produce",) in seen
            assert (("layered produce",) in seen)==requested
            if requested:
                assert seen.index(("joint produce",))<seen.index(("layered produce",))
            assert {(row[1],row[2]) for row in seen if row[0]=="ordinary"}=={(slug,None) for slug in slugs}
            assert (out/native.PROOF_FILE).exists()==requested
            stdout=capsys.readouterr().out
            assert ("Layered native qualification not requested; no native claim." in stdout)==(not requested)

            (out/"ci-payload.json").write_text("{}")
            seen.clear()
            if requested:
                delivery.run("verify",plan,ROOT,out,layered_native=True)
            else:
                delivery.run("verify",plan,ROOT,out)
            assert seen[:len(slugs)]==[("ordinary",slug,replay) for slug in sorted(slugs)]
            assert ("joint verify",) in seen
            assert (("layered verify",) in seen)==requested
            if requested:
                assert seen.index(("joint verify",))<seen.index(("layered verify",))
            stdout=capsys.readouterr().out
            assert ("Layered native qualification not requested; no native claim." in stdout)==(not requested)
            assert ('Layered Windows Common readback: {"outcome": "no-go"}' in stdout)==requested

            # Requested envelopes cannot silently enter the default contract.
            if not requested:
                (out/native.PROOF_FILE).write_bytes(b"unexpected layered envelope")
            seen.clear()
            with pytest.raises(ValueError,match="wrong selected sample artifact inventory"):
                delivery.run("verify",plan,ROOT,out)
            assert seen==[]

        seen.clear()
        for command in ("build","verify"):
            out=tmp_path/("not-selected-"+command)
            with pytest.raises(ValueError,match="requires the selected layered-solid-material fixture"):
                delivery.run(command,{"release_samples":{rs.JOINT_FIXTURE:{}}},ROOT,out,dxc,layered_native=True)
            assert not out.exists()
        with pytest.raises(ValueError,match="requires build or verify"):
            delivery.run("preflight",plan,ROOT,tmp_path/"not-preflight",layered_native=True)
        for wrong in (1,"yes",None):
            with pytest.raises(ValueError,match="request must be boolean"):
                delivery.run("build",plan,ROOT,tmp_path/"bad-request",dxc,layered_native=wrong)
        assert seen==[]

    # The public flag forwards one explicit request; ordinary callers retain
    # the default. Actual selection/command validation is exercised above.
    calls=[]
    with monkeypatch.context() as m:
        m.setenv("PLAN","{}")
        m.setattr(delivery.rs,"load",lambda raw:plan)
        m.setattr(delivery,"check",lambda actual:None)
        m.delenv("NW_RELEASE_SHARD",raising=False)
        m.setattr(delivery,"run",lambda command,actual,root,out,dxc,*,layered_native,shard,demo_native:
                  calls.append((command,actual,layered_native,shard,demo_native)))
        for options in ([],["--layered-native"]):
            m.setattr(sys,"argv",["release_sample_delivery.py","verify","--out",str(tmp_path),*options])
            delivery.main()
    assert calls==[("verify",plan,False,None,False),("verify",plan,True,None,False)]


def _check_shared_capture_deadline(tmp_path,monkeypatch):
    import subprocess
    import tempfile
    from contextlib import contextmanager
    import layered_material_native as native

    private=tmp_path/"clock-probe";private.mkdir()
    reader=private/"reader.exe";reader.write_bytes(b"stock")
    ordinary,twin=b"ordinary NWP",b"diagnostic NWP"
    reader_sha=native.sha(reader.read_bytes())
    original_dir=tempfile.TemporaryDirectory
    clock=SimpleNamespace(tick=0,monotonic_ns=lambda:clock.tick)
    sec=1_000_000_000
    spans=[]
    cap=10
    init=3
    cleanup=1
    reader_check=2
    failure_at=None

    @contextmanager
    def scratch(**kwargs):
        clock.tick+=init*sec
        with original_dir(**kwargs) as folder:
            yield folder
        clock.tick+=cleanup*sec

    def stock_process(argv,*,timeout,**kwargs):
        spans.append(timeout)
        if len(spans)==failure_at:
            raise subprocess.CalledProcessError(0xc0000005,["private-command"],"private-stdout","private-stderr")
        folder=Path(argv[argv.index("--capture-dir")+1])
        data=kwargs["input"]
        binary=type(data) is bytes
        commands=data.decode("ascii") if binary else data
        ticks=tuple(int(line.split()[1]) for line in commands.splitlines() if line.startswith("render "))
        if binary:
            assert ticks==native.SEQUENCE and commands=="".join(f"render {t}\r\n" for t in ticks)+"quit\r\n"
            assert kwargs["stdout"]==subprocess.PIPE and kwargs["stderr"]==subprocess.DEVNULL and not kwargs["check"]
        else:
            assert kwargs["text"] and kwargs["capture_output"] and kwargs["check"]
        actual=(folder/"input.nwp").read_bytes()
        body,_=_native_session(native,ticks,native.sha(actual))
        (folder/"stats.json").write_text(json.dumps(body["stats"]))
        for tick in ticks:
            with (folder/f"tick_{tick}.rgba32f").open("xb") as f:
                f.truncate(native.CAPTURE_BYTES)  # sparse local test transport
        clock.tick+=cap*sec
        output=("\r\n" if binary else "\n").join(map(json.dumps,body["events"]))
        return SimpleNamespace(stdout=output.encode("ascii") if binary else output,returncode=0)

    def check_reader():
        assert sorted(p.name for p in private.iterdir())==[reader.name]
        clock.tick+=reader_check*sec

    with monkeypatch.context() as m:
        m.setattr(native,"time",clock)
        m.setattr(native.tempfile,"TemporaryDirectory",scratch)
        m.setattr(native.subprocess,"run",stock_process)
        args=(reader,ordinary,twin,reader_sha,private,check_reader)
        sessions,data,elapsed=native._capture_sessions(*args,reader_size=reader.stat().st_size)
        assert [s["elapsed_ms"] for s in sessions]==[14_000]*4
        assert elapsed==58*sec and len(data)==native.SAMPLE_BYTES
        assert spans==[117,57,117,57]
        # Compare the selected binary CRLF success with the former text route
        # on identical data. This is a mock of the existing stock transport.
        with original_dir(dir=private) as binary, original_dir(dir=private) as legacy:
            assert native._capture(reader,ordinary,reader_sha,Path(binary),native.SEQUENCE,clock.tick+60*sec,
                                   reader_size=reader.stat().st_size)==native._capture(
                                       reader,ordinary,reader_sha,Path(legacy),native.SEQUENCE,clock.tick+60*sec)

        # A stall before launching consumes the live remaining budget.
        clock.tick=0
        spans.clear()
        init=120
        with pytest.raises(subprocess.TimeoutExpired):
            native._capture_sessions(*args,reader_size=reader.stat().st_size)
        assert spans==[]

        # Even with a successful child, case teardown can exhaust the deadline.
        clock.tick=0
        init,cap,cleanup=3,115,3
        with pytest.raises(subprocess.TimeoutExpired):
            native._capture_sessions(*args,reader_size=reader.stat().st_size)
        assert spans==[117] and sorted(p.name for p in private.iterdir())==[reader.name]

        # Fast process exits do not certify the complete operation; all four
        # can finish within their own caps yet remaining overhead exceed 360 s.
        clock.tick=0
        spans.clear()
        init,cap,cleanup,reader_check=3,54,1,129
        with pytest.raises(subprocess.TimeoutExpired):
            native._capture_sessions(*args,reader_size=reader.stat().st_size)
        assert spans==[117,57,117,57] and sorted(p.name for p in private.iterdir())==[reader.name]

        # Compress the total clock to exercise the min(total, per-arm) branch:
        # only 9 s remain by the third launch, rather than its 117 s local cap.
        m.setattr(native,"_CAPTURE_CAP",40*sec)
        clock.tick=0
        spans.clear()
        init,cap,cleanup,reader_check=3,10,1,2
        with pytest.raises(subprocess.TimeoutExpired):
            native._capture_sessions(*args,reader_size=reader.stat().st_size)
        assert spans==[37,23,9] and sorted(p.name for p in private.iterdir())==[reader.name]

        # A nonzero child is not a pass and records only the frozen arm and
        # Win32 code, without leaking a private command or its output.
        m.setattr(native,"_CAPTURE_CAP",360*sec)
        clock.tick=0
        spans.clear()
        failure_at=3
        with pytest.raises(native.CaptureProcessError) as stopped:
            native._capture_sessions(*args,reader_size=reader.stat().st_size)
        assert spans==[117,57,117] and sorted(p.name for p in private.iterdir())==[reader.name]
        assert stopped.value.__suppress_context__
        evidence=native._failure_body({},native.STAGES[3],None,stopped.value)
        assert evidence["failure"]=="CalledProcessError"
        assert evidence["process"]=={"arm":"twin-sequence","exit_code":0xc0000005}
        assert "private-" not in native._dump(evidence)
        for malformed in ({"arm":"private-name","exit_code":42},
                          {"arm":"ordinary-fresh","exit_code":0},
                          {"arm":"ordinary-sequence","exit_code":-1},
                          {"arm":"twin-fresh","exit_code":0x100000000},
                          {"arm":"twin-sequence","exit_code":21,"path":"private-name"}):
            with pytest.raises(ValueError,match="invalid layered capture arm or Windows process exit"):
                native._checked_process_failure(malformed)


def _check_reader_checkout_release_is_not_child_exit(tmp_path,monkeypatch):
    import subprocess
    import layered_material_native as native
    import whole_film_proof

    rs=native.rs
    src=tmp_path/"proof-source";src.mkdir()
    work=tmp_path/"proof-work";work.mkdir()
    archive=tmp_path/"ordinary.zip";archive.write_bytes(b"untouched ordinary archive")
    ident=dict(source="1"*40,source_tree="2"*40,qualified_tree="2"*40)
    frozen=dict(zip_sha256=native.sha(archive.read_bytes()),exe_sha256="b"*64,package_sha256="c"*64)
    calls=[]

    def capture(*args,**kwargs):
        calls.append("capture")
        if body_failure=="child exit":
            raise native.CaptureProcessError("twin-sequence",42)
        if body_failure=="other subprocess":
            raise subprocess.CalledProcessError(129,["private-helper"],stderr="private detail")
        return [],b"",0

    def git(_root,*args):
        if args[:4]==("-c","core.autocrlf=false","worktree","add"):
            calls.append("enter")
            if git_failure=="enter":
                raise subprocess.CalledProcessError(128,["private-git","add"],stderr="private detail")
            return b""
        if args==("rev-parse","HEAD"):
            return ident["source"].encode()+b"\n"
        assert args[:3]==("worktree","remove","--force")
        calls.append("release")
        if git_failure=="release":
            raise subprocess.CalledProcessError(128,["private-git","remove"],stderr="private detail")
        return b""

    with monkeypatch.context() as m:
        m.setattr(native,"sys",SimpleNamespace(platform="win32"))
        m.setattr(native,"trust",lambda *a:None)
        m.setattr(native,"ordinary",lambda *a:(frozen,b"ordinary"))
        m.setattr(native,"subject",lambda *a:"narrow source")
        m.setattr(native,"compile_controls",lambda *a:(b"twin",b"alpha"))
        m.setattr(native,"require_twin",lambda *a:None)
        m.setattr(rs,"git",git)
        m.setattr(native.stock,"reader_sources",lambda *a,**kw:{})
        m.setattr(native.stock,"configure_header_runtime",lambda *a:None)
        m.setattr(native.stock,"build_reader",lambda *a:({}, {}, None))
        m.setattr(native.stock,"_verify_fixed_headers",lambda *a:None)
        m.setattr(native.stock,"_verify_overlay",lambda *a:None)
        m.setattr(native.stock,"_reader_record",lambda *a:{"outputs":{native.stock.READER:{"sha256":"d"*64,"bytes":3}}})
        m.setattr(whole_film_proof,"windows_imports",lambda *a:[])
        m.setattr(native,"_capture_sessions",capture)
        m.setattr(native,"sessions_proof",lambda *a:pytest.fail("failure must not qualify samples"))

        cases=((None,"release",native.SDK_RELEASE,"CalledProcessError",None),
               ("child exit","release",native.SDK_RELEASE,"CalledProcessError",None),
               ("child exit",None,native.STAGES[3],"CalledProcessError",{"arm":"twin-sequence","exit_code":42}),
               ("other subprocess",None,native.STAGES[3],native.NON_READER_FAILURE,None),
               (None,"enter",native.STAGES[2],"CalledProcessError",None))
        for i,(body_failure,git_failure,stage,failure,extra) in enumerate(cases):
            calls.clear()
            dest=tmp_path/f"no-go-{i}";dest.mkdir()
            native.produce(src,src,ident,{},dest,work,archive,lambda p:None,dxc=src/"dxc.exe")
            proof=dest/native.PROOF_FILE
            record,members=native._read(proof)
            assert not members and record["failure"]==failure and record["stage"]==stage
            assert not list(work.iterdir()) and native.sha(archive.read_bytes())==frozen["zip_sha256"]
            assert "private" not in native._dump(record)
            assert calls==(["enter"] if git_failure=="enter" else ["enter","capture","release"])
            expected={"outcome":"no-go","stage":stage,"failure":failure}
            if extra is not None:
                expected["process"]=extra
            else:
                assert "process" not in record
            observed=native.verify(src,ident,{},proof,None,src,work,None)
            assert observed==expected

        # A release failure cannot assert an arm or attach any raw payload.
        invalid=dest/"forged.zip"
        native._write(invalid,{**record,"stage":native.SDK_RELEASE,"process":{"arm":"twin-sequence","exit_code":42}},{})
        with pytest.raises(ValueError,match="malformed layered diagnostic failure"):
            native.verify(src,ident,{},invalid,None,src,work,None)
        invalid.unlink()
        native._write(invalid,{**record,"stage":native.SDK_RELEASE,"failure":"TimeoutExpired"},{})
        with pytest.raises(ValueError,match="malformed layered diagnostic failure"):
            native.verify(src,ident,{},invalid,None,src,work,None)


def _check_observation_roundtrips(tmp_path,monkeypatch):
    from contextlib import contextmanager
    import subprocess
    import tempfile
    import layered_material_native as native
    import whole_film_proof

    directory=tmp_path/"d2-roundtrip";directory.mkdir()
    work=directory/"work";work.mkdir()
    archive=directory/"ordinary.zip";archive.write_bytes(b"untouched")
    ordinary=b"checked ordinary NWP"
    reader_bytes=b"x"*(native._IDENTITY_CHUNK+7)
    ident=dict(source="1"*40,source_tree="2"*40,qualified_tree="2"*40,run="1",attempt="1")
    digest=native.sha(ordinary)
    frozen=dict(zip_sha256=native.sha(archive.read_bytes()),exe_sha256="b"*64,package_sha256=digest)
    base,_=_native_session(native,native.SEQUENCE,digest)
    ready,*renders,_=base["events"]
    ready["driver_version"]="10.0.26100.33648"
    failed=lambda i,code:{"event":"render-failed","tick":native.SEQUENCE[i],"ok":False,
                          "exit_code":code,"device_removed":code==51}
    missed={**renders[1],"capture":False,"ok":False}
    quit_event={"event":"shutdown","ok":False,"fence_retired":False,"session_renders":6}
    quit_prefix=[ready,failed(0,42),missed,*renders[2:]]
    encode=lambda events:("\r\n".join(map(json.dumps,events))+"\r\n").encode("utf-8")
    initialized=encode([{"event":"init-failed","exit_code":51}])
    near_limit=initialized+b" "*(native._OBSERVATION_LIMIT-len(initialized))
    malformed_utf=initialized+b"\xff"
    valid_quit=encode([*quit_prefix,quit_event])
    calls=[]
    stamps=[]
    reads=[]
    clock=SimpleNamespace(tick=0,monotonic_ns=lambda:clock.tick)
    np=native._bounded_identity
    original_dir=tempfile.TemporaryDirectory
    original_open=Path.open
    no_history=True
    carrier=(b"",51,"normal")
    seen=set()

    def build(_root,_sdk,_rev,_runtime,build):
        build.mkdir()
        (build/native.stock.READER).write_bytes(reader_bytes[:-1] if carrier[2]=="prelaunch wrong size" else reader_bytes)
        return {native.stock.READER:reader_bytes},{},None

    def stock_process(argv,*,cwd,input,timeout,stdout,stderr,check):
        assert argv==[str(cwd/native.stock.READER),"--package",argv[2],"--session","--width","1920","--height",
                      "1080","--stats-json",argv[9],"--capture-dir",argv[11]]
        case=Path(argv[11]);source=Path(argv[2]);reader=cwd/native.stock.READER
        assert source==case/"input.nwp" and Path(argv[9])==case/"stats.json"
        assert input==b"render 800\r\nrender 3200\r\nrender 5600\r\nrender 10400\r\nrender 8000\r\nrender 10800\r\nquit\r\n"
        assert stdout==subprocess.PIPE and stderr==subprocess.DEVNULL and check is False and 0<timeout<=120
        assert source.read_bytes()==ordinary
        calls.append("child")
        data,result,fault=carrier
        if fault=="input changed":
            source.write_bytes(b"!"*len(ordinary))
        if fault=="same-byte replacement":
            replacement=reader.with_suffix(".tmp")
            replacement.write_bytes(reader_bytes)
            replacement.replace(reader)
        if fault=="post I/O":
            source.unlink()
        if fault=="post deadline":
            clock.tick=120*native._NS
        return SimpleNamespace(stdout=data,returncode=result)

    def bounded(path,*args):
        after="child" in calls
        stamps.append((path.name,after))
        return np(path,*args)

    def opened(path,*args,**kwargs):
        handle=original_open(path,*args,**kwargs)
        if args!=("rb",) or kwargs.get("buffering")!=0:
            return handle

        class CheckedRead:
            def __enter__(self):
                handle.__enter__()
                return self

            def __exit__(self,*exc):
                return handle.__exit__(*exc)

            def fileno(self):
                return handle.fileno()

            def read(self,n):
                assert type(n) is int and 0<n<=native._IDENTITY_CHUNK
                data=handle.read(n)
                reads.append((path.name,"child" in calls,n))
                if carrier[2]=="during rehash" and "child" in calls and path.name==native.stock.READER:
                    clock.tick=120*native._NS
                return data

        return CheckedRead()

    @contextmanager
    def scratch(**kwargs):
        case=kwargs.get("prefix")=="case-"
        with original_dir(**kwargs) as folder:
            if case and carrier[2]=="prelaunch deadline":
                clock.tick=120*native._NS
            yield folder
        # A generator's normal tail is skipped when the body raises. The
        # context's own wrapper below handles the failure while unwinding.

    @contextmanager
    def closing_scratch(**kwargs):
        try:
            with scratch(**kwargs) as folder:
                yield folder
        finally:
            if kwargs.get("prefix")=="case-":
                if carrier[2]=="scratch budget":
                    clock.tick=120*native._NS
                if carrier[2]=="scratch I/O":
                    raise OSError("private scratch detail")

    @contextmanager
    def sdk(_root,sdk,_rev,_private):
        try:
            yield sdk,False
        finally:
            if carrier[2]=="release":
                raise subprocess.CalledProcessError(128,["private git command"],stderr="private stderr")

    def decode(raw,*,allow_dev,max_total_bytes):
        assert raw==ordinary and allow_dev is False and max_total_bytes==native.TWIN_LIMIT
        seen.add("decoded exact ordinary")
        return SimpleNamespace(history=() if no_history else (1,))

    with monkeypatch.context() as m:
        m.setattr(native,"sys",SimpleNamespace(platform="win32"))
        m.setattr(native,"time",clock)
        m.setattr(native,"trust",lambda *a:None)
        m.setattr(native,"ordinary",lambda *a:(frozen,ordinary))
        m.setattr(native,"subject",lambda *a:"narrow source")
        m.setattr(native,"compile_controls",lambda *a:(b"twin",b"alpha"))
        m.setattr(native,"require_twin",lambda *a:None)
        m.setattr(native.stock,"exact_reader_sdk",sdk)
        m.setattr(native.stock,"build_reader",build)
        m.setattr(native.stock,"_verify_fixed_headers",lambda *a:None)
        m.setattr(native.stock,"_verify_overlay",lambda *a:None)
        m.setattr(native.stock,"_reader_record",lambda *a:{"outputs":{native.stock.READER:
                  {"sha256":native.sha(reader_bytes),"bytes":len(reader_bytes)}}})
        m.setattr(whole_film_proof,"windows_imports",lambda *a:[])
        m.setattr(native.nwp,"decode_package",decode)
        m.setattr(native.tempfile,"TemporaryDirectory",closing_scratch)
        m.setattr(native.subprocess,"run",stock_process)
        m.setattr(native,"_bounded_identity",bounded)
        m.setattr(Path,"open",opened)
        m.setattr(native,"sessions_proof",lambda *a:pytest.fail("failure cannot qualify samples"))

        def attempt(raw,expected,*,fault="normal",code=51,identity=ident):
            nonlocal carrier
            carrier=(raw,code,fault)
            clock.tick=0
            calls.clear();stamps.clear();reads.clear()
            dest=directory/f"proof-{len(list(directory.iterdir()))}";dest.mkdir()
            native.produce(directory,directory,identity,{},dest,work,archive,lambda p:None,dxc=directory/"dxc.exe")
            proof=dest/native.PROOF_FILE
            record,members=native._read(proof)
            assert not members and not list(work.iterdir()) and native.sha(archive.read_bytes())==frozen["zip_sha256"]
            assert "private" not in native._dump(record)
            result=native.verify(directory,identity,{},proof,None,directory,work,None)
            assert result["outcome"]=="no-go"
            obs=result.get("observation")
            if expected is not None:
                assert (obs["status"],obs["phase"],obs["failing_tick"])==expected
                assert calls==["child"] and result["process"]=={"arm":"ordinary-sequence","exit_code":51}
                assert stamps[:2]==[(native.stock.READER,False),("input.nwp",False)]
                if obs["status"] in ("complete","incomplete"):
                    assert stamps==[(native.stock.READER,False),("input.nwp",False),
                                    (native.stock.READER,True),("input.nwp",True)]
                    assert obs["reader_sha256"]==native.sha(reader_bytes)
                    assert [n for name,after,n in reads if name==native.stock.READER and after]==[
                        native._IDENTITY_CHUNK,7,1]
                else:
                    assert obs==native._blank_observation(digest,obs["status"])
            else:
                assert obs is None
            return result,record

        attempt(initialized,("complete","init",None))
        attempt(near_limit,("complete","init",None))
        for i,tick in enumerate(native.SEQUENCE):
            attempt(encode([ready,*renders[:i],failed(i,51)]),("complete","render",tick))
        partial,_=attempt(encode([ready,failed(0,42),missed]),("incomplete","unknown",None))
        assert partial["observation"]["attempts"][1]["capture"] is False
        quit_result,valid=attempt(valid_quit,("complete","quit",None))
        assert quit_result["observation"]["session_renders"]==6
        assert quit_result["observation"]["attempts"][0]["exit_code"]==42
        assert quit_result["observation"]["adapter"]["driver_version"]=="10.0.26100.33648"
        for altered in ({**ready,"adapter_identity_queried":False},{**ready,"driver_version":"private path"}):
            result,_=attempt(encode([altered,failed(0,51)]),("complete","render",800))
            adapter=result["observation"]["adapter"]
            assert adapter is None if not altered["adapter_identity_queried"] else adapter["driver_version"] is None
        for bad in (malformed_utf,near_limit+b" ",encode([*quit_prefix,{**quit_event,"session_renders":5}]),
                    encode([ready,renders[1],failed(0,51)]),encode([ready,failed(0,51),renders[1]]),
                    encode([{**ready,"package_sha256":"e"*64},failed(0,51)]),
                    encode([ready,{**failed(0,51),"device_removed":False}]),
                    encode([ready,{**failed(0,51),"tick":True}]),
                    encode([{**ready,"adapter_luid_low":True},failed(0,51)]),
                    encode([ready,{**failed(0,51),"extra":True}]),
                    encode([ready,failed(0,51)]).replace(b'"tick": 800',b'"tick": 800, "tick": 800'),
                    encode([ready,failed(0,51)]).replace(b'"tick": 800',b'"tick": NaN'),
                    encode([ready,*renders,quit_event,quit_event])):
            attempt(bad,("invalid","unknown",None))
        attempt(b"",("unavailable","unknown",None))
        for fault in ("input changed","same-byte replacement","post I/O","post deadline","during rehash",
                      "scratch budget","scratch I/O"):
            attempt(initialized,("unavailable","unknown",None),fault=fault)
        early,_=attempt(initialized,None,fault="prelaunch deadline")
        assert not calls and early["failure"]=="TimeoutExpired"
        preflight,_=attempt(initialized,None,fault="prelaunch wrong size")
        assert not calls and preflight["failure"]=="ValueError"
        release,_=attempt(initialized,None,fault="release")
        assert calls==["child"] and release["stage"]==native.SDK_RELEASE and "process" not in release
        other,_=attempt(malformed_utf,None,code=42)
        assert other["process"]=={"arm":"ordinary-sequence","exit_code":42}
        mismatch={**ident,"qualified_tree":"3"*40}
        freeze,_=attempt(initialized,None,identity=mismatch)
        assert not calls and freeze["stage"]==native.STAGES[0]
        assert "decoded exact ordinary" in seen

        def reject(body,reason,identity=ident):
            candidate=directory/"forged.zip"
            candidate.unlink(missing_ok=True)
            native._write(candidate,body,{})
            with pytest.raises(ValueError,match=reason):
                native.verify(directory,identity,{},candidate,None,directory,work,None)

        reject({**valid,"identity":mismatch},"requires equal trees",mismatch)
        no_history=False
        reject(valid,"requires authenticated no-History")
        no_history=True
        obs=valid["observation"]
        for forged,reason in (
            ({**obs,"session_renders":5},"invalid layered quit attempt count"),
            ({**obs,"failing_tick":10800},"unexpected layered observed failure tick"),
            ({**obs,"package_sha256":"e"*64},"invalid layered failure observation"),
            ({**obs,"adapter":{**obs["adapter"],"driver_version":"private path"}},"invalid layered observed adapter"),
            ({**obs,"status":"unavailable"},"unexpected facts in empty layered failure observation"),
        ):
            reject({**valid,"observation":forged},reason)
        reject({**valid,"process":{"arm":"twin-sequence","exit_code":51}},"malformed layered diagnostic failure")
        reject({k:v for k,v in valid.items() if k!="observation"},"malformed layered diagnostic failure")
