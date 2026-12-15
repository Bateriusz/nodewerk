"""Neutral authored post ownership; synthetic containers do not claim GPU output."""
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import struct
import sys
from types import SimpleNamespace

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"tools"),str(ROOT/"tools/ci")]
import film_glare_wire as glare
import nw03_compiler as compiler
import nw08_editor as editor
import nw20_composition as composition
import nw20_whole_film as whole
import nwp_package as nwp
from ci.film_role_demand import authored_cues, known_material_markers, resolve
from test_ci_point_shadow_programs import film_control
from test_nw03_package_contract import make_dxil_container


def recipe(**changes):
    return dict(version=1,owner=101,**{"pass":31},flags=0,interval=[3000,9000],
                threshold=96,tint=[160,224,255],radii=[.01,.005],gains=[1.375,1.375],smooth=.75)|changes


def document(folder, *, selected=True, fracture=False):
    doc,_=film_control(folder,selected=selected)
    if fracture:
        from test_nw13_film_quad_fracture import FIXTURE,edit
        child=compiler.load_graph(FIXTURE)
        edit(child,lambda p:p["rendering"].update(width=1920,height=1080))
        child.settings.update(nw05_output_width="1920",nw05_output_height="1080")
        (folder/"selected.nwgraph").write_text(editor.emit_graph_text(child),encoding="utf-8")
    doc.nodes["sequence"].version="2.0.0"
    doc.nodes["sequence"].params["glare"]=[json.dumps(recipe())]
    path=folder/"neutral-film.nwgraph"
    path.write_text(editor.emit_graph_text(doc),encoding="utf-8")
    doc=compiler.load_graph(path)
    return doc,composition.read(doc)


def program(doc,film,extent=(1920,1080)):
    return whole.lower_program(doc,film,whole.overlay_atlas(film,extent),extent)


def mixed_source(folder, *, hierarchy=False, retained_sampling=False):
    """Reuse a neutral mixed master and choose the ordinary typed raster leaf."""
    doc,_=document(folder,selected=False)
    if hierarchy:
        from test_nw06_raster_hierarchy import hierarchy_document

        child = hierarchy_document()
        # Both occurrences keep the leaf's absolute projection origin at zero.
        # Reentry advances its local clock instead of restarting the same track.
        child.nodes["render"].params["duration_ticks"] = ["14400"]
        camera = json.loads(child.nodes["camera"].params["recipe"][0])
        camera["windows"][0].update(local_end=14400, cut_end_q16=3*65536)
        child.nodes["camera"].params["recipe"] = [json.dumps(camera)]
        doc.nodes["color"].params["local_start"] = ["2400"]
        doc.nodes["wall"].params["local_start"] = ["9600"]
        doc.nodes["neutral"].params["production"] = ["selected.nwgraph"]
        doc.nodes["wall"].params["production"] = ["stock.nwgraph"]
        window = [4800, 9600]  # Two SDF occurrences share one post bank.
    else:
        leaf = ("fixtures/nw06/retained-sampled-recipe/neutral-raw.nwgraph" if retained_sampling
                else "fixtures/graphs/channels15/neutral-group-deformation.nwgraph")
        child = compiler.load_graph(ROOT/leaf)
        window = [4800, 7200]
    child.settings.update(nw06_output_width="1920",nw06_output_height="1080")
    (folder/"stock.nwgraph").write_text(editor.emit_graph_text(child),encoding="utf-8")
    doc.nodes["sequence"].params["glare"]=[json.dumps(recipe(interval=window))]
    path=folder/"neutral-film.nwgraph"
    path.write_text(editor.emit_graph_text(doc),encoding="utf-8")
    return compiler.load_graph(path)


def mixed_document(folder):
    doc = mixed_source(folder)
    return doc,composition.read(doc)


