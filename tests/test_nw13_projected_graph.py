"""Real graph/Studio/CPU and exact-source mixed-film role checks."""
from dataclasses import replace
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"tools"),str(ROOT/"tools/ci")]
import film_role_demand as demands
import film_projected_surface_hlsl as emitter
import nw03_compiler as compiler
import nw08_editor as editor
import nw13_film as film
import nw13_render
import nw20_composition
import nw20_whole_film

FIXTURE=ROOT/"fixtures/release-samples/projected-material"
REGION=(957,537,962,542)


def graph(name="projected.nwgraph"):
    return compiler.load_graph(FIXTURE/name)


def lowering(doc):
    got,diagnostics=compiler.lower_to_fused_hlsl(doc,portable_scene=True)
    assert not diagnostics and len(got)==1
    return got[0].hlsl


def test_studio_phase_edit_preserves_scene_bytes_and_ordinary_projection_uses_same_hit(tmp_path):
    p=tmp_path/"projected.nwgraph"
    shutil.copyfile(FIXTURE/"projected.nwgraph",p)
    candidate=compiler.load_graph(p)
    root=candidate.nodes["film"]
    current=film.FrameOracle(candidate,root)
    stock=graph("moving-stock.nwgraph")
    plain=film.FrameOracle(stock,stock.nodes["film"])
    for tick in (0,599,1200,2399,1200):
        a,b,_=current.sample(tick,REGION)
        c,d,_=plain.sample(tick,REGION)
        assert a!=c and b==d
    def at(renderer,pose):
        return renderer.render_region(200,REGION,action_tick=650,camera_tick=pose)
    for pose in (25.5,1300.5):
        _,projected_depth=at(current.renderer,pose)
        _,plain_depth=at(plain.renderer,pose)
        assert projected_depth==plain_depth
    assert at(current.renderer,25.5)!=at(current.renderer,1300.5)
    hit=current.renderer.trace((0.,0.,3.),(0.,0.,-1.))
    assert hit is not None
    with pytest.raises(nw13_render.RenderError,match="resolved camera basis"):
        current.renderer.shade(hit,(0.,0.,-1.))
    original=lowering(candidate)
    session=editor.GraphEditorSession.open(p)
    opt=json.loads(session.node("film").params["production"][0])
    opt["projected_surface"]["materials"]["plaster"]["layers"][0]["phase_track"]["keys"][1]["value"]=[.25,.25]
    update=session.set_parameter("film","production",[json.dumps(opt,sort_keys=True,separators=(",",":"))])
    assert update.valid
    session.save(p)
    reopened=editor.GraphEditorSession.open(p)
    assert reopened.semantic_digest==update.semantic_digest
    changed=compiler.load_graph(p)
    assert changed.nodes["film"].params["scene"]==candidate.nodes["film"].params["scene"]
    changed_source=lowering(changed)
    assert emitter.MARKER in changed_source and changed_source!=original


def test_authored_mixed_film_demands_real_roles_and_reentry_not_stock(tmp_path):
    doc=graph("projected-material.nwgraph")
    movie=nw20_composition.read(doc)
    extent=(1920,1080)
    atlas=nw20_whole_film.overlay_atlas(movie,extent)
    _,params,_,frame,_,shaders,_=nw20_whole_film.lower_program(doc,movie,atlas,extent)
    sources=tuple(demands.authored_cues(movie))
    assert len(sources)==6 and sources[0].features==()
    assert sources[2].child_digest==sources[5].child_digest
    assert sources[2].features==sources[5].features
    assert sources[2].features!=sources[3].features!=sources[4].features
    rows=demands.resolve(frame,shaders,sources,known_markers=demands.known_material_markers())
    assert [(n.cue,n.entry) for n in rows]==[(1,"CSMain"),*[
        (i,r) for i in (2,3,4,5) for r in ("FilmPrepare","FilmRefit","CSMain")]]
    tables=[p.value for p in params if p.type=="film_scene_v1"]
    assert all(tables[i]==tables[0] for i in (2,3,4,5))
    first=next(n for n in rows if n.cue==2 and n.entry=="FilmPrepare")
    stale=list(shaders)
    stale[first.slot-1]=replace(shaders[first.slot-1],hlsl=shaders[first.slot-1].hlsl.replace(emitter.MARKER,""))
    with pytest.raises(ValueError,match="wrong feature markers"):
        demands.resolve(frame,stale,sources,known_markers=demands.known_material_markers())
    shifted=list(frame)
    at=next(i for i,op in enumerate(frame) if op.opcode=="frame.dispatch" and op.operands[-1].value==first.slot)
    shifted[at]=replace(frame[at],operands=frame[at].operands[:-1]+(replace(frame[at].operands[-1],value=first.slot+1),))
    with pytest.raises(ValueError,match="repeated shader slot"):
        demands.resolve(shifted,shaders,sources,known_markers=demands.known_material_markers())


