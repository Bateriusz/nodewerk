"""Actual terminal Debris splice and isolated mixed-cue ownership controls.

DXIL containers here are explicit structural fixtures. Source-selected HLSL
replay and native output are separate release/Windows observations.
"""
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
import json
import shutil
from pathlib import Path
import struct
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"tools"),str(ROOT/"tools/ci")]
import nw03_compiler as compiler
import nw06_retained_layout as abi
import nw13_audio
import nw20_composition as composition
import nw20_whole_film as whole
import nwp_package as nwp
import nwp_retained
import nwp_raster
import release_sample_delivery as delivery
import debris_material_source as source
from test_nw03_package_contract import make_dxil_container

FOLDER=ROOT/"samples/debris-village-study"
NEUTRAL_FOLDER=ROOT/"fixtures/nw08/linked-film"


def mixed_parent():
    # Generic bank tests own their complete composition. Production additions
    # such as timed post effects must not leak into their shorter clip lane.
    document=compiler.load_graph(NEUTRAL_FOLDER/"sequence.nwgraph")
    document.nodes["score"].params["source"]=["silent-clock.song.json"]
    return document


def mixed_score(duration):
    # Preserve the existing silent 24-tick fixture note without depending on
    # the growing production's score, duration or future soundtrack.
    song=json.loads((NEUTRAL_FOLDER/"tone.song.json").read_bytes())
    song["duration_ticks"]=duration
    song["instruments"][0]["gain"]=0
    song["tracks"][0]["id"]="clock_only"
    song["tracks"][0]["notes"][0].update(duration=24,velocity=0)
    return song


def structural_program(document,render_extent=(1920,1080)):
    film=composition.read(document)
    lowered=whole.lower_program(document,film,whole.overlay_atlas(film,render_extent),render_extent)
    resources,params,init,frame,selected,generated,_=lowered
    roots=whole.program_roots(selected);root_ids=whole.shader_root_ids(init)
    shaders=[nwp.ShaderRecord(i,s.entry_point,s.target,
        make_dxil_container(shader_type={"cs_6_0":5,"vs_6_0":1,"ps_6_0":0}[s.target]),
        root_ids[i],s.family,*s.thread_group) for i,s in enumerate(generated,1)]
    capability=nwp.CapabilityRecord(**nwp.derive_capability_requirements(resources,init,frame,shaders,roots),
        compiler_fingerprint="sha256:v1:"+sha256(b"retained structural fixture").hexdigest(),
        emitted_shader_targets=tuple(sorted({s.target for s in shaders})),
        required_init_instructions=tuple(sorted({op.opcode for op in init})),
        required_frame_instructions=tuple(sorted({op.opcode for op in frame})))
    capability=replace(capability,profile_fingerprint=capability.computed_profile_fingerprint())
    model=nwp.NwpPackage(capability=capability,resources=resources,parameters=params,
        initialization=init,frame=frame,shaders=shaders,root_signatures=roots,
        audio_song=film.score,flags=nwp.AUDIO_EXTENSION_FLAG)
    return document,film,lowered,model


@pytest.fixture(scope="module")
def actual(tmp_path_factory):
    source.authenticated(source.MASTER.read_bytes(), source.MASTER_SHA)
    history = shutil.copytree(FOLDER, tmp_path_factory.mktemp("history") / FOLDER.name)
    (history / source.CHILD.name).write_bytes(source.historical_projection(source.CHILD.read_bytes()))
    return structural_program(compiler.load_graph(history / source.MASTER.name))


def test_actual_master_appends_after_original_sixteen_cues_and_extends_both_score_hashes(actual):
    check_cues(actual, (118,802,543,261,20))


def check_cues(actual, inventory):
    document,film,lowered,model=actual
    durations=[235033,235032,235033,235032,470065,235032,235033,235032,
               235032,352549,554006,209849,235032,293791,470065,705097,705097]
    names=["facade","stairs","rise","breakout","release","greet-06","greet-02","greet-03",
           "parking-01","greet-04","greet-lines-04","fade-black","hund-street","hund-lookout",
           "hund-breakout","breakout-wall","retained-facades"]
    cursor=0
    for clip,name,duration in zip(film.clips,names,durations,strict=True):
        assert (clip.target,clip.start,clip.end,clip.local_start)==(name+".nwgraph",cursor,cursor+duration,0)
        cursor+=duration
    assert (film.clips[-1].start,cursor,film.end,film.score_end)==(5170713,5875810,5875810,5875810)
    assert film.credit is None and not film.titles
    assert set(whole.raster_inputs(film))=={16}
    manifest=json.loads((FOLDER/"delivery.json").read_bytes())
    assert set(manifest["children"])=={name+".nwgraph" for name in names}
    assert sha256(film.score).hexdigest()==manifest["score"]["sha256"]==document.nodes["score"].params["sha256"][0]
    assert nw13_audio.decode_nwas(film.score)["duration_ticks"]==5875810
    assert (len(model.resources),len(model.initialization),len(model.frame),
            len(model.shaders),len(model.root_signatures))==inventory
    assert sum(op.opcode=="frame.present" for op in model.frame)==17
    assert nwp.decode_package(nwp.encode_package(model),allow_dev=True)==model


