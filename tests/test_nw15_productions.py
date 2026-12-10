"""Two independently playable full timelines, exact editable imports, and sample-bound cues."""
from pathlib import Path
import hashlib
import json
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"tools"),str(ROOT/"tools/nw15")]
import author
import nw03_compiler as compiler
import nw05_export
import nw09_export
import nw13_audio
import nw13_film
import nw13_production
import nw13_scene
import nwp_package


@pytest.mark.parametrize("code",["latchkey","umbra"])
def test_editable_original_native_production_regenerates_and_admits(code):
    files=author.authored(code)
    assert all((ROOT/path).read_bytes()==content.encode() for path,content in files.items())
    p=nw13_production.load_production(ROOT,f"productions/nw15/{code}.production.json")
    assert nw13_production.validate_production(ROOT,p)["ok"]
    graph,(prepared,_,_,scene,_,_)=nw13_production.film_graph(ROOT,p)
    _,dispatch,work=nw13_film.admit_film(graph,compiler._reachable_shader_roots(graph)[0])
    assert dispatch.extent==(1920,1080) and dispatch.groups==(240,135,1)
    assert len(scene.shots)==8 and tuple(scene.cuts)==tuple(s.start_tick for s in scene.shots[1:])
    geometry=json.loads((ROOT/p["geometry"]).read_text())
    assert prepared.stats["nodes"]<=geometry["budget"]["max_nodes"]
    assert work["work_units"]<=work["work_limit"]
    assert 60*author.HZ<=scene.duration_ticks<=120*author.HZ
    assert {s.id for s in scene.shots}=={
        nw13_scene.camera_state(scene,t).shot_id for t in p["fixed_ticks"]}
    assert p["provenance"]["farbrausch_assets_copied"] is False
    assert p["optional_requests"]==["dxr_inline_ray_query"]