def test_authored_cue_clock_and_bound_scene_reject_mismatch():
    """Valid-shaped schedule substitutions, not corrupting PE or weakening parse."""
    doc=graph("projected-material.nwgraph")
    movie=nw20_composition.read(doc)
    extent=(1920,1080)
    args=(doc,movie,nw20_whole_film.overlay_atlas(movie,extent),extent)
    _,_,_,frame,_,shaders,_=nw20_whole_film.lower_program(*args)
    cues=tuple(demands.authored_cues(movie))
    known=demands.known_material_markers()
    assert len(demands.resolve(frame,shaders,cues,known_markers=known))==13

    selected=[(i,ins) for i,ins in enumerate(frame) if ins.opcode=="frame.select_cue"]
    idx,op=selected[2]
    stale_clock=list(frame)
    # Both original and substituted local_start fit the same 2,400-tick child.
    stale_clock[idx]=replace(op,operands=op.operands[:2]+(replace(op.operands[2],value=201),))
    with pytest.raises(ValueError,match="wrong source time range"):
        demands.resolve(stale_clock,shaders,cues,known_markers=known)

    idx2=selected[3][0]
    table_at=next(i for i in range(idx+1,idx2)
                  if frame[i].opcode=="frame.set_descriptor_table"
                  and frame[i].operands[0].value==2)
    op=frame[table_at]
    # The normal-only child's table has identical bytes, but another cue
    # owns its resource. The scheduled role cannot be justified by equality
    # of payload size or even equality of the geometry records.
    wrong_table=list(frame)
    wrong_table[table_at]=replace(op,operands=op.operands[:2]+(replace(op.operands[2],value=19),))
    with pytest.raises(ValueError,match="wrong scene resource"):
        demands.resolve(wrong_table,shaders,cues,known_markers=known)


def test_projection_presentation_phase_does_not_follow_hold_reverse_or_camera_override():
    held=graph()
    opt=json.loads(held.nodes["film"].params["production"][0])
    opt["transport_script"]={"freeze_at":600,"reverse_at":1000,"forward_at":1400}
    held.nodes["film"].params["production"]=[json.dumps(opt)]
    oracle=film.FrameOracle(held,held.nodes["film"])
    lighting={"left":0,"right":0}  # Isolate material phase from light/cue time.
    def at(t,p=725.5):
        a=oracle.timing.at(t)["action_tick"]
        return a,*oracle.renderer.render_region(t,REGION,action_tick=a,camera_tick=p,light_gain=lighting)
    a,early,depth=at(600)
    b,later,depth_later=at(999)
    assert a==b==600 and depth==depth_later and early!=later
    # Reverse revisits geometry from the forward leg, but not its procedural
    # material phase. The same override pose must not replace presentation t.
    a,c,za=at(400)
    b,d,zb=at(1200)
    assert a==b==400 and za==zb and c!=d
    assert at(1300)[0]==300 and at(1300)[2]!=zb
    assert at(1200)==(b,d,zb)  # Re-entry after a later action.
    assert at(1200,p=800.5)[1:]!=(d,zb)


def test_backfacing_geometric_hit_normal_is_not_flipped_by_projection():
    doc=graph()
    root=doc.nodes["film"]
    raw=json.loads(root.params["scene"][0])
    raw["lights"]=[]
    shot=raw["cameras"][0]["shots"][0]
    shot.pop("position_track",None)
    shot.update(position=[0,0,0],target=[0,0,1])
    root.params["scene"]=[json.dumps(raw)]
    opt=json.loads(root.params["production"][0])
    opt.pop("flashes",None)
    layer=opt["projected_surface"]["materials"]["plaster"]["layers"][1]
    layer.update(axes=[[0,0,.25],[0,.25,0]],phase=[.25,.5],opacity=1,color=[1,0,0])
    opt["projected_surface"]["materials"]["plaster"]["layers"]=[layer]
    root.params["production"]=[json.dumps(opt)]
    oracle=film.FrameOracle(doc,root)
    hit=oracle.renderer.trace((0.,0.,0.),(0.,0.,1.))
    assert hit is not None and hit.object_id=="tile" and hit.normal[2]>.9999
    # This nonuniform parent has negative determinant. The ray from inside
    # sees the geometrically backfacing surface, with normal parallel to ray.
    basis=((-1.,0.,0.),(0.,1.,0.),(0.,0.,1.))
    context=((0.,0.,0.),basis,0)
    rgb=oracle.renderer.shade(hit,(0.,0.,1.),projection=context)
    flipped=oracle.renderer.shade(replace(hit,normal=(0.,0.,-1.)),(0.,0.,1.),projection=context)
    base=oracle.scene.materials["plaster"].base_color[:3]
    assert rgb==pytest.approx((.065,.025,.025),abs=1e-8)
    assert flipped==pytest.approx(tuple(.025+.04*v for v in base),abs=1e-8)
    p,d,_=oracle.sample(0,(960,540,961,541))
    opt.pop("projected_surface")
    root.params["production"]=[json.dumps(opt)]
    stock=film.FrameOracle(doc,root)
    q,e,_=stock.sample(0,(960,540,961,541))
    assert p!=q and d==e