def test_rpt7_glare_is_reserved_before_any_linked_source_reader(tmp_path, monkeypatch):
    import nw06_raster_hierarchy_catalog as catalog

    doc = mixed_source(tmp_path, hierarchy=True)
    no_glare = deepcopy(doc)
    del no_glare.nodes["sequence"].params["glare"]
    receipts = []

    class FirstReaderReached(RuntimeError):
        pass

    def first_reader(*args):
        assert receipts and receipts[-1]["actual_roles"] == 0
        raise FirstReaderReached

    monkeypatch.setattr(composition, "_source_graph", first_reader)
    for candidate in (no_glare, doc):
        with pytest.raises(FirstReaderReached):
            composition.read(candidate, observe_budget=receipts.append)
    baseline, with_glare = receipts
    bank, = [row for row in with_glare["banks"] if row["family"] == "global_glare"]
    assert bank["role_reservation"] == 8 and bank["source_reservation"] == 40200
    assert bank["actual"] is None and bank["construction"] is None
    assert baseline["reserved_roles"] + 8 == with_glare["reserved_roles"]
    assert baseline["reserved_source_bytes"] + 40200 == with_glare["reserved_source_bytes"]
    monkeypatch.setattr(catalog, "MASTER_ROLE_LIMIT", baseline["reserved_roles"])
    receipts.clear()

    def forbidden(*args):
        pytest.fail("overbooked Glare reservation reached a linked source reader")

    monkeypatch.setattr(composition, "_source_graph", forbidden)
    with pytest.raises(compiler.CompilerError, match="complete linked role reservation"):
        composition.read(doc, observe_budget=receipts.append)
    assert receipts == []


def hierarchy_glare_wire_cases(folder):
    """Actual mixed lowering and wire parity, with synthetic checker payloads."""
    from test_nw20_cue_package_wire import _set_u32, _with_param

    doc = mixed_source(folder, hierarchy=True)
    admission = []
    film = composition.read(doc, observe_budget=admission.append)
    assert [(film.clips[i].start, film.clips[i].end, film.clips[i].local_start)
            for i in (1, 4)] == [(2400, 4800, 2400), (9600, 12000, 9600)]
    extent = (1920, 1080)
    receipts = []
    data = whole.lower_program(doc, film, whole.overlay_atlas(film, extent), extent,
                               observe_budget=receipts.append)
    initial, complete = receipts
    assert admission == [initial]
    bank, = [row for row in complete["banks"] if row["family"] == "global_glare"]
    assert bank["actual"] == {"roles": 8, "source_bytes": 40200, "maximum_role_bytes": 5025}
    assert bank["construction"]["roles"] == 8 and bank["construction"]["source_bytes"] == 40200
    assert complete["section_counts"]["SHDR"] == complete["actual_roles"] == len(data[5])
    raster_bank, = [row for row in complete["banks"] if row["family"] == "hierarchy_rpt7"]
    assert raster_bank["occurrences"] == [1, 4]
    model = structural_package(doc, film, program_data=data)
    check_hierarchy_glare_replay(doc, film, model, data, raster_bank["occurrences"])
    entries = {s.shader_id: s.entry_point for s in model.shaders}
    glare_slots = [op.operands[-1].value for op in model.frame if op.opcode == "frame.dispatch"
                   and entries[op.operands[-1].value] in glare.STAGES]
    assert len(glare_slots) == 16 and glare_slots[:8] == glare_slots[8:]
    assert tuple(entries[slot] for slot in glare_slots[:8]) == glare.STAGES
    encoded = nwp.encode_package(model)
    assert model.flags == 12 and model.version_minor == 3
    assert any(p.type == "raster_parts_v7" for p in model.parameters)
    yield "rpt7-glare-mixed", encoded, None
    yield ("rpt7-glare-mixed-overlap", _with_param(encoded, model, glare.PARAMETER,
                                               lambda value: _set_u32(value, 20, 4799)), "package_film_cue_schedule")

    # Exercise the actual-extent reservation and a final PARM rejection in
    # the same owner. No complete observation may survive the failure.
    other_extent = (2560, 1440)
    rejected = []
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(nwp, "MAX_LINKED_FILM_PARAMETER_BYTES", 6)
        with pytest.raises(ValueError, match="complete linked-film PARM"):
            whole.lower_program(doc, film, whole.overlay_atlas(film, other_extent), other_extent,
                                observe_budget=rejected.append)
    prospective, = rejected
    assert prospective["extent"] == [2560, 1440] and prospective["section_counts"] is None
    bank, = [row for row in prospective["banks"] if row["family"] == "global_glare"]
    assert (bank["source_reservation"], bank["role_reservation"]) == whole.glare_source_reservation(other_extent)


