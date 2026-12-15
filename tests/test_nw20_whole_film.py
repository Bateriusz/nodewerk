"""One real film graph expands to frame-program fragments, never cue packages."""
import struct
from hashlib import sha256
from pathlib import Path
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools"))

import nw03_compiler as compiler
import nw20_composition as composition
import nw20_whole_film as whole


def _bunt_program(mixed=True, render_extent=(1920,1080)):
    path=(ROOT/"fixtures/release-samples/candytron-bunt-mixed/candytron-bunt-mixed.nwgraph" if mixed else
          ROOT/"samples/candytron-opening/candytron-opening.nwgraph")
    document=compiler.load_graph(path)
    film=composition.read(document)
    program=whole.lower_program(document,film,whole.overlay_atlas(film,render_extent),render_extent)
    return document,film,program


def _bunt_structural_package(mixed=True, render_extent=(1920,1080)):
    """Ordinary authored lowering with explicit non-release container fixtures."""
    from dataclasses import replace
    import nwp_package as nwp
    from test_nw03_package_contract import make_dxil_container
    _,film,(resources,params,init,frame,selected,generated,_)=_bunt_program(mixed,render_extent)
    roots=whole.program_roots(selected)
    root_ids=whole.shader_root_ids(init)
    shaders=[nwp.ShaderRecord(i,s.entry_point,s.target,
              make_dxil_container(shader_type={"cs_6_0":5,"vs_6_0":1,"ps_6_0":0}[s.target]),
              root_ids[i],s.family,*s.thread_group) for i,s in enumerate(generated,1)]
    capability=nwp.CapabilityRecord(**nwp.derive_capability_requirements(resources,init,frame,shaders,roots),
        compiler_fingerprint="sha256:v1:"+sha256(b"bunt structural fixture").hexdigest(),
        emitted_shader_targets=tuple(sorted({s.target for s in shaders})),
        required_init_instructions=tuple(sorted({op.opcode for op in init})),
        required_frame_instructions=tuple(sorted({op.opcode for op in frame})))
    capability=replace(capability,profile_fingerprint=capability.computed_profile_fingerprint())
    return nwp.NwpPackage(capability=capability,resources=resources,parameters=params,
        initialization=init,frame=frame,shaders=shaders,root_signatures=roots,
        audio_song=film.score,flags=nwp.AUDIO_EXTENSION_FLAG)


def test_actual_bunt_linked_sources_and_immutable_reentry():
    import nw06_raster as raster
    import nwp_package as nwp
    import nwp_raster
    folder=ROOT/"fixtures/release-samples/candytron-bunt-mixed"
    actual=(ROOT/"samples/candytron-opening/bunt.nwgraph").read_bytes()
    assert (folder/"bunt.nwgraph").read_bytes()==actual
    assert (folder/"stock.nwgraph").read_bytes()==(ROOT/"fixtures/release-samples/joint-material-layers/stock.nwgraph").read_bytes()
    expected=actual.replace(b"param scale -0.9961090087890625 ",b"param scale -0.875 ",1).replace(
        b"0.69439697265625,0.3581695556640625",b"0.625,0.3581695556640625",1)
    assert (folder/"bunt-edited.nwgraph").read_bytes()==expected
    _,film,(_,params,init,frame,roots,generated,maximum)=_bunt_program()
    assert [(c.start,c.end,c.local_start) for c in film.clips]==[
        (0,174542,0),(174542,175542,0),(175542,176542,40000),(176542,216542,30000)]
    assert film.end==film.score_end==216542 and film.titles==() and film.credit is None
    package=_bunt_structural_package()
    proof=nwp_raster.parse_ownership(package)
    assert len(proof.banks)==2 and len(proof.body_spans)==3 and maximum>0
    a,b=proof.banks
    assert not (a.resources&b.resources or a.roots&b.roots or a.shaders&b.shaders)
    bodies=[tuple(frame[start:stop]) for start,stop in proof.body_spans]
    assert bodies[0]==bodies[2]==a.body and bodies[1]==b.body
    assert all(len(body)==19 for body in bodies)
    assert all(sum(op.opcode=="init.create_resource" and op.operands[0].value==rid for op in init)==1
               for rid in proof.resource_ids)
    assert [p for p in params if p.name=="time"]==[whole.param(1,"time","uint",bytes(4),"frame")]
    assert not any(p.name.startswith("nw06.") for p in params)
    starts=[i for i,op in enumerate(frame) if op.opcode=="frame.select_cue"]
    suffixes=[frame[end-8:end] for end in (*starts[1:],len(frame))]
    assert suffixes==[suffixes[0]]*4
    assert suffixes[0][:3]==[whole.ins("frame.global_clock"),whole.root(),whole.constants()]
    assert all(sum(op.opcode=="frame.present" for op in frame[start:end])==1
               for start,end in zip(starts,(*starts[1:],len(frame)),strict=True))
    root_ids=whole.shader_root_ids(init)
    assert {root_ids[i] for i in a.shaders}==a.roots
    a_seed=next(i for i in a.shaders if generated[i-1].entry_point=="RasterSeedCS")
    b_seed=next(i for i in b.shaders if generated[i-1].entry_point=="RasterSeedCS")
    assert generated[a_seed-1].hlsl_sha256!=generated[b_seed-1].hlsl_sha256
    a_scene=raster.read(compiler.load_graph(folder/"bunt.nwgraph"))
    assert a_scene.source_time(60000)==(55125,22528)
    assert nwp.decode_package(nwp.encode_package(package),allow_dev=True)==package