def test_projected_phase_and_camera_studio_cli_package_roundtrip(tmp_path):
    dxc=shutil.which("dxc")
    if not dxc:
        pytest.skip("real DXC is unavailable")
    import nodewerkc
    import nw08_studio as studio
    import nwp_package

    project=tmp_path/"editable"
    shutil.copytree(FIXTURE,project)
    master=project/"projected-material.nwgraph"
    child=project/"projected.nwgraph"
    original_bytes={p.name:p.read_bytes() for p in project.iterdir()}
    initial=editor.GraphEditorSession.open(child)
    options=initial.node("film").params["production"][0]
    scene=initial.node("film").params["scene"][0]
    changed_phase=json.loads(options)
    changed_phase["projected_surface"]["materials"]["plaster"]["layers"][0]["phase_track"]["keys"][1]["value"][1]=.625
    changed_camera=json.loads(scene)
    shot=changed_camera["cameras"][0]["shots"][0]
    # Change eye X inside the existing scalar eye/scene extent; a camera
    # edit that expands that envelope may legitimately change refit code.
    shot["position_track"]["keys"][-1]["value"][0]+=.125

    def change(param,raw):
        app=studio.StudioApplication.create(child)
        try:
            update=app.set_parameter("film",param,[raw])
            assert update.valid
            app.session.save(child)
        finally:
            app.close()
        reopened=editor.GraphEditorSession.open(child)
        assert reopened.semantic_digest==update.semantic_digest
        assert reopened.node("film").params[param]==[raw]

    def build(label):
        dest=tmp_path/(label+".nwp")
        out=tmp_path/("studio-"+label)
        cache=tmp_path/"cache"
        app=studio.StudioApplication.create(master)
        try:
            report=app.export_report(out,dxc_executable=dxc,cache_dir=cache,allow_unpinned_dxc=os.name!="nt")
        finally:
            app.close()
        raw=(out/report["package_file"]).read_bytes()
        args=["export",str(master),str(dest),"--dxc",dxc,"--cache-dir",str(cache)]
        if os.name!="nt": args.append("--allow-unpinned-dxc")
        assert nodewerkc.main(args)==0
        assert dest.read_bytes()==raw and sha256(raw).hexdigest()==report["package_sha256"]
        return raw,nwp_package.decode_package(raw,allow_dev=os.name!="nt")

    start,base=build("initial")
    assert options.count('"opacity":0.875')==1
    change("production",options.replace('"opacity":0.875','"opacity":-0e-400',1))
    _,zero=build("literal-zero")
    assert zero.parameters==base.parameters and zero.frame==base.frame
    assert [a.shader_id for a,b in zip(base.shaders,zero.shaders,strict=True) if a.blob!=b.blob]==[7,16]
    change("production",json.dumps(changed_phase,sort_keys=True,separators=(",",":")))
    edit_phase,phase_package=build("phase")
    change("production",options)
    assert child.read_bytes()==original_bytes[child.name]
    change("scene",json.dumps(changed_camera,sort_keys=True,separators=(",",":")))
    moved=compiler.load_graph(child)
    current=film.FrameOracle(moved,moved.nodes["film"])
    old=graph()
    before=film.FrameOracle(old,old.nodes["film"])
    a,b,c=current.sample(1200,REGION)
    x,y,z=before.sample(1200,REGION)
    assert (a,b)!=(x,y) and c.position!=z.position
    assert moved.nodes["film"].params["production"]==[options]
    edit_camera,camera_package=build("camera")
    change("scene",scene)
    restored,final_package=build("restored")
    assert original_bytes=={p.name:p.read_bytes() for p in project.iterdir()}
    assert restored==start and final_package==base and len({start,edit_phase,edit_camera})==3
    for later in (phase_package,camera_package):
        for name in ("resources","initialization","frame","root_signatures","audio_song"):
            assert getattr(later,name)==getattr(base,name),name
        assert [replace(s,blob=b"") for s in later.shaders]==[replace(s,blob=b"") for s in base.shaders]
    assert base.parameters==phase_package.parameters
    assert [a.shader_id for a,b in zip(base.shaders,phase_package.shaders,strict=True) if a.blob!=b.blob]==[7,16]
    assert base.shaders==camera_package.shaders
    changed=[a.name for a,b in zip(base.parameters,camera_package.parameters,strict=True) if a!=b]
    assert changed==["nw.buffer.init.18","nw.buffer.init.21"]


