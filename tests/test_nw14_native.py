"""Native-film regressions, runnable without a GPU. Test DXIL is not hardware evidence."""
import json
from pathlib import Path

import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import nw03_compiler as compiler
import nw05_export as export
import nw09_export
import nw13_artifact_measure as measure
import nw13_film as film
import nw13_production as production
import nwp_package as nwp


ROOT = Path(__file__).resolve().parents[1]
SOURCE = "fixtures/nw14/hotel_corridor.production.json"


def source():
    doc = production.load_production(ROOT, SOURCE)
    graph, _ = production.film_graph(ROOT, doc)
    return doc, graph, compiler._reachable_shader_roots(graph)[0]


def test_fullhd_source_graph_and_portable_package(tmp_path, monkeypatch):
    doc, graph, root = source()
    rebuilt = tmp_path / "import.nwgraph"
    production.import_graph(ROOT, doc, rebuilt)
    assert rebuilt.read_bytes() == (ROOT / doc["graph"]).read_bytes()
    small = json.loads((ROOT / "fixtures/nw13/hotel_corridor.inspection.production.json").read_text())
    for key in ("scene", "geometry", "song", "fixed_ticks", "particles", "effects", "transport_script"):
        assert doc[key] == small[key]
    assert {k:v for k,v in doc["rendering"].items() if k not in {"width", "height", "work_profile"}} == {
        k:v for k,v in small["rendering"].items() if k not in {"width", "height", "work_profile"}}
    monkeypatch.setenv("NODEWERK_NW03_TEST_DIGEST", "1")
    path = ROOT / doc["graph"]
    result = export.export_graph(path, tmp_path / "export", allow_test_payloads=True,
            settings=export.ExportSettings(),
            audio_song_payload=production.playback_song(ROOT, doc, graph=graph),
            dxc_executable=nw09_export._test_dxc(tmp_path / "dxc"))
    artifact = result.artifacts[nwp.COMMON_PROFILE_ID]
    generated = (tmp_path/"export"/"common.player.cpp").read_text()
    for fragment in ('#include "player/film_benchmark.h"', "bench.Start()", "bench.Begin()", "bench.End(", "bench.Report(", "config.record_present_qpc = audio_evidence", "NW14_ETW_GUARD_PRESENTS=6", "player.allocation_stats().present_qpc_before"):
        assert fragment in generated
    assert 'audio_evidence && !has_explicit_tick && !config.headless' in generated
    assert 'GetEnvironmentVariableA("NODEWERK_NW14_LOCAL_VIDEO_MEMORY"' in generated
    assert generated.count('player.sample_local_video_memory(&used)')==1
    assert generated.index('bench.Report(')<generated.index('player.sample_local_video_memory(&used)')
    assert generated.index('player.sample_local_video_memory(&used)')<generated.index('const auto shutdown = player.shutdown()')
    assert '--gpu-stage-profile' in generated
    assert '--gpu-stage-tick' in generated and '--gpu-stage-cold-history' in generated
    assert 'config.profile_history_reuse = !cold_history' in generated
    assert 'NW_GPU_STAGE_REQUIRES_FIXED_TICK' in generated
    assert 'config.profile_gpu_stages && audio_evidence' in generated
    model = artifact.manifest["film_workload"]
    assert artifact.size_report["stateful"]["memory_budget_bytes"] == measure.film_memory_budget(path)
    with pytest.raises(export.ExportError, match="budget"):
        export.export_graph(path, tmp_path/"too-small", allow_test_payloads=True,
                settings=export.ExportSettings(memory_budget=export.DEFAULT_MEMORY_BUDGET),
                dxc_executable=nw09_export._test_dxc(tmp_path/"dxc"))
    assert model["raster"] == [1920, 1080]
    assert model["cache_frames"] and model["cache_bvh"]
    assert model["cached_frame_setup_iterations_per_group"]==0
    assert model["max_object_frame_initializations"]==34
    from film_scene_table import particle_bytes,particle_groups
    particle_count=doc["particles"]["emitter"]["count"]
    assert model["particle_prepared_bytes"]==2*particle_bytes(particle_count)
    assert model["prepared_scene_bytes"]==5792+model["particle_prepared_bytes"]
    assert model["particle_dispatch_groups"]==list(particle_groups(particle_count,True))
    assert model["particle_projection_mode"]=="global-axis-bins"
    assert model["prepared_dispatch_groups"]==[1,1,2]
    assert model["refit_dispatch_groups"]==[33,1,2]
    assert model["max_bvh_refit_leaf_updates"]==34
    assert model["refit_group_shared_bytes"]==1536
    assert model["group_cache_frame_loads_per_group"]==17
    assert model["group_shared_bytes"]<=8192
    assert model["max_particle_evaluations"] == 2 * particle_count
    assert model["max_particle_projection_slots"] == 2 * particle_count
    assert model["max_particle_evaluations"] < model["max_particle_coverage_tests"] // 90
    assert model["work_units"] <= model["work_limit"]
    assert artifact.package.history[0].state_bytes == 1920 * 1080 * 16
    assert artifact.package.audio_song == production.playback_song(ROOT, doc, graph=graph)
    assert not nwp.validate_package_model(artifact.package)
    prepare=next(s for s in artifact.package.shaders if s.entry_point=="FilmPrepare")
    refit=next(s for s in artifact.package.shaders if s.entry_point=="FilmRefit")
    particle=next(s for s in artifact.package.shaders if s.entry_point=="FilmParticles")
    assert (prepare.shader_id,refit.shader_id,particle.shader_id)==(3,4,5)
    assert [tuple(o.value for o in cmd.operands) for cmd in artifact.package.frame
            if cmd.opcode=="frame.dispatch" and cmd.operands[3].value in (3,4,5)]==[
                (1,1,2,3),(33,1,2,4),(*particle_groups(particle_count,True),5)]
    assert all(tuple(o.value for o in cmd.operands[:3]) == (240, 135, 1) for cmd in artifact.package.frame
               if cmd.opcode in ("frame.dispatch", "frame.simulation_step") and cmd.operands[3].value not in (3,4,5))