def check_hierarchy_glare_replay(doc,film,model,data,raster_occurrences):
    import raster_shader_verify as shader_replay
    import release_sample_delivery as delivery

    rows=delivery.raster_program_rows(doc,film,model,data)
    slots=[row for row in rows if row["entry"] in glare.STAGES]
    assert tuple(row["entry"] for row in slots)==glare.STAGES
    expected=[[i,sha256(film.clips[i].graph.encode()).hexdigest()] for i in (2,3)]
    assert all(row["occurrences"]==expected for row in slots)
    assert all([i for i,_ in row["occurrences"]]==raster_occurrences for row in rows
               if row["entry"]=="RasterVS")
    assert next(row for row in rows if row["entry"]=="FilmCompose")["occurrences"]==[]

    observed=[]

    class ContractReplay:
        def verify(self,*,hlsl,slot,actual_dxil,entry_point,target,thread_group,family):
            shader_replay.role_contract(entry_point,target,thread_group,family)
            observed.append((entry_point,hlsl,slot,actual_dxil))
            return {}

    # Enter the actual mixed-film receipt path with a neutral descriptor-level
    # reader. Synthetic payloads never enter the real-DXC comparison.
    cap=replace(model.capability,toolchain_dxc_version="1.8.2407.7",toolchain_identity="dxc:1.8.2407.7")
    delivery.replay_raster_candidates(film,replace(model,capability=cap),rows,
                                    SimpleNamespace(raster_replay=ContractReplay()),"neutral-rpt7-glare")
    assert observed==[(row["entry"],row["hlsl"],row["ordinal"],shader.blob)
                      for row,shader in zip(rows,model.shaders,strict=True)]
    for descriptor in (("FilmGlareUnknown","cs_6_0",(8,8,1),whole.FAMILY),
                       (glare.STAGES[0],"ps_6_0",(8,8,1),whole.FAMILY),
                       (glare.STAGES[0],"cs_6_0",(64,1,1),whole.FAMILY),
                       (glare.STAGES[0],"cs_6_0",(8,8,1),"compute.nw06.raster_init")):
        with pytest.raises(ValueError,match="unsupported entry, target, thread group or family"):
            shader_replay.role_contract(*descriptor)

    frame=list(model.frame)
    glare_id=slots[0]["slot"]
    dispatches=[i for i,op in enumerate(frame)
                if op.opcode=="frame.dispatch" and op.operands[-1].value==glare_id]
    first,second=dispatches
    for at,replacement in ((first-1,whole.barrier(whole.OUTPUT)),(second,frame[second+2])):
        changed=frame.copy()
        changed[at]=replacement
        with pytest.raises(ValueError,match="invalid global Glare or compositor suffix"):
            delivery.raster_role_sources(film,replace(model,frame=changed))


def structural_package(doc,film,extent=(1920,1080),*,program_data=None):
    resources,params,init,frame,selected,generated,maximum=(program_data if program_data is not None else program(doc,film,extent))
    roots=whole.program_roots(selected)
    root_ids=whole.shader_root_ids(init)
    shaders=[nwp.ShaderRecord(i,s.entry_point,s.target,
             make_dxil_container(shader_type={"cs_6_0":5,"vs_6_0":1,"ps_6_0":0}[s.target]),root_ids[i],s.family,*s.thread_group)
             for i,s in enumerate(generated,1)]
    capability=nwp.CapabilityRecord(**nwp.derive_capability_requirements(resources,init,frame,shaders,roots),
        compiler_fingerprint="sha256:v1:"+sha256(b"neutral glare wire fixture").hexdigest(),
        emitted_shader_targets=tuple(sorted({s.target for s in shaders})),
        required_init_instructions=tuple(sorted({op.opcode for op in init})),
        required_frame_instructions=tuple(sorted({op.opcode for op in frame})))
    capability=replace(capability,profile_fingerprint=capability.computed_profile_fingerprint())
    return nwp.NwpPackage(capability=capability,resources=resources,parameters=params,
        initialization=init,frame=frame,shaders=shaders,root_signatures=roots,
        audio_song=film.score,flags=nwp.linked_film_flags(params,mixed_glare=len(roots)>1 and film.glare is not None))