@pytest.mark.parametrize("code",["latchkey","umbra"])
def test_shared_export_embeds_full_original_soundtrack_and_the_bound_sample_clock(tmp_path,monkeypatch,code):
    p=nw13_production.load_production(ROOT,f"productions/nw15/{code}.production.json")
    graph,(_,_,_,scene,settings,_)=nw13_production.film_graph(ROOT,p)
    actual=nw13_production.playback_song(ROOT,p,graph=graph)
    decoded=nw13_audio.decode_nwas(actual)
    cue_path=ROOT/f"productions/nw15/{code}.cues.json"
    cue=json.loads(cue_path.read_text())
    assert decoded["version"]==2 and decoded["duration_ticks"]==scene.duration_ticks==cue["duration_samples"]
    assert len(decoded["notes"])==len(cue["notes"])<nw13_audio.MAX_NWAS_EVENTS
    assert {i["waveform"] for i in decoded["instruments"]}>= {"sine","saw","triangle","noise"}
    assert [n["tick"] for n in decoded["notes"]]==[n["sample_48khz"] for n in cue["notes"]]
    assert {n["bus"] for n in cue["notes"]}=={"music","effect"}
    timeline,flashes=nw13_film.film_timing(scene,settings)
    for original in cue["notes"]:
        if original["action_cue"]:
            assert timeline.cue_onsets(original["action_cue"])==(original["sample_48khz"],)
    assert 0 < len(flashes)==1
    # Existing build-only native artifact includes all fixed ticks, cuts, and
    # significant transport/flash positions and caps the proof set at 32.
    fixed={*p["fixed_ticks"], *flashes, *(e["presentation_tick"] for e in timeline.events
                                         if e["kind"] in ("cut","reverse","resume","freeze"))}
    assert len(fixed)<=32
    monkeypatch.setenv("NODEWERK_NW03_TEST_DIGEST","1")
    report=nw05_export.export_graph(ROOT/p["graph"],tmp_path/"portable-export",
         allow_test_payloads=True,settings=nw05_export.ExportSettings(memory_budget=nw05_export.profile_memory_budget(graph),byte_ceiling=None),
         dxc_executable=nw09_export._test_dxc(tmp_path/"dxc-fixture"),audio_song_payload=actual)
    artifact=report.artifacts[nwp_package.COMMON_PROFILE_ID]
    assert artifact.package.audio_song==actual
    assert artifact.manifest["audio"]["song_sha256"]==hashlib.sha256(actual).hexdigest()
    assert artifact.manifest["film_workload"]["raster"]==[1920,1080]
    from film_scene_table import prepared_layout,particle_count_from_blob,particle_groups
    blob=next(p.value for p in artifact.package.parameters if p.type=="film_scene_v1")
    count=particle_count_from_blob(blob)
    size,groups=prepared_layout(len(scene.objects),len(scene.lights),False,particle_count=count)
    assert artifact.manifest["film_workload"]["prepared_scene_bytes"]==size
    assert artifact.manifest["film_workload"]["max_object_frame_initializations"]==len(scene.objects)
    assert next(r for r in artifact.package.resources if r.name=="film_prepared").size_bytes==size
    from film_scene_table import refit_groups
    assert next(s for s in artifact.package.shaders if s.entry_point=="FilmPrepare").shader_id==2
    assert next(s for s in artifact.package.shaders if s.entry_point=="FilmRefit").shader_id==3
    calls=[tuple(o.value for o in op.operands) for op in artifact.package.frame if op.opcode=="frame.dispatch"]
    expected=[(*groups,2),(*refit_groups(len(scene.objects),False),3)]
    if count:
        assert next(s for s in artifact.package.shaders if s.entry_point=="FilmParticles").shader_id==4
        expected.append((*particle_groups(count,False),4))
    else:
        assert not any(s.entry_point=="FilmParticles" for s in artifact.package.shaders)
    assert calls==[*expected,(240,135,1,1)]
    from test_dependency_closure_and_accounting import build_synthetic_pe64
    import evidence
    import nw13_physical_film as handoff
    role=tmp_path/f"qualified-{code}"
    common=role/"arms/common"; common.mkdir(parents=True)
    manifest=nw05_export.optimizer.manifest_bytes(artifact.manifest)
    exe=nw05_export.embed_package(build_synthetic_pe64(["kernel32.dll","d3d12.dll"]),
                                  artifact.package_bytes,manifest)
    snapshots={handoff.PLAYER:exe,"common.nwp":artifact.package_bytes,"link-manifest.json":manifest}
    for name,data in snapshots.items():
        (common/name).write_bytes(data)
    (role/"nodewerk-player.exe").write_bytes(exe)
    hashes={"executable_sha256":hashlib.sha256(exe).hexdigest(),
            "package_sha256":hashlib.sha256(artifact.package_bytes).hexdigest(),
            "manifest_file_sha256":hashlib.sha256(manifest).hexdigest()}
    bound=hashlib.sha256(actual).hexdigest()
    check={**hashes,"manifest_sha256":hashes["manifest_file_sha256"],"link_manifest_sha256":artifact.manifest["manifest_sha256"],
           "song_sha256":bound,"executable":"arms/common/"+handoff.PLAYER,
           "package":"arms/common/common.nwp","manifest":"arms/common/link-manifest.json"}
    handoff.arm_bytes(role,"common",check,bound,[1920,1080],"a"*40,sampled_history=False)
    with pytest.raises(ValueError,match="History disagrees"):
        handoff.arm_bytes(role,"common",check,bound,[1920,1080],"a"*40,sampled_history=True)
    report={"revision":"a"*40,"tree":"b"*40,"render_size":[1920,1080],"arms":{"common":hashes},
            "measured_sources":{"production":{"path":f"productions/nw15/{code}.production.json"},
                                "song":{"nwas_sha256":bound}}}
    (role/"build.json").write_text(json.dumps(report))
    assert evidence.integrity(p,role)[1]["NWAS_sha256"]==bound
    report["measured_sources"]["song"]["nwas_sha256"]="0"*64
    (role/"build.json").write_text(json.dumps(report))
    with pytest.raises(ValueError,match="binding changed"):
        evidence.integrity(p,role)


def test_latchkey_action_clock_freezes_reverses_and_never_replays_scored_world_cues():
    p=nw13_production.load_production(ROOT,"productions/nw15/latchkey.production.json")
    _,(_,_,_,scene,settings,_)=nw13_production.film_graph(ROOT,p)
    timeline, _ = nw13_film.film_timing(scene,settings)
    a,b=[author.tick(t) for t in (39.1,40.4)]
    assert timeline.at(a)["action_tick"]==timeline.at(b)["action_tick"]
    assert nw13_scene.camera_state(scene,a).position!=nw13_scene.camera_state(scene,b).position
    a,b=[author.tick(t) for t in (44.3,45.1)]
    assert timeline.at(a)["action_tick"]>timeline.at(b)["action_tick"]
    assert author.tick(49.9)<timeline.cue_onsets("disruptor")[0]
    assert len(timeline.cue_onsets("arc-onset"))==1
    escape=nw13_scene.object_world_position(scene,"escape_agent",author.tick(33.2))
    left_behind=nw13_scene.object_world_position(scene,"hotel_agent",author.tick(33.2))
    assert escape[2]>0>left_behind[2]
    assert scene.objects["disruptor_prop"].parent=="escape_agent_drawing_arm"