def test_swept_broad_phase_covers_all_objects_and_respects_hierarchy():
    _, graph, root = source()
    _, _, bounds, scene, settings, _ = film.read_film(graph, root)
    tree = film._bounds_tree(scene, bounds, settings["rendering"]["epsilon"])
    def leaves(node):
        lo, hi, child = node
        if isinstance(child, int):
            return [child]
        for lower, upper, _ in child:
            assert all(a <= b <= c <= d for a,b,c,d in zip(lo, lower, upper, hi))
        return leaves(child[0])+leaves(child[1])
    assert sorted(leaves(tree)) == list(range(len(scene.objects)))
    hlsl = film.emit(graph, root, entry_point="NativeFilm")
    assert "node=next;continue;" in hlsl and "&& occlusion)return true;" in hlsl and "firstbitlow(mask)" not in hlsl
    assert hlsl.index("hit.localHit=p;") < hlsl.index("uint i=hit.objectId;") < hlsl.index("normal[axis]+=")
    assert "chunk<=lastChunk;++chunk" in hlsl
    assert "void FilmParticles(" in hlsl
    raster=hlsl.split("void applyDust(",1)[1]
    assert "trackAt(" not in raster and "exp(" not in raster
    assert "particleTileMask(stateBase,chunk" in raster
    assert "rangeMask(firstParticle,endParticle,first)" in raster
    particle_code=hlsl.split("groupshared uint2 particleIntervals[64]",1)[1].split("void NativeFilm(",1)[0]
    assert "gatherParticleMask" in particle_code and "Interlocked" not in particle_code
    dust_code=particle_code.split("void applyDust(",1)[1]
    assert "GroupMemoryBarrierWithGroupSync" not in dust_code
    assert "i>=word(68)" in dust_code
    assert "#define FILM_CACHE_FRAMES 1" in hlsl
    assert "#define FILM_CACHE_BVH 1" in hlsl
    assert "#define FILM_DIRECT_LIGHTS 1" in hlsl
    assert "#define FILM_CACHE_LIGHTS 1" in hlsl
    assert "#define FILM_PARTICLE_CHUNK 64" in hlsl
    assert hlsl.index("cachedFrames[i]=readPreparedFrame(stateBase,i)") < hlsl.index("value=scenePixel")
    assert "void FilmPrepare(" in hlsl
    assert "ObjectFrame f=frameAt(objectIndex,action)" in hlsl
    assert hlsl.count("frameAt(objectIndex,action)")==1
    assert "void FilmRefit(" in hlsl
    assert "branch=refitLeaf(f,branch)" in hlsl
    assert "word(objectAddress+72)!=0xffffffffu" in hlsl
    assert "storePreparedBranch(base,i,branch)" in hlsl
    assert "cachedBranches[i]=readPreparedBranch(stateBase,i)" in hlsl
    assert "preparedLeafIndex(stateBase,i)" in hlsl
    assert "marchFieldScalar(pose.fieldId,localOrigin.x,localOrigin.y,localOrigin.z," in hlsl
    march_caller = hlsl.split("bool traceObject(",1)[1].split("bool trace(",1)[0]
    assert "TRACE_STEPS" not in march_caller and "objectFieldScalar(" not in march_caller
    assert "objectFieldScalar(pose.fieldId,q.x,q.y,q.z)" in hlsl
    assert "slot+=PARTICLE_LANES" in hlsl
    assert hlsl.index("applyDust(lane,group.xy,corner,t,stateBase,cam);\n    GroupMemoryBarrierWithGroupSync();") < hlsl.index("if (pixel.x>=FRAME_WIDTH")