def test_actual_master_retained_roles_are_relocated_and_owned_by_terminal_source(actual):
    check_bank(actual, abi.V2_TABLE_TYPE, (62,98,19,212))


def check_bank(actual, table_type, inventory):
    document,film,lowered,model=actual
    proof=nwp_retained.parse_ownership(model);bank,=proof.banks
    assert (len(bank.rows),len(bank.resources),len(bank.roots),len(bank.shaders))==inventory
    sidecars=[p for p in model.parameters if p.type=="retained_geometry_recipe_v1"]
    assert len(sidecars)==3 and {p.parameter_id for p in sidecars}<=bank.resources
    assert [struct.unpack_from("<3I",p.value,8) for p in sidecars]==[
        (1,0,bank.table),(1,1,bank.table),(2,0,bank.table)]
    assert len(proof.body_spans)==1 and len(bank.body)==198
    assert not nwp_raster.present(model,proof)
    assert 1 not in bank.resources and 2 not in bank.resources
    assert bank.table!=abi.TABLE
    table=next(p for p in model.parameters if p.type==table_type)
    assert table.name==f"nw.buffer.init.{bank.table}"
    assert struct.unpack_from("<I",table.value,12)==(bank.table,)
    assert all(row.table==bank.table for row in bank.rows)
    rows=delivery.raster_program_rows(document,film,model,lowered)
    owned=[row for row in rows if row["slot"] in bank.shaders]
    assert len(owned)==inventory[-1]
    assert all(row["occurrences"]==[[16,sha256(film.clips[16].graph.encode()).hexdigest()]] for row in owned)
    assert {row["entry"] for row in owned}>={"RetainedProducerCS","RetainedProducerPS","RetainedReceiverCS",
        "RetainedPoseCS","RetainedShadowVS","RetainedLightPS","RetainedPostPS","RetainedOutputCS"}
    assert rows[-1]["entry"]=="FilmCompose" and rows[-1]["occurrences"]==[]


def test_actual_master_rejects_stale_draw_upload_and_wrong_light_shadow_face(actual):
    check_corruption(actual, abi.V2_TABLE_TYPE)


def check_corruption(actual, table_type):
    _,_,_,model=actual
    table=next(p for p in model.parameters if p.type==table_type)
    payload=bytearray(table.value);struct.pack_into("<I",payload,12,abi.TABLE)
    changed=replace(model,parameters=[replace(p,value=bytes(payload)) if p==table else p for p in model.parameters])
    with pytest.raises(nwp.PackageValidationError):nwp.encode_package(changed)
    # A structurally valid face resource from the other light cannot replace
    # this light's owned cubemap face, even when its dimensions match exactly.
    bank,=nwp_retained.parse_ownership(model).banks
    light0=next(row for row in bank.rows if row.role==abi.LIGHT_ROLE and row.light==1)
    light1=next(row for row in bank.rows if row.role==abi.LIGHT_ROLE and row.light==2)
    other_face=next(row.depth for row in bank.rows if row.role==abi.SHADOW_ROLE and row.light==2)
    frame=list(model.frame)
    start=next(i for i,op in enumerate(frame) if op.opcode=="frame.set_graphics_root_signature"
               and op.operands[0].value==light0.root)
    at=next(i for i in range(start,len(frame)) if frame[i].opcode=="frame.set_graphics_descriptor_table"
            and frame[i].operands[0].value==3)
    assert light0.root!=light1.root and frame[at].operands[-1].value!=other_face
    operands=list(frame[at].operands);operands[-1]=replace(operands[-1],value=other_face)
    frame[at]=replace(frame[at],operands=tuple(operands))
    with pytest.raises(nwp.PackageValidationError):nwp.encode_package(replace(model,frame=frame))