def wire_cases(folder):
    """Share the existing cue test's single fresh public C++ reader build."""
    from test_nw20_cue_package_wire import (_change_section,_frame_change,_set_u32,
                                           _swapped_frame,_with_param,_with_value)
    doc,film=document(folder)
    for label,extent in whole.RENDER_PROFILES.items():
        candidate=replace(film,end=film.score_end+100,credit="Neutral coda") if label=="1080p" else film
        model=structural_package(doc,candidate,extent)
        data=nwp.encode_package(model)
        yield "glare-"+label,data,None
        wrong_resources=[replace(r,size_bytes=r.size_bytes-4) if r.resource_id==7 else r for r in model.resources]
        yield "glare-short-"+label,_change_section(data,nwp.SECTION_RESOURCES,nwp._encode_resources(wrong_resources)),"package_film_cue_schedule"
        if label!="1080p":
            continue
        entries={s.shader_id:s.entry_point for s in model.shaders}
        first=next(i for i,op in enumerate(model.frame) if op.opcode=="frame.dispatch"
                   and entries[op.operands[-1].value]=="FilmGlareGrab")
        prefix=first-glare.PREFIX_COMMANDS
        category="package_film_cue_schedule"
        yield "glare-clock",_swapped_frame(data,model,prefix,first+2*len(glare.STAGES)+2),category
        yield "glare-reuse-order",_frame_change(data,model,first-1,lambda op:_with_value(op,1,2)),category
        yield "glare-stage-order",_frame_change(data,model,first+1,lambda op:_with_value(op,1,2)),category
        yield "glare-foreign-input",_frame_change(data,model,prefix+4,lambda op:_with_value(op,2,16)),category
        yield "glare-aliased-stage",_swapped_frame(data,model,first+6,first+8),category
        yield "glare-work-extent",_frame_change(data,model,first+2,lambda op:_with_value(op,0,65)),category
        yield "glare-inactive-schedule",_with_param(data,model,glare.PARAMETER,lambda value:_set_u32(value,20,8999)),category
        for offset,word in ((0,0),(4,2),(8,0),(12,16),(16,1),(24,0xffffffff),(28,255),
                            (32,0xffffffff),(36,1),(40,0),(44,0x7f800000),(48,1),(56,0x3f800001)):
            yield (f"glare-wire-{offset}",_with_param(data,model,glare.PARAMETER,
                   lambda value,offset=offset,word=word:_set_u32(value,offset,word)),"package_film_glare")
    # One fresh reader/build receives the complete mixed ownership path and
    # independent checksummed boundary mutations, without compiling DXIL.
    doc,film=mixed_document(folder/"mixed")
    model=structural_package(doc,film)
    data=nwp.encode_package(model)
    assert model.version_minor==3 and model.flags==12
    yield "glare-mixed",data,None
    yield "glare-mixed-raster-overlap",_with_param(data,model,glare.PARAMETER,
        lambda value:_set_u32(value,20,4799)),"package_film_cue_schedule"
    no_flag=bytearray(data);struct.pack_into("<HI",no_flag,10,2,64)
    struct.pack_into("<I",no_flag,16,4)
    no_flag[-32:]=sha256(no_flag[:-32]).digest()
    yield "glare-mixed-legacy-flag",bytes(no_flag),"package_linked_film_extension_mismatch"
    wrong_version=bytearray(data);struct.pack_into("<H",wrong_version,10,2)
    wrong_version[-32:]=sha256(wrong_version[:-32]).digest()
    yield "glare-mixed-version",bytes(wrong_version),"package_linked_film_extension_mismatch"
    yield from hierarchy_glare_wire_cases(folder/"hierarchy")

    # Produce a neutral v9 sampled retained peer in the same mixed master.
    # Production distribution filters these retained rows out of the full
    # combined program before separately verifying their shader sources.
    from retained_sampling_shader_verify import demands
    doc=mixed_source(folder/"retained-sampling",retained_sampling=True)
    film=composition.read(doc)
    extent=(1920,1080)
    lowered=program(doc,film,extent)
    model=structural_package(doc,film,program_data=lowered)
    retained=demands(doc,film,model,lowered,extent)
    expected=[[i,sha256(film.clips[i].graph.encode()).hexdigest()] for i in (1,3)]
    assert retained and all(occurrences==expected and row.entry_point not in glare.STAGES
                            for _,occurrences,_,_,row in retained)
    yield "retained-sampling-glare-mixed",nwp.encode_package(model),None