def test_actual_bunt_one_cue_has_no_unused_prepared_or_child_present():
    import nwp_package as nwp
    import nwp_raster
    _,film,_=_bunt_program(False)
    assert [(c.start,c.end,c.local_start) for c in film.clips]==[(0,174542,0)]
    package=_bunt_structural_package(False)
    proof=nwp_raster.parse_ownership(package)
    assert len(proof.banks)==1 and len(proof.body_spans)==1
    assert 7 not in {r.resource_id for r in package.resources}
    assert not any(p.type=="film_scene_v1" for p in package.parameters)
    assert sum(op.opcode=="frame.present" for op in package.frame)==1
    assert package.root_signatures[0].bindings==whole.BINDINGS
    assert nwp.decode_package(nwp.encode_package(package),allow_dev=True)==package


def test_actual_bunt_mixed_rejects_foreign_bank_clock_and_global_suffix():
    from dataclasses import replace
    import nwp_package as nwp
    package=_bunt_structural_package()
    import nwp_raster
    a,b=nwp_raster.parse_ownership(package).banks
    changes=(("frame.set_indexed_mesh",0,b.vertex),
             ("frame.set_graphics_descriptor_table",2,b.images[0]),
             ("frame.set_render_targets",0,b.color),
             ("frame.set_graphics_root_signature",0,b.graphics_root),
             ("frame.set_timeline",0,0))
    for opcode,operand,value in changes:
        frame=list(package.frame)
        at=next(i for i,op in enumerate(frame) if op.opcode==opcode)
        args=list(frame[at].operands);args[operand]=replace(args[operand],value=value)
        frame[at]=replace(frame[at],operands=tuple(args))
        with pytest.raises(nwp.PackageValidationError):nwp.encode_package(replace(package,frame=frame))
    frame=list(package.frame)
    at=next(i for i,op in enumerate(frame) if op.opcode=="frame.global_clock")
    del frame[at]
    with pytest.raises(nwp.PackageValidationError):nwp.encode_package(replace(package,frame=frame))
    frame=list(package.frame)
    at=next(i for i,op in enumerate(frame) if op.opcode=="frame.global_clock")+2
    frame[at]=whole.ins("frame.set_root_constants",("u32",0),("resource_ref",1),("u32",1))
    with pytest.raises(nwp.PackageValidationError):nwp.encode_package(replace(package,frame=frame))
    changed=replace(package,parameters=[*package.parameters,whole.param(1000,"nw06.params.1.time","uint",bytes(4),"frame")])
    with pytest.raises(nwp.PackageValidationError):nwp.encode_package(changed)