def test_sampled_master_preserves_predecessors_and_owns_the_terminal_bank(actual):
    live = structural_program(compiler.load_graph(source.MASTER))
    check_cues(live, (121,935,543,269,22))
    check_bank(live, abi.V4_TABLE_TYPE, (62,101,21,220))
    check_corruption(live, abi.V4_TABLE_TYPE)
    assert live[1].score == actual[1].score
    assert [c.graph for c in live[1].clips[:16]] == [c.graph for c in actual[1].clips[:16]]
    assert live[1].clips[16].graph.encode() == source.CHILD.read_bytes()


def mixed_program(tmp_path,render_extent=(1920,1080)):
    # This separate source-selected test composition contains a predecessor,
    # unrelated Bunt bank, successor and retained re-entry. It is not appended
    # to the actual Debris product chronology above.
    source=mixed_parent()
    clips={"stock":("fixtures/release-samples/joint-material-layers/stock.nwgraph",1000,0),
           "bunt":("samples/candytron-opening/bunt.nwgraph",1000,0),
           "red":("fixtures/nw06/retained-clothing/full-red-v1.nwgraph",1000,40000),
           "after":("fixtures/release-samples/joint-material-layers/stock.nwgraph",1000,1000),
           "wormhole":("samples/theta/wormhole.nwgraph",1000,146086),
           "return":("fixtures/nw06/retained-clothing/full-red-v1.nwgraph",1000,30000)}
    template=source.nodes["shot"]
    source.nodes={key:node for key,node in source.nodes.items() if node.operator_id!="nw.film.clip"}
    previous="clips"
    for name,(path,duration,local) in clips.items():
        child=Path(path).name;(tmp_path/child).write_bytes((ROOT/path).read_bytes())
        node=deepcopy(template);node.node_id=name
        node.params={"duration":[str(duration)],"local_start":[str(local)],"label":[name],"production":[child]}
        node.inputs={"previous":(previous,"out")};source.nodes[name]=node;previous=name
    source.nodes["sequence"].inputs["clips"]=(previous,"out")
    song=mixed_score(sum(duration for _,duration,_ in clips.values()))
    score=nw13_audio.compile_to_nwas(song)
    (tmp_path/"silent-clock.song.json").write_text(json.dumps(song))
    source.nodes["score"].params["sha256"]=[sha256(score).hexdigest()]
    path=tmp_path/"mixed.nwgraph";path.write_text(compiler.emit_semantic_graph_text(source))
    return structural_program(compiler.load_graph(path),render_extent)


def test_diagnostic_stock_bunt_retained_reentry_has_disjoint_banks_and_no_product_successor(tmp_path):
    document,film,lowered,model=mixed_program(tmp_path)
    assert film.glare is None
    retained=nwp_retained.parse_ownership(model);raster=nwp_raster.parse_ownership(model,retained)
    rb,=retained.banks
    bb,=tuple(bank for bank in raster.banks if not bank.parts)
    tb,=tuple(bank for bank in raster.banks if bank.parts)
    assert len(retained.body_spans)==2 and len(raster.body_spans)==2
    assert not (rb.resources&bb.resources or rb.roots&bb.roots or rb.shaders&bb.shaders)
    assert all(not (tb.resources&bank.resources or tb.roots&bank.roots or tb.shaders&bank.shaders) for bank in (bb,rb))
    assert len(tb.parts)==3 and raster.part_table_ids
    assert all(tuple(model.frame[a:b])==rb.body for a,b in retained.body_spans)
    assert nwp.decode_package(nwp.encode_package(model),allow_dev=True)==model
    rows=delivery.raster_program_rows(document,film,model,lowered)
    assert all([o[0] for o in row["occurrences"]]==[2,5] for row in rows if row["slot"] in rb.shaders)
    assert all([o[0] for o in row["occurrences"]]==[1] for row in rows if row["slot"] in bb.shaders)
    assert all([o[0] for o in row["occurrences"]]==[4] for row in rows if row["slot"] in tb.shaders)
    # A valid alternative local offset still cannot inherit this source replay.
    frame=list(model.frame);at=[i for i,op in enumerate(frame) if op.opcode=="frame.select_cue"][-1]
    operands=list(frame[at].operands);operands[-1]=replace(operands[-1],value=30001)
    frame[at]=replace(frame[at],operands=tuple(operands));changed=replace(model,frame=frame)
    nwp.decode_package(nwp.encode_package(changed),allow_dev=True)
    with pytest.raises(ValueError,match="schedule disagrees with source"):
        delivery.raster_program_rows(document,film,changed,lowered)