def test_sparse_oracle_equals_full_pixels_including_edges_and_history():
    doc = production.load_production(ROOT, "fixtures/nw13/hotel_corridor.production.json")
    graph, _ = production.film_graph(ROOT, doc)
    oracle = film.FrameOracle(graph, compiler._reachable_shader_roots(graph)[0])
    w,h = oracle.width,oracle.height
    for tick in (0, 123200, 192000, 252000):
        whole = oracle.render(tick)
        for rect in ((0,0,2,2), (w//2,h//2,w//2+2,h//2+2), (w-2,h-2,w,h)):
            expected = [k for y in range(rect[1],rect[3]) for x in range(rect[0],rect[2])
                        for k in whole[(y*w+x)*4:(y*w+x+1)*4]]
            assert oracle.render_crop(tick, rect) == expected


def test_profile_budget_ignores_unreachable_film_and_explicit_nonfilm(tmp_path):
    from nw08_editor import emit_graph_text
    doc, film_graph, _ = source()
    unrelated = ROOT / "fixtures/nw05/procedural_image.nwgraph"
    graph = compiler.load_graph(unrelated)
    assert measure.film_memory_budget(unrelated) == 64 * 1024**2
    for key,node in film_graph.nodes.items():
        if node.operator_id in {"nw.render.present","nw.render.film"}:
            continue
        node.node_id = "unused_"+key
        node.inputs = {port:("unused_"+src,out) for port,(src,out) in node.inputs.items()}
        graph.nodes[node.node_id] = node
    mixed = tmp_path/"mixed.nwgraph"
    mixed.write_text(emit_graph_text(graph))
    assert measure.film_memory_budget(mixed) == 64 * 1024**2


@pytest.mark.parametrize("size", [(640,360),(1280,720)])
def test_native_intermediate_presets_lower_editable_graph(tmp_path, size):
    path = tmp_path/"variant.nwgraph"
    doc, original, _ = source()
    production.write_native_variant(ROOT,doc,size,path)
    g = compiler.load_graph(path)
    _, dispatch, work = film.admit_film(g,g.nodes["film"])
    assert dispatch.extent == size and dispatch.groups == ((size[0]+7)//8,(size[1]+7)//8,1)
    assert work["work_units"] < work["work_limit"]
    assert g.nodes["film"].params["scene"] == original.nodes["film"].params["scene"]


def test_native_objective_rejects_missing_proof_and_slow_tails():
    import nw13_physical_film as handoff
    from copy import deepcopy
    metric = {"status":"observed","p95_ms":12,"count":450}
    setup={"endpoint_display_binding":"salted","refresh_numerator":75,"refresh_denominator":1,"present_sync_interval":1}
    sample = {"status":"observed","setup":setup,"rendered_frames":450,"displayed_app_frames":450,"rendered_fps":75,"full_second_render_counts":[75]*6,"full_second_display_counts":[75]*6,"presented_fps_lower_bound":74,"render_intervals":{"p95_ms":14},
              "audio_counters":{"underruns":0},"presentmon":{"native_join":{"joined_presents":450,"not_displayed_presents":0,"observed_lead_and_tail":True},"gpu_time":metric,"display_intervals":dict(metric)}}
    def verdict(samples,device="pci:10de:2803"):
        return handoff.native_objective(samples,device=device,qualified=True,correct=True,warmup_setup=setup)
    assert verdict([sample]*3)=="met"
    mixed=deepcopy(sample)
    mixed.update(displayed_app_frames=420,full_second_display_counts=[70]*6,presented_fps_lower_bound=70)
    mixed["presentmon"]["native_join"]["not_displayed_presents"]=30
    mixed["presentmon"]["display_intervals"].update(count=420,p95_ms=14.286)
    assert verdict([mixed]*3)=="met" # 75 renders, 70 observed scanouts each second
    weak=deepcopy(mixed);weak["presentmon"]["gpu_time"]["count"]=400
    assert verdict([weak]*3)=="unavailable" # GPU population still includes all 450 renders
    incomplete=deepcopy(sample);incomplete["presentmon"]["native_join"]["joined_presents"]-=1
    assert verdict([incomplete,sample,sample])=="unavailable"
    incomplete["presented_fps_lower_bound"]=59
    assert verdict([incomplete,sample,sample])=="unavailable" # telemetry loss is not a measured miss

    assert verdict([sample]*2)=="not_qualified"
    burst=deepcopy(sample);burst["full_second_display_counts"]=[75,75,56,75,75,75]
    burst["presented_fps_lower_bound"]=431/6
    assert verdict([burst,sample,sample])=="below_target"
    assert verdict([incomplete,burst,sample])==verdict([burst,incomplete,sample])=="below_target"
    for key,value in (("endpoint_display_binding","different"),("refresh_numerator",74),("present_sync_interval",0)):
        changed=deepcopy(sample);changed["setup"][key]=value
        assert verdict([sample,changed,sample])=="unavailable"
    assert handoff.native_objective([sample]*3,device="pci:10de:2803",qualified=True,correct=True,
                                    warmup_setup={**setup,"refresh_denominator":2})=="unavailable"
    assert verdict([sample]*3,device="pci:10de:2c05")=="not_qualified"
    bad=deepcopy(sample);bad["presentmon"]["display_intervals"]["count"]=2
    assert verdict([bad,sample,sample])=="unavailable"
    bad=deepcopy(sample);bad["presentmon"]["gpu_time"]["p95_ms"]=22
    assert verdict([bad,sample,sample])=="below_target"
    bad=deepcopy(sample);bad["audio_counters"]["underruns"]=1
    assert verdict([bad,sample,sample])=="below_target"


def test_unrecognized_or_incomplete_native_samples_never_qualify(tmp_path, monkeypatch):
    import nw13_physical_film as h
    prefix = """NW14_COMPLETE_SONG=1
NW14_FOREGROUND=1
NW14_EXTENT_STABLE=1
NW14_TRACE_OVERFLOW=0
AUDIO_STARVATION_OBSERVATIONS=0
AUDIO_CLOCK_DISCONTINUITIES=0
AUDIO_OBSERVED_UNDERRUNS=0
"""
    refresh = "AUDIO_PLAYBACK_EVIDENCE_V1="+",".join(["a"*64,"b"*64,"75","1","456","288000"])+"\n"
    stamps = "".join(f"NW14_RENDER_SAMPLE={i*640},{i*13333},{i*13333+5000}\n" for i in range(450))
    size = [1920,1080]
    native={"same_adapter":True,"source_extent":size,"present_extent":size,"frames_rendered":456,
            "successful_present_calls":456,"present_sync_interval":1,"native_startup_us":100}
    launch={"returncode":0,"timed_out":False}
    metric={"status":"observed","p95_ms":13.3,"count":450}
    monkeypatch.setattr(h,"performance",lambda *a,**kw:{"native_join":{"joined_presents":450,"not_displayed_presents":0,"observed_lead_and_tail":True},"gpu_time":metric,"display_intervals":metric,"bound_rows":450,"observed_displayed_app_frames":450,"full_second_display_counts":[75]*6})
    def run(text):
        (tmp_path/"stdout.bin").write_text(text)
        return h.native_sample(tmp_path,launch,native,size,bundle_identity="c"*64,song_ticks=288000)
    good = (prefix+refresh+stamps+"NW14_QPC_FREQUENCY=1000000\nNW14_ETW_GUARD_PRESENTS=6\n"+
            "".join(f"NW14_PRESENT_QPC={i*640},{i*13333+100},{i*13333+400}\n" for i in range(450)))
    row = run(good)
    assert row["rendered_fps"] == 75 and row["elapsed_s"]==6
    assert h.native_objective([row]*3,device="pci:10de:2803",qualified=True,correct=True,warmup_setup=row["setup"])=="met"
    for marker in ("NW14_COMPLETE_SONG=1","NW14_FOREGROUND=1","NW14_EXTENT_STABLE=1","NW14_TRACE_OVERFLOW=0"):
        assert run(good.replace(marker,"missing"))["status"]=="unavailable"
    assert run(good.replace("NW14_RENDER_SAMPLE=640,", "NW14_RENDER_SAMPLE=0,"))["status"]=="unavailable"
    assert run(good.replace(refresh,""))["status"]=="unavailable"
    native["present_extent"] = [1280,720]
    assert run(good)["status"]=="unavailable"


@pytest.mark.parametrize("fixture", ["hotel_corridor", "hotel_corridor.inspection"])
def test_qualified_reference_profiles_do_not_enable_production_acceleration(fixture):
    doc=production.load_production(ROOT,f"fixtures/nw13/{fixture}.production.json")
    graph,_=production.film_graph(ROOT,doc)
    root=graph.nodes["film"]
    hlsl=film.emit(graph,root,entry_point="Main")
    _,_,work=film.admit_film(graph,root)
    assert work["max_swept_aabb_tests"]==work["max_particle_coverage_tests"]==0
    assert work["max_particle_evaluations"]>0
    production_particle_markers = (
        "void FilmParticles(", "gatherParticleMask",
        "applyDust(lane,group.xy,corner,t,stateBase,cam)",
        "particleTileMask(stateBase,chunk", "firstbitlow(bits)",
    )
    assert all(text not in hlsl for text in production_particle_markers)
    assert "marchFieldScalar" not in hlsl and "packedField" not in hlsl
    assert all(text not in hlsl for text in ("candidateMask", "prepareDust", "dustList", "@film-"))
    assert "for (uint index=0;index<OBJECT_COUNT;++index)" in hlsl

    # The exact same authored dimensions/content can use the new production
    # lowering. The extra work is charged only in the path that executes it.
    settings=json.loads(root.params["production"][0])
    settings["rendering"]["work_profile"]="production-v1"
    root.params["production"]=[json.dumps(settings)]
    _,_,work=film.admit_film(graph,root)
    hlsl=film.emit(graph,root,entry_point="Main")
    assert work["max_swept_aabb_tests"]>0 and work["max_particle_coverage_tests"]>work["max_particle_evaluations"]>0
    # Require the actual global projection/binning path, not the removed
    # shared append list. Keep the qualified reference path independent.
    assert "word(40)" in hlsl
    assert all(text in hlsl for text in production_particle_markers)
    assert "marchFieldScalar(pose.fieldId," in hlsl and "[noinline] float packedField" in hlsl
    assert all(text not in hlsl for text in ("candidateMask", "dustList", "dustCount"))
    assert work["max_particle_bin_atomic_ops"] == 0
    assert work["max_particle_bin_membership_tests"] > 0


def test_exact_sixty_rounded_microseconds_and_first_display_event(tmp_path, monkeypatch):
    import nw13_physical_film as h
    size=[1920,1080]
    native={"same_adapter":True,"source_extent":size,"present_extent":size,"frames_rendered":366,
            "successful_present_calls":366,"present_sync_interval":1,"native_startup_us":100}
    launch={"returncode":0,"timed_out":False}
    out=("NW14_COMPLETE_SONG=1\nNW14_FOREGROUND=1\nNW14_EXTENT_STABLE=1\nNW14_TRACE_OVERFLOW=0\n"
         "AUDIO_STARVATION_OBSERVATIONS=0\nAUDIO_CLOCK_DISCONTINUITIES=0\nAUDIO_OBSERVED_UNDERRUNS=0\n"
         +"AUDIO_PLAYBACK_EVIDENCE_V1="+",".join(["a"*64,"b"*64,"60","1","366","288000"])+"\n")
    out+="NW14_QPC_FREQUENCY=1000000\nNW14_ETW_GUARD_PRESENTS=6\n"
    for i in range(360):
        out+=f"NW14_PRESENT_QPC={i*800},{i*16000+10},{i*16000+90}\n"
        end=round((i+1)*1_000_000/60)
        out+=f"NW14_RENDER_SAMPLE={i*800},{end-1000},{end}\n"
    (tmp_path/"stdout.bin").write_text(out)
    observed={"status":"observed","count":359,"p95_ms":16.6667}
    etw={"native_join":{"joined_presents":360,"not_displayed_presents":0,"observed_lead_and_tail":True},"gpu_time":{**observed,"count":360},"display_intervals":observed,"observed_displayed_app_frames":360,"full_second_display_counts":[60]*6}
    monkeypatch.setattr(h,"performance",lambda *a,**kw:etw)
    def verdict():
        row=h.native_sample(tmp_path,launch,native,size,bundle_identity="c"*64,song_ticks=288000)
        return h.native_objective([row]*3,device="pci:10de:2803",qualified=True,correct=True,warmup_setup=row["setup"])
    assert verdict()=="met"
    (tmp_path/"stdout.bin").write_text(out.replace("366,288000","366,288480"))
    assert verdict()=="met" # normal 10 ms WASAPI poll lag isn't a render stall
    (tmp_path/"stdout.bin").write_text(out.replace(",6000000\n",",6010000\n"))
    assert verdict()=="below_target" # an actually late render still counts
    (tmp_path/"stdout.bin").write_text(out)
    etw["observed_displayed_app_frames"]=359;etw["native_join"]["not_displayed_presents"]=1
    assert verdict()=="below_target"
    etw["observed_displayed_app_frames"]=360;etw["native_join"]["not_displayed_presents"]=0;observed["p95_ms"]=16.68
    assert verdict()=="below_target"


def test_optional_rejection_never_overrides_independently_correct_native_target():
    from nw13_physical_film import evidence_exit_code, CROPS
    import copy
    common={"functional":{"status":"pass"},"correctness":{"status":"pass"},"budgets":{"managed":"pass"},
            "performance":{"native_1080p60":"met"}}
    rejected={"functional":{"status":"fail"},"correctness":{"status":"unavailable"},"budgets":{"managed":"unavailable"},
              "performance":{"native_1080p60":"not_qualified"}}
    run={"image_reference":CROPS,"arms":{"common":common,"fallback":copy.deepcopy(common),"dxr":rejected}}
    assert evidence_exit_code(run,collect_timing=True)==0
    run["arms"]["fallback"]["functional"]["status"]="fail"
    assert evidence_exit_code(run,collect_timing=False)==1
    run["arms"]["fallback"]["functional"]["status"]="pass"
    for key in ("common","fallback"):
        run["arms"][key]["performance"]["native_1080p60"]="below_target"
    assert evidence_exit_code(run,collect_timing=True)==1
    assert evidence_exit_code(run,collect_timing=False)==0


def test_fullhd_graph_validates_via_normal_cli_without_test_digest():
    import os
    import subprocess
    import shutil
    if not any(shutil.which(c) for c in ("c++","g++","clang++","clang-cl","cl")):
        pytest.skip("authoritative graph digest requires a C++ compiler")
    env=dict(os.environ);env.pop("NODEWERK_NW03_TEST_DIGEST",None)
    graph=production.load_production(ROOT,SOURCE)["graph"]
    result=subprocess.run([sys.executable,str(ROOT/"tools/nodewerkc.py"),"validate",str(ROOT/graph)],
                          cwd=ROOT,env=env,capture_output=True,text=True)
    assert result.returncode==0, result.stdout+result.stderr
    report=json.loads(result.stdout)
    assert report["valid"] and report["semantic_digest"].startswith("sha256:v1:")


@pytest.mark.parametrize("fixture", ["nw13/hotel_corridor", "nw14/hotel_corridor"])
def test_inline_ray_query_is_only_a_candidate_source_for_ordered_solid_hits(fixture):
    doc = production.load_production(ROOT, f"fixtures/{fixture}.production.json")
    graph, _ = production.film_graph(ROOT, doc)
    hlsl = film.emit(graph, graph.nodes["film"], entry_point="Main")
    if fixture.startswith("nw14/"):
        query=hlsl.split("while(query.Proceed())",1)[1].split("#else",1)[0]
        assert "CandidatePrimitiveIndex" in query and "traceObject(" in query
        assert "CommitProcedural" not in hlsl and "query.Abort" not in hlsl and "rayCandidates" not in hlsl
        assert "candidate==hit.distance && i>=hit.objectId" in hlsl
        return
    query = hlsl.split("while (query.Proceed())", 1)[1].split("#else", 1)[0]
    collecting, ordered = query.split("for (uint mask=rayCandidates", 1)
    assert "CandidatePrimitiveIndex" in collecting and "rayCandidates|=1u << index" in collecting
    assert "CommitProcedural" not in hlsl and "query.Abort" not in hlsl and "traceObject" not in collecting
    assert "mask &= mask-1u" in ordered and "firstbitlow(mask)" in ordered and "traceObject" in ordered


def test_independent_readback_mismatch_remains_fatal_and_retains_sanitized_observations(tmp_path, monkeypatch):
    import nw13_artifact_measure as measure
    _, graph, _ = source()
    payload = b"test-audio"
    def export(graph, output, *args, **kwargs):
        output.mkdir(parents=True)
        return output.name[-1]
    monkeypatch.setattr(measure, "_export", export)
    monkeypatch.setattr(measure, "_description", lambda result: {
        "executable_sha256": "a"*64, "package_sha256": "b"*64, "manifest_file_sha256": "c"*64,
        "dependency_identities": [], "audio_song_sha256": measure._sha256(payload)})
    monkeypatch.setattr(measure, "_smoke", lambda result, *args, **kwargs: {
        "status": "pass", "returncode": 0, "capture_sha256": ("d" if result=="a" else "e")*64,
        "acceleration_structure_bytes": 4096, "error": str(tmp_path/"private")})
    with pytest.raises(measure.evidence.EvidenceError, match="standalones disagree"):
        measure._independent_observations(graph, tmp_path/"out", tmp_path/"build", None, None, payload, (48,27))
    retained = (tmp_path/"out"/"independent-smoke-diagnostics.json").read_text()
    assert str(tmp_path) not in retained
    assert json.loads(retained)["b"]["smoke"]["capture_sha256"]=="e"*64
    report=tmp_path/"out"/"determinism-diagnostic-error.json"
    assert json.loads(report.read_text())=={"error_type":"EvidenceError"}


def test_independent_readback_diagnostics_keep_original_failure_with_matching_repeats(tmp_path, monkeypatch):
    import base64
    import struct
    import nw13_artifact_measure as measure

    payload=b"test-audio"
    dimensions=(2,1)
    first=struct.pack("<8f",.25,.25,.25,1,0,0,0,1)
    second=struct.pack("<8f",.5,.25,.25,1,0,0,0,1)
    filename="tick-148800.rgba32f"
    output=tmp_path/"out"

    def export(graph,directory,*args,**kwargs):
        directory.mkdir(parents=True)
        return directory.name[-1]

    def observe(directory,raw):
        directory.mkdir(parents=True,exist_ok=True)
        (directory/filename).write_bytes(raw)
        return {"status":"pass","returncode":0,"capture":filename,
                "capture_sha256":measure._sha256(raw)}

    def smoke(result,directory,*args,**kwargs):
        return observe(directory,first if result=="a" else second)

    calls=[]
    def repeat(executable,directory,dimensions,*,tick,adapter,timeout):
        assert tick==148800 and 0<timeout<=30
        assert (output/"determinism-original-captures.json").is_file()
        calls.append(executable.parent.name)
        # Even if every repeat from both binaries agrees, the observed
        # original mismatch is still authoritative.
        return observe(directory,first)

    monkeypatch.setattr(measure,"_export",export)
    monkeypatch.setattr(measure,"_description",lambda result:{
        "executable_sha256":"a"*64,"package_sha256":"b"*64,"manifest_file_sha256":"c"*64,
        "dependency_identities":[],"audio_song_sha256":measure._sha256(payload)})
    monkeypatch.setattr(measure,"_smoke",smoke)
    monkeypatch.setattr(measure,"_capture",repeat)
    # Use a fixed monotonic clock so the test cannot fail due to machine load.
    monkeypatch.setattr("time.monotonic",lambda:1.0)
    with pytest.raises(measure.evidence.EvidenceError,match="standalones disagree"):
        measure._independent_observations(None,output,tmp_path/"build",None,None,payload,dimensions)
    report=json.loads((output/"determinism-repro.json").read_text())
    assert report["original_capture_retention"]=="retained"
    original=json.loads((output/"determinism-original-captures.json").read_text())
    assert original["diagnostic_only"] and original["tick"]==148800 and original["dimensions"]==[2,1]
    assert original["format"]=="rgba32f-le" and original["encoding"]=="base64"
    for arm,raw,key in (("a",first,"first_sha256"),("b",second,"second_sha256")):
        entry=original["captures"][arm]
        assert base64.b64decode(entry["data"],validate=True)==raw
        assert entry["size_bytes"]==len(raw)
        assert entry["sha256"]==report["original_difference"][key]==measure._sha256(raw)
    assert report["original_difference"]["different_pixels"]==1
    assert report["original_difference"]["different_float_words"]==1
    assert report["original_difference"]["max_abs"]==.25
    assert calls==["independent-a","independent-b"]*10
    assert len(report["repeats"])==20
    assert all(row["against_a"]["different_pixels"]==0 and
               row["against_b"]["different_pixels"]==1 for row in report["repeats"])
    assert (output/"independent-a"/filename).read_bytes()==first
    assert (output/"independent-b"/filename).read_bytes()==second
    assert not list((output/"determinism-repro").rglob("*.rgba32f"))
    assert not (output/"determinism-diagnostic-error.json").exists()

    # Matching initial observations neither attach a diagnostic nor replay.
    matching=tmp_path/"matching"
    monkeypatch.setattr(measure,"_smoke",lambda result,directory,*args,**kwargs:observe(directory,first))
    measure._independent_observations(None,matching,tmp_path/"matched-build",None,None,payload,dimensions)
    assert not list(matching.glob("determinism-*"))
    assert len(calls)==20


def test_original_mismatch_capture_retention_is_bounded_and_hash_bound(tmp_path,monkeypatch):
    import struct
    import nw13_artifact_measure as measure

    dimensions=(2,1)
    tick=148800
    paths={arm:tmp_path/f"independent-{arm}"/"tick-148800.rgba32f" for arm in ("a","b")}
    for i,path in enumerate(paths.values()):
        path.parent.mkdir()
        path.write_bytes(struct.pack("<8f",i,.25,.25,1,0,0,0,1))
    diagnostic=tmp_path/"determinism-original-captures.json"
    difference=measure._capture_difference(paths["a"],paths["b"],dimensions)

    with monkeypatch.context() as bounds:
        bounds.setattr(measure,"_ORIGINAL_CAPTURE_PAIR_MAX_BYTES",63)
        assert measure._retain_original_capture_pair(tmp_path,paths,dimensions,tick,difference)=="over_diagnostic_budget"
    assert not diagnostic.exists()

    external=tmp_path/"not-an-independent-capture.rgba32f"
    external.write_bytes(paths["a"].read_bytes())
    with pytest.raises(measure.evidence.EvidenceError,match="invalid original diagnostic capture path"):
        measure._retain_original_capture_pair(tmp_path,{**paths,"a":external},dimensions,tick,difference)
    with pytest.raises(measure.evidence.EvidenceError,match="size or hash changed"):
        measure._retain_original_capture_pair(tmp_path,paths,dimensions,tick,{**difference,"first_sha256":"sha256:"+"0"*64})
    assert not diagnostic.exists()


@pytest.mark.parametrize(
    ("source_path", "additional_fields", "additional_paths"),
    [
        pytest.param(SOURCE, (), (), id="hotel-corridor"),
        pytest.param(
            "productions/nw19/the-cube.production.json",
            ("geometry", "scene"),
            (
                "productions/nw19/the-cube.cues.json",
                "docs/nw19/fr-062_party.inventory.v1.json",
                "docs/nw19/fr-062_texts_kb.inventory.v1.json",
                "docs/nw19/production-coverage.v1.json",
                "references/operator_catalog/werkkzeug4.json",
            ),
            id="the-cube",
        ),
    ],
)
def test_native_provenance_sources_survive_checkout_with_autocrlf(
    tmp_path, source_path, additional_fields, additional_paths,
):
    import subprocess

    production_record = json.loads((ROOT / source_path).read_bytes())
    sources = (
        source_path,
        *(production_record[field] for field in ("graph", "song", *additional_fields)),
        *additional_paths,
    )
    payloads = {path: (ROOT / path).read_bytes() for path in sources}
    control = "plain.json"  # Without an EOL attribute, prove autocrlf is active.
    for name, data in {".gitattributes": (ROOT / ".gitattributes").read_bytes(),
                       control: b"{}\n", **payloads}.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def git(*arguments):
        return subprocess.run(["git", *arguments], cwd=tmp_path, check=True, capture_output=True).stdout

    git("init")
    git("config", "core.autocrlf", "false")
    git("add", "--", ".gitattributes", control, *sources)
    git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
        "-c", "commit.gpgsign=false", "commit", "-m", "Native handoff provenance sources")
    revision = git("rev-parse", "HEAD").decode("ascii").strip()
    git("config", "core.autocrlf", "true")
    for name in (control, *sources):
        (tmp_path / name).unlink()
    git("checkout-index", "--force", "--", control, *sources)

    assert (tmp_path / control).read_bytes() == b"{}\r\n"
    for name in sources:
        assert measure._tracked_source(tmp_path, name, revision) == (name, payloads[name])



def test_gpu_stage_profile_requires_complete_ordered_counter_intervals(monkeypatch):
    import nw13_evidence as evidence
    rows = [
        "NW_GPU_STAGE_V1=0,800,frame,4294967295,0,800,100,1000,100000",
        "NW_GPU_STAGE_V1=0,800,history_sample,3,1,400,110,400,100000",
        "NW_GPU_STAGE_V1=0,800,history_copy,3,0,400,410,420,100000",
        "NW_GPU_STAGE_V1=0,800,dispatch,5,1,800,430,700,100000",
        "NW_GPU_STAGE_V1=0,800,dispatch,8,2,800,720,950,100000",
    ]
    parsed = evidence.parse_gpu_stage_profile("\n".join(rows))
    assert parsed[0]["total"]["ms"] == 9
    assert parsed[0]["stages"][0]["stage_tick"] == 400
    assert parsed[0]["stages"][0]["ms"] == 2.9
    # A repeat must preserve the stage identities and have a new queue interval.
    repeat = []
    for row in rows:
        fields = row.split(",")
        fields[0] = "NW_GPU_STAGE_V1=1"
        fields[6] = str(int(fields[6])+1000)
        fields[7] = str(int(fields[7])+1000)
        repeat.append(",".join(fields))
    assert len(evidence.parse_gpu_stage_profile("\n".join(rows+repeat))) == 2
    for damaged in (
        rows[1:], rows[:1], rows+[rows[-1]],
        rows[:-1]+[rows[-1].replace(",720,950,",",690,950,")],
        rows[:-1]+[rows[-1].replace(",720,950,",",720,1001,")],
        rows[:-1]+[rows[-1].replace(",100000",",0")],
        rows[:-1]+[rows[-1].replace("=0,800", "=1,800")],
        rows+repeat[:-1],
        rows[:-1]+[rows[-1].replace(",8,2,",",8,0,")],
    ):
        with pytest.raises(evidence.EvidenceError):
            evidence.parse_gpu_stage_profile("\n".join(damaged))
    # Explicit variable-tick diagnostics have a fixed non-History plan and
    # can replace only the sampled step with a matching cache operation.
    def at_tick(tick,frame,mode):
        out=[f"NW_GPU_STAGE_V1={frame},{tick},frame,4294967295,0,{tick},{100+1000*frame},{1000+1000*frame},100000"]
        past=max(0,tick//400-1)*400
        shader=1 if mode=="history_sample" else 0
        out.append(f"NW_GPU_STAGE_V1={frame},{tick},{mode},3,{shader},{past},{110+1000*frame},{400+1000*frame},100000")
        if mode!="history_reuse_previous":
            out.append(f"NW_GPU_STAGE_V1={frame},{tick},history_copy,3,0,{past},{410+1000*frame},{420+1000*frame},100000")
        for instruction,shader,start,end in ((5,1,430,700),(8,2,720,950)):
            out.append(f"NW_GPU_STAGE_V1={frame},{tick},dispatch,{instruction},{shader},{tick},{start+1000*frame},{end+1000*frame},100000")
        return out
    seq=[800,1200,1201]
    variable=at_tick(800,0,"history_sample")+at_tick(1200,1,"history_reuse_current")+at_tick(1201,2,"history_reuse_previous")
    assert len(evidence.parse_gpu_stage_profile("\n".join(variable),expected_ticks=seq))==3
    for damaged in (variable[:-1],variable[:6]+variable[7:],at_tick(800,0,"history_reuse_previous")+variable[5:]):
        with pytest.raises(evidence.EvidenceError):
            evidence.parse_gpu_stage_profile("\n".join(damaged),expected_ticks=seq)
    with pytest.raises(evidence.EvidenceError):
        evidence.parse_gpu_stage_profile("\n".join(variable),expected_ticks=[800,1200,1202])
    with pytest.raises(evidence.EvidenceError):
        evidence.parse_gpu_stage_profile("\n".join(variable))
    from types import SimpleNamespace
    completed=SimpleNamespace(returncode=3221225477,stdout="",
        stderr="NW_GPU_STAGE_TRACE=pso_begin,4\nprivate path C:/users/example\n"
               "NW_GPU_STAGE_TRACE=dispatch,4,3,1,1\nNW_GPU_STAGE_TRACE=submit_begin\n"
               "NW_GPU_STAGE_TRACE=pso_end,1/path\n")
    monkeypatch.setattr(evidence.subprocess,"run",lambda *a,**k:completed)
    fail=evidence.smoke_observation("test.exe",["--headless","--gpu-stage-profile"],failure_trace=True)
    assert fail["status"]=="fail" and fail["returncode"]==3221225477
    assert fail["failure_trace"]==["NW_GPU_STAGE_TRACE=pso_begin,4",
          "NW_GPU_STAGE_TRACE=dispatch,4,3,1,1","NW_GPU_STAGE_TRACE=submit_begin"]
    assert "failure_trace" not in evidence.smoke_observation("test.exe")
