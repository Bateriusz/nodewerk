"""The complete public NW-19 editable production, not a smaller test shader."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools"))
sys.path.insert(0,str(ROOT/"tools"/"ci"))
import audio_song
import nw03_compiler
import nw13_audio
import nw13_film
import nw13_physical_film
import nw13_production
import operator_catalog
import production_targets
from nw19.author import BASE, authored
from nw19.clock import DURATION, END_BEAT, at_beat


def test_cube_exact_editable_artifact_inputs_and_entire_cue_clock():
    outputs=authored()
    assert all((ROOT/name).read_bytes()==value.encode() for name,value in outputs.items())
    doc=nw13_production.load_production(ROOT,BASE+".production.json")
    evidence=nw13_production.validate_production(ROOT,doc)
    assert evidence["ok"],evidence["diagnostics"]
    assert evidence["film_workload"]["raster"]==[1920,1080]
    assert evidence["film_workload"]["peak_lights"]==2 and evidence["film_workload"]["title_layers"]==8
    assert evidence["film_workload"]["work_units"]<evidence["film_workload"]["work_limit"]
    ledger=json.loads(outputs[BASE+".cues.json"])
    assert ledger["fixed_evidence_ticks"]==doc["fixed_ticks"] and len(doc["fixed_ticks"])<=32
    assert ledger["duration_ticks"]==DURATION and ledger["duration_beats"]==END_BEAT
    graph=nw03_compiler.load_graph(ROOT/doc["graph"])
    oracle=nw13_film.FrameOracle(graph,graph.nodes["film"])
    assert oracle.scene.duration_ticks==DURATION==ledger["visual"][-1]["end_tick"]
    assert [s.id for s in oracle.scene.shots]==[row["id"] for row in ledger["visual"]]
    for i,(ref,shot) in enumerate(zip(ledger["visual"],oracle.scene.shots,strict=True)):
        start,mid,end=(ref[key] for key in ("start_tick","sample_tick","end_tick"))
        assert (start,end)==(shot.start_tick,shot.end_tick) and start<=mid<end
        for tick in (start,mid,end-1):
            gates=oracle.light_gains(tick)
            assert {k for k,g in gates.items() if g}=={f"{shot.id}_key",f"{shot.id}_fill"}
            assert oracle.timing.at(tick)["action_tick"]==tick
        if i:
            assert start==oracle.scene.shots[i-1].end_tick
    assert max(oracle.light_gains(DURATION).values())==0
    actual=nw13_film.native_proof_ticks(doc["fixed_ticks"],oracle.timing,oracle.onsets)
    assert len(actual)==32 and set(oracle.scene.cuts)<=set(actual)
    assert set(oracle.onsets)<=set(actual) and set(ledger["fixed_evidence_ticks"])<=set(actual)
    assert {at_beat(32)-1,at_beat(10),at_beat(304),at_beat(492),at_beat(500),DURATION}<=set(actual)
    with pytest.raises(ValueError,match="after cuts, retimes and light onsets; got 33"):
        nw13_film.native_proof_ticks([*doc["fixed_ticks"],1],oracle.timing,oracle.onsets)
    assert doc["provenance"]["artistic_license"]=="CC-BY-SA-3.0"
    assert not doc["provenance"]["farbrausch_assets_copied"]
    exact_reference=json.loads((ROOT/"docs/nw19/fr-062_party.inventory.v1.json").read_text(encoding="utf-8"))
    node_catalogue={node["id"]:node["catalogue"] for page in exact_reference["pages"] for node in page["shown"]}
    for mapping in doc["mappings"]:
        assert {node_catalogue[ref] for ref in mapping["reachable_dependencies"]}==set(mapping["catalog_entries"])
    assert operator_catalog.verify_catalog(ROOT)["ok"]


def test_cube_reference_driven_camera_lattice_and_cave_controls_are_authored():
    import math
    doc=nw13_production.load_production(ROOT,BASE+".production.json")
    graph,(_,_,_,scene,settings,_)=nw13_production.film_graph(ROOT,doc)
    frames=json.loads((ROOT/"docs/nw19/kb-reference-preview.v1.json").read_text(encoding="utf-8"))
    assert frames["observed_preview_range_seconds"]==[0,214] and frames["frames_inspected"]==108
    assert len({item["encoded_sha256"] for item in frames["preview_sheets"]})==13
    entry=scene.shots[0]
    assert math.dist(entry.position_track.value_at(0),entry.target_track.value_at(0)) > 2*math.dist(
        entry.position_track.value_at(at_beat(22)), entry.target_track.value_at(at_beat(22)))
    front=scene.objects["approach_hoop_00"]
    later=scene.objects["lattice_a_hoop_00"]
    assert front.geometry==later.geometry=="cube_back_hoop"
    arrival=front.tracks["transform.position"]
    assert arrival.value_at(0)[1] < arrival.value_at(at_beat(17))[1]-10
    cave=scene.lights["cavern_key"]
    assert cave.position_track.value_at(at_beat(224)) != cave.position_track.value_at(at_beat(278))
    assert settings["effects"]["bloom"]["radius"]==3 and settings["rendering"]["width"]==1920
    assert graph.nodes["cavern_web_11"].operator_id=="nw.geom.subtract"
    roll=scene.objects["orbit_hoop_00"].tracks["transform.rotation"]
    assert roll.value_at(at_beat(440))[2]-roll.value_at(at_beat(408))[2]>120
    assert scene.lights["orbit_key"].position_track.value_at(at_beat(408))!=scene.lights["orbit_key"].position_track.value_at(at_beat(440))
    from nw19.coverage import report
    path=ROOT/"docs/nw19/production-coverage.v1.json"
    traced=report(path.parent)
    assert json.loads(path.read_text(encoding="utf-8"))==traced
    rows=[record for group in traced["groups"] for record in group["record_ids"]]
    assert len(rows)==len(set(rows))==traced["reached_records"]==395
    assert len(traced["runtime_text_links"])==8
    assert set(traced["runtime_text_links"]["p15/s057"]["reference_writers_by_document"])=={"party"}


def test_cube_tilt_authored_camera_carrier_and_optional_atmosphere_match_source_witnesses():
    import math
    import nw13_scene

    doc=nw13_production.load_production(ROOT,BASE+".production.json")
    graph,(_,_,_,scene,settings,_)=nw13_production.film_graph(ROOT,doc)
    oracle=nw13_film.FrameOracle(graph,graph.nodes["film"])
    renderer=oracle.renderer
    audit=json.loads((ROOT/"docs/nw19/fidelity-semantics.v1.json").read_bytes())["tilt_source_audit"]
    # The source mathematical witnesses are decoded from WZ4, not derived
    # from these authoring data or from the Nodewerk first-hit query.
    objects={name for name in scene.objects if name.startswith("tilt_")}
    assert objects=={"tilt_web_00","tilt_web_01","tilt_web_02"}
    assert settings["rendering"]["prepare_mask_centers"] is True
    shot=next(row for row in scene.shots if row.id=="tilt")
    assert (shot.start_tick,shot.end_tick)==(at_beat(64),at_beat(96))
    atmosphere,=settings["effects"]["shot_atmosphere"]
    assert atmosphere["shot"]=="tilt" and atmosphere["transfer"]=="direct-linear"
    assert atmosphere["fog"]["near"]==pytest.approx(3.9850001335)
    assert atmosphere["fog"]["miss"]=="saturated"
    assert atmosphere["colored_bloom"]["highlight"]==pytest.approx([167/255]*3)
    assert atmosphere["colored_bloom"]["tint"]==[0,1,1]
    for beat,source in zip((72,80,88),audit["witnesses"],strict=True):
        tick=at_beat(beat)
        renderer.action_tick=oracle.timing.at(tick)["action_tick"]
        renderer.presentation_tick=tick
        camera=nw13_scene.camera_state(scene,tick,action_tick=renderer.action_tick)
        expected_eye=source["camera_eye"]
        assert camera.position==pytest.approx((-expected_eye[0],expected_eye[1],288+expected_eye[2]))
        forward=tuple(x/math.hypot(*camera.forward) for x in camera.forward)
        near=tuple(x+camera.near*d for x,d in zip(camera.position,forward,strict=True))
        hit=renderer.trace(near,forward,max_distance=renderer.max_distance-camera.near)
        expected=source["center_ray"]["first"]
        assert hit and not renderer.unresolved_rays
        assert hit.object_id==f"tilt_web_{2-expected['axis']:02d}"
        x,y,z=expected["world_point"]
        assert math.dist(hit.position,(-x,y,288+z))<.005
        assert abs(hit.distance+camera.near-expected["eye_distance"])<.005
    _,_,resources=nw13_film.admit_film(graph,graph.nodes["film"])
    assert resources["colored_bloom_output_bytes"]==37_324_800
    assert resources["work_limit"]==4_194_304 and resources["work_units"]<resources["work_limit"]


def test_cube_tilt_preview_adds_cyan_only_in_the_authored_cut():
    # Regenerate the very same editable production at a small preview size.
    # This exercises active optics without expanding historical fallback
    # coordinates into four HD halo renders. The native proof stays Full HD.
    name=BASE+".nwgraph"
    graph,issues=nw03_compiler.parse_graph_text(authored(96,54)[name],source_name=name)
    assert graph is not None and not issues
    with_bloom=nw13_film.FrameOracle(graph,graph.nodes["film"])
    control=deepcopy(graph)
    shader=control.nodes["film"]
    settings=json.loads(shader.params["production"][0])
    optics,=settings["effects"]["shot_atmosphere"]
    optics.pop("colored_bloom")
    shader.params["production"]=[json.dumps(settings)]
    no_bloom=nw13_film.FrameOracle(control,shader)

    # This aperture truly receives cyan light; merely parsing the flag or
    # selecting an empty/dark crop would not detect a broken composite.
    rect=(80,30,84,34)
    tick=at_beat(76)
    lit,depth,view=with_bloom.sample(tick,rect)
    bare,bare_depth,bare_view=no_bloom.sample(tick,rect)
    assert view.shot_id=="tilt" and view==bare_view and depth==bare_depth
    assert lit[0::4]==bare[0::4] and lit[3::4]==bare[3::4]==[1.0]*16
    assert any(lit[i+1]>bare[i+1]+.1 and lit[i+2]>bare[i+2]+.1 for i in range(0,len(lit),4))
    for tick in (at_beat(64)-1,at_beat(96)):
        actual=with_bloom.sample(tick,rect)
        assert actual[2].shot_id!="tilt" and actual==no_bloom.sample(tick,rect)


def test_cube_designated_title_and_credit_crops_really_contain_letters():
    from nw19.evidence import regions_for
    doc=nw13_production.load_production(ROOT,BASE+".production.json")
    graph,_=nw13_production.film_graph(ROOT,doc)
    with_titles=nw13_film.FrameOracle(graph,graph.nodes["film"])
    unlabelled=deepcopy(graph)
    shader=unlabelled.nodes["film"]
    settings=json.loads(shader.params["production"][0]); settings["effects"].pop("title_layers")
    shader.params["production"]=[json.dumps(settings)]
    bare=nw13_film.FrameOracle(unlabelled,shader)
    regions=regions_for(with_titles.width,with_titles.height)
    for name,tick in (("title-left",at_beat(10)),("credit-left",at_beat(492))):
        actual=with_titles.render_crop(tick,regions[name])
        baseline=bare.render_crop(tick,regions[name])
        assert max(actual)>0
        assert max(a-b for a,b in zip(actual,baseline))>.5
        assert actual[3::4]==baseline[3::4]


def test_cube_one_bound_runtime_nwas_clock_with_independent_edit_and_seek():
    doc=nw13_production.load_production(ROOT,BASE+".production.json")
    graph,_=nw13_production.film_graph(ROOT,doc)
    src=json.loads((ROOT/doc["song"]).read_text(encoding="utf-8"))
    nwas=nw13_production.playback_song(ROOT,doc,graph=graph)
    wire=audio_song.decode_song(nwas)
    assert wire["version"]==3 and wire["duration_ticks"]==DURATION and len(wire["instruments"])==17
    assert 0< audio_song.peak_voices(wire) <=src["budget"]["max_voices"]
    assert nw13_physical_film.native_playback_limits(src,nwas)==(DURATION,245,223)
    assert hashlib.sha256(nwas).digest()==hashlib.sha256(nw13_film.compile_film_song(src,graph)).digest()
    kick=next(track for track in src["tracks"] if track["id"]=="kick")
    kick_ticks={n["tick"] for n in kick["notes"]}
    assert at_beat(32) in kick_ticks and at_beat(312) in kick_ticks
    assert at_beat(0) not in kick_ticks and at_beat(224) not in kick_ticks and at_beat(472) not in kick_ticks
    for cue in [32,224,304,312,472,500]:
        start=at_beat(cue)
        n=257
        full=nw13_audio.render_pcm(src,first_sample=start,sample_count=n)
        assert full==nw13_audio.render_pcm(src,first_sample=start,sample_count=31)+nw13_audio.render_pcm(
            src,first_sample=start+31,sample_count=n-31)
    old=nw13_audio.render_pcm(src,first_sample=at_beat(32),sample_count=850)
    edited=deepcopy(src)
    next(row for row in edited["instruments"] if row["id"]=="kick")["gain"]*=.5
    edited_nwas=nw13_film.compile_film_song(edited,graph)
    assert edited_nwas!=nwas and audio_song.decode_song(edited_nwas)["duration_ticks"]==DURATION
    assert nw13_audio.render_pcm(edited,first_sample=at_beat(32),sample_count=850)!=old
    with pytest.raises(ValueError,match="exceeds"):
        nw13_audio.render_pcm(src,first_sample=DURATION-1,sample_count=2)


def test_cube_uses_the_existing_exact_source_delivery_registry():
    path=BASE+".scene.json"
    targets,inputs=production_targets.select([path])
    assert [target["id"] for target in targets]==["nw19.the_cube"] and path in inputs
    only,=targets
    assert only["graph_authority"]=="imported"
    assert only["input_roles"][BASE+".nwgraph"]=="runtime-graph"
    assert only["input_roles"][BASE+".song.json"]=="runtime-song"
    assert only["input_roles"][BASE+".cues.json"]=="reference-metadata"
    for source in ("tools/nw19/source_lattice.py","tools/nw19/source_tilt.py",
                   "docs/nw19/fidelity.md","docs/nw19/fidelity-semantics.v1.json"):
        assert source in inputs and only["input_roles"][source]=="reference-metadata"
    tilt, _=production_targets.select(["tools/nw19/source_tilt.py"])
    assert tilt==targets
    assert not any(input.endswith((".ogg",".wav",".wz4",".wz4tex",".ttf")) for input in inputs)