def test_actual_projected_feature_fails_closed_for_unsupported_profiles_and_json(tmp_path):
    doc=graph()
    root=doc.nodes["film"]
    options=json.loads(root.params["production"][0])
    for mutation in (
        lambda p:p["rendering"].update(reflection_bounces=1),
        lambda p:p.update(solid_surface={}),
        lambda p:p.update(analytic_surfaces={}),
        lambda p:p.update(media={}),
    ):
        altered=json.loads(json.dumps(options))
        mutation(altered)
        root.params["production"]=[json.dumps(altered)]
        with pytest.raises(ValueError,match="ordinary stateless solid Common"):
            film.admit_film(doc,root)
    duplicate=json.dumps(options)
    root.params["production"]=['{"unrelated": 1, "unrelated": 2,'+duplicate[1:]]
    with pytest.raises(ValueError,match="duplicate authored JSON"):
        film.admit_film(doc,root)
    root.params["production"]=[json.dumps(options)]
    with pytest.raises(ValueError,match="not DLSS/DLAA"):
        film.emit_reconstruction(doc,root,entry_point="CSMain")
    with pytest.raises(ValueError,match="not inline DXR"):
        film.compile_inline_ray_payload(doc,tmp_path,None)
    lowered,diagnostics=compiler.lower_to_fused_hlsl(doc,target="cs_6_5")
    assert not lowered and "Common cs_6_0" in str(diagnostics)

def test_projected_and_screen_roles_only_coexist_in_separate_children(tmp_path):
    """Keep the original collection node for the unaffected separate-child route."""
    screen=ROOT/"fixtures/release-samples/screen-layers/layered.nwgraph"
    linked=tmp_path/"film"
    shutil.copytree(FIXTURE,linked)
    (linked/"screen-layered.nwgraph").write_bytes(screen.read_bytes())
    master=linked/"projected-material.nwgraph"
    source=master.read_text(encoding="utf-8")
    assert source.count('"normal-only.nwgraph"')==1
    master.write_text(source.replace('"normal-only.nwgraph"','"screen-layered.nwgraph"'),encoding="utf-8")
    doc=compiler.load_graph(master)
    movie=nw20_composition.read(doc)
    extent=(1920,1080)
    _,_,_,frame,_,shaders,_=nw20_whole_film.lower_program(
        doc,movie,nw20_whole_film.overlay_atlas(movie,extent),extent)
    authored=tuple(demands.authored_cues(movie))
    assert [f.name for f in authored[2].features]==["projected_surface"]
    assert [f.name for f in authored[3].features]==["screen_layers"]
    cases=demands.resolve(frame,shaders,authored,known_markers=demands.known_material_markers())
    assert [c.entry for c in cases if c.cue==2]==["FilmPrepare","FilmRefit","CSMain"]
    assert [c.entry for c in cases if c.cue==3]==["CSMain"]

def _joint_options():
    # Keep one actual neutral scene/camera/geometry for all four arms.
    target=graph()
    opt=json.loads(target.nodes["film"].params["production"][0])
    screen=ROOT/"fixtures/release-samples/screen-layers/layered.nwgraph"
    layers=json.loads(compiler.load_graph(screen).nodes["film"].params["production"][0])["screen_layers"]
    for lane in layers["layers"]:
        for key in lane["offset_track"]["keys"]:
            if key["tick"]==3000:
                key["tick"]=2400
    assert film.film_screen_layers.parse(layers,2400)
    return opt,layers


def _joint_document(options):
    doc=graph()
    doc.nodes["film"].params["production"]=[json.dumps(options,separators=(",",":"))]
    return doc