def test_compose_versions_preserve_legacy_identity_and_reject_downgrades(monkeypatch):
    # This reads graph metadata only. It never admits a Cube scene or exports
    # the production; the full UHD promotion predicate remains unchanged.
    monkeypatch.delenv("NODEWERK_NW03_TEST_DIGEST",raising=False)
    cube=compiler.load_graph(ROOT/composition.GRAPH).semantic_identity()
    assert not cube.is_test
    assert cube.digest=="sha256:v1:95c78a5332aeaa44b5e5bcf17352b63c48863ec1dc107d41b8ece99174bdf891"
    legacy=compiler.load_graph(ROOT/"fixtures/nw08/linked-film/sequence.nwgraph")
    before=legacy.semantic_identity()
    explicit=deepcopy(legacy)
    explicit.nodes["sequence"].version="2.0.0"
    current=explicit.semantic_identity()
    assert not current.is_test and current.digest!=before.digest
    reopened,diagnostics=compiler.parse_graph_text(editor.emit_graph_text(explicit))
    assert not diagnostics and reopened.nodes["sequence"].version=="2.0.0"
    assert reopened.semantic_identity()==current and not reopened.nodes["sequence"].params

    for node_id,version,params,code in (
            ("sequence","1.0.0",{"glare":[json.dumps(recipe())]},"unknown_parameter"),
            ("sequence","3.0.0",{},"unknown_operator_version"),
            ("clock","2.0.0",{},"unknown_operator_version")):
        invalid=deepcopy(legacy)
        invalid.nodes[node_id].version=version
        invalid.nodes[node_id].params=params
        _,diagnostics=compiler.parse_graph_text(editor.emit_graph_text(invalid))
        assert any(row["code"]==code for row in diagnostics)
        with pytest.raises(compiler.CanonicalSourceRejected) as rejected:
            invalid.semantic_identity()
        assert any(row["code"]==code for row in rejected.value.diagnostics)


def test_compose_root_contract_precedes_source_and_metadata_work(monkeypatch):
    legacy=compiler.load_graph(ROOT/"fixtures/nw08/linked-film/sequence.nwgraph")
    for version in ("1.0.0","2.0.0"):
        valid=deepcopy(legacy)
        valid.nodes["sequence"].version=version
        assert composition.authored_duration(valid,primary=True)==12000
        assert composition.release_sample_end(valid)==12000

    def forbidden(*args,**kwargs):
        pytest.fail("invalid composition root reached source preparation")
    monkeypatch.setattr(composition,"_source_folder",forbidden)
    monkeypatch.setattr(composition,"_source_graph",forbidden)
    for version,params in (("1.0.0",{"glare":[json.dumps(recipe())]}),
                           ("3.0.0",{}),("2.0.0",{"foreign":["1"]}),
                           ("2.0.0",{"glare":["{}"]})):
        invalid=deepcopy(legacy)
        invalid.nodes["sequence"].version=version
        invalid.nodes["sequence"].params=params
        assert composition.authored_duration(invalid) is None
        with pytest.raises(ValueError):
            composition.release_sample_end(invalid)
        with pytest.raises(ValueError):
            composition.read(invalid,observe_source=forbidden)