def test_umbra_destructed_rock_is_replaced_by_independent_fragments_along_real_routes():
    p=nw13_production.load_production(ROOT,"productions/nw15/umbra.production.json")
    _,(_,_,_,scene,settings,_)=nw13_production.film_graph(ROOT,p)
    timeline,flashes=nw13_film.film_timing(scene,settings)
    start=timeline.cue_onsets("major-fracture")[0]
    assert flashes==(start,)
    pos=lambda name,t:nw13_scene.object_world_position(scene,name,author.tick(t))
    assert pos("ore_moon_intact",44.38)[0]<5<pos("ore_moon_intact",44.43)[0]
    after=[pos(f"ore_fragment_{i}",47.1) for i in (1,2,3,4)]
    assert len(set(after))==4 and all(x<7 for x,_,_ in after)
    assert pos("silver_gannet_keel",58)[2]>pos("black_kite_fuselage",58)[2]+22


def authoritative_scene(code):
    p=nw13_production.load_production(ROOT,f"productions/nw15/{code}.production.json")
    graph,_=nw13_production.film_graph(ROOT,p)
    oracle=nw13_film.FrameOracle(graph,compiler._reachable_shader_roots(graph)[0])
    return p,oracle


def world_field(oracle,object_id,when,position):
    import nw13_geometry
    obj=next(o for o in oracle.renderer._objects_at(when) if o.object_id==object_id)
    return nw13_geometry.evaluate_node(obj.node,nw13_scene.transform_point(obj.inverse,position))


def actual_point(scene,object_id,tick,local=(0,0,0)):
    return nw13_scene.transform_point(nw13_scene.world_matrix(scene,object_id,tick),local)