def test_joint_layers_and_projection_lower_in_same_primary_with_exact_source_roles(tmp_path):
    from film_screen_layers_hlsl import MARKER as SCREEN_MARKER
    project=tmp_path/"joint"
    shutil.copytree(FIXTURE,project)
    master=project/"projected-material.nwgraph"
    source=master.read_text(encoding="utf-8")
    opt,layers=_joint_options()
    p=opt["projected_surface"]
    base={k:v for k,v in opt.items() if k!="projected_surface"}
    arms={"S":base,"P":dict(base,projected_surface=p),"L":dict(base,screen_layers=layers),
          "B":dict(base,projected_surface=p,screen_layers=layers)}
    for arm,values in arms.items():
        doc=_joint_document(values)
        target=project/(arm.lower()+".nwgraph")
        target.write_text(editor.emit_graph_text(doc),encoding="utf-8",newline="\n")
    for old,new,count in (("moving-stock","S",1),("static-v1","P",1),
                          ("projected","B",2),("normal-only","L",1),("stale-phase","S",1)):
        token=f'"{old}.nwgraph"'
        assert source.count(token)==count
        source=source.replace(token,f'"{new.lower()}.nwgraph"')
    # Match the first four arms at the same local tick, with a different
    # inlet for the real B re-entry. No screenshot determines arm identity.
    assert source.count("  param local_start 0") == 1
    source=source.replace("  param local_start 0","  param local_start 200",1)
    reentry='  param label "Projected re-entry"'+chr(10)+'  param local_start 200'
    assert source.count(reentry)==1
    source=source.replace(reentry,reentry.replace("200","400"),1)
    master.write_text(source,encoding="utf-8",newline="\n")
    doc=compiler.load_graph(master)
    movie=nw20_composition.read(doc)
    extent=(1920,1080)
    resources,params,init,frame,root,shaders,_=nw20_whole_film.lower_program(
        doc,movie,nw20_whole_film.overlay_atlas(movie,extent),extent)
    authored=tuple(demands.authored_cues(movie))
    assert [tuple(f.name for f in cue.features) for cue in authored]==[
        (),("projected_surface",),("projected_surface","screen_layers"),("screen_layers",),
        (),("projected_surface","screen_layers")]
    assert authored[2].child_digest==authored[5].child_digest
    assert [cue.local_start for cue in authored[:4]]==[200]*4
    assert authored[5].local_start==400
    markers=demands.known_material_markers()
    slots=demands.resolve(frame,shaders,authored,known_markers=markers)
    assert [(s.cue,s.entry) for s in slots]==[
        (i,entry) for i,entries in ((1,("FilmPrepare","FilmRefit","CSMain")),
                                    (2,("FilmPrepare","FilmRefit","CSMain")),
                                    (3,("CSMain",)),(5,("FilmPrepare","FilmRefit","CSMain")))
        for entry in entries]
    core=[p.value for p in params if p.type=="film_scene_v1"]
    assert len(core)==6 and all(raw==core[0] for raw in core)
    joint=next(s for s in slots if s.cue==2 and s.entry=="CSMain")
    actual=shaders[joint.slot-1].hlsl
    assert actual.count(emitter.MARKER)==actual.count(SCREEN_MARKER)==1
    assert actual.count("nwPSApply(word(sceneObject")==1
    assert actual.count("color=nwSLApply(color,pixel.xy,t);")==1
    assert actual.index("nwPSApply(word(sceneObject") < actual.index("color=nwSLApply(color,pixel.xy,t);")
    assert shaders[next(s.slot for s in slots if s.cue==5 and s.entry=="CSMain")-1].hlsl==actual
    for cue in (1,3):
        substitute=next(s for s in slots if s.cue==cue and s.entry=="CSMain")
        wrong=list(shaders)
        wrong[joint.slot-1]=shaders[substitute.slot-1]
        with pytest.raises(ValueError,match=r"cue 2 role CSMain has wrong feature markers"):
            demands.resolve(frame,wrong,authored,known_markers=markers)
    # This first proof does not require developer DXC on all portable hosts.
    # Exact sealed producer equality and native RGB go through the later
    # fixture; the ordinary role union is already exercised above.


