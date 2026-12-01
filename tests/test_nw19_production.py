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
    assert not any(input.endswith((".ogg",".wav",".wz4",".wz4tex",".ttf")) for input in inputs)
