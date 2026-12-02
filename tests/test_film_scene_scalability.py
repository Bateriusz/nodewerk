"""Exercise the ordinary production film, not a mask demo or alternative renderer."""
import copy
import json
import struct
from pathlib import Path
import pytest
from test_nw14_native import source,film,ROOT,nwp,export,nw09_export
import film_scene_table as wire
from nw08_editor import emit_graph_text
import nw13_geometry as geometry
import nw13_scene as scenes


def scaled(count,size=(96,64),dense_keys=False):
    _,graph,root=source()
    scene=json.loads(root.params["scene"][0]); settings=json.loads(root.params["production"][0])
    scene["bounds"]={"minimum":[-100000,-100000,-100000],"maximum":[100000,100000,100000]}
    originals=[o for o in scene["objects"] if o["id"]=="character_head"]
    # More than 32 relevant in the same shot, followed by distant partitions.
    # Last stable ID is nearest on the centre line; IDs 63 and 64 coincide.
    objects=[]
    for i in range(count):
        x=0 if i<65 or i==count-1 else (i%32)*200
        y=0 if i<65 or i==count-1 else (i//32)*200
        z=-(i*.02) if i<65 else -10
        if i in (63,64): z=-1.26
        if i==count-1: z=3
        objects.append({"id":f"instance_{i}","geometry":"character_head" if i%2 else "lamp_sphere",
                        "material":"wall","transform":{"position":[x,y,z]}})
    if dense_keys:
        objects[-1]["tracks"]=[{"channel":"transform.position","value_type":"vec3",
            "keys":[{"tick":t,"value":[0,0,3+t*0.0001],"interpolation":"linear"} for t in range(4097)]}]
    scene["objects"]=objects
    for i in range(12):
        scene["lights"].append(dict(scene["lights"][0],id=f"extra{i}"))
    settings["rendering"].update(width=size[0],height=size[1],max_steps=160,max_distance=160,
                                 samples=2,reflection_bounces=2,shadows=False)
    settings["effects"]["bloom"]["radius"]=3
    graph.settings.update(nw05_output_width=str(size[0]),nw05_output_height=str(size[1]))
    root.params["scene"]=[json.dumps(scene)];root.params["production"]=[json.dumps(settings)]
    return graph,root


def branches(blob,origin,ray):
    header=wire.HEADER.unpack_from(blob)
    index=0; result=[]
    while index<header[5]:
        row=wire.BRANCH.unpack_from(blob,header[10]+index*wire.BRANCH.size)
        if geometry.ray_interval(geometry.AABB(row[:3],row[4:7]),origin,ray,0,160) is None:
            index=row[3];continue
        if row[7]!=wire.NONE: result.append(row[7])
        index+=1
    return result


@pytest.mark.parametrize("count",[33,65,1024])
def test_stackless_scene_against_linear_swept_bounds(count):
    graph,root=scaled(count,dense_keys=count==1024)
    (_,recipes,bounds,scene,settings,_),_,model=film.admit_film(graph,root)
    blob=film.packed_scene(scene,recipes,bounds,settings["rendering"]["epsilon"])
    assert wire.validate(blob) and len(blob)==model["scene_table_bytes"]
    assert model["work_units"]<=model["work_limit"]
    assert model["max_object_frame_initializations"]==2*count
    assert (model["prepared_scene_bytes"],tuple(model["prepared_dispatch_groups"]))==wire.prepared_layout_from_blob(blob,True)
    assert model["prepared_dispatch_groups"]==[(max(2*count-1,len(scene.lights))+63)//64,1,2]
    assert model["refit_dispatch_groups"]==list(wire.refit_groups(count,True))
    assert model["max_bvh_refit_leaf_updates"]==2*count
    assert model["max_bvh_refit_branch_visits"]<=2*(2*count-1)*(count-1).bit_length()
    all_bounds=list(film._swept_candidate_bounds(scene,bounds,settings["rendering"]["epsilon"]))
    for origin in ((0,0,6),(200,600,6)):
        direction=(0,0,-1)
        expected=[i for i,(lo,hi) in enumerate(all_bounds) if geometry.ray_interval(geometry.AABB(lo,hi),origin,direction,0,160)]
        assert sorted(branches(blob,origin,direction))==expected
    assert count-1 in branches(blob,(0,0,6),(0,0,-1)) and len(branches(blob,(0,0,6),(0,0,-1)))>=33
    hlsl=film.emit(graph,root,entry_point="Main")
    assert "sharedObjects[OBJECT_COUNT]" not in hlsl
    # Each unique field has one shared evaluator and one specialized marching
    # case, regardless of instance count; normals still sample the same field.
    field_ids=film._field_ids(scene)
    assert len(field_ids)==2
    assert hlsl.count("[noinline] float packedField")==len(field_ids)
    kernel=hlsl.split("[noinline] float marchFieldScalar(",1)[1].split("default:return -1.0;}}",1)[0]
    assert kernel.count("switch(field)")==1
    assert kernel.count("step<TRACE_STEPS && t<=end")==len(field_ids)
    assert kernel.count("if(worldRayDistance(t,scale)>=rayEnd)break;")==len(field_ids)
    assert "objectFieldScalar(" not in kernel
    for i in field_ids.values():
        case=kernel.split(f"case {i}u:{{",1)[1].split("return -1.0;}",1)[0]
        assert f"float d=abs(packedField{i}(p.x,p.y,p.z));" in case
        assert "if(d<=EPS)return t;" in case and "float following=t+d*stepScale;" in case
        assert "if(following<=t)break;" in case
        assert f"case {i}u:return packedField{i}(x,y,z);" in hlsl
    caller=hlsl.split("bool traceObject(",1)[1].split("bool trace(",1)[0]
    assert caller.count("marchFieldScalar(")==1 and "TRACE_STEPS" not in caller
    assert "candidate==hit.distance && i>=hit.objectId" in caller
    assert "if(!(candidate<rayEnd))return false;" in caller
    assert "hit.distance" not in caller.split("float candidate=",1)[0]
    traversal=hlsl.split("bool trace(",1)[1].split("float3 miss(",1)[0]
    assert traversal.count("boundHit(origin,ray,begin,rayEnd,")==2
    assert "boundHit(origin,ray,begin,hit.distance," not in traversal
    assert "objectFieldScalar(pose.fieldId,q.x,q.y,q.z)" in hlsl
    assert "word(sceneObject(index)+4)" not in hlsl
    if count==1024:
        assert not model["cache_frames"] and not model["cache_bvh"]
        assert "#define FILM_CACHE_FRAMES 0" in hlsl
        assert "#define FILM_CACHE_BVH 0" in hlsl
    if count==1024:
        assert wire.HEADER.unpack_from(blob)[6]>=4097
        assert scenes.object_world_position(scene,"instance_1023",950.5)==pytest.approx((0,0,3.09505))
        oracle=film.FrameOracle(graph,root)
        hit=oracle.renderer.trace((0,0,6),(0,0,-1))
        assert hit and hit.object_id=="instance_1023"


def test_real_export_above_full_hd_with_history_and_checked_resource_failures(tmp_path,monkeypatch):
    graph,root=scaled(65,(2560,1440))
    path=tmp_path/"scene.nwgraph";path.write_text(emit_graph_text(graph))
    monkeypatch.setenv("NODEWERK_NW03_TEST_DIGEST","1")
    result=export.export_graph(path,tmp_path/"export",allow_test_payloads=True,
        dxc_executable=nw09_export._test_dxc(tmp_path/"dxc"),
        settings=export.ExportSettings(memory_budget=512*1024**2,byte_ceiling=None))
    artifact=result.artifacts[nwp.COMMON_PROFILE_ID]
    package=nwp.decode_package(artifact.package_bytes)
    blob=next(p.value for p in package.parameters if p.type=="film_scene_v1")
    assert wire.validate(blob) and wire.HEADER.unpack_from(blob)[2]==65
    assert package.history[0].state_bytes==2560*1440*16
    from dataclasses import replace
    size,groups=wire.prepared_layout_from_blob(blob,True)
    prepared=next(r for r in package.resources if r.name==wire.PREPARED_NAME)
    shader=next(s for s in package.shaders if s.entry_point=="FilmPrepare")
    assert prepared.size_bytes==size and groups==(3,1,2) and shader.shader_id==3
    refit=next(s for s in package.shaders if s.entry_point=="FilmRefit")
    assert refit.shader_id==4
    refit_grid=wire.refit_groups_from_blob(blob,True)
    assert refit_grid==(129,1,2)
    particle=next(s for s in package.shaders if s.entry_point=="FilmParticles")
    particle_grid=wire.particle_groups_from_blob(blob,True)
    assert particle.shader_id==5 and particle_grid is not None
    seq=nwp.prepared_scene_commands(groups,shader.shader_id,refit_groups=refit_grid,particle_groups=particle_grid)
    index=tuple(package.frame).index(seq[0])
    assert tuple(package.frame[index:index+8])==seq
    assert package.frame[index+8].opcode=="frame.simulation_step"
    wrong_size=replace(package,resources=tuple(replace(r,size_bytes=size-4) if r==prepared else r for r in package.resources))
    wrong_order=replace(package,frame=tuple(package.frame[:index+3])+tuple(package.frame[index+4:]))
    wrong_groups=replace(package,frame=tuple(package.frame[:index+2])+(
        replace(seq[2],operands=(seq[2].operands[0],seq[2].operands[1],replace(seq[2].operands[2],value=1),seq[2].operands[3])),)+tuple(package.frame[index+3:]))
    missing_refit=replace(package,frame=tuple(package.frame[:index+4])+tuple(package.frame[index+5:]))
    missing_refit_barrier=replace(package,frame=tuple(package.frame[:index+5])+tuple(package.frame[index+6:]))
    wrong_refit_grid=replace(package,frame=tuple(package.frame[:index+4])+(
        replace(seq[4],operands=(replace(seq[4].operands[0],value=128),*seq[4].operands[1:])),)+tuple(package.frame[index+5:]))
    missing_particles=replace(package,frame=tuple(package.frame[:index+6])+tuple(package.frame[index+7:]))
    missing_particle_barrier=replace(package,frame=tuple(package.frame[:index+7])+tuple(package.frame[index+8:]))
    wrong_particle_grid=replace(package,frame=tuple(package.frame[:index+6])+(
        replace(seq[6],operands=(replace(seq[6].operands[0],value=particle_grid[0]+1),*seq[6].operands[1:])),)+tuple(package.frame[index+7:]))
    for malformed in (wrong_size,wrong_order,wrong_groups,missing_refit,missing_refit_barrier,wrong_refit_grid,
                      missing_particles,missing_particle_barrier,wrong_particle_grid):
        assert any(d["code"]=="package_film_prepared_scene" for d in nwp.validate_package_model(malformed))
    assert any(i.opcode=="frame.dispatch" and tuple(a.value for a in i.operands[:3])==(320,180,1) for i in package.frame)
    assert artifact.manifest["film_workload"]["historical_whole_frame_units"]>225_000_000_000
    table=next(r for r in package.resources if r.resource_id==6)
    assert table.format=="DXGI_FORMAT_R32_UINT"
    malformed=replace(package,resources=tuple(
        replace(r,format="DXGI_FORMAT_R8G8B8A8_UNORM") if r==table else r
        for r in package.resources))
    assert any(d["code"]=="package_film_scene_table" for d in nwp.validate_package_model(malformed))
    import shutil,subprocess
    compiler=shutil.which("c++") or shutil.which("g++") or shutil.which("clang++")
    if compiler:
        src=tmp_path/"scene-srv.cpp";exe=tmp_path/"scene-srv"
        src.write_text(
            '#include "nwp_format.h"\n'
            '#include <fstream>\n#include <iterator>\n#include <algorithm>\n'
            'int main(int argc,char**argv){if(argc!=2)return 2;'
            'std::ifstream f(argv[1],std::ios::binary);'
            'std::vector<uint8_t>d(std::istreambuf_iterator<char>(f),{});'
            'nw::package::Package p;std::vector<nw::package::Diagnostic> diag;'
            'if(!nw::package::DecodePackage(d.data(),d.size(),p,diag,true))return 3;'
            'for(auto& r:p.resources)if(r.resource_id==6u)r.format="DXGI_FORMAT_R8G8B8A8_UNORM";'
            'diag.clear();if(nw::package::ValidatePackage(p,diag,true))return 4;'
            'return std::any_of(diag.begin(),diag.end(),[](const auto& x){'
            'return x.code=="package_film_scene_table";})?0:5;}')
        package_path=tmp_path/"scene-srv.nwp";package_path.write_bytes(artifact.package_bytes)
        subprocess.run([compiler,"-std=c++20","-O1","-I"+str(ROOT/"src/package"),str(src),
                        str(ROOT/"src/package/nwp_format.cpp"),"-o",str(exe)],check=True)
        subprocess.run([str(exe),str(package_path)],check=True)
    for name in ("max_surface_bytes","max_pixel_iterations","max_scene_bytes","max_dispatch_samples"):
        options=json.loads(root.params["production"][0]);options["rendering"]["resource_budget"]={name:1}
        root.params["production"]=[json.dumps(options)]
        with pytest.raises(ValueError,match="requires.*available"):film.admit_film(graph,root)
    damaged=bytearray(blob);struct.pack_into("<I",damaged,wire.HEADER.size,0)
    assert not wire.validate(damaged)


def effect_crowd():
    graph,root=scaled(65)
    scene=json.loads(root.params["scene"][0]);settings=json.loads(root.params["production"][0])
    base=settings["particles"].pop("emitter");settings.pop("flash")
    settings["particles"]["emitters"]=[];settings["flashes"]=[]
    for i in range(4):
        cue="spark"+str(i)
        scene["cues"].append({"id":cue,"kind":"flash","policy":"one-shot","tick":800+400*i})
        keys=[{"tick":j*960,"value":[i*.1+j*.001,1.5,2],"interpolation":"linear"} for j in range(32)]
        settings["particles"]["emitters"].append(dict(base,id=f"burst{i}",count=180+i,seed=22+i,
                    lifetime_ticks=120000,origin_track={"keys":keys},active_cue={"cue":cue,"duration_ticks":4000}))
        settings["flashes"].append({"cue":cue,"duration_ticks":4000,"light":f"extra{i}"})
        light=next(l for l in scene["lights"] if l["id"]==f"extra{i}")
        light["position_track"]={"keys":keys}
    shot=scene["cameras"][0]["shots"][0].copy();shot.pop("position_track")
    scene["cameras"][0]["shots"]=[dict(shot,id="shot"+str(k),start_tick=k*24000,end_tick=(k+1)*24000,
                                    position=[k*.05,1.6,5.2],transition="smoothstep",transition_ticks=800) for k in range(12)]
    root.params["scene"]=[json.dumps(scene)];root.params["production"]=[json.dumps(settings)]
    return graph,root


def test_moving_overlapping_effects_shared_storage_freeze_seek_and_last_sprite(tmp_path,monkeypatch):
    import film_effects
    import nw13_particles as particles
    graph,root=effect_crowd()
    (_,recipes,bounds,scene,settings,emitters),dispatch,report=film.admit_film(graph,root)
    oracle=film.FrameOracle(graph,root)
    assert report["peak_particles"]==726
    assert report["max_particle_evaluations"]==2*726
    assert report["max_particle_projection_slots"]==2*726
    assert report["particle_dispatch_groups"]==[12,1,2]
    assert report["particle_prepared_bytes"]==2*wire.particle_bytes(726)
    assert report["max_particle_bin_atomic_ops"]==0
    assert report["max_particle_bin_membership_tests"]==2*12*128*32
    assert report["max_particle_binning_work"]==(
        report["max_particle_eligibility_tests"]+report["max_particle_bin_membership_tests"]+
        report["max_particle_bin_mask_writes"]+report["max_particle_projection_slots"])
    assert report["particle_projection_group_shared_bytes"]==512
    assert report["group_shared_bytes"] < 32768
    assert len(scene.shots)==12
    assert scenes.camera_state(scene,240000+400).position[0]==pytest.approx(.475)
    assert sum(oracle.light_gains(1600).values())==3
    assert sum(oracle.light_gains(2000).values())==4
    assert sum(oracle.light_gains(6000).values())==0
    blob=film.packed_scene(scene,recipes,bounds,settings["rendering"]["epsilon"])
    header=wire.HEADER.unpack_from(blob)
    assert wire.validate(blob) and len(blob)==report["scene_table_bytes"]
    assert header[15]==4 and header[17]==726 and header[21]==12
    assert len({e.origin_track.keys for e in emitters.items})==4
    assert all(len(e.origin_track.keys)==32 and e.lifetime_steps==300 for e in emitters.items)
    assert len(blob)<32*1024
    for i,e in enumerate(emitters.items):
        row=wire.EMITTER.unpack_from(blob,header[14]+i*wire.EMITTER.size)
        velocity=wire.VELOCITY.unpack_from(blob,header[16]+(row[0]+row[1]-1)*wire.VELOCITY.size)
        assert velocity==pytest.approx(particles._spawn(e,e.count-1,0).velocity)
        assert film_effects.active(scene.film_lanes[1][e.id],2000)
        assert not film_effects.active(scene.film_lanes[1][e.id],6000)
        def last(t):
            return particles.film_particles(e,oracle.timing.at(t)["action_tick"]//400)[-1]
        assert last(120000)==last(123600)
        assert last(239600)==last(240400)
    path=tmp_path/"cue-lanes.nwgraph";path.write_text(emit_graph_text(graph))
    monkeypatch.setenv("NODEWERK_NW03_TEST_DIGEST","1")
    out=export.export_graph(path,tmp_path/"out",allow_test_payloads=True,
        dxc_executable=nw09_export._test_dxc(tmp_path/"dxc"))
    package=nwp.decode_package(out.artifacts[nwp.COMMON_PROFILE_ID].package_bytes)
    assert next(p.value for p in package.parameters if p.type=="film_scene_v1")==blob
    for key in ["max_particle_projections","max_particle_coverage_tests","max_particle_binning_tests"]:
        settings["rendering"]["resource_budget"]={key:1};root.params["production"]=[json.dumps(settings)]
        with pytest.raises(ValueError,match="requires.*available"):film.admit_film(graph,root)
    # All-inactive slots still dispatch mask construction.
    inactive_graph,inactive_root=effect_crowd()
    inactive_options=json.loads(inactive_root.params["production"][0])
    inactive_options["rendering"]["resource_budget"]={
        "max_particle_projections":1,"max_particle_coverage_tests":1,
        "max_particle_binning_tests":1}
    inactive_root.params["production"]=[json.dumps(inactive_options)]
    original_read=film_effects.read
    def inactive_read(*args):
        batch,enabled,lights=original_read(*args)
        return batch,{key:() for key in enabled},lights
    monkeypatch.setattr(film_effects,"read",inactive_read)
    with pytest.raises(ValueError,match="particle global binning work: requires .* available 1"):
        film.admit_film(inactive_graph,inactive_root)
    # Structural limits validated *before* any huge host allocation.
    with pytest.raises(particles.ParticleError,match="requires.*available"):
        particles.ParticleHistory(particles.compile_emitter({"id":"huge","count":2**30}),max_memory_bytes=1024)


@pytest.mark.parametrize("code,count",[("latchkey",87),("umbra",113)])
def test_short_nw15_studies_are_reproducible_editable_audible_productions(code,count,tmp_path,monkeypatch):
    import film_fragments as fragments
    import nw08_editor as studio
    import nw13_production as production
    import nw13_audio as audio
    import audio_song
    fragments.write(code,tmp_path)
    for role in ("geometry", "scene", "score", "study"):
        rel=f"fixtures/film-scale/{code}.{role}.json"
        assert (tmp_path/rel).read_bytes()==(ROOT/rel).read_bytes()
    data,_,_,score=fragments.documents(code)
    # The registered delivery derives the exact same editable graph from
    # tracked JSON, not from an untracked worktree path or a reduced raster.
    import nw13_artifact_measure as measurement
    import subprocess
    revision=subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip()
    name,derived,inputs=measurement._derived_graph_source(ROOT,data,revision)
    assert name==data["graph"] and derived==(tmp_path/name).read_bytes()
    assert set(inputs)=={"geometry","scene"}
    assert all(inputs[k]["path"]==data[k] for k in inputs)
    import schema_validator
    schema=json.loads((ROOT/"schemas/nw13-instrument-sequence.v2.json").read_text())
    schema_validator.validate_instance(score,schema)
    import copy
    for kind in ("mixed","empty"):
        amended=copy.deepcopy(score)
        if kind=="mixed":
            amended["tracks"][0]["notes"]=[]
            schema_validator.validate_instance(amended,schema)
            assert audio.compile_sequence(amended).notes==audio.compile_sequence(score).notes
        else:
            amended["tracks"][0].pop("clips")
            with pytest.raises(schema_validator.SchemaValidationError):schema_validator.validate_instance(amended,schema)
            with pytest.raises(audio.AudioError):audio.compile_sequence(amended)
    session=studio.GraphEditorSession.open(tmp_path/data["graph"])
    assert "film" in session.document.nodes
    # Studio uses the ordinary preflight and undoable graph mutation, not
    # a parallel budget model. A failed edit leaves the accepted graph intact.
    from nw08_studio import StudioApplication
    app=StudioApplication.create(tmp_path/data["graph"],allow_test_payloads=True,
        export_settings={"audio_song_path":str(tmp_path/data["song"])})
    current=app.film_budgets("film")
    digest=app.session.semantic_digest
    with pytest.raises(studio.EditorError,match="requires"):
        app.set_film_budgets("film",current["geometry"],{**current["rendering"],"max_scene_bytes":1})
    assert app.session.semantic_digest==digest
    changed={**current["rendering"],"max_scene_bytes":nwp.MAX_BLOB_BYTES}
    assert app.set_film_budgets("film",current["geometry"],changed).valid
    assert app.film_budgets("film")["rendering"]==changed
    original=(tmp_path/data["song"]).read_bytes()
    copy_path=tmp_path/"score-budget-copy.json"
    with pytest.raises(studio.EditorError,match="voice overflow"):
        app.save_audio_score_budget_as(copy_path,{"max_voices":1})
    assert not copy_path.exists()
    score_budget={**app.audio_score_budget(),"max_voices":128}
    app.save_audio_score_budget_as(copy_path,score_budget)
    assert app.export_settings["audio_song_path"]==str(copy_path)
    assert json.loads(copy_path.read_text())["budget"]==score_budget
    assert (tmp_path/data["song"]).read_bytes()==original
    g,(_,_,_,scene,settings,batch)=production.film_graph(tmp_path,data)
    assert len(scene.objects)==count and len(scene.lights)==10 and batch.count>512
    payload=production.playback_song(tmp_path,data,graph=g)
    assert payload[:4]==b"NWAS" and int.from_bytes(payload[4:6],"little")==3
    seq=audio.compile_sequence(score)
    assert len(seq.notes)==134 and len(seq.automation["glass"])==81
    # Direct, exact sample cue onsets; these notes use the same clock as GPU flash.
    timing,_=film.film_timing(scene,settings)
    assert [timing.cue_onsets(f"foil_{i}")[0] for i in range(4)]==[n.tick for n in seq.notes if n.bus=="effect"]
    # Same audio-bearing exporter used by the Windows qualification chain.
    monkeypatch.setenv("NODEWERK_NW03_TEST_DIGEST","1")
    exported=export.export_graph(tmp_path/data["graph"],tmp_path/"out",allow_test_payloads=True,
        dxc_executable=nw09_export._test_dxc(tmp_path/"dxc"),audio_song_payload=payload)
    expected=[(f"foil_{i}",48000+i*4800) for i in range(4)]
    for artifact in exported.artifacts.values():
        sched=artifact.manifest["audio"]["presentation_cues"]
        assert [(c["cue_id"],c["presentation_tick"]) for c in sched["cues"]]==expected
        song=audio_song.decode_song(payload)
        for cue in sched["cues"]:
            note=song["notes"][cue["effect_note_index"]]
            assert (note["bus"],note["tick"])==("effect",cue["presentation_tick"])

    # Legacy and new lanes have the same identity rules. Repeated lights on one
    # cue collapse; coincident distinct cues are not evidence of A/V sync.
    import audio_presentation_cues
    import nw03_compiler
    r=nw03_compiler._reachable_shader_roots(g)[0]
    cfg=json.loads(r.params["production"][0])
    cfg["flash"]=cfg["flashes"].pop(0)
    cfg["flashes"].append(dict(cfg["flash"],light="practical_9"))
    r.params["production"]=[json.dumps(cfg)]
    assert [(c["cue_id"],c["presentation_tick"]) for c in audio_presentation_cues.from_film(g,payload)["cues"]]==expected
    source=json.loads(r.params["scene"][0])
    source["cues"][1]["tick"]=source["cues"][0]["tick"]
    r.params["scene"]=[json.dumps(source)]
    assert audio_presentation_cues.from_film(g,payload) is None



def test_high_index_camera_line_occlusion_and_two_real_reflections(tmp_path):
    import film_readback
    import nw03_compiler
    p=tmp_path/"proof.nwgraph";p.write_text(film_readback.make_graph())
    g=nw03_compiler.load_graph(p);r=nw03_compiler._reachable_shader_roots(g)[0]
    oracle=film.FrameOracle(g,r)
    def pixels():
        return {label:oracle.render_crop(800,(x,y,x+1,y+1)) for label,(x,y) in film_readback.controls().items()}
    native=pixels()
    assert native["two-bounce-red"][0]>1 and native["foreground-green"][1]>.8
    oracle.renderer.reflection_bounces=1
    assert pixels()["two-bounce-red"][0]<.25
    assert pixels()["foreground-green"]==native["foreground-green"]
    # Independent reference proves this History test is not a cache-neutral
    # static image. The same geometry/depth receives a timed flash.
    h=tmp_path/"history-control.nwgraph"
    h.write_text(film_readback.make_graph(96,64,particles=True,history=True))
    g=nw03_compiler.load_graph(h);r=nw03_compiler._reachable_shader_roots(g)[0]
    history=film.FrameOracle(g,r)
    x,y=film_readback.history_pixel(96,64);rect=(x,y,x+1,y+1)
    raw=history.sample(1200,rect)[0];blended=history.render_crop(1200,rect)
    assert max(abs(a-b) for a,b in zip(raw[:3],blended[:3]))>=.03
    assert history.render_crop(2400,rect)==history.sample(2400,rect)[0]


def test_scene_wire_rejects_malformed_forward_links_curves_and_nonfinite_payloads():
    graph,root=effect_crowd()
    (_,recipes,bounds,s,p,_),_,_=film.admit_film(graph,root)
    blob=film.packed_scene(s,recipes,bounds,p["rendering"]["epsilon"]);head=wire.HEADER.unpack_from(blob)
    # Valid addresses alone do not imply complete BVHs, safe hierarchy or finite interpolation.
    for offset,value in [(head[10]+12,1),(head[22]+12,1),(head[11]+16,99),
                         (head[8]+24,0),(head[16],0x7fc00000),(head[7]+72,0)]:
        bad=bytearray(blob);struct.pack_into("<I",bad,offset,value)
        assert not wire.validate(bad)


def test_all_tracks_and_shared_history_clock_beyond_historical_one_hour(tmp_path):
    g,r=scaled(33)
    scene=json.loads(r.params["scene"][0]);p=json.loads(r.params["production"][0])
    dur=48_000*3661;scene["duration_ticks"]=dur;scene["cameras"][0]["shots"][-1]["end_tick"]=dur
    r.params["scene"]=[json.dumps(scene)];(_,recipes,bounds,s,opt,_),_,_=film.admit_film(g,r)
    b=film.packed_scene(s,recipes,bounds,opt["rendering"]["epsilon"]);head=wire.HEADER.unpack_from(b)
    assert wire.validate(b) and wire.SHOT.unpack_from(b,head[20]+wire.SHOT.size)[1]==dur
    assert scenes.camera_state(s,dur-8).shot_id==s.shots[-1].id

def test_sparse_emitter_gpu_schedule_visits_only_active_authored_ids(tmp_path):
    import bisect, shutil, subprocess
    g,r=scaled(33)
    src=json.loads(r.params["scene"][0]);cfg=json.loads(r.params["production"][0])
    base=cfg["particles"].pop("emitter");cfg["particles"]["emitters"]=[];cfg["transport_script"]={}
    for i in range(512):
        cue="lane"+str(i)
        src["cues"].append({"id":cue,"kind":"flash","policy":"one-shot","tick":100+i*128})
        cfg["particles"]["emitters"].append(dict(base,id=cue,count=1,active_cue={"cue":cue,"duration_ticks":32}))
    r.params["scene"]=[json.dumps(src)];r.params["production"]=[json.dumps(cfg)]
    (_,recipes,bounds,scene,opt,_),_,rep=film.admit_film(g,r)
    assert rep["emitter_schedule_mode"]=="indexed"
    tiles=rep["max_scene_passes"]*rep["dispatch_groups"][0]*rep["dispatch_groups"][1]
    assert rep["max_emitter_schedule_tests"]==tiles*(11+1+1) < tiles*512
    blob=film.packed_scene(scene,recipes,bounds,opt["rendering"]["epsilon"]);assert wire.validate(blob)
    h=wire.HEADER.unpack_from(blob);rows=list(wire.ACTIVITY.iter_unpack(blob[h[26]:h[28]]))
    ids=[v for v, in struct.iter_unpack("<I",blob[h[28]:])]
    def active(t):
        stamp,first,n=rows[bisect.bisect_right(rows,t,key=lambda r:r[0])-1]
        return ids[first:first+n]
    assert all(active(100+i*128)==[i] and active(132+i*128)==[] for i in range(512))
    # Exercise the independent native decoder against the index itself.
    bad=[]
    for offset,value in ((h[28],513),(h[28],1),(h[26],1),(h[26]+24,133),
                         (h[26]+12*(len(rows)-1),rows[-1][0]+1)):
        invalid=bytearray(blob);struct.pack_into("<I",invalid,offset,value);bad.append(invalid)
        assert not wire.validate(invalid)
    # Deleting the final empty sentinel leaves a structurally valid full
    # layout but would keep the previous lane playing until the end of time.
    missing=bytearray(blob[:h[28]-12]+blob[h[28]:])
    struct.pack_into("<II",missing,108,h[27]-1,h[28]-12)
    assert not wire.validate(missing);bad.append(missing)
    if shutil.which("c++"):
        cpp=tmp_path/"scene-codec.cpp"
        cpp.write_text('#include "package/film_scene_wire.h"\n#include <fstream>\n#include <iterator>\nint main(int argc,char**v){std::ifstream f(v[1],std::ios::binary);std::vector<uint8_t>d(std::istreambuf_iterator<char>(f),{});return nw::package::filmwire::Valid(d)?0:1;}')
        exe=tmp_path/"decode";subprocess.run(["c++","-std=c++20","-I"+str(ROOT/"src"),str(cpp),"-o",str(exe)],check=True)
        for raw,code in ((blob,0),*((invalid,1) for invalid in bad)):
            path=tmp_path/"scene.bin";path.write_bytes(raw);assert subprocess.run([str(exe),str(path)]).returncode==code
    # Not enough room for expanded lists: don't silently accept a full scan
    # as if it had the sparse cost. Report its real eligibility bound.
    cfg["rendering"]["resource_budget"]={"max_scene_bytes":len(blob)-4,"max_emitter_schedule_tests":rep["max_emitter_schedule_tests"]}
    r.params["production"]=[json.dumps(cfg)]
    with pytest.raises(ValueError,match="emitter schedule lookups: requires .* available"):film.admit_film(g,r)

def test_transition_camera_and_history_charge_adjacent_key_searches():
    g,r=scaled(33);src=json.loads(r.params["scene"][0])
    shots=src["cameras"][0]["shots"]
    assert len(shots)==2
    for shot in shots:
        for name,pos in (("position","position"),("target","target")):
            shot[name+"_track"]={"channel":"transform."+name,"value_type":"vec3","keys":[
                {"tick":i*900,"value":shot[pos],"interpolation":"linear"} for i in range(257)]}
    shots[1].update(transition="smoothstep",transition_ticks=800)
    r.params["scene"]=[json.dumps(src)];_,_,report=film.admit_film(g,r)
    # One shot lookup, then two 257-key tracks on both sides of the blend.
    assert report["camera_lookup_iterations"]==1+4*(2+9)
    assert report["history_lookup_iterations"]>=2*report["camera_lookup_iterations"]+1
    shots[1]["transition"]="cut";r.params["scene"]=[json.dumps(src)]
    _,_,cut=film.admit_film(g,r);assert cut["camera_lookup_iterations"]==1+2*(2+9)


def test_group_cache_policy_is_optional_and_accounts_for_storage():
    import film_resources as resources
    p=resources.group_cache_plan(1,17,2,96,24,12)
    assert p["cache_frames"] and p["cache_bvh"] and p["cache_camera"]
    assert p["direct_lights"] and p["cache_lights"]
    assert p["particle_chunk"]==64
    assert p["group_shared_bytes"]==100*20+64+17*128+33*32+2*48
    assert p["group_shared_bytes"]<=resources.GROUP_CACHE_TARGET
    large=resources.group_cache_plan(3,1024,14,1000,1024,65)
    assert not large["cache_frames"] and not large["cache_bvh"]
    assert not large["direct_lights"] and not large["cache_lights"]
    assert large["group_shared_bytes"]<=resources.GROUP_CACHE_TARGET
    assert large["particle_chunk"]==64
    sparse=resources.group_cache_plan(1,17,2,96,10000,1)
    assert not sparse["cache_frames"]
    # Optional caches cannot turn an otherwise valid halo into a rejection.
    halo=resources.group_cache_plan(15,17,2,96,24,12)
    assert halo["group_shared_bytes"]==38*38*20
    assert not halo["cache_frames"] and not halo["cache_camera"]



def test_refit_layout_python_cpp_parity_and_dispatch_spill(tmp_path):
    """Check sizing independently from the full NFS1 codec, including >65535 branches."""
    import shutil
    import subprocess

    def layout_blob(count, lights, *, skew=False):
        rows=[]
        def build(first,n):
            i=len(rows)
            rows.append(None)
            leaf=first if n==1 else wire.NONE
            if n>1:
                split=1 if skew else n//2
                build(first,split)
                build(first+split,n-split)
            rows[i]=wire.BRANCH.pack(0,0,0,len(rows),1,1,1,leaf)
        build(0,count)
        # Layout-only header and tree span. Full codec tests independently
        # validate the other NFS1 sections, fields, topology and indices.
        header=[0]*30
        header[2]=count;header[5]=len(rows);header[10]=wire.HEADER.size
        header[13]=lights
        return wire.HEADER.pack(*header)+b"".join(rows)

    compiler=shutil.which("c++")
    exe=tmp_path/"refit-layout"
    if compiler:
        src=tmp_path/"refit-layout.cpp"
        src.write_text(
            '#include "package/film_scene_wire.h"\n'
            '#include <fstream>\n#include <iterator>\n#include <iostream>\n'
            'int main(int argc,char**argv){if(argc!=4)return 2;'
            'std::ifstream f(argv[1],std::ios::binary);'
            'std::vector<uint8_t>d(std::istreambuf_iterator<char>(f),{});'
            'auto p=nw::package::filmwire::Prepared(d,argv[2][0]==\'1\',argv[3][0]==\'1\');'
            'std::cout<<p.bytes<<" "<<p.groups_x<<" "<<p.states<<" "<<p.refit_x<<" "<<p.refit_y;}'
        )
        subprocess.run([compiler,"-std=c++20","-O2","-I"+str(ROOT/"src"),
                        str(src),"-o",str(exe)],check=True)

    path=tmp_path/"layout.bin"
    for count in (1,2,17,32,33,65,70,1024,32768,32769,41000):
        for lights in (0,2,130):
            blob=layout_blob(count,lights)
            path.write_bytes(blob)
            for history in (False,True):
                states=2 if history else 1
                for refit in (False,True):
                    size,grid=wire.prepared_layout_from_blob(blob,history,refit=refit)
                    lanes=2*count-1 if refit else count
                    expected_stride=64+96*count+32*lights
                    if refit:
                        expected_stride+=32*(2*count-1)+16*((4*count+15)//16)
                    assert size==expected_stride*states
                    assert grid==((max(1,lanes,lights)+63)//64,1,states)
                    refit_grid=wire.refit_groups_from_blob(blob,history) if refit else (0,0,states)
                    if refit:
                        assert refit_grid[0]*refit_grid[1]>=2*count-1
                        assert 1<=refit_grid[0]<=65535 and 1<=refit_grid[1]<=65535
                        assert refit_grid[2]==states
                        if count==32769:assert refit_grid==(65535,2,states)
                    if compiler:
                        values=tuple(map(int,subprocess.check_output(
                            [str(exe),str(path),str(int(history)),str(int(refit))],text=True).split()))
                        assert values==(size,grid[0],states,refit_grid[0],refit_grid[1])

    # The refit schedule depends on the compiler's balanced binary topology;
    # reject a skewed tree or truncated tree, not a large authored count.
    for blob in (layout_blob(8,2,skew=True),layout_blob(17,2)[:-1]):
        with pytest.raises(ValueError):
            wire.prepared_layout_from_blob(blob,True)
        path.write_bytes(blob)
        if compiler:
            assert subprocess.check_output([str(exe),str(path),"1","1"],text=True)=="0 0 0 0 0"


def test_particle_bin_membership_and_independent_layout(tmp_path):
    """No false negatives, lost high bits, cross-emitter leakage or stale blocks."""
    import math,random,shutil,subprocess
    rng=random.Random(75)
    def bin_index(v,extent):
        # Same inclusive clamped intervals, independent arbitrary precision
        # masks for the complete 64-ID chunk. Exact disc tests are the oracle.
        return min(31,int(max(0,min(extent,v))*32/extent))
    for width,height in ((17,9),(1920,1080),(2561,1441)):
        discs=[(rng.uniform(-width,width*2),rng.uniform(-height,height*2),
                rng.choice((.6,8,64,max(width,height)*2))) for _ in range(134)]
        discs[31]=(width/2,height/2,.6)
        discs[32]=(width/2,height/2,1.0)
        discs[63]=(width/2,height/2,2.0)
        discs[64]=(width/2,height/2,3.0)
        discs[-1]=(width/2,height/2,4.0)
        for live in (set(range(len(discs))),set(range(65,132)),{133},set()):
            masks=[[[0]*32 for _ in range(2)] for _ in range((len(discs)+63)//64)]
            for i,(x,y,r) in enumerate(discs):
                if i not in live:continue
                for axis,(c,extent) in enumerate(((x,width),(y,height))):
                    low=max(0,bin_index(c-r,extent)-1)
                    high=min(31,bin_index(c+r,extent)+1)
                    for b in range(low,high+1):masks[i//64][axis][b]|=1<<(i%64)
            # Independent mask writer: one lane gathers 32 packed ranges
            # per axis/bin/half. Include inactive and padded final lanes.
            for block in range(len(masks)):
                intervals=[(32,32) for _ in range(64)]
                for lane in range(64):
                    i=block*64+lane
                    if i>=len(discs) or i not in live:continue
                    x,y,r=discs[i]
                    intervals[lane]=tuple(max(0,bin_index(c-r,extent)-1)|
                                          (min(31,bin_index(c+r,extent)+1)<<6)
                                          for c,extent in ((x,width),(y,height)))
                gathered=[[0]*32 for _ in range(2)]
                for word_index in range(128):
                    axis=word_index>>6
                    b=(word_index>>1)&31
                    half=word_index&1
                    mask=0
                    for bit in range(32):
                        span=intervals[half*32+bit][axis]
                        if (span&63)<=b<=(span>>6):mask|=1<<bit
                    gathered[axis][b]|=mask<<(32*half)
                assert gathered==masks[block]
            tiles=[(-3,-3),(width-8,height-8),(width//2-3,height//2-3)]
            tiles += [(rng.randrange(-3,width),rng.randrange(-3,height)) for _ in range(80)]
            for x,y in tiles:
                lo=(x-1,y-1);hi=(x+15,y+15) # includes a 3-pixel bloom halo
                for first,end in ((0,65),(65,132),(132,133),(133,134)):
                    actual=set()
                    for block in range(first//64,(end-1)//64+1):
                        axes=[]
                        for axis,extent in enumerate((width,height)):
                            m=0
                            for b in range(bin_index(lo[axis],extent),bin_index(hi[axis],extent)+1):
                                m|=masks[block][axis][b]
                            axes.append(m)
                        for half in (0,1):
                            base=block*64+half*32
                            if end<=base or first>=base+32:
                                valid=0
                            else:
                                lo_bit=max(first,base)-base
                                hi_bit=min(end,base+32)-base
                                valid=(0xffffffff>>(32-hi_bit))&((0xffffffff<<lo_bit)&0xffffffff)
                            word=((axes[0]&axes[1])>>(half*32))&valid
                            for bit in range(32):
                                if word&(1<<bit):actual.add(base+bit)
                    expected={i for i in live if first<=i<end and
                              discs[i][0]+discs[i][2]>=lo[0] and discs[i][1]+discs[i][2]>=lo[1] and
                              discs[i][0]-discs[i][2]<=hi[0] and discs[i][1]-discs[i][2]<=hi[1]}
                    assert expected<=actual<=live
                    assert all(first<=i<end for i in actual)
                    if not live:assert not actual
    g,r=effect_crowd()
    (_,recipes,bounds,scene,opt,_),_,report=film.admit_film(g,r)
    blob=film.packed_scene(scene,recipes,bounds,opt["rendering"]["epsilon"])
    assert wire.particle_count_from_blob(blob)==726
    assert wire.particle_groups_from_blob(blob,True)==(12,1,2)
    old_size,groups=wire.prepared_layout_from_blob(blob,True,particles=False)
    new_size,new_groups=wire.prepared_layout_from_blob(blob,True)
    assert new_size-old_size==2*(16*726+512*12) and groups==new_groups
    assert new_size==report["prepared_scene_bytes"]
    h=wire.HEADER.unpack_from(blob)
    bad=[]
    for offset,value in ((h[14],1),(h[14]+wire.EMITTER.size,0),
                         (h[14]+4,0),(68,h[17]+1)):
        damaged=bytearray(blob);struct.pack_into("<I",damaged,offset,value)
        with pytest.raises(ValueError):wire.particle_count_from_blob(damaged)
        bad.append(damaged)
    if shutil.which("c++"):
        src=tmp_path/"particles-layout.cpp";exe=tmp_path/"particles-layout"
        src.write_text(
            '#include "package/film_scene_wire.h"\n'
            '#include <fstream>\n#include <iterator>\n#include <iostream>\n'
            'int main(int argc,char**argv){if(argc!=2)return 2;'
            'std::ifstream f(argv[1],std::ios::binary);'
            'std::vector<uint8_t>d(std::istreambuf_iterator<char>(f),{});'
            'auto p=nw::package::filmwire::Prepared(d,true,true,true);'
            'std::cout<<p.bytes<<" "<<p.particle_x;}')
        subprocess.run(["c++","-std=c++20","-O2","-I"+str(ROOT/"src"),str(src),"-o",str(exe)],check=True)
        for data,expected in [(blob,f"{new_size} 12"),*((d,"0 0") for d in bad)]:
            p=tmp_path/"particles.bin";p.write_bytes(data)
            assert subprocess.check_output([str(exe),str(p)],text=True)==expected


def test_particle_readback_controls_exercise_gate_order_depth_and_last_id(tmp_path):
    import film_readback
    import nw03_compiler
    p=tmp_path/"particles.nwgraph";p.write_text(film_readback.make_graph(256,144,particles=True,particle_halo=1))
    g=nw03_compiler.load_graph(p);r=nw03_compiler._reachable_shader_roots(g)[0]
    oracle=film.FrameOracle(g,r)
    controls=film_readback.controls(256,144,particles=True)
    def pixel(label,t):
        x,y=controls[label];return oracle.render_crop(t,(x,y,x+1,y+1))
    assert pixel("red-bin",800)[0]>.7
    assert pixel("green-bin",800)[1]>.7
    assert pixel("green-bin",0)[1]<.2 and pixel("green-bin",1600)[1]<.2
    assert pixel("final-sprite",800)[2]>.7
    assert pixel("two-bounce-red",800)[0]>1
    overlap=pixel("overlap-right",800)
    assert overlap[0]>.1 and overlap[1]>.1


@pytest.mark.parametrize("code", ["latchkey", "umbra"])
def test_hero_detail_studies_matched_controls(code, tmp_path):
    """Actual authored solids, matched cameras, and real CPU visibility checks."""
    import math
    import nw03_compiler as compiler
    import nw08_editor as studio
    import nw13_production as production
    import nw13_audio as audio

    def read(stem, role):
        return json.loads((ROOT / f"fixtures/film-scale/{stem}.{role}.json").read_text(encoding="utf-8"))

    stem = "detail-" + code
    manifest, geom, src, score = (read(stem, k) for k in ("study", "geometry", "scene", "score"))
    previous = read(code, "geometry")
    old_scene = read(code, "scene")
    offset = 24 if code == "latchkey" else 48
    period = 192000
    assert manifest["id"] == "detail." + code
    assert src["duration_ticks"] == score["duration_ticks"] == 2 * period
    assert manifest["rendering"]["width"] == 1920
    assert manifest["rendering"]["height"] == 1080
    assert manifest["rendering"]["samples"] == 2
    assert manifest["rendering"]["reflection_bounces"] == 1
    assert manifest["rendering"]["shadows"]
    assert manifest["fixed_ticks"][:4] == [24000, 72000, 120000, 168000]
    assert manifest["fixed_ticks"][4:] == [v + period for v in manifest["fixed_ticks"][:4]]

    def index(node):
        result = {node["id"]: node}
        for child in node.get("children", ()):
            result.update(index(child))
        return result

    defs = index(geom["root"])
    old_defs = index(previous["root"])
    controls = [o for o in src["objects"] if o["id"].startswith("control_")
                and not o["id"].endswith("_backdrop")]
    detailed = [o for o in src["objects"] if o["id"].startswith("detail_")
                and not o["id"].endswith("_backdrop")]
    original = {o["id"]: o for o in old_scene["objects"]}
    for o in controls:
        old = original[o["id"].removeprefix("control_")]
        assert o["geometry"] == old["geometry"]
        assert o["material"] == old["material"]
        assert o["transform"] == old["transform"]
        assert defs[o["geometry"]] == old_defs[old["geometry"]]

    def leaves(node):
        return sum(leaves(c) for c in node.get("children", ())) if node.get("children") else 1

    def primitive_definitions(objects):
        return sum(leaves(defs[g]) for g in {o["geometry"] for o in objects})

    # These are fixture regressions, not engine admission ceilings.
    assert len(detailed) > 32
    assert primitive_definitions(detailed) > 10 * primitive_definitions(controls)
    assert len({o["geometry"] for o in detailed}) > 32
    assert len({o["material"] for o in detailed}) > 6

    shots = src["cameras"][0]["shots"]
    assert len(shots) == 4
    def relative(p):
        return (p[0] - offset, p[1], p[2])

    for before, after in zip(shots[:2], shots[2:], strict=True):
        assert after["start_tick"] - before["start_tick"] == period
        assert after["end_tick"] - before["end_tick"] == period
        assert before["projection"] == after["projection"]
        assert before["up"] == after["up"]
        for key in ("position", "target"):
            assert relative(after[key]) == pytest.approx(before[key])
        for a,b in zip(before["position_track"]["keys"], after["position_track"]["keys"], strict=True):
            assert b["tick"] - a["tick"] == period
            assert b["interpolation"] == a["interpolation"]
            assert relative(b["value"]) == pytest.approx(a["value"])

    controls_lights = [l for l in src["lights"] if l["id"].startswith("control_")]
    detailed_lights = [l for l in src["lights"] if l["id"].startswith("detail_")]
    for a,b in zip(controls_lights, detailed_lights, strict=True):
        assert relative(b["position"]) == pytest.approx(a["position"])
        assert {k:v for k,v in a.items() if k not in ("id","position")} == {
            k:v for k,v in b.items() if k not in ("id","position")}
        # The local ray and light reaches are much smaller than the cell separation.
        assert offset > 2 * max(a["range"], manifest["rendering"]["max_distance"])

    graph_path = tmp_path / "hero.nwgraph"
    graph_path.write_text(film.import_graph(geom, src, manifest, source_name=manifest["graph"]),
                          encoding="utf-8", newline="\n")
    session = studio.GraphEditorSession.open(graph_path)
    assert "film" in session.document.nodes
    graph = compiler.load_graph(graph_path)
    root = compiler._reachable_shader_roots(graph)[0]
    (_, _, _, scene, settings, _), dispatch, workload = film.admit_film(graph, root)
    assert dispatch.extent == (1920,1080)
    assert workload["work_units"] <= workload["work_limit"]
    seq = audio.compile_sequence(score)
    assert len(seq.notes) == 268
    assert len(seq.automation["glass"]) == 161
    # Compile through the ordinary audio encoder, including timeline mapping.
    payload = production.playback_song(ROOT, manifest, graph=graph)
    assert payload[:4] == b"NWAS" and int.from_bytes(payload[4:6], "little") == 3

    # Independent actual renderer, native-coordinate rays, not a count of
    # declarations or copies. Cover the two principal views. The deliberately
    # coarse grid is sufficient to prove several distinct parts are visible;
    # exact native image comparisons/crops remain a separate physical gate.
    oracle = film.FrameOracle(graph, root)
    renderer = oracle.renderer
    def unit(v):
        length = math.sqrt(sum(x*x for x in v))
        return tuple(x/length for x in v)
    def cross(a,b):
        return (a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0])

    def visible(t):
        camera = scenes.camera_state(scene,t)
        forward = camera.forward
        right = unit(cross(forward, camera.up))
        up = unit(cross(right,forward))
        lens = math.tan(math.radians(camera.fov_degrees)/2)
        renderer.presentation_tick = renderer.action_tick = t
        hits = set()
        for fy in (-.70,-.47,-.24,0,.24,.47,.70):
            for fx in (-.70,-.47,-.24,0,.24,.47,.70):
                ray = unit(tuple(forward[i]+lens*(fx*camera.aspect*right[i]+fy*up[i])
                                 for i in range(3)))
                hit = renderer.trace(camera.position, ray, max_distance=camera.far)
                if hit and not hit.object_id.endswith("_backdrop"):
                    hits.add(hit.object_id)
        return hits

    before = visible(24000) | visible(120000)
    after = visible(24000+period) | visible(120000+period)
    assert before and all(name.startswith("control_") for name in before)
    assert after and all(name.startswith("detail_") for name in after)
    assert len(after) > len(before)
    assert len(after) >= 8


def test_pixel_probe_preserves_native_trace_and_records_actual_cpu_hits(tmp_path,monkeypatch):
    import film_pixel_probe as probe
    import nw03_compiler as compiler
    import film_readback
    small=tmp_path/"stateless.nwgraph"
    small.write_text(film_readback.make_graph(96,64),encoding="utf-8",newline="\n")
    graph=compiler.load_graph(small)
    root=compiler._reachable_shader_roots(graph)[0]
    original=film.emit(graph,root,entry_point="Main")
    modified=probe.instrument(original,48,32,1)
    assert "traceObject(ObjectFrame" in modified
    assert "void FilmPrepare(" in modified and "void FilmRefit(" in modified
    assert "int2(48,32)+int2(int(p%3u)-1,int(p/3u)-1)" in modified
    assert "outputImage.Store4" in modified
    assert "int2 corner=int2(group.xy)" not in modified
    multi=probe.instrument(original,48,32,1,extra_pixels=[(10,12)])
    assert "pixel.y<18u*RAY_SAMPLES" in multi
    assert "case 1u:center=int2(10,12);break;" in multi
    assert "p=p%9u;" in multi
    with pytest.raises(ValueError,match="duplicate diagnostic center"):
        probe.instrument(original,48,32,1,extra_pixels=[(48,32)])
    assert film.emit(graph,root,entry_point="Main")==original
    with pytest.raises(ValueError,match="anchor"):
        probe.instrument(original.replace("float projection=dot(ray,forward);","float projection=0;"),48,32,1)
    # Use the real imported hero scene, not a separately coded ray tracer.
    stem=ROOT/"fixtures/film-scale/detail-umbra"
    docs=[json.loads(stem.with_suffix("."+k+".json").read_text(encoding="utf-8")) for k in ("geometry","scene","study")]
    graph_path=tmp_path/"hero.nwgraph"
    graph_path.write_text(film.import_graph(*docs,source_name=docs[-1]["graph"]),encoding="utf-8",newline="\n")
    graph=compiler.load_graph(graph_path)
    oracle=film.FrameOracle(graph,compiler._reachable_shader_roots(graph)[0])
    row=probe.cpu_probe(oracle,192000,1443,543)["rows"][0]
    assert row["final_rgba"]==pytest.approx([.3377409577,.2813851237,.2414066643,1],abs=2e-6)
    hits=[e["hit"]["object_id"] for e in row["events"] if e["kind"]=="primary"]
    assert hits==["detail_right_radiator_heat_sink","detail_right_radiator_base"]
    assert any(e["kind"]=="reflection" for e in row["events"])
    assert any(e["kind"]=="shadow" for e in row["events"])
    # The observed radiator divergence was reproduced by changing only
    # the independent renderer's order to Common BVH preorder. The
    # reference tie key now stays the authored ID under both permutations.
    def leaves(node):
        payload=node[2]
        if isinstance(payload,int):
            yield payload
        else:
            for child in payload:
                yield from leaves(child)
    order=list(leaves(oracle.scene.film_tree))
    original=oracle.renderer._objects_at
    rect=(1443,543,1444,544)
    expected=oracle.render_crop(192000,rect)
    assert expected==row["final_rgba"]
    for indices in (order,list(reversed(range(len(order))))):
        with monkeypatch.context() as m:
            m.setattr(oracle.renderer,"_objects_at",lambda tick:[original(tick)[i] for i in indices])
            assert oracle.render_crop(192000,rect)==expected


def test_pixel_probe_decode_and_exact_capture_diagnostics(tmp_path):
    import film_pixel_probe as probe
    import nw13_artifact_measure as measure
    width,height=32,4
    slots=len(probe.FIELDS)+2
    raw=b"".join(struct.pack("<4f",float(i),0,0,1) for i in range(width*height))
    path=tmp_path/"probe.rgba32f"
    path.write_bytes(raw)
    rows=probe.decode_strip(path,width,height,2,["key"],7,2,0)
    assert rows[1]["pixel"]==[7,2] and rows[1]["sample"]==1
    with pytest.raises(ValueError,match="outside native raster"):
        probe.decode_strip(path,width,height,2,["key"],7,5,0)
    assert rows[1]["fields"]["reflection_light:key"]==[float(width+slots-1),0,0]
    multi=probe.decode_strip(path,width,height,2,["key"],7,2,0,extra_pixels=[(5,1)])
    assert len(multi)==4
    assert multi[2]["center"]==multi[2]["pixel"]==[5,1]
    assert multi[2]["sample"]==0 and multi[2]["fields"]["ray"]==[float(2*width),0,0]
    with pytest.raises(ValueError,match="does not fit"):
        probe.decode_strip(path,width,height,2,["key"],7,2,0,extra_pixels=[(5,1),(3,2)])
    other=tmp_path/"other.rgba32f"
    data=bytearray(raw)
    struct.pack_into("<f",data,16*3+4,-0.0)
    struct.pack_into("<f",data,16*(width+5),float(width+5)+.5)
    other.write_bytes(data)
    diff=measure._capture_difference(path,other,(width,height))
    assert diff["different_pixels"]==2
    assert diff["different_float_words"]==2
    assert diff["pixel_bounds_inclusive"]==[3,0,5,1]
    assert diff["max_abs"]==.5
    assert diff["largest"][0]["pixel"]==[5,1]
    assert measure._capture_difference(path,path,(width,height))["different_pixels"]==0


def test_stable_hit_order_cpu_and_native_shader_controls(tmp_path,monkeypatch):
    import film_readback
    import nw03_compiler as compiler
    path=tmp_path/"tie.nwgraph"
    path.write_text(film_readback.make_tie_graph(),encoding="utf-8",newline="\n")
    graph=compiler.load_graph(path)
    root=compiler._reachable_shader_roots(graph)[0]
    oracle=film.FrameOracle(graph,root)
    renderer=oracle.renderer
    assert list(oracle.scene.objects)==["first","second"]
    assert film._field_ids(oracle.scene)=={"sheet":0}
    original=renderer._objects_at
    ray=(1.,0.,0.)
    # Positive same-face hit with nonuniform object scales; t=0 tangent
    # hit on the shared surface. The actual field evaluations are unchanged.
    for origin in ((-2.,0.,0.),(0.,1.,0.)):
        first=renderer.trace(origin,ray)
        assert first and first.object_id=="first" and first.material=="red"
        other=renderer.trace(origin,ray,ignore="first")
        assert other and other.object_id=="second" and other.material=="green"
        assert first.distance==other.distance
        if origin[0]==0.:
            assert first.distance==0.
        assert renderer.trace(origin,ray,max_distance=first.distance) is None
        with monkeypatch.context() as m:
            m.setattr(renderer,"_objects_at",lambda tick:list(reversed(original(tick))))
            assert renderer.trace(origin,ray)==first
    hlsl=film.emit(graph,root,entry_point="Main")
    injected=film_readback.hit_order_source(hlsl)
    assert "void FilmPrepare(" in injected and "void FilmRefit(" in injected
    assert "traceObject(a,0u,origin,ray,0,rayEnd,chosen)" in injected
    assert "traceObject(b,1u,origin,ray,0,rayEnd,chosen)" in injected
    assert "onlyA.distance==onlyB.distance" in injected
    assert "materialAt(chosen.objectId).emission" in injected
    assert "0x3dcdaec5u" in injected and "0x3d4dd5d7u" in injected
    assert film.emit(graph,root,entry_point="Main")==hlsl


def test_binary32_tie_witness_is_order_independent_without_local_best_clipping():
    # Independent numeric counterexample, including both standard binary32
    # division and reciprocal/multiply. The hosted shader proof exercises
    # the real emitted march, not this small independent arithmetic model.
    def f32(v):
        return struct.unpack("<f",struct.pack("<f",v))[0]
    def word(v):
        return struct.unpack("<I",struct.pack("<f",v))[0]
    def value(v):
        return struct.unpack("<f",struct.pack("<I",v))[0]
    distance,scale,t=(value(v) for v in (0x3f001850,0x3dcdaec5,0x3d4dd5d7))
    assert f32((f32(scale*scale))**.5)==scale
    assert f32(scale*f32(1/scale))==1.
    assert value(word(f32(distance*scale))+1)==t
    assert f32(t/scale)==f32(t*f32(1/scale))==distance
    for convert in (lambda t,s:f32(t/s),lambda t,s:f32(t*f32(1/s))):
        for candidates in (((0,t,scale),(1,distance,1.)),((0,0.,2.),(1,0.,1.))):
            def select(order,old=False,flush=False):
                best=(2.,0xffffffff)
                for index,local,s in order:
                    if old:
                        end=f32(best[0]*s)
                        if best[1]!=0xffffffff:
                            end=value(word(end)+1)
                        if flush and end<value(0x00800000):
                            end=0.
                        if not local<end:
                            continue
                    d=convert(local,s)
                    if d<2. and (d,index)<best:
                        best=(d,index)
                return best
            expected=(convert(candidates[0][1],candidates[0][2]),0)
            assert select(candidates)==select(reversed(candidates))==expected
            assert select(candidates,old=True,flush=True)[1]==0
            assert select(reversed(candidates),old=True,flush=True)[1]==1


def _material_mask_control(tmp_path, *, history=False):
    import nw03_compiler
    import nw13_film
    from nw15.model import World, box, camera
    world = World("Mask witness", 1)
    first = world.material("filtered", (.9, .1, .1), specular=0)
    second = world.material("opaque", (.05, .6, .05), specular=0)
    world.add("surface", first, box(1,1,1))
    world.add("background", second, box(1,1,.1), (0,0,3))
    world.shots.append(camera("proof",0,1,(0,0,-5),(0,0,0)))
    world.materials[0]["surface_mask"] = {
        "sources":[{"center":[0,0,1], "strength":1, "core":.125,
                    "motion":{"amplitude":[0,0,4], "period_ticks":48000, "phase_turns":0}}],
        "mode":"linear", "scale":1, "bias":0, "window":[.8,1.0], "edge_width":.035,
        "edge_tint":[.1,.2,1.0],
    }
    geometry, scene = world.documents()
    production = {"rendering":{"width":48,"height":27,"work_profile":"production-v1",
                              "samples":1,"max_steps":120,"max_distance":16,
                              "shadows":True,"reflection_bounces":1,"epsilon":.001,
                              "miss_radiance":[.01,.01,.01]}}
    if history:
        production["effects"]={"temporal_feedback":{"weight":.3,"depth_tolerance":.04}}
        production["transport_script"]={"freeze_at":10_000,"resume_at":16_000,
                                        "reverse_at":20_000,"forward_at":24_000}
    path=tmp_path/"proof.nwgraph"
    path.write_text(nw13_film.import_graph(geometry,scene,production,source_name=str(path)),encoding="utf-8")
    graph=nw03_compiler.load_graph(path)
    return path,graph,graph.nodes["film"]


def test_surface_mask_continues_between_surfaces_and_other_objects(tmp_path):
    import json
    import nw13_film
    _, graph, root = _material_mask_control(tmp_path)
    oracle=nw13_film.FrameOracle(graph,root)
    renderer=oracle.renderer
    assert renderer.action_tick == 0
    hit=renderer.trace((0,0,-5),(0,0,1))
    assert hit.object_id=="surface" and hit.position[2]==pytest.approx(1,abs=.002)
    rgb=renderer.shade(hit,(0,0,1))
    assert rgb[2]>rgb[0]  # The mask paints its upper edge blue, not red.
    assert not renderer.trace((0,0,-5),(0,0,1),max_distance=5)
    renderer.action_tick=12000
    hit=renderer.trace((0,0,-5),(0,0,1))
    assert hit.object_id=="background" and hit.position[2]==pytest.approx(2.9,abs=.002)
    renderer.action_tick=48000
    assert renderer.trace((0,0,-5),(0,0,1)).object_id=="surface"
    _,_,usage=nw13_film.admit_film(graph,root)
    token=json.loads(root.params["scene"][0])
    token["materials"][0].pop("surface_mask")
    root.params["scene"]=[json.dumps(token)]
    _,_,unmasked_usage=nw13_film.admit_film(graph,root)
    assert usage["work_units"]>unmasked_usage["work_units"]


def test_surface_mask_wrapping_applies_binary32_before_accepting_in_cpu_oracle(tmp_path):
    import json
    import nw13_film
    _,graph,root=_material_mask_control(tmp_path)
    token=json.loads(root.params["scene"][0])
    mask=token["materials"][0]["surface_mask"]
    mask.update(sources=[{"center":[0,0,-1],"core":1,"strength":1/64}],
                mode="repeat", bias=524288, window=[.010,.020], edge_width=0)
    root.params["scene"]=[json.dumps(token)]
    masked=nw13_film.FrameOracle(graph,root)
    # A Python binary64 calculation would admit the near surface well
    # inside the window. DXIL float addition rounds this sum before frac().
    assert .010 < (524288+1/64)%1 < .020
    hit=masked.renderer.trace((0,0,-5),(0,0,1))
    assert hit.object_id=="background"
    # Changing the ordinary editable bias restores the same surface.
    mask["bias"]=0
    root.params["scene"]=[json.dumps(token)]
    actual=nw13_film.FrameOracle(graph,root)
    assert actual.renderer.trace((0,0,-5),(0,0,1)).object_id=="surface"


def test_surface_mask_continues_when_quarter_epsilon_is_below_an_ulp(tmp_path):
    import json
    import film_surface_mask
    import nw13_film
    _,graph,root=_material_mask_control(tmp_path)
    production=json.loads(root.params["production"][0])
    production["rendering"]["max_distance"]=16100
    root.params["production"]=[json.dumps(production)]
    oracle=nw13_film.FrameOracle(graph,root)
    assert film_surface_mask._f32(15999+.001*.25)==15999
    exact=film_surface_mask.continue_band(15999.,.001*.25)
    assert exact==15999.0009765625
    moving=oracle.renderer.trace((0,0,-16000),(0,0,1))
    assert moving.object_id=="surface" and moving.position[2]==pytest.approx(1,abs=.002)
    assert not oracle.renderer.trace((0,0,-16000),(0,0,1),max_distance=16000.5)


@pytest.mark.parametrize("strength,scale,bias,mode,window,accepted", [
    (0,1,-1e-40,"repeat",[.90,1],False),
    (-2**-126,.5,0,"repeat",[.90,1],False),
    (0,1,-1e-8,"repeat",[.90,1],True),
    (0,1,-.1,"repeat",[.90,1],True),
    (0,1,.9,"repeat",[.90,1],True),
    (0,1,.1,"repeat",[.90,1],False),
    (0,1,-.125,"sine",[-.73,-.69],True),
    (0,1,.875,"sine",[-.73,-.69],True),
])
def test_surface_mask_wrap_and_ftz_match_generated_dxil(tmp_path,strength,scale,bias,mode,window,accepted):
    from dataclasses import replace
    import json
    import re
    import subprocess
    import os
    import shutil
    import film_surface_mask
    import nw03_compiler
    import nw13_film
    _,graph,root=_material_mask_control(tmp_path)
    token=json.loads(root.params["scene"][0])
    mask=token["materials"][0]["surface_mask"]
    mask.update(sources=[{"center":[0,0,-1],"core":1,"strength":strength}], mode=mode,
                scale=scale,bias=bias,window=window,edge_width=0)
    root.params["scene"]=[json.dumps(token)]
    oracle=nw13_film.FrameOracle(graph,root)
    assert oracle.renderer.trace((0,0,-5),(0,0,1)).object_id==("surface" if accepted else "background")
    if dxc := shutil.which("dxc"):
        (shader,),issues=nw03_compiler.lower_to_fused_hlsl(graph)
        assert not issues and "maskWrap(f)" in shader.hlsl and "r=v-lo" in shader.hlsl
        out=tmp_path/"repeat-ftz.dxil"
        result=nw03_compiler.compile_generated_shader(shader,out,dxc_executable=dxc,
                                                        allow_unpinned_dxc=os.name!="nt")
        assert result["blob"]==out.read_bytes()
        _,_,_,scene,_,_=nw13_film.read_film(graph,root)
        functions=film_surface_mask.emit(scene,nw13_film._literal)
        # Invoke the exact same generated material function at the source's
        # center and verify what genuine cs_6_0 actually stores, rather than
        # treating successful shader compilation as evidence of the result.
        proof=tmp_path/"repeat-witness.dxil"
        hlsl=functions+"""
RWBuffer<float4> Witness : register(u0);
[numthreads(1,1,1)] void WitnessMain(){
    Witness[0]=sampleFilmSurfaceMask(0u,float3(0,0,-1),0u);
}
"""
        nw03_compiler.compile_generated_shader(replace(shader,entry_point="WitnessMain",hlsl=hlsl),proof,
                                                dxc_executable=dxc,allow_unpinned_dxc=os.name!="nt")
        ir=subprocess.run([dxc,"-dumpbin",str(proof)],check=True,capture_output=True,
                          encoding="utf-8",timeout=30).stdout
        store,=re.findall(r"call void @dx\.op\.bufferStore\.f32\([^\n]*float ([^,]+), i8 15\)",ir)
        wanted="0.000000e+00" if accepted else "-1.000000e+00"
        if store!=wanted:
            # DXC can retain the finite-coordinate guard even when its
            # operands are constant. Resolve just this displayed SSA result,
            # not any unknown arithmetic or conditional coverage in the IR.
            cond,yes,no=re.search(r"^  "+re.escape(store)+r" = select i1 (%\d+), float ([^,]+), float ([^\n]+)$",
                                  ir,re.MULTILINE).groups()
            head,tail=re.search(r"^  "+re.escape(cond)+r" = and i1 (%\d+), (%\d+)$",ir,re.MULTILINE).groups()
            for pred in (head,tail):
                value,=re.search(r"^  "+re.escape(pred)+r" = call i1 @dx\.op\.isSpecialFloat\.f32\(i32 10, float ([^\)]+)\)",
                                 ir,re.MULTILINE).groups()
                assert value in {"0.000000e+00","-1.000000e+00"}
            assert (yes,no)==(wanted,"-1.000000e+00")


@pytest.mark.parametrize("kind", ["core","window","period","tint","overflow"])
def test_surface_mask_rejects_bad_float32_contract(tmp_path, kind):
    import json
    import nw13_film
    _,graph,root=_material_mask_control(tmp_path)
    token=json.loads(root.params["scene"][0])
    mask=token["materials"][0]["surface_mask"]
    if kind=="core":
        mask["sources"][0]["core"]=0
    elif kind=="window":
        mask["window"]=[.8,.80000000001]
    elif kind=="period":
        mask["sources"][0]["motion"]["period_ticks"]=True
    elif kind=="tint":
        mask["edge_tint"][0]=float("nan")
    else:
        mask["scale"]=10**6
        mask["sources"][0]["strength"]=10**6
    root.params["scene"]=[json.dumps(token)]
    with pytest.raises(ValueError,match="surface_mask"):
        nw13_film.admit_film(graph,root)


def test_surface_mask_uses_normal_export_shader_and_guide_paths(tmp_path):
    from copy import deepcopy
    import json
    import os
    import shutil
    import sys
    import nw03_compiler
    import nw13_film

    path,graph,root=_material_mask_control(tmp_path)
    shaders, notes=nw03_compiler.lower_to_fused_hlsl(graph)
    assert not notes
    source=shaders[0].hlsl
    assert "#define FILM_SURFACE_MASKS 1" in source
    assert "marchMaskedField" in source and "sampleFilmSurfaceMask" in source
    # Vendor RGB and guides have no status channel. Exercise both actual
    # supported Full HD mode preparations as well as direct lowering.
    import nw17_reconstruction
    full=deepcopy(graph)
    product=json.loads(full.nodes["film"].params["production"][0])
    product["rendering"].update(width=1920,height=1080)
    full.nodes["film"].params["production"]=[json.dumps(product)]
    full.settings.update(nw05_output_width="1920",nw05_output_height="1080")
    for mode in ("dlss-quality","dlaa"):
        with pytest.raises(ValueError,match="cannot preserve masked film ray diagnostics"):
            nw17_reconstruction.prepare(full,mode)
    for lower in (nw13_film.emit_guides,nw13_film.emit_reconstruction):
        with pytest.raises(ValueError,match="cannot preserve masked film ray diagnostics"):
            lower(graph,root,entry_point="Main",width=48,height=27)
    # Compile on standard Linux/Windows hosts wherever actual DXC is installed.
    # This never substitutes fabricated bytecode or asserts native execution.
    if dxc := shutil.which("dxc"):
        import subprocess
        dest=tmp_path/"normal.dxil"
        result=nw03_compiler.compile_generated_shader(shaders[0],dest,dxc_executable=dxc,
                                                        allow_unpinned_dxc=os.name!="nt")
        assert result["blob"]==dest.read_bytes()
        meta=nw13_film.compile_inline_ray_payload(graph,tmp_path/"ray",dxc,allow_unpinned_dxc=os.name!="nt")
        assert meta["bounds_count"]==2
        cli=Path(nw03_compiler.__file__).with_name("nodewerkc.py")
        nwp=tmp_path/"proof.nwp"
        flags=["--allow-unpinned-dxc"] if os.name!="nt" else []
        subprocess.run([sys.executable,str(cli),"compile-package",str(path),str(nwp),
                        "--dxc",dxc,*flags],check=True,capture_output=True,timeout=120)
        subprocess.run([sys.executable,str(cli),"inspect",str(nwp),"--allow-dev"],
                       check=True,capture_output=True,timeout=30)


def _mask_cache_option(graph,value):
    root=graph.nodes["film"]
    settings=json.loads(root.params["production"][0])
    settings["rendering"]["prepare_mask_centers"]=value
    root.params["production"]=[json.dumps(settings)]
    return root


def test_mask_center_cache_changes_only_when_opted_in_and_preloads_before_tracing(tmp_path):
    import film_surface_mask as mask_math
    from nw13_film import FrameOracle, admit_film, emit, packed_scene
    _,original,root=_material_mask_control(tmp_path)
    _,_,legacy_report=admit_film(original,root)
    legacy_source=emit(original,root,entry_point="Main")
    graph=copy.deepcopy(original)
    disabled=_mask_cache_option(graph,False)
    assert emit(graph,disabled,entry_point="Main")==legacy_source
    enabled=_mask_cache_option(graph,True)
    hlsl=emit(graph,enabled,entry_point="Main")
    (__,recipes,bounds,scene,settings,___),dispatch,usage=admit_film(graph,enabled)
    mask=scene.materials["filtered"].surface_mask
    assert mask is not None
    original_data=admit_film(original,root)[0]
    assert packed_scene(scene,recipes,bounds,settings["rendering"]["epsilon"])==packed_scene(
        original_data[3],original_data[1],original_data[2],original_data[4]["rendering"]["epsilon"])
    assert scene.film_motion_cache=={mask.sources[0]:0}
    assert usage["film_mask_center_slots"]==1 and usage["film_mask_center_group_bytes"]==16
    assert usage["group_shared_bytes"]==legacy_report["group_shared_bytes"]+16
    assert usage["film_mask_center_setup_work_per_group"]==1*(64+45+4)+2*64
    assert mask_math.contact_work(mask,scene.film_motion_cache)==mask.operations-39
    assert "cachedFilmMaskCenters" not in legacy_source
    assert "groupshared uint4 cachedFilmMaskCenters[1];" in hlsl
    assert hlsl.count("maskMovingCenter(")==2 # declaration plus one evaluated initializer
    assert "if(lane==0u%(GROUP_X*GROUP_Y))cachedFilmMaskCenters[0u]=uint4(asuint(" in hlsl
    assert "center0=maskFlush3(asfloat(cachedFilmMaskCenters[0u].xyz))" in hlsl
    assert "center0=asfloat(cachedFilmMaskCenters[0u].xyz)" in hlsl # interval proof
    start=hlsl.index("void Main(")
    assert (hlsl.index("action=preparedScene.Load(stateBase+56)",start)
            <hlsl.index("prepareFilmMaskCenters(lane,action);",start)
            <hlsl.index("GroupMemoryBarrierWithGroupSync();",start)
            <hlsl.index("value=scenePixel(",start))
    a,b=FrameOracle(original,root),FrameOracle(graph,enabled)
    cropped=lambda o,t:o.sample(t,(23,12,25,15))[:2]
    already=[cropped(a,t) for t in (0,12_000,36_000)]
    assert len({tuple(frame) for frame,_ in already})>=2 # actual visible motion
    assert [cropped(b,t) for t in (0,12_000,36_000)]==already
    assert [cropped(b,t) for t in (36_000,0,12_000)]==[already[i] for i in (2,0,1)]


def test_mask_center_cache_fails_closed_for_wrong_profile_type_and_budget(tmp_path):
    import nw13_film
    _,g,r=_material_mask_control(tmp_path)
    for malformed in (1,"true",[],None):
        _mask_cache_option(g,malformed)
        with pytest.raises(ValueError,match="requires a boolean"):
            nw13_film.admit_film(g,r)
    _mask_cache_option(g,True)
    source=json.loads(r.params["scene"][0])
    usage=nw13_film.admit_film(g,r)[2]
    baseline=json.loads(r.params["production"][0])
    config=copy.deepcopy(baseline)
    config["rendering"]["resource_budget"]={"max_pixel_iterations":usage["work_units"]-1}
    r.params["production"]=[json.dumps(config)]
    with pytest.raises(ValueError,match=f"requires {usage['work_units']}"):
        nw13_film.admit_film(g,r)
    config=copy.deepcopy(baseline)
    config["rendering"]["work_profile"]="inspection-v1"
    r.params["production"]=[json.dumps(config)]
    with pytest.raises(ValueError,match="production-v1 when enabled"):
        nw13_film.admit_film(g,r)
    r.params["production"]=[json.dumps(baseline)]
    del source["materials"][0]["surface_mask"]
    r.params["scene"]=[json.dumps(source)]
    hs=nw13_film.emit(g,r,entry_point="Main")
    assert "cachedFilmMaskCenters" not in hs
    assert "film_mask_center_slots" not in nw13_film.admit_film(g,r)[2]
    _mask_cache_option(g,False)
    assert hs==nw13_film.emit(g,r,entry_point="Main")


def test_mask_center_cache_actual_common_and_inline_compilation_when_dxc_available(tmp_path):
    import hashlib
    import os
    import shutil
    import subprocess
    import nw03_compiler
    import nw13_film
    dxc=shutil.which("dxc")
    if not dxc:
        return # Native runtime is not invoked by this portable contract.
    _,g,r=_material_mask_control(tmp_path)
    _mask_cache_option(g,True)
    shaders,notes=nw03_compiler.lower_to_fused_hlsl(g)
    assert not notes and len(shaders)==1
    assert "prepareFilmMaskCenters(lane,action);" in shaders[0].hlsl
    dev=os.name!="nt"
    out=tmp_path/"common.dxil"
    result=nw03_compiler.compile_generated_shader(shaders[0],out,dxc_executable=dxc,allow_unpinned_dxc=dev)
    assert result["blob"]==out.read_bytes()
    meta=nw13_film.compile_inline_ray_payload(g,tmp_path/"inline",dxc,allow_unpinned_dxc=dev)
    assert meta["bounds_count"]==2
    assert meta["film_workload"]["film_mask_center_slots"]==1
    native=tmp_path/"inline"/"film_inline_ray.dxil"
    assert meta["inline_shader_sha256"]=="sha256:"+hashlib.sha256(native.read_bytes()).hexdigest()
    assert native.read_bytes()!=out.read_bytes()
    for path in (out,native):
        ir=subprocess.run([dxc,"-dumpbin",str(path)],check=True,
                          capture_output=True,text=True,encoding="utf-8",timeout=30).stdout.splitlines()
        writes=[i for i,line in enumerate(ir) if "cachedFilmMaskCenters" in line and "store i32" in line]
        reads=[i for i,line in enumerate(ir) if "cachedFilmMaskCenters" in line and "load i32" in line]
        init=[i for i,line in enumerate(ir) if "maskTimedSin" in line and "call" in line]
        barrier=next(i for i,line in enumerate(ir) if "call void @dx.op.barrier(" in line)
        assert len(writes)>=3 and reads and len(init)==1
        assert init[0]<min(writes)<=max(writes)<barrier<min(reads)


def test_mask_center_cache_covers_lanes_past_first_wave_and_real_lds_limit(tmp_path):
    import nw03_compiler
    import nw13_film
    from nw15.model import World,box,camera
    scene=World("Many disjoint motion phases",1)
    for i in range(17):
        xyz=[i*80,0,0]
        material=scene.material(f"surface_{i}",(1,1,1))
        scene.materials[-1]["surface_mask"]={
            "sources":[{"center":[xyz[0],j*.25,0],"strength":1,"core":.125,
                        "motion":{"amplitude":[0,0,j*.125],"period_ticks":48000+i,
                                  "phase_turns":j*.125}} for j in range(1,5)],
            "mode":"linear","scale":1,"bias":0,"window":[0,1],"edge_width":.035,
            "edge_tint":[0,0,0],
        }
        scene.add(f"object_{i}",material,box(1,1,1),xyz)
    scene.shots.append(camera("proof",0,1,(0,0,-5),(0,0,0)))
    geom,description=scene.documents()
    description["bounds"]["maximum"][0]=1500
    production={"rendering":{"width":48,"height":27,"work_profile":"production-v1",
        "samples":1,"max_steps":120,"max_distance":16,"shadows":False,
        "reflection_bounces":0,"epsilon":.001,"miss_radiance":[.01,.01,.01]}}
    path=tmp_path/"many-phases.nwgraph"
    path.write_text(nw13_film.import_graph(geom,description,production,source_name=str(path)),encoding="utf-8")
    graph=nw03_compiler.load_graph(path)
    root=_mask_cache_option(graph,True)
    _,_,usage=nw13_film.admit_film(graph,root)
    assert usage["film_mask_center_slots"]==68 and usage["film_mask_center_group_bytes"]==1088
    shader=nw13_film.emit(graph,root,entry_point="Main")
    lo=shader.index("void prepareFilmMaskCenters")
    hi=shader.index("float filmMaskDistance",lo)
    initialization=shader[lo:hi]
    for index in range(68):
        assert initialization.count(f"if(lane=={index}u%(GROUP_X*GROUP_Y))cachedFilmMaskCenters[{index}u]=")==1
    assert initialization.count("maskMovingCenter(")==68
    config=json.loads(root.params["production"][0])
    config["effects"]={"bloom":{"radius":16,"threshold":.7,"intensity":.3}}
    config["rendering"]["prepare_mask_centers"]=False
    root.params["production"]=[json.dumps(config)]
    assert nw13_film.admit_film(graph,root)[2]["group_shared_bytes"]==32000
    config["rendering"]["prepare_mask_centers"]=True
    root.params["production"]=[json.dumps(config)]
    with pytest.raises(ValueError,match=r"group shared bytes: requires 33088, available 32768"):
        nw13_film.admit_film(graph,root)


def test_mask_center_cache_history_uses_each_prepared_action_tick(tmp_path):
    import nw13_film
    _,original,root=_material_mask_control(tmp_path,history=True)
    enabled=copy.deepcopy(original)
    opted=_mask_cache_option(enabled,True)
    hlsl=nw13_film.emit(enabled,opted,entry_point="Main")
    assert "#define FILM_CAPTURE_DEPTH 1" in hlsl
    assert "t=predecessorTick(t)" in hlsl and "Store2(base+52,uint2(t,action))" in hlsl
    assert "uint stateBase=preparedBase(t), action=preparedScene.Load(stateBase+56);" in hlsl
    assert hlsl.count("prepareFilmMaskCenters(lane,action);")==1
    main=hlsl.index("void Main(")
    barrier=hlsl.index("GroupMemoryBarrierWithGroupSync();",main)
    # No lane can skip setup on a partial edge tile: even a lane writing no
    # output can own a mask slot and pass the barrier before pixel bounds.
    assert "return" not in hlsl[main:barrier]
    assert barrier<hlsl.index("if (all(pixelCoord>=0)",main)
    a,b=nw13_film.FrameOracle(original,root),nw13_film.FrameOracle(enabled,opted)
    assert a.feedback and b.feedback
    for tick,action in [(8_000,8_000),(12_000,10_000),(17_000,11_000),(22_000,12_000),(26_000,12_000)]:
        assert b.timing.at(tick)["action_tick"]==action
        assert a.render_crop(tick,(23,12,25,15))==b.render_crop(tick,(23,12,25,15))