def test_joint_admission_retains_cumulative_work_raw_lexemes_and_fail_closed_options(tmp_path):
    opt,layers=_joint_options()
    projection=opt["projected_surface"]
    stock={k:v for k,v in opt.items() if k!="projected_surface"}
    choices=[stock,dict(stock,projected_surface=projection),dict(stock,screen_layers=layers),
             dict(stock,projected_surface=projection,screen_layers=layers)]

    def report(settings):
        doc=_joint_document(settings)
        return film.admit_film(doc,doc.nodes["film"])[2]

    base,p,l,b=map(report,choices)
    assert p["projected_surface_shading_work"]>0 and l["screen_layer_pixel_work"]>0
    assert b["work_units"]==base["work_units"]+p["projected_surface_shading_work"]+l["screen_layer_pixel_work"]
    assert b["work_units"]==p["work_units"]+l["work_units"]-base["work_units"]
    for i,options in enumerate(choices):
        limited=dict(options,rendering=dict(options["rendering"],resource_budget={
            "max_pixel_iterations":max(p["work_units"],l["work_units"])}))
        if i==3:
            with pytest.raises(ValueError,match="worst pixel iterations with projected shading"):
                report(limited)
        else:
            assert report(limited)["work_units"] <= limited["rendering"]["resource_budget"]["max_pixel_iterations"]

    mixed=_joint_document(choices[-1])
    node=mixed.nodes["film"]
    raw=node.params["production"][0]
    for altered,reason in (
            ('{"unused":1,"unused":2,'+raw[1:], "duplicate authored JSON"),
            (raw.replace('"screen_layers":{','"screen_layers":{"version":1,',1), "duplicate authored JSON"),
            (raw.replace('"opacity":0.875','"opacity":1e-400',1), "normal binary32 number or zero")):
        assert altered!=raw
        node.params["production"]=[altered]
        with pytest.raises(ValueError,match=reason):
            film.admit_film(mixed,node)
    _,_,_,interior=_normal_midpoint_cases()
    node.params["production"]=[raw.replace('"opacity":0.875','"opacity":'+interior,1)]
    (_,_,_,scene,_,_),_,_=film.admit_film(mixed,node)
    assert scene.film_screen_layers and scene.film_projected_surfaces["plaster"][0].opacity==.875+2**-24
    node.params["production"]=[raw]
    with pytest.raises(ValueError,match="not DLSS/DLAA"):
        film.emit_reconstruction(mixed,node,entry_point="CSMain")
    with pytest.raises(ValueError,match="not inline DXR"):
        film.compile_inline_ray_payload(mixed,tmp_path,None)
    lowered,diagnostics=compiler.lower_to_fused_hlsl(mixed,target="cs_6_5")
    assert not lowered and "Common cs_6_0" in str(diagnostics)
    for extra in ("solid_surface","analytic_surfaces","media"):
        with pytest.raises(ValueError,match="ordinary stateless solid Common"):
            report(dict(choices[-1],**{extra:{}}))


def _normal_midpoint_cases():
    from decimal import Decimal, localcontext
    with localcontext() as ctx:
        ctx.prec=300
        middle=Decimal(2)**-126-Decimal(2)**-150
        delta=Decimal(2)**-220
        interior=Decimal("0.875")+Decimal(2)**-25+delta
        return tuple(format(v,"f") for v in (middle-delta,middle,middle+delta,interior))


def test_raw_projected_decimals_in_editor_linked_cli_and_source_binder(tmp_path,capsys):
    import nodewerkc
    import nw08_studio as studio

    project=tmp_path/"edit"
    shutil.copytree(FIXTURE,project)
    master=project/"projected-material.nwgraph"
    child=project/"projected.nwgraph"
    authored=child.read_text(encoding="utf-8")
    initial=nw20_composition.read(compiler.load_graph(master))
    token=r'\"opacity\":0.875'
    assert authored.count(token)==1
    original_editor=editor.GraphEditorSession.open(child)
    original_json=original_editor.node("film").params["production"][0]
    assert original_json.count('"opacity":0.875')==1
    below,tie,above,interior=_normal_midpoint_cases()
    for literal,expected in (("0",0.),("-0.000e-700",0.),("1.1754943508222875e-38",2.**-126),
                             ("0.875",.875),(below,None),(tie,2.**-126),(above,2.**-126),(interior,.875+2.**-24),
                             ("1e-400",None),("-1E-400",None),("1e-60",None),
                             ("1.1754942106924411e-38",None)):
        raw=authored.replace(token,rf'\"opacity\":{literal}',1)
        child.write_text(raw,encoding="utf-8",newline="\n")
        session=editor.GraphEditorSession.open(child)
        param=original_json.replace('"opacity":0.875',f'"opacity":{literal}',1)
        assert session.node("film").params["production"]==[param]
        session.save(child)
        assert editor.GraphEditorSession.open(child).node("film").params["production"]==[param]
        doc=compiler.load_graph(child)
        if expected is not None:
            (_,_,_,scene,_,_),_,_=film.admit_film(doc,doc.nodes["film"])
            assert scene.film_projected_surfaces["plaster"][0].opacity==expected
            updated=nw20_composition.read(compiler.load_graph(master))
            assert len(tuple(demands.authored_cues(updated)))==6
            app=studio.StudioApplication.create(child)
            try:
                assert app.set_film_budgets("film",geometry={},rendering={}).valid
                app.session.save(child)
            finally:
                app.close()
            reopened=compiler.load_graph(child)
            (_,_,_,scene,_,_),_,_=film.admit_film(reopened,reopened.nodes["film"])
            assert scene.film_projected_surfaces["plaster"][0].opacity==expected
            continue

        pattern=r"projected_surface\.materials\.plaster.*opacity: expected normal binary32"
        out=tmp_path/"not-produced.nwp"
        assert nodewerkc.main(["export",str(master),str(out)])==1 and not out.exists()
        assert "expected normal binary32 number or zero" in capsys.readouterr().err
        # Exercise the independent binder separately from composition
        # admission. Hash and supply the actual edited linked child bytes.
        encoded=child.read_bytes()
        new_clips=tuple(replace(clip,graph=encoded.decode("utf-8"),
                                sources={"graph":sha256(encoded).hexdigest()})
                        if clip.target=="projected.nwgraph" else clip for clip in initial.clips)
        with pytest.raises(ValueError,match=pattern):
            tuple(demands.authored_cues(replace(initial,clips=new_clips)))
        if literal in ("1e-400","-1E-400",below):
            app=studio.StudioApplication.create(child)
            try:
                before=app.session.semantic_digest
                with pytest.raises(editor.EditorError,match=pattern):
                    app.set_film_budgets("film",geometry={},rendering={})
                assert app.session.semantic_digest==before
                assert app.session.node("film").params["production"]==[param]
            finally:
                app.close()

    # Both review reproductions must fail before the budget editor can
    # launder an earlier value, and must leave the saved source untouched.
    for repeated in ("0.125","1e-400"):
        duplicate=authored.replace(token,rf'\"opacity\":{repeated},\"opacity\":0.875',1)
        child.write_text(duplicate,encoding="utf-8",newline="\n")
        original=child.read_bytes()
        app=studio.StudioApplication.create(child)
        try:
            before=(app.session.semantic_digest,app.session.snapshot_generation,app.session.source_text)
            with pytest.raises(editor.EditorError,match="duplicate authored JSON field 'opacity'"):
                app.set_film_budgets("film",geometry={},rendering={})
            assert (app.session.semantic_digest,app.session.snapshot_generation,app.session.source_text)==before
            assert child.read_bytes()==original
        finally:
            app.close()

    # Authored representation outside #127 deliberately retains old numeric
    # behavior, including other options in a document containing it.
    assert film.parse_production('{"projected_surface":{},"foreign":[1e-400,-1e-400]}')["foreign"]==[0.,-0.]
    for key in ("solid_surface","screen_layers"):
        settings=film.parse_production(f'{{"{key}":{{"legacy_decimal":1e-400}}}}')
        assert settings[key]["legacy_decimal"]==0.