def test_glare_recipe_has_closed_finite_authored_and_wire_domains():
    from film_shader_roles import validate_entry
    from test_ci_film_shader_roles import dump

    source=recipe()
    value=glare.parse(json.dumps(source))
    assert glare.read(value.wire())==value and len(value.wire())==60
    assert value.active_in(2999,3001) and not value.active_in(0,3000)
    assert value.active_in(8999,9000) and not value.active_in(9000,9001)
    assert value.radii==tuple(struct.unpack("<f",struct.pack("<f",x))[0] for x in source["radii"])
    for changed in (dict(version=True),dict(owner=0),dict(flags=1),{"pass":16},dict(extra=0),
                    dict(interval=[9000,3000]),dict(interval=[1,0xffffffff]),dict(threshold=255),
                    dict(tint=[256,0,0]),dict(radii=[0,.01]),dict(radii=[.01]),
                    dict(gains=[1e-100,1]),dict(smooth=float("nan"))):
        with pytest.raises((ValueError,ArithmeticError)):
            glare.parse(json.dumps(source|changed))
    duplicate=json.dumps(source).replace('"version": 1','"version": 1, "version": 1')
    with pytest.raises(ValueError,match="duplicate"):
        glare.parse(duplicate)
    valid=value.wire()
    for offset,word in ((0,0),(4,2),(8,0),(12,16),(16,1),(24,0xffffffff),(28,255),
                        (32,0xffffffff),(36,1),(40,0),(44,0x7f800000),(48,1),(56,0x3f800001)):
        changed=bytearray(valid);struct.pack_into("<I",changed,offset,word)
        assert glare.read(changed) is None,(offset,word)
    assert glare.read(valid[:-4]) is None and glare.read(valid+bytes(4)) is None
    for entry in glare.STAGES:
        validate_entry(dump(entry),entry)
        with pytest.raises(ValueError,match="scheduled Common"):
            validate_entry(dump("CSMain"),entry)


def test_glare_reuses_one_bounded_workspace_and_global_stage_bank(tmp_path):
    doc,film=document(tmp_path)
    for extent in whole.RENDER_PROFILES.values():
        resources,params,init,frame,_,shaders,maximum=program(doc,film,extent)
        value=next(p for p in params if p.type==glare.TYPE)
        assert value.parameter_id==9 and value.value==film.glare.wire()
        assert maximum==glare.scratch_bytes(*extent) and maximum<=nwp.MAX_BUFFER_BYTES
        assert [(r.resource_id,r.size_bytes) for r in resources if r.resource_id in (7,9)]==[(7,maximum),(9,60)]
        assert sum(op.opcode=="init.upload_resource" and op.operands[0].value==9 for op in init)==1
        starts=[i for i,op in enumerate(frame) if op.opcode=="frame.select_cue"]
        for i,(begin,end) in enumerate(zip(starts,(*starts[1:],len(frame)),strict=True)):
            entries=[shaders[op.operands[-1].value-1].entry_point for op in frame[begin:end] if op.opcode=="frame.dispatch"]
            selected=[name for name in entries if name in glare.STAGES]
            assert selected==list(glare.STAGES if i in (1,2,3) else ())
            assert entries[-1]=="FilmCompose"
            if selected:
                first=next(j for j in range(begin,end) if frame[j].opcode=="frame.global_clock")
                assert frame[first+6:first+8]==[whole.barrier(2),whole.barrier(7)]
        model=structural_package(doc,film,extent)
        assert nwp.decode_package(nwp.encode_package(model),allow_dev=True)==model
    # Omission retains the original scene/score/atlas roles and literal program.
    legacy_doc,_=film_control(tmp_path/"legacy")
    legacy=composition.read(legacy_doc)
    old=program(legacy_doc,legacy)
    removed=replace(film,glare=None)
    assert program(doc,removed)==old


def test_glare_keeps_coda_outside_the_effect_and_rejects_foreign_routes(tmp_path):
    doc,film=document(tmp_path)
    coda=replace(film,end=film.score_end+100,credit="Neutral coda")
    model=structural_package(doc,coda)
    assert nwp.decode_package(nwp.encode_package(model),allow_dev=True)==model
    last=max(i for i,op in enumerate(model.frame) if op.opcode=="frame.select_cue")
    assert [op.opcode for op in model.frame[last:]]==["frame.select_cue","frame.set_timeline",
        "frame.global_clock","frame.set_root_signature","frame.set_root_constants",
        "frame.set_descriptor_table","frame.set_descriptor_table","frame.barrier","frame.dispatch","frame.present"]
    with pytest.raises(ValueError,match="primary linked"):
        doc.nodes["sequence"].params["glare"]=[json.dumps(recipe(interval=[12000,12100]))]
        composition.read(doc)
    raster_doc,raster_film=mixed_document(tmp_path/"mixed")
    with pytest.raises(ValueError,match="cannot overlap a raster cue"):
        program(raster_doc,replace(raster_film,glare=film.glare))
    model=structural_package(raster_doc,raster_film)
    assert nwp.decode_package(nwp.encode_package(model),allow_dev=True)==model
    assert model.version_minor==3 and model.flags==12
    assert nwp.parameter_section_bytes(model.parameters)==len(nwp._encode_parameters(model.parameters))
    omitted=replace(raster_film,glare=None)
    original=structural_package(raster_doc,omitted)
    assert original.version_minor==2 and original.flags==4
    assert nwp.decode_package(nwp.encode_package(original),allow_dev=True)==original