@pytest.mark.parametrize("render_extent", whole.RENDER_PROFILES.values(), ids=whole.RENDER_PROFILES)
@pytest.mark.parametrize("mixed", (False, True))
def test_linked_raster_profiles_preserve_authority_and_exact_canvas(render_extent,mixed):
    import nwp_package as nwp
    import nwp_raster
    import nw06_raster
    document,film,(_,_,_,frame,_,_,maximum)=_bunt_program(mixed,render_extent)
    package=_bunt_structural_package(mixed,render_extent)
    assert nwp.decode_package(nwp.encode_package(package),allow_dev=True)==package
    proof=nwp_raster.parse_ownership(package)
    assert all((bank.width,bank.height)==render_extent for bank in proof.banks)
    assert next(r for r in package.resources if r.resource_id==2).size_bytes==16*render_extent[0]*render_extent[1]
    assert (7 in {r.resource_id for r in package.resources})==mixed
    assert (maximum>0)==mixed
    assert package.audio_song==film.score
    for ordinal,child in whole.raster_inputs(film).items():
        expected=nw06_raster.lower_program(child,extent=render_extent)
        viewport=next(op for op in expected.frame_body if op.opcode=="frame.set_viewport_scissor")
        starts=[i for i,op in enumerate(frame) if op.opcode=="frame.select_cue"]
        begin=starts[ordinal]+1
        end=starts[ordinal+1] if ordinal+1<len(starts) else len(frame)
        assert next(op for op in frame[begin:end] if op.opcode==viewport.opcode)==viewport
    # Resolution projection does not rewrite the editable input or its identity.
    original,original_film,_=_bunt_program(mixed)
    assert document.semantic_identity()==original.semantic_identity()
    assert film==original_film


def test_linked_procedural_table_is_checked_before_shader_cache(monkeypatch, tmp_path):
    """The compiler must recognize and validate the typed table before any DXC work."""
    from types import SimpleNamespace
    import nw06_retained_layout as abi
    from nwp_raster import RasterError

    # Exercise just the fingerprint boundary. A malformed RDL12 record after a
    # scalar must reach the real table reader before creating a shader cache.
    parameters = [whole.param(1, "time", "uint", bytes(4), "frame"),
                  whole.param(10, "nw.buffer.init.10", abi.V12_TABLE_TYPE, bytes(4))]
    document = SimpleNamespace(source_name="neutral.nwgraph",
                               semantic_identity=lambda: SimpleNamespace(digest="fixture", is_test=False))
    film = SimpleNamespace(clips=(), score=b"")
    monkeypatch.setattr(whole, "lower_program", lambda *a, **kw: ([], parameters, [], [], (), [], 0))
    monkeypatch.setattr(compiler, "resolve_dxc", lambda _: "fixture")
    monkeypatch.setattr(compiler, "query_dxc_version", lambda _: "fixture")
    monkeypatch.setattr(compiler, "ShaderCache", lambda _: pytest.fail("unvalidated table reached shader cache"))
    with pytest.raises(RasterError, match="RDL12 table byte capacity"):
        whole.compile_whole(document, film, b"", dxc=None, cache_dir=None, optimization="O2",
                            allow_unpinned_dxc=True, stage=tmp_path)


def test_linked_raster_rejects_unsupported_output_profiles_before_dxc(monkeypatch,tmp_path):
    document,film,_=_bunt_program()
    def forbidden(*args,**kwargs):
        pytest.fail("unsupported mixed extent reached the offline compiler")
    monkeypatch.setattr(compiler,"resolve_dxc",forbidden)
    for extent in ((1280,720),(4096,2160),(2160,3840)):
        with pytest.raises(ValueError,match="unsupported whole-film output raster"):
            whole.compile_whole(document,film,whole.overlay_atlas(film,extent),dxc=None,
                cache_dir=tmp_path,optimization="O2",allow_unpinned_dxc=True,stage=tmp_path,render_extent=extent)