def test_raw_projected_decimals_in_legacy_recipe_imports(tmp_path):
    import nw13_geometry
    import nw13_production

    project=tmp_path/"recipe"
    shutil.copytree(FIXTURE,project)
    master=project/"projected-material.nwgraph"
    child=compiler.load_graph(project/"projected.nwgraph")
    root=child.nodes["film"]
    geometry,_=film.graph_geometry(child,root)
    manifest=project/"projected.production.json"
    settings=json.loads(root.params["production"][0])
    settings.update(format="nw13.production",version=1,id="recipe.projected",graph="projected.nwgraph",
                    geometry="projected.geometry.json",scene="projected.scene.json",song="projected.song.json")
    authored=json.dumps(settings,sort_keys=True,separators=(",",":"))
    assert authored.count('"opacity":0.875')==1
    (project/settings["geometry"]).write_text(json.dumps({"format":nw13_geometry.FORMAT,
        "schema_version":nw13_geometry.SCHEMA_VERSION,"root":geometry,"budget":{}}),encoding="utf-8")
    (project/settings["scene"]).write_text(root.params["scene"][0],encoding="utf-8")
    source=master.read_text(encoding="utf-8")
    assert source.count('"projected.nwgraph"')==2
    master.write_text(source.replace('"projected.nwgraph"','"projected.production.json"'),encoding="utf-8")
    doc=compiler.load_graph(master)

    below,tie,above,interior=_normal_midpoint_cases()
    cases=(("1e-400",None),("-1e-400",None),(below,None),("-0e-400",0.0),
           ("0.875",.875),(tie,2.**-126),(above,2.**-126),(interior,.875+2.**-24))
    for literal,expected in cases:
        manifest.write_text(authored.replace('"opacity":0.875',f'"opacity":{literal}',1),encoding="utf-8")
        if expected is None:
            pattern=r"projected_surface\.materials\.plaster.*opacity: expected normal binary32"
            with pytest.raises(nw13_production.ProductionError,match=pattern):
                nw13_production.load_production(project,manifest)
            with pytest.raises(ValueError,match=pattern):
                nw20_composition.read(doc)
            continue
        spec=nw13_production.load_production(project,manifest)
        assert film.film_projected_surface._scalar(
            spec["projected_surface"]["materials"]["plaster"]["layers"][0]["opacity"],"test")==expected
        imported=project/"imported.nwgraph"
        nw13_production.import_graph(project,spec,imported)
        for actual in [compiler.load_graph(imported),*[
            compiler.parse_graph_text(clip.graph,source_name=clip.target)[0]
            for clip in nw20_composition.read(doc).clips if clip.target=="recipe.projected"
        ]]:
            (_,_,_,scene,_,_),_,_=film.admit_film(actual,actual.nodes["film"])
            assert scene.film_projected_surfaces["plaster"][0].opacity==expected


    for repeated in ("0.125","1e-400"):
        bad=authored.replace('"opacity":0.875',f'"opacity":{repeated},"opacity":0.875',1)
        manifest.write_text(bad,encoding="utf-8")
        with pytest.raises(nw13_production.ProductionError,match="duplicate authored JSON field 'opacity'"):
            nw13_production.load_production(project,manifest)
        with pytest.raises(ValueError,match="duplicate.*opacity"):
            nw20_composition.read(doc)

    # #127 also protects non-material fields in the same authored production.
    # A legacy standalone importer must not drop the earlier valid distance.
    outside='"max_distance":12,"max_distance":1'
    manifest.write_text(authored.replace('"max_distance":12',outside,1),encoding="utf-8")
    blocked=project/"not-imported.nwgraph"
    with pytest.raises(nw13_production.ProductionError,match="duplicate.*max_distance"):
        spec=nw13_production.load_production(project,manifest)
        nw13_production.import_graph(project,spec,blocked)
    assert not blocked.exists()
    with pytest.raises(ValueError,match="duplicate.*max_distance"):
        nw20_composition.read(doc)
    del settings["projected_surface"]
    ordinary=json.dumps(settings,sort_keys=True,separators=(",",":"))
    manifest.write_text(ordinary.replace('"max_distance":12',outside,1),encoding="utf-8")
    spec=nw13_production.load_production(project,manifest)
    assert spec["rendering"]["max_distance"]==1
    unopted=project/"last-wins.nwgraph"
    nw13_production.import_graph(project,spec,unopted)
    loaded=compiler.load_graph(unopted)
    assert film.parse_production(loaded.nodes["film"].params["production"][0])["rendering"]["max_distance"]==1
    # Linked legacy recipes already had their own strict JSON rule.
    with pytest.raises(ValueError,match="duplicate.*max_distance"):
        nw20_composition.read(doc)