def test_glare_roles_preserve_independent_scene_receiver_ownership(tmp_path):
    import point_shadow_shader_verify
    import quad_fracture_shader_verify
    from ci import release_sample_delivery
    for fracture in (False,True):
        doc,film=document(tmp_path/str(fracture),fracture=fracture)
        *_,frame,_,shaders,_=program(doc,film)
        cues=tuple(authored_cues(film))
        selected=resolve(frame,shaders,cues,known_markers=known_material_markers())
        posts=[row for row in selected if row.entry in glare.STAGES]
        assert [row.entry for row in posts]==list(glare.STAGES) and {row.cue for row in posts}=={1}
        for row in posts:
            source,root,features=release_sample_delivery._pattern_origin(film,row.authored,row.entry)
            assert (source,root)==(film.digest,"nw.film.compose") and features[0][:2]==["glare",1]
        if fracture:
            rows=quad_fracture_shader_verify.source_demands(film,frame,shaders)
        else:
            rows,_=point_shadow_shader_verify.source_demands(film,frame,shaders)
        assert len(rows)==9 and {row.cue for row in rows}=={0,2,4}
        wrong=list(frame)
        at=next(i for i,op in enumerate(wrong) if op.opcode=="frame.dispatch"
                and shaders[op.operands[-1].value-1].entry_point=="FilmGlareX0")
        peer=next(op for op in wrong if op.opcode=="frame.dispatch"
                  and shaders[op.operands[-1].value-1].entry_point=="FilmGlareY0")
        wrong[at]=peer
        with pytest.raises(ValueError,match="wrong global Glare"):
            resolve(wrong,shaders,cues,known_markers=known_material_markers())


def test_glare_studio_edit_save_reopen_and_invalid_change_rollback(tmp_path):
    from nw08_studio import StudioApplication
    from types import SimpleNamespace
    legacy=StudioApplication(editor.GraphEditorSession.open(
        ROOT/"fixtures/nw08/linked-film/sequence.nwgraph"),SimpleNamespace(apply_edit=lambda value:value))
    session=legacy.session
    original=(session.source_text,session.semantic_digest,session.snapshot_generation)
    assert session.node("sequence").version=="1.0.0"
    assert "glare" not in session.parameter_names("sequence")
    with pytest.raises(editor.EditorError,match="explicit nw.film.compose@2.0.0"):
        legacy.set_parameter("sequence","glare",json.dumps(recipe()))
    assert (session.source_text,session.semantic_digest,session.snapshot_generation)==original

    doc,film=document(tmp_path)
    app=StudioApplication(editor.GraphEditorSession.open(tmp_path/"neutral-film.nwgraph"),
                          SimpleNamespace(apply_edit=lambda value:value))
    assert app.session.node("sequence").version=="2.0.0"
    assert "glare" in app.session.parameter_names("sequence")
    before=app.session.source_text
    assert app.set_parameter("sequence","glare",json.dumps(recipe(threshold=128))).valid
    path=app.session.save(tmp_path/"edited.nwgraph")
    reopened=compiler.load_graph(path)
    assert reopened.nodes["sequence"].version=="2.0.0"
    updated=composition.read(reopened)
    assert updated.glare.threshold==128 and updated.score==film.score and updated.clips==film.clips
    fixed=app.session.source_text
    for invalid in (recipe(interval=[12000,12100]),recipe(flags=1),recipe(gains=[0,1e-100])):
        with pytest.raises(editor.EditorError):
            app.set_parameter("sequence","glare",json.dumps(invalid))
        assert app.session.source_text==fixed
    assert app.session.undo().valid and app.session.source_text==before
    assert app.session.node("sequence").version=="2.0.0"
    assert composition.read(app.session.document).glare==film.glare