def test_actual_cube_single_film_program_and_overlay_assets(monkeypatch):
    def forbidden(*args,**kwargs):
        raise AssertionError("an individual cue cannot compile a standalone NWP")
    monkeypatch.setattr(compiler,"compile_package",forbidden)
    doc=compiler.load_graph(ROOT/composition.GRAPH)
    film=composition.read(doc)
    assert len(film.clips)==15 and len(film.titles)==9
    assert sha256(film.score).hexdigest()=="edd6009fd53fa826f48143808e52626f2d1480f871bd7c46fb34a46a55b4c53d"
    count=1
    for i,clip in enumerate(film.clips):
        data,scratch,shaders,frame=whole.scene_program(clip,i,16+i,count)
        count+=len(shaders)
        assert [x.value for x in frame[0].operands]==[clip.start,clip.end,clip.local_start]
        assert scratch>0 and data[4] in (1,2,3)
        assert any(p.opcode=="frame.dispatch" for p in frame)
        assert not any(p.opcode=="frame.present" for p in frame)
    assert film.clips[4].start==1974862 and film.clips[5].start==2633149
    atlas=whole.overlay_atlas(film)
    assert struct.unpack_from("<7I",atlas)==(whole.ATLAS_MAGIC,9,10368023,10368023,9,1920,1080)
    assert film.end==film.score_end and film.credit is None
    masks=[]
    for i,title in enumerate(film.titles):
        begin,end,x,y,w,h,offset,_,_,_ = whole.ATLAS_TITLE.unpack_from(atlas,28+40*i)
        assert (begin,end)==(title.start,title.end)
        assert (x,y,w,h)==composition.title_output_pixels(title)[0]
        raster=atlas[4*offset:4*offset+w*h]
        assert raster==bytes(composition.title_output_pixels(title)[1])
        masks.append(((x,y,w,h),raster))
    assert len(atlas)==4*offset+((w*h+3)//4)*4  # no hidden coda/metadata payload
    left,right=film.titles[-2:]
    assert (left.start,left.end)==(right.start,right.end)==(9956594,10285737)
    assert (left.fade_in,left.fade_out)==(right.fade_in,right.fade_out)==(.1,.9)
    assert composition.ink_bounds(*masks[-2])==(59,991,690,1054)
    assert composition.ink_bounds(*masks[-1])==(1356,991,1861,1049)
    assert masks[-2][0][1]==masks[-1][0][1]==974
    doc.nodes["title_7"].params["begin"]= ["9956600"]
    doc.nodes["title_7"].params["fade_in"]= ["0.15"]
    updated=composition.read(doc)
    bound,mirror=updated.titles[-2:]
    assert (bound.start,bound.fade_in)==(mirror.start,mirror.fade_in)==(9956600,.15)


def test_native_profiles_preserve_authored_masks_cues_and_normalized_post():
    import math
    import re

    document=compiler.load_graph(ROOT/composition.GRAPH)
    film=composition.read(document)
    clip=film.clips[5]  # c_pre_d exercises native depth-aware post and partition data.
    reference_atlas=whole.overlay_atlas(film)
    baseline=whole.scene_program(clip,5,21,1)
    assert whole.RENDER_PROFILES=={"1080p":(1920,1080),"1440p":(2560,1440),"2160p":(3840,2160)}

    def medium_taps(source):
        row=re.search(r"static const float4 dofMedium\[\d+\]=\{([^\n]+)\};",source)[1]
        return [tuple(map(float,v.split(","))) for v in re.findall(r"float4\(([^)]+)\)",row)]

    base_taps=medium_taps(baseline[2][0].hlsl)
    for name,(width,height) in whole.RENDER_PROFILES.items():
        extent=width,height
        scale=height/1080
        atlas=whole.overlay_atlas(film,extent)
        assert struct.unpack_from("<7I",atlas)==(whole.ATLAS_MAGIC,9,10368023,10368023,9,width,height)
        title_shader=whole.overlay_shader(extent).hlsl
        assert f"id.x>={width}u || id.y>={height}u" in title_shader
        assert f"id.y*{width}u+id.x" in title_shader
        assert f"titleAtlas[5]!={width}u || titleAtlas[6]!={height}u" in title_shader
        if name=="1080p":
            assert atlas==reference_atlas
            assert title_shader==(ROOT/"shaders/nw13/film_composition.hlsl").read_text(encoding="utf-8")
        else:
            assert title_shader!=whole.overlay_shader().hlsl
        margins=[]
        for row in (7,8):
            begin,end,x,y,w,h,offset,fade_in,fade_out,_=whole.ATLAS_TITLE.unpack_from(atlas,28+row*40)
            assert (begin,end)==(9956594,10285737)
            assert struct.pack("<2f",fade_in,fade_out)==struct.pack("<2f",.1,.9)
            ink=composition.ink_bounds((x,y,w,h),atlas[4*offset:4*offset+w*h])
            assert abs(ink[1]/scale-991)<=1.0
            margins.append(ink[0] if row==7 else width-ink[2])
        assert margins[0]==margins[1] and abs(margins[0]/scale-59)<=1.0

        scene,scratch,shaders,commands=whole.scene_program(clip,5,21,1,extent)
        assert scene==baseline[0]  # all scene/NFS1 inputs are identical, not rewritten.
        assert [x.value for x in commands[0].operands]==[2633149,3291436,0]
        main=next(i for i in commands if i.opcode=="frame.dispatch" and i.operands[3].value==1)
        assert [i.value for i in main.operands[:3]]==[width//8,height//8,1]
        source=shaders[0].hlsl
        assert f"#define FRAME_WIDTH {width}" in source and f"#define FRAME_HEIGHT {height}" in source
        if name=="1080p":
            assert source==baseline[2][0].hlsl and "SCREEN_REFERENCE_SCALE" not in source
        else:
            assert "*SCREEN_REFERENCE_SCALE" in source and "BLUR_RADIUS*FRAME_HEIGHT/1080.0" in source
            for actual,base in zip(medium_taps(source),base_taps,strict=True):
                assert math.isclose(actual[0],base[0]*scale,abs_tol=1e-7)
                assert math.isclose(actual[1],base[1]*scale,abs_tol=1e-7)
                assert actual[2:]==base[2:]
        prepared,_=whole.film_scene_table.prepared_layout_from_blob(scene,False)
        assert scratch==prepared+whole.film_surface_screen.scratch_bytes(*extent,True)


def test_native_uhd_partition_label_allows_a_nonpartition_production():
    from dataclasses import replace

    extent=whole.RENDER_PROFILES["2160p"]
    # Labels are independent of the referenced production. Keep the authored
    # c_pre_d label and choose existing content, with and without analytic
    # surfaces, that fits the same clip and score timeline.
    for source in ("c_intro.production.json","c_post_c.production.json"):
        document=compiler.load_graph(ROOT/composition.GRAPH)
        selected=composition.read(document).clips[5]
        document.nodes[selected.node].params["production"]=[source]
        clip=composition.read(document).clips[5]
        assert (clip.label,clip.start,clip.end,clip.local_start)==(
            selected.label,selected.start,selected.end,selected.local_start)
        assert clip.target!=selected.target
        actual=whole.scene_program(clip,5,21,71,extent,partition_stack=True)
        ordinary=whole.scene_program(replace(clip,label="arbitrary clip"),5,21,71,extent,
                                    partition_stack=True)
        data,_,shaders,_=actual
        assert data[4]!=3 and "bool tracePartition(" not in shaders[0].hlsl
        assert actual==ordinary


def test_native_uhd_canonical_partition_kernel_promotion_stays_exact():
    expected={
        5:(71,"30a0c512febf8bb806899e78f2db4a31f0a25b56c2f12e5d802b30501e990142"),
        6:(92,"fe7d665b5ad1300de45f1eba723752081eb361491b9fe38c4c4590f41eb3d9bd"),
        9:(148,"93349e26e8bfbe9e16c05922284680d043075939f702d40eb2ca5656fb1e8cbb"),
        10:(169,"0e88be5db89fc1e8ce1aad756b8a9befa249983e6ff431b1505c9492c78a9519"),
    }
    extent=whole.RENDER_PROFILES["2160p"]
    film=composition.read(compiler.load_graph(ROOT/composition.GRAPH))
    for index,(slot,digest) in expected.items():
        args=(film.clips[index],index,16+index,slot,extent)
        ordinary=whole.scene_program(*args)
        promoted=whole.scene_program(*args,partition_stack=True)
        assert promoted[0][4]==3 and promoted[:2]==ordinary[:2]
        assert promoted[2][0].hlsl_sha256==digest
        assert promoted[2][1:]==ordinary[2][1:]
        assert promoted[3]==ordinary[3]