def test_latchkey_boot_touches_hinged_mesh_and_score_in_the_same_frame():
    p,oracle=authoritative_scene("latchkey")
    scene=oracle.scene
    onset,=oracle.timing.cue_onsets("door-kick")
    assert onset==author.tick(21.15)
    before=onset-author.HZ//60
    foot="protagonist_right_boot"
    door="hinged_leaf"
    # Actual curved toe face, not an expanded axis-aligned box.
    point=(.01,-.784,-.052-.082*1.67)
    toe=actual_point(scene,foot,onset,point)
    assert abs(world_field(oracle,foot,onset,toe)) < .014
    assert -.020 < world_field(oracle,door,onset,toe) < .014
    yaw=lambda t:scene.objects[door].local_components(t)[1][1]
    assert yaw(before)==0 and abs(yaw(onset))<2
    assert abs(yaw(onset+author.HZ//60))>2


@pytest.mark.parametrize(("code","beam","emitter","emitter_point","launch","impact","effect","receiver"),[
    ("latchkey","corridor_energy_ray","reactor_sidearm",(0,0,-.18),"arc-onset","arc-contact","ion_assembly","hotel_agent"),
    ("latchkey","corridor_energy_ray","disruptor_prop",(0,0,-.158),"disruptor","disruptor-halo","ion_assembly","protagonist_root"),
    ("umbra","pursuit_laser_line","black_kite_magnetoplasma",(0,-.30,.612),"shelf-laser","shelf-contact","molten_impact","impact_shelf"),
    ("umbra","gannet_defense_line","silver_gannet_propulsion",(0,-.23,1.328),"return-laser","basalt-contact","molten_impact","left_ridge"),
    ("umbra","pursuit_laser_line","black_kite_magnetoplasma",(0,-.30,.612),"fracture-laser","major-fracture","molten_impact","ore_moon_intact"),
    ("umbra","gannet_defense_line","silver_gannet_propulsion",(0,-.23,1.328),"debris-spark","shard-contact","molten_impact","ore_fragment_1"),
])
def test_authored_energy_travel_links_muzzle_to_solid_with_one_frame_cue(
    code,beam,emitter,emitter_point,launch,impact,effect,receiver
):
    _p,oracle=authoritative_scene(code)
    timeline=oracle.timing
    launch_sample,=timeline.cue_onsets(launch)
    impact_sample,=timeline.cue_onsets(impact)
    a=timeline.at(launch_sample)["action_tick"]
    b=timeline.at(impact_sample)["action_tick"]
    assert a < b
    muzzle=actual_point(oracle.scene,emitter,a,emitter_point)
    # The step starts on the very next sample. Just after impact the effect
    # lies against the incoming segment and touches the actual target SDF.
    contact=actual_point(oracle.scene,effect,b+2)
    assert abs(world_field(oracle,beam,a+2,muzzle)) < .012
    assert abs(world_field(oracle,beam,b+2,contact)) < .012
    assert abs(world_field(oracle,receiver,b-2,contact)) < .012
    assert impact_sample-launch_sample < author.HZ


@pytest.mark.parametrize("code",["latchkey","umbra"])
def test_native_refinement_compares_different_geometry_at_identical_clock_and_camera(tmp_path,code):
    import evidence
    p,_graph,nwas=evidence.read(code)
    draft,geometry,scene,song=author.settings(code,refined=False)
    final_geometry=json.loads((ROOT/p["geometry"]).read_text())
    final_scene=json.loads((ROOT/p["scene"]).read_text())
    assert geometry!=final_geometry
    assert scene["cameras"]==final_scene["cameras"]
    assert draft["rendering"]==p["rendering"]
    assert draft["transport_script"]==p["transport_script"]
    graph=tmp_path/"study.nwgraph"
    graph.write_text(nw13_film.import_graph(geometry,scene,draft,source_name=str(graph)),encoding="utf-8")
    model=compiler.load_graph(graph)
    _film,dispatch,_work=nw13_film.admit_film(model,compiler._reachable_shader_roots(model)[0])
    assert dispatch.extent==(1920,1080)
    assert nw13_film.compile_film_song(song,model)==nwas
    assert len(evidence.MATCHED[code])>=5


def test_windows_autocrlf_checkout_preserves_exact_native_comparison_recipe_bytes(tmp_path,monkeypatch):
    import evidence
    import subprocess
    from pathlib import PurePosixPath

    primary=tmp_path/"primary"
    primary.mkdir()
    def git(*args,cwd=primary):
        return subprocess.check_output(["git",*args],cwd=cwd)
    git("init","-q")
    git("config","core.autocrlf","true")
    git("config","user.name","Native comparison fixture")
    git("config","user.email","fixture@example.invalid")
    (primary/".gitattributes").write_bytes((ROOT/".gitattributes").read_bytes())
    archive=tmp_path/"published"
    for name in ("author.py","model.py","scores.py","latchkey.py"):
        rel=PurePosixPath("tools/nw15")/name
        target=primary/rel
        target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes((ROOT/rel).read_bytes().replace(b"\n",b"\r\n"))
    git("add",".")
    git("commit","-qm","canonical recipe bytes")
    exact=tmp_path/"windows-like"
    git("worktree","add","--detach",str(exact),"HEAD")
    for name in ("author.py","model.py","scores.py","latchkey.py"):
        rel=PurePosixPath("tools/nw15")/name
        bound=git("show","HEAD:"+str(rel))
        assert b"\r\n" not in bound and (exact/rel).read_bytes()==bound
        member=archive/"source"/rel
        member.parent.mkdir(parents=True,exist_ok=True)
        member.write_bytes(bound)
    monkeypatch.setattr(evidence,"ROOT",exact)
    assert len(evidence.comparator_sources(archive,"latchkey"))==4
    # Still reject a local change; do not normalize either compared input.
    changed=exact/"tools/nw15/author.py"
    changed.write_bytes(changed.read_bytes()+b"\n# untrusted local change\n")
    with pytest.raises(ValueError,match="differs from qualified"):
        evidence.comparator_sources(archive,"latchkey")


@pytest.mark.parametrize("truncated",["video","audio"])
def test_viewing_receipt_rejects_independently_truncated_stream_even_for_full_container(truncated):
    import evidence
    first,second=24,50
    def packets(i,rate,n):
        return [{"stream_index":i,"pts_time":round(j/rate,6),"duration_time":round(1/rate,6)}
                for j in range(n*rate)]
    video=packets(0,first,1 if truncated=="video" else 74)
    audio=packets(1,second,1 if truncated=="audio" else 74)
    with pytest.raises(ValueError,match="overlapping"):
        evidence.viewing_coverage(video+audio,0,1,74)


def test_viewing_receipt_bounds_mkv_fallback_and_rejects_discontinuity():
    import evidence
    # No duration_time fields on either stream; ffprobe's Matroska fallback.
    packets=[{"stream_index":i,"pts_time":j/rate} for i,rate in ((0,30),(1,50)) for j in range(2*rate)]
    found,overlap=evidence.viewing_coverage(packets,0,1,2)
    assert overlap==pytest.approx(2) and found["audio"]["packet_count"]==100
    malformed=[p for p in packets if p["stream_index"]==0 or not .9 < p["pts_time"] < 1.2]
    with pytest.raises(ValueError,match="discontinuous audio"):
        evidence.viewing_coverage(malformed,0,1,2)


@pytest.mark.parametrize("code",["latchkey","umbra"])
def test_native_fixed_tick_set_contains_every_named_visible_cue_within_one_frame(code):
    from model import HZ
    p,oracle=authoritative_scene(code)
    timeline=oracle.timing
    named=p["native_evidence_markers"]
    required=author.EVIDENCE_EVENTS[code]
    assert {m["id"] for m in named}==set(required) and len(named)==len(required)
    for marker in named:
        cue,offset=required[marker["id"]]
        nominal,=timeline.cue_onsets(cue)
        assert marker["cue"]==cue and marker["nominal_sample"]==nominal
        assert marker["presentation_tick"] in p["fixed_ticks"]
        assert 0<abs(offset)<=HZ//60
        assert marker["presentation_tick"]==nominal+offset
        assert marker["action_tick"]==timeline.at(nominal+offset)["action_tick"]
    if code=="umbra":
        by_id={m["id"]:m for m in named}
        intact=by_id["fracture.intact"]["action_tick"]
        active=by_id["fracture.active"]["action_tick"]
        assert actual_point(oracle.scene,"ore_moon_intact",intact)[0]<5
        assert actual_point(oracle.scene,"ore_moon_intact",active)[0]>70
        assert actual_point(oracle.scene,"ore_fragment_1",intact)[0]>70
        assert actual_point(oracle.scene,"ore_fragment_1",active)[0]<5
    else:
        assert all(timeline.at(m["presentation_tick"])["action_tick"]<m["presentation_tick"]
                   for m in named if m["id"].startswith("disruptor"))


@pytest.mark.parametrize(("code","end","song_sha"),[
    ("latchkey","latchkey_end","853ed0f6bd6cf8ccfe61e3eb1fcfedd9c6d7d4d3a29852d917889a889bd1446e"),
    ("umbra","umbra_end","683f412ebfc9f1ffb222475f37f4711099f5ef5076e259c2759b7cdfe87820a5"),
],ids=["latchkey","umbra"])
def test_reauthored_films_keep_existing_native_targets_ending_and_score(code,end,song_sha):
    registry=json.loads((ROOT/"ci/production-targets.v1.json").read_text())
    target=registry["native"][f"nw15.{code}"]
    p=nw13_production.load_production(ROOT,target["manifest"])
    assert p["id"]==f"nw15.{code}"
    assert {"path":"docs/nw15/visual-reauthoring.md","role":"reference-metadata"} in target["additional_inputs"]
    assert hashlib.sha256((ROOT/p["song"]).read_bytes()).hexdigest()==song_sha
    _,(_,_,_,scene,_,_)=nw13_production.film_graph(ROOT,p)
    assert scene.shots[-1].id==end
    assert scene.shots[-1].end_tick==scene.duration_ticks


def test_flight_rail_keeps_authored_ticks_without_pausing_at_interior_waypoints():
    from model import flight_curve,points,tick,track
    # Straight acceleration and an independent lateral apex. The lead craft
    # must continue forwards through its authored waypoint, not ease to rest.
    controls=points((0,(0.,0.,0.)),(3,(1.,0.,3.)),(6,(0.,0.,6.)))
    keys=track("position",flight_curve(controls))["keys"]
    by_tick={row["tick"]:row for row in keys}
    assert [by_tick[tick(t)]["value"] for t,_,_ in controls]==[list(v) for _,v,_ in controls]
    assert all(0<=row["value"][0]<=1 for row in keys)
    assert all(a["value"][2]<b["value"][2] for a,b in zip(keys,keys[1:]))
    waypoint=next(i for i,row in enumerate(keys) if row["tick"]==tick(3))
    previous,at,following=keys[waypoint-1:waypoint+2]
    speed=lambda a,b: (b["value"][2]-a["value"][2])*author.HZ/(b["tick"]-a["tick"])
    assert speed(previous,at)==pytest.approx(speed(at,following),abs=.01)
    assert speed(previous,at)>.9
