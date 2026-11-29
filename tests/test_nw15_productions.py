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
    assert prepared.stats["nodes"]<=512 and work["work_units"]<=work["work_limit"]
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