def test_opted_in_render_distance_duplicate_rejects_before_studio_rewrite(tmp_path,capsys):
    import math
    import nodewerkc
    import nw08_studio as studio

    project=tmp_path/"edit"
    shutil.copytree(FIXTURE,project)
    master=project/"projected-material.nwgraph"
    child=project/"projected.nwgraph"
    clean=compiler.load_graph(child)
    point=(960,540,961,541)
    _,depth,_=film.FrameOracle(clean,clean.nodes["film"]).sample(0,point)
    assert math.isfinite(depth[0]) and depth[0]>1
    canonical=child.read_text(encoding="utf-8")
    key=r'\"max_distance\":12'
    assert canonical.count(key)==1
    dup=canonical.replace(key,key+r',\"max_distance\":1',1)
    child.write_text(dup,encoding="utf-8",newline="\n")
    exact=child.read_bytes()
    out=tmp_path/"not-produced.nwp"
    assert nodewerkc.main(["export",str(master),str(out)])==1 and not out.exists()
    assert "duplicate authored JSON field 'max_distance'" in capsys.readouterr().err
    app=studio.StudioApplication.create(child)
    try:
        before=(app.session.semantic_digest,app.session.snapshot_generation,app.session.source_text)
        with pytest.raises(editor.EditorError,match="duplicate authored JSON field 'max_distance'"):
            app.set_film_budgets("film",geometry={},rendering={})
        assert (app.session.semantic_digest,app.session.snapshot_generation,app.session.source_text)==before
        assert child.read_bytes()==exact
    finally:
        app.close()

    # Real unopted Studio behavior remains unchanged: an unrelated budget
    # edit on historical stock JSON consumes the old last-key value.
    stock=project/"moving-stock.nwgraph"
    old=stock.read_text(encoding="utf-8")
    assert old.count(key)==1
    stock.write_text(old.replace(key,key+r',\"max_distance\":1',1),encoding="utf-8",newline="\n")
    app=studio.StudioApplication.create(stock)
    try:
        assert app.set_film_budgets("film",geometry={},rendering={}).valid
        app.session.save(stock)
    finally:
        app.close()
    ordinary=compiler.load_graph(stock)
    settings=film.parse_production(ordinary.nodes["film"].params["production"][0])
    assert "projected_surface" not in settings and settings["rendering"]["max_distance"]==1
    assert math.isinf(film.FrameOracle(ordinary,ordinary.nodes["film"]).sample(0,point)[1][0])
