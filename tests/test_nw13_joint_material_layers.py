"""Portable controls for the same-child fixture, not a native capture receipt."""
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"tools"),str(ROOT/"tools/ci")]
import film_role_demand as demands
import joint_material_native as proof
import nw03_compiler as compiler
import nw08_editor as editor
import nw13_film
import nw20_composition
import nw20_whole_film

FIXTURE=ROOT/"fixtures/release-samples/joint-material-layers"


def program(master):
    document=compiler.load_graph(master)
    film=nw20_composition.read(document)
    size=(proof.WIDTH,proof.HEIGHT)
    return film,nw20_whole_film.lower_program(document,film,nw20_whole_film.overlay_atlas(film,size),size)


def test_native_fixture_source_drives_ordinary_matched_roles_and_packed_inputs():
    film,(_resources,parameters,_init,frame,_root,shaders,_scratch)=program(FIXTURE/"joint-material-layers.nwgraph")
    proof.check_sources(film)
    table={p.parameter_id:p.value for p in parameters if p.type=="film_scene_v1"}
    assert all(table[16+i]==table[16] for i in proof.ARMS)
    assert table[20]!=table[16]
    assert sha256(table[16]).hexdigest()=="aa1fc78527cfd219b751e8d70f967d440ce8d348588ff2996745545f2aaa7c64"
    for t,z in ((600,0x40414000),(1500,0x40457800)):
        expected=(0,0,z,0,0,0,0,0x3f800000,0,0x42340000,0x3fe38e39,0x3dcccccd,0x41a00000,t,t,0)
        assert all(proof.prepared_words(table[16+i],t)==expected for i in proof.ARMS)
    roles=demands.resolve(frame,shaders,tuple(demands.authored_cues(film)),known_markers=demands.known_material_markers())
    assert [(r.cue,r.entry,r.slot) for r in roles]==[
        (1,"FilmPrepare",5),(1,"FilmRefit",6),(1,"CSMain",4),(2,"CSMain",7),
        (3,"FilmPrepare",11),(3,"FilmRefit",12),(3,"CSMain",10),
        (5,"FilmPrepare",17),(5,"FilmRefit",18),(5,"CSMain",16)]


def test_portable_cpu_color_controls_keep_numeric_headroom_and_depth():
    oracles=[]
    for arm in ("stock","projected","layers","both"):
        document=compiler.load_graph(FIXTURE/(arm+".nwgraph"))
        oracles.append(nw13_film.FrameOracle(document,document.nodes["film"]))
    rows={}
    for t in proof.LOCAL:
        arms={i:{} for i in proof.ARMS}
        for p in proof.POINTS:
            x,y=p
            result=[p.sample(t,(x,y,x+1,y+1)) for p in oracles]
            assert all(depth==result[0][1] for _color,depth,_rest in result)
            for i,(rgba,_depth,_rest) in zip(proof.ARMS,(*result,result[3]),strict=True):
                arms[i][p]=tuple(map(proof.f32,rgba))
        rows.update({proof.global_tick(i,t):pixels for i,pixels in arms.items()})
    result=proof.compare_pixels(rows)
    assert result["q8"]=={600:(209,176,202),1500:(207,178,201)}
    assert result["q8_min_boundary_distance"]==.5
    assert result["min_clamp_headroom"]>.0075
    assert result["min_visible_projection"]>.044
    assert result["min_visible_layer"]>.032
    assert result["max_background_difference"]==0.
    # A full row taken from the genuine layer-only arm may be finite and
    # nonclipping, but the measured projected contribution disappears.
    wrong=dict(rows)
    wrong[proof.global_tick(proof.BOTH,600)]=rows[proof.global_tick(proof.LAYERS,600)]
    with pytest.raises(ValueError,match="wrong multiply|not visible"):
        proof.compare_pixels(wrong)


def _feature_edit(original,feature):
    changed=json.loads(original)
    if feature=="projected_surface":
        keys=changed[feature]["materials"]["plaster"]["layers"][0]["phase_track"]["keys"]
        keys[1]["value"][1]=.625
    else:
        changed[feature]["layers"][0]["base_rgb_q16"][0]+=256
    return json.dumps(changed,sort_keys=True,separators=(",",":"))


def _studio_save_reopen(child,raw):
    session=editor.GraphEditorSession.open(child)
    update=session.set_parameter("film","production",[raw])
    assert update.valid
    session.save(child)
    reopened=editor.GraphEditorSession.open(child)
    assert reopened.semantic_digest==update.semantic_digest
    assert reopened.node("film").params["production"]==[raw]


@pytest.mark.parametrize("feature",["projected_surface","screen_layers"])
def test_linked_edit_reaches_both_cues_but_not_ordinary_scene_or_clock(tmp_path,feature):
    project=tmp_path/"joint"
    shutil.copytree(FIXTURE,project)
    master=project/"joint-material-layers.nwgraph"
    original,before=program(master)
    knob=project/"both.nwgraph"
    source=editor.GraphEditorSession.open(knob).node("film").params["production"][0]
    initial_files={p.name:p.read_bytes() for p in project.iterdir()}
    _studio_save_reopen(knob,_feature_edit(source,feature))
    edited,after=program(master)
    assert before[:5]==after[:5] and original.score==edited.score
    assert [i for i,(a,b) in enumerate(zip(before[5],after[5],strict=True)) if a.hlsl!=b.hlsl]==[9,10,11,15,16,17]
    assert edited.clips[3].sources==edited.clips[5].sources!=original.clips[3].sources
    other="screen_layers" if feature=="projected_surface" else "projected_surface"
    changed=editor.GraphEditorSession.open(knob).node("film").params["production"][0]
    assert json.loads(changed)[other]==json.loads(source)[other]
    assert {p.name for p in project.iterdir() if p.read_bytes()!=initial_files[p.name]}=={knob.name}
    with pytest.raises(ValueError,match="feature data differs"):
        proof.check_sources(edited)
    _studio_save_reopen(knob,source)
    assert {p.name:p.read_bytes() for p in project.iterdir()}==initial_files
    assert program(master)[1]==before


def check_studio_edits_restore_ordinary_joint_export(tmp_path,dxc):
    """Called by the existing pinned Windows film shader qualification matrix."""
    import os
    import nodewerkc
    import nwp_package
    project=tmp_path/"editable"
    shutil.copytree(FIXTURE,project)
    child=project/"both.nwgraph"
    master=project/"joint-material-layers.nwgraph"
    source=editor.GraphEditorSession.open(child).node("film").params["production"][0]
    def export(label):
        dest=tmp_path/(label+".nwp")
        args=["export",str(master),str(dest),"--dxc",dxc,"--cache-dir",str(tmp_path/"cache")]
        if os.name!="nt":
            args.append("--allow-unpinned-dxc")
        assert nodewerkc.main(args)==0
        return dest.read_bytes()
    base=export("base")
    package=nwp_package.decode_package(base,allow_dev=os.name!="nt")
    for feature in ("projected_surface","screen_layers"):
        _studio_save_reopen(child,_feature_edit(source,feature))
        raw=export(feature)
        edited=nwp_package.decode_package(raw,allow_dev=os.name!="nt")
        assert edited.parameters==package.parameters and edited.frame==package.frame
        assert edited.audio_song==package.audio_song and edited.resources==package.resources
        assert [a.shader_id for a,b in zip(edited.shaders,package.shaders,strict=True) if a.blob!=b.blob]==[10,16]
        _studio_save_reopen(child,source)
        assert export("restored-"+feature)==base


def test_full_frame_sanity_covers_off_grid_pixels_across_chunk_boundary():
    import io
    import struct
    width,height=257,256
    points=((0,0),(1,255))
    pixel=struct.pack("<4f",-3.0,.25,2.0,1.0) # finite HDR is allowed
    raw=pixel*(width*height)
    good=proof._scan_rgba32f(io.BytesIO(raw),width,height,points)
    assert good=={"sha256":sha256(raw).hexdigest(),"finite_opaque_pixels":width*height,
                  "samples":[[x,y,list(struct.unpack("<4I",pixel))] for x,y in points]}
    for index,channel,word in ((23,0,0x7f800000),(65536,1,0x7fc00000),
                               (width*height-1,2,0xff800000),(65537,3,0x3f7fffff)):
        bad=bytearray(raw)
        struct.pack_into("<I",bad,index*16+channel*4,word)
        with pytest.raises(ValueError,match="full-frame RGBA32F"):
            proof._scan_rgba32f(io.BytesIO(bad),width,height,points)
    for wrong in (raw[:-16],raw+b"X"):
        with pytest.raises(ValueError,match="RGBA32F"):
            proof._scan_rgba32f(io.BytesIO(wrong),width,height,points)


def _sessions(digest,*,is_software=False):
    """Portable receipt shape/counterexample only, no native claim."""
    import struct

    oracles=[]
    for arm in ("stock","projected","layers","both"):
        document=compiler.load_graph(FIXTURE/(arm+".nwgraph"))
        oracles.append(nw13_film.FrameOracle(document,document.nodes["film"]))
    adapter=dict(adapter_vendor_id=0x1414,adapter_device_id=0x8c,adapter_subsystem_id=0,
                 adapter_luid_low=17,adapter_luid_high=-2,adapter_is_software=is_software,
                 driver_version="12.34.56.78",windows_build_number=26100)
    raw={}
    for i,oracle in zip(proof.ARMS,(*oracles,oracles[-1]),strict=True):
        for t in proof.LOCAL:
            points=[]
            for x,y in proof.POINTS:
                values=oracle.sample(t,(x,y,x+1,y+1))[0]
                points.append([x,y,list(struct.unpack("<4I",struct.pack("<4f",*values)))])
            # Whole-frame SHA sentinel computed from deterministic sample
            # rows, NOT a real full-frame readback or a Windows fixture run.
            raw[proof.global_tick(i,t)]=(points,sha256(json.dumps(points).encode()).hexdigest())
    results=[]
    for ticks in (proof.SEQUENCE,*((t,) for t in proof.RETURNS)):
        events=[{"event":"ready","adapter_identity_queried":True,"package_sha256":digest,**adapter}]
        events.extend({"event":"rendered","ok":True,"tick":t,"capture":True,"stats":True,"exit_code":0} for t in ticks)
        events.append({"event":"shutdown","ok":True,"fence_retired":True,"session_renders":len(ticks)})
        rows=[{"tick":t,"cue":proof._occurrence(t),"bytes":proof.FRAME_BYTES,"sha256":raw[t][1],
               "samples":raw[t][0],"finite_opaque_pixels":proof.WIDTH*proof.HEIGHT} for t in ticks]
        results.append({"elapsed_ms":50,"events":events,"captures":rows,"stats":{
            **adapter,"adapter_identity_queried":True,"fence_retired":True,"package_sha256":digest,
            "session_renders":len(ticks),"width":proof.WIDTH,"height":proof.HEIGHT}})
    return results


def test_stock_events_words_and_actual_observed_adapter_gate():
    import copy

    digest="a"*64
    stock=_sessions(digest)
    good=proof._session_proof(stock,digest)
    assert good["adapter_label"]=="observed Windows D3D12 adapter"
    assert good["capture_bytes_total"]==398131200
    assert good["capture_bytes_peak"]==331776000
    assert good["producer_checked_finite_opaque_pixels"]==24883200
    missing=copy.deepcopy(stock)
    missing[0]["captures"][0]["finite_opaque_pixels"]-=1
    with pytest.raises(ValueError,match="coverage or occurrence"):
        proof._session_proof(missing,digest)
    software=copy.deepcopy(stock)
    for case in software:
        case["events"][0]["adapter_is_software"]=case["stats"]["adapter_is_software"]=True
    assert proof._session_proof(software,digest)["adapter_label"]=="Microsoft WARP"
    for field in ("capture","stats","ok"):
        failed=copy.deepcopy(stock)
        failed[0]["events"][1][field]=False
        with pytest.raises(ValueError,match="render/readback"):
            proof._session_proof(failed,digest)
    failed=copy.deepcopy(stock)
    failed[0]["events"][-1]["fence_retired"]=False
    with pytest.raises(ValueError,match="retirement"):
        proof._session_proof(failed,digest)
    failed=copy.deepcopy(stock)
    failed[0]["captures"][0]["samples"][0][2][0]=0x7f800000
    with pytest.raises(ValueError,match="nonfinite"):
        proof._session_proof(failed,digest)
    failed=copy.deepcopy(stock)
    failed[0]["captures"][0]["cue"][1]+=1
    with pytest.raises(ValueError,match="occurrence"):
        proof._session_proof(failed,digest)
    failed=copy.deepcopy(stock)
    failed[2]["captures"][0]["sha256"]="7"*64
    with pytest.raises(ValueError,match="fresh/post-seek"):
        proof._session_proof(failed,digest)


def _prepared_anchor():
    from types import SimpleNamespace
    from nwp_package import ShaderRecord

    film,(resources,parameters,_init,frame,_root,shaders,_scratch)=program(
        FIXTURE/"joint-material-layers.nwgraph")
    records=[]
    for i,shader in enumerate(shaders,1):
        # CMake/Windows DXIL is not part of portable tests. Represent the
        # fixture's real prepared role-equality relationships with distinct
        # stand-ins; keep authored tables, actual slots, scheduling and clock.
        blob=(f"test-only {shader.entry_point}/{i in (14,15)}".encode()
              if shader.entry_point in ("FilmPrepare","FilmRefit") else shader.hlsl.encode())
        records.append(ShaderRecord(i,shader.entry_point,shader.target,blob,1,shader.family,
                                    *shader.thread_group))
    return proof.common_anchor(SimpleNamespace(audio_song=film.score,shaders=records,
                               parameters=parameters,resources=resources,frame=frame))


def test_separate_proof_same_attempt_same_reader_and_ordinary_package(tmp_path,monkeypatch):
    import copy
    import whole_film_proof

    raw=b"known ordinary package from the separately verified lane"
    frozen={"zip_sha256":"a"*64,"exe_sha256":"b"*64,"package_sha256":sha256(raw).hexdigest()}
    identity={"source":"1"*40,"source_tree":"2"*40,"qualified_merge":"3"*40,"qualified_tree":"4"*40,
              "effective_base":"5"*40,"event_base":"5"*40,"plan":"6"*64,"run":"200","attempt":"3"}
    anchor=_prepared_anchor()
    words=anchor["prepared_camera_input_words"]
    assert set(words)=={"600","1500"} and all(
        len(words[key])==16 and words[key][13:15]==(int(key),int(key)) for key in words)
    # A two-tick JSON round trip must not change the strict comparison.
    # With the former integer map, Python sorted 600 before 1500, then
    # sorted the parsed JSON keys lexically in the other order.
    wire=json.loads(proof._exact(anchor))
    assert proof._exact(wire)==proof._exact(anchor)
    legacy={**anchor,"prepared_camera_input_words":{int(k):v for k,v in words.items()}}
    assert proof._exact(json.loads(proof._exact(legacy)))!=proof._exact(legacy)
    closure={"files":1,"sha256":"d"*64}
    cfg={"toolchain_manifest_sha256":"e"*64}
    files={proof.READER:b"frozen reader binary",**{k:k.encode() for k in proof.DERIVED}}
    # Stand-ins for the independently pinned Windows template outputs in
    # this synthetic envelope. Never derive the pins from the candidate in run().
    monkeypatch.setattr(proof,"FIXED_HEADER_SHA",{name:sha256(name.encode()).hexdigest()
                       for name in proof.FIXED_HEADER_SHA})
    monkeypatch.setattr(proof,"_fixed_header_inputs",lambda root,rev:proof.FIXED_HEADER_INPUTS)
    sessions=_sessions(frozen["package_sha256"])
    envelope={**proof.base_receipt(identity),"outcome":"passed","ordinary":frozen,
              "reader":proof._reader_record(files,closure,cfg,30,["d3d12.dll"]),"source_anchor":anchor,
              "sessions":sessions,"observations":proof._session_proof(sessions,frozen["package_sha256"])}
    monkeypatch.setattr(proof,"require_trusted_helper",lambda *a:None)
    monkeypatch.setattr(proof,"reader_sources",lambda *a:closure)
    monkeypatch.setattr(proof,"_verify_overlay",lambda *a:None)
    monkeypatch.setattr(whole_film_proof,"windows_imports",lambda p:["d3d12.dll"])
    def run(i,body,contents):
        folder=tmp_path/str(i)
        folder.mkdir()
        archive=folder/proof.PROOF_FILE
        proof._archive_bytes(archive,body,contents)
        return proof.verify(ROOT,identity,cfg,archive,frozen,raw,anchor,folder)
    assert run(0,envelope,files)["fresh_and_reentry_equal"]
    other=copy.deepcopy(envelope);other["identity"]["attempt"]="2"
    with pytest.raises(ValueError,match="run/attempt"):
        run(1,other,files)
    other=copy.deepcopy(envelope);other["ordinary"]["zip_sha256"]="f"*64
    with pytest.raises(ValueError,match="exact checked ordinary"):
        run(2,other,files)
    with pytest.raises(ValueError,match="stock reader hash"):
        run(3,envelope,{**files,proof.READER:b"bytes of another reader"})
    other=copy.deepcopy(envelope);other["reader"]["source_closure"]["sha256"]="8"*64
    with pytest.raises(ValueError,match="stock reader hash"):
        run(4,other,files)
    other=copy.deepcopy(envelope);other["observations"]["max_rgb_error"]=.25
    with pytest.raises(ValueError,match="altered native observations"):
        run(5,other,files)
    other=copy.deepcopy(envelope);other["reader"]["toolchain"]=dict(cfg,version=5)
    with pytest.raises(ValueError,match="stock reader hash"):
        run(6,other,files)
    # Change one actual word; drop a tick, use a noncanonical tick string,
    # add a tick, or associate otherwise exact words with the other tick.
    changed=list(words["600"])
    changed[2]^=1
    for i,bad_words in enumerate((
        {**words,"600":changed},
        {"1500":words["1500"]},
        {"0600":words["600"],"1500":words["1500"]},
        {**words,"601":words["600"]},
        {"600":words["1500"],"1500":words["600"]},
    ),7):
        other=copy.deepcopy(envelope)
        other["source_anchor"]["prepared_camera_input_words"]=bad_words
        with pytest.raises(ValueError,match="exact checked ordinary"):
            run(i,other,files)
    other=copy.deepcopy(envelope);other["observations"]["q8"]["600"][0]^=1
    with pytest.raises(ValueError,match="altered native observations"):
        run(12,other,files)
    for i,name in enumerate(proof.FIXED_HEADER_SHA,13):
        stale={**files,name:files[name]+b" stale header"}
        other=copy.deepcopy(envelope)
        other["reader"]=proof._reader_record(stale,closure,cfg,30,["d3d12.dll"])
        with pytest.raises(ValueError,match="independently qualified Windows release template"):
            run(i,other,stale)


def test_fixed_header_inputs_use_exact_shipping_rules_not_the_envelope(monkeypatch):
    assert proof._fixed_header_inputs(ROOT,"HEAD")==proof.FIXED_HEADER_INPUTS
    git=proof.rs.git
    path="HEAD:shaders/display_fixture.hlsl"
    monkeypatch.setattr(proof.rs,"git",lambda root,cmd,arg: git(root,cmd,arg)+(b"// changed" if arg==path else b""))
    assert proof._fixed_header_inputs(ROOT,"HEAD")!=proof.FIXED_HEADER_INPUTS
    with pytest.raises(ValueError,match="independently qualified shipping inputs"):
        proof._verify_fixed_headers(ROOT,"HEAD",{})


@pytest.mark.parametrize("failure,reason",[
    (ValueError("private command paths should not leak"),"ValueError"),
    (proof.ReaderBuildCheck("reader-tool-mismatch"),"reader-tool-mismatch"),
])
def test_native_failure_preserves_frozen_peer_zip_and_completes_ordinary_verification(
        tmp_path,monkeypatch,failure,reason):
    import release_sample_delivery as delivery
    import release_samples as rs
    import solid_surface_shader_verify as strict
    import whole_film_proof

    out=tmp_path/"destination";out.mkdir()
    work=tmp_path/"work";work.mkdir()
    peer="solid-surface"
    slugs=(rs.JOINT_FIXTURE,peer)
    for slug in slugs:
        (out/(slug+"-fhd.zip")).write_bytes((slug+" (ordinary bytes)").encode())
    ordinary={p.name:p.read_bytes() for p in out.iterdir()}
    identity={"source":"1"*40,"qualified_merge":"2"*40,"attempt":"1"}
    frozen={"zip_sha256":"a"*64,"exe_sha256":"b"*64,"package_sha256":"c"*64}
    monkeypatch.setattr(proof,"require_trusted_helper",lambda *a:None)
    def failed_build(*args):
        raise failure
    monkeypatch.setattr(proof,"build_reader",failed_build)
    monkeypatch.setattr(proof,"exact_reader_sdk",lambda *a:__import__("contextlib").nullcontext((ROOT,False)))
    proof.produce(ROOT,ROOT,identity,{},out,work,lambda p,sdk:(frozen,b"ordinary",{}),dxc=work/"dxc.exe")
    receipt,extra=proof.read_proof(out/proof.PROOF_FILE)
    assert receipt=={**proof.base_receipt(identity),"outcome":"failed","stage":"prepare stock reader",
                     "failure":reason,"ordinary":frozen} and not extra
    assert {p.name:p.read_bytes() for p in out.iterdir() if p.name in ordinary}==ordinary
    assert not list(work.iterdir())
    (out/"ci-payload.json").write_text("{}")
    monkeypatch.setattr(delivery,"identity",lambda *a:identity)
    monkeypatch.setattr(delivery,"toolchain",lambda *a:{})
    monkeypatch.setattr(strict,"SolidSurfaceReplay",lambda:__import__("contextlib").nullcontext(None))
    seen=[]
    def individual(_root,slug,_target,*args,**kwargs):
        seen.append(slug)
        return None
    monkeypatch.setattr(delivery,"verify_one",individual)
    monkeypatch.setattr(delivery,"freeze_joint",lambda *a,**kw:(frozen,b"ordinary",{}))
    monkeypatch.setattr(whole_film_proof,"windows_imports",lambda p:[])
    plan={"release_samples":{slug:{} for slug in slugs}}
    with pytest.raises(ValueError,match="selected joint native collection failed: prepare stock reader"):
        delivery.run("verify",plan,ROOT,out)
    assert seen==sorted(slugs)
    (out/proof.PROOF_FILE).unlink()
    seen.clear()
    with pytest.raises(ValueError,match="missing selected joint native proof"):
        delivery.run("verify",plan,ROOT,out)
    assert seen==sorted(slugs)


def test_unselected_route_cannot_consume_native_proof_or_do_reader_work(tmp_path,monkeypatch):
    import release_samples as rs
    import release_sample_delivery as delivery
    import solid_surface_shader_verify as strict

    peer=rs.SCREEN_LAYERS_FIXTURE
    out=tmp_path/"out";out.mkdir()
    (out/(peer+"-fhd.zip")).write_bytes(b"ordinary peer bytes")
    (out/"ci-payload.json").write_text("{}")
    seen=[]
    identity={"source":"1"*40,"qualified_merge":"2"*40}
    monkeypatch.setattr(delivery,"identity",lambda *a:identity)
    monkeypatch.setattr(delivery,"toolchain",lambda *a:{})
    monkeypatch.setattr(strict,"SolidSurfaceReplay",lambda:__import__("contextlib").nullcontext(None))
    monkeypatch.setattr(delivery,"verify_one",lambda _,slug,*a,**k:seen.append(slug))
    monkeypatch.setattr(proof,"verify",lambda *a:pytest.fail("unselected native verifier ran"))
    monkeypatch.setattr(proof,"produce",lambda *a:pytest.fail("unselected native producer ran"))
    plan={"release_samples":{peer:{}}}
    delivery.run("verify",plan,ROOT,out)
    assert seen==[peer]
    assert not (out/proof.PROOF_FILE).exists()
    (out/proof.PROOF_FILE).write_bytes(b"stale proof")
    with pytest.raises(ValueError,match="wrong selected sample artifact inventory"):
        delivery.run("verify",plan,ROOT,out)
    assert seen==[peer]

    catalog={peer:{"inputs":{"peer.nwgraph":{}}},rs.JOINT_FIXTURE:{"inputs":{"joint.nwgraph":{}}}}
    # The real planner marks tools/ci/** comprehensive. Do not patch the
    # lower-level sample selector to mask that existing infrastructure rule.
    assert rs.select(catalog,(rs.JOINT_NATIVE_HELPER,))=={}
    assert rs.select(catalog,(rs.JOINT_NATIVE_HELPER,),comprehensive=True)==catalog
    assert rs.select({peer:catalog[peer]},(rs.JOINT_NATIVE_HELPER,))=={}
    assert rs.select(catalog,(rs.JOINT_NATIVE_HELPER,),explicit=True)=={}


def test_unselected_windows_producer_uses_only_ordinary_peer_path(tmp_path,monkeypatch):
    from types import SimpleNamespace
    import release_sample_delivery as delivery
    import release_samples as rs

    out=tmp_path/"out"
    dxc=tmp_path/"dxc.exe"
    dxc.touch()
    identity={"source":"1"*40,"qualified_merge":"1"*40}
    peer=rs.SOLID_SURFACE_FIXTURE
    calls=[]
    monkeypatch.setattr(delivery,"os",SimpleNamespace(name="nt"))
    monkeypatch.setattr(delivery,"identity",lambda *a:identity)
    monkeypatch.setattr(delivery,"toolchain",lambda *a:{})
    monkeypatch.setattr(rs,"git",lambda *a:(identity["source"]+"\n").encode())
    def normal(_root,_sdk,slug,_target,_ident,dest,_work,_dxc):
        calls.append(("ordinary-build",slug))
        (dest/(slug+"-fhd.zip")).write_bytes(b"ordinary fixture bytes")
    monkeypatch.setattr(delivery,"package_one",normal)
    def verify(_root,slug,_target,*args,**kwargs):
        calls.append(("ordinary-verify",slug))
    monkeypatch.setattr(delivery,"verify_one",verify)
    monkeypatch.setattr(proof,"produce",lambda *a:pytest.fail("unselected native build or capture ran"))
    delivery.run("build",{"release_samples":{peer:{}}},ROOT,out,dxc)
    assert calls==[("ordinary-build",peer),("ordinary-verify",peer)]
    assert {p.name for p in out.iterdir()}=={peer+"-fhd.zip"}


def test_only_enrolled_joint_catalog_needs_repository_owned_helper(tmp_path):
    import subprocess
    import release_samples as rs

    def git(*args):
        return subprocess.check_output(["git","-C",str(tmp_path),*args],text=True).strip()
    git("init","-q")
    dir_=tmp_path/rs.folder(rs.JOINT_FIXTURE)
    dir_.parent.mkdir(parents=True)
    shutil.copytree(FIXTURE,dir_)
    git("add","--all")
    tree=git("write-tree")
    with pytest.raises(ValueError,match=rs.JOINT_NATIVE_HELPER):
        rs.catalog(tmp_path,tree)
    helper=tmp_path/rs.JOINT_NATIVE_HELPER
    helper.parent.mkdir(parents=True)
    helper.write_text("# repository-owned fixture tool\n")
    git("add","--all")
    tree=git("write-tree")
    catalog=rs.catalog(tmp_path,tree)
    assert set(catalog)=={rs.JOINT_FIXTURE}
    assert not any(m["role"]=="tools" for m in catalog[rs.JOINT_FIXTURE]["inputs"].values())
    helper.unlink()
    git("add","--all")
    tree=git("write-tree")
    with pytest.raises(ValueError,match=rs.JOINT_NATIVE_HELPER):
        rs.catalog(tmp_path,tree)


CMAKE_VERSION="3.30.2"
CL,LINK,NINJA="CMAKE_CXX_COMPILER","CMAKE_LINKER","CMAKE_MAKE_PROGRAM"


def write_configure(build, entries, tools, *, cached=False, detected=True):
    # Shapes emitted by CMake 3.30.2: Ninja is cached; cl/link may be
    # non-cache variables supplied by the toolchain. All effective CXX tools
    # are named in the generated CXX platform metadata.
    majors={f"CMAKE_CACHE_{k}_VERSION":v for k,v in
            zip(("MAJOR","MINOR","PATCH"),CMAKE_VERSION.split("."),strict=True)}
    cache={**entries,**majors,"CMAKE_CACHEFILE_DIR":build,NINJA:tools[NINJA]}
    if cached:
        cache.update({k:tools[k] for k in (CL,LINK)})
    cache_path=build/"CMakeCache.txt"
    cache_path.write_text("".join(f"{k}:STRING={v.as_posix() if isinstance(v,Path) else v}\n"
                                  for k,v in cache.items()),encoding="utf-8")
    generated=build/"CMakeFiles"/CMAKE_VERSION/"CMakeCXXCompiler.cmake"
    generated.parent.mkdir(parents=True,exist_ok=True)
    generated.write_text(f'set({CL} "{tools[CL].as_posix()}")\n'
                         f'set({LINK} "{tools[LINK].as_posix()}")\n'
                         f'set(CMAKE_CXX_COMPILER_LINKER "{tools[LINK].as_posix() if detected else ""}")\n',
                         encoding="utf-8")
    return generated


def pinned_tools(folder):
    folder.mkdir()
    tools=dict(zip((CL,LINK,NINJA),(folder/name for name in ("cl.exe","link.exe","ninja.exe")),strict=True))
    for p in tools.values():p.touch()
    return tools


def test_pinned_reader_rejects_merge_and_stale_cmake_cache(tmp_path):
    sdk=tmp_path/"shipping"
    merge=tmp_path/"tested-merge"
    build=tmp_path/"reader"
    for p in (sdk,merge,build):p.mkdir()
    tools=pinned_tools(tmp_path/"Visual Studio with spaces")
    flags=proof.BUILD_SETTINGS
    paths={"NW_STUDIO_ROOT":sdk,"CMAKE_HOME_DIRECTORY":sdk/"src/studio"}
    write_configure(build,{**flags,**paths},tools)
    proof._cache(build,flags,paths)
    shutil.copytree(build,tmp_path/"copy")
    with pytest.raises(ValueError,match="reader-cache-binding"):
        proof._cache(tmp_path/"copy",flags,paths)
    write_configure(build,{**flags,**paths,"NW_STUDIO_ROOT":merge},tools)
    with pytest.raises(ValueError,match="reader-cache-binding"):
        proof._cache(build,flags,paths)


@pytest.mark.parametrize("cached",[False,True])
def test_cmake_330_2_generated_msvc_identity_with_or_without_optional_cache(tmp_path,cached):
    build=tmp_path/"reader"
    build.mkdir()
    tools=pinned_tools(tmp_path/"Visual Studio with spaces")
    metadata=write_configure(build,{},tools,cached=cached,detected=cached)
    # This file is parsed as literal data, never included for execution.
    baseline=metadata.read_text(encoding="utf-8")
    metadata.write_text(baseline+'message(FATAL_ERROR "do not execute generated CMake")\n',encoding="utf8")
    assert proof._compiler_paths(build,CMAKE_VERSION)==tools
    with pytest.raises(ValueError,match="reader-tool-metadata"):
        proof._compiler_paths(build,"3.30.1")
    for bad in (baseline+baseline.splitlines(keepends=True)[0],
                baseline.replace(tools[CL].as_posix(),"cl.exe"),
                baseline.replace(f'set({LINK} ',f'set({LINK} BAD ')):
        metadata.write_text(bad,encoding="utf-8")
        with pytest.raises(ValueError,match="reader-tool-metadata"):
            proof._compiler_paths(build,CMAKE_VERSION)
    metadata.write_text(baseline.replace(tools[LINK].as_posix(),(tmp_path/"missing.exe").as_posix()),
                        encoding="utf-8")
    with pytest.raises(ValueError,match="reader-tool-metadata"):
        proof._compiler_paths(build,CMAKE_VERSION)
    foreign=pinned_tools(tmp_path/"other")
    metadata.write_text(baseline.rsplit("set(",1)[0]+
                        f'set(CMAKE_CXX_COMPILER_LINKER "{foreign[LINK].as_posix()}")\n',encoding="utf-8")
    with pytest.raises(ValueError,match="reader-tool-mismatch"):
        proof._compiler_paths(build,CMAKE_VERSION)
    cache=build/"CMakeCache.txt"
    cache_data=cache.read_text(encoding="utf-8")
    metadata.write_text(baseline,encoding="utf-8")
    if cached:
        cache.write_text(cache_data.replace(tools[LINK].as_posix(),foreign[LINK].as_posix()),encoding="utf-8")
        with pytest.raises(ValueError,match="reader-tool-mismatch"):
            proof._compiler_paths(build,CMAKE_VERSION)
    for bad_cache in (cache_data+f"{NINJA}:FILEPATH={tools[NINJA].as_posix()}\n",
                      cache_data.replace(tools[NINJA].as_posix(), "ninja.exe")):
        cache.write_text(bad_cache,encoding="utf-8")
        with pytest.raises(ValueError,match="reader-tool-metadata"):
            proof._compiler_paths(build,CMAKE_VERSION)


def test_exact_joint_sdk_reuses_pr_and_cleans_same_source_worktree(tmp_path):
    import subprocess

    root=tmp_path/"active"
    root.mkdir()
    def git(cwd,*args):
        return subprocess.check_output(["git","-C",str(cwd),*args],text=True).strip()
    git(root,"init","-q")
    git(root,"config","core.autocrlf","true")
    # Ensure the same-source test represents ordinary Windows smudging
    # without setting any global Git preference or borrowing the real runner.
    for path in proof.BUILD_FILES:
        out=root/path
        out.parent.mkdir(parents=True,exist_ok=True)
        out.write_bytes(b"fixture bytes\n")
    git(root,"add","--all")
    git(root,"-c","user.name=Nodewerk test","-c","user.email=nodewerk-test@users.noreply.github.com",
        "commit","-qm","isolated SDK")
    rev=git(root,"rev-parse","HEAD")
    (root/proof.BUILD_FILES[0]).unlink()
    git(root,"checkout","--",proof.BUILD_FILES[0])
    assert (root/proof.BUILD_FILES[0]).read_bytes()==b"fixture bytes\r\n"
    separate=tmp_path/"pr"
    git(root,"-c","core.autocrlf=false","worktree","add","--detach",str(separate),rev)
    private=tmp_path/"private"
    private.mkdir()
    with proof.exact_reader_sdk(root,separate,rev,private) as (selected,reconfigured):
        assert selected==separate and not reconfigured
        assert not list(private.iterdir())
    assert separate.is_dir()
    with pytest.raises(RuntimeError,match="capture failed"):
        with proof.exact_reader_sdk(root,root,rev,private) as (selected,reconfigured):
            assert selected==private/"shipping-sdk" and reconfigured
            assert (selected/proof.BUILD_FILES[0]).read_bytes()==b"fixture bytes\n"
            assert proof.reader_sources(root,rev,checkout=selected)==proof.reader_sources(root,rev)
            raise RuntimeError("capture failed")
    assert not list(private.iterdir())
    assert str(private/"shipping-sdk") not in git(root,"worktree","list","--porcelain")
    assert (root/proof.BUILD_FILES[0]).read_bytes()==b"fixture bytes\r\n"


def test_same_source_header_configure_keeps_same_pinned_tools(tmp_path,monkeypatch):
    from whole_film_proof import CONFIG

    sdk=tmp_path/"exact"
    ordinary_sdk=tmp_path/"active"
    ordinary=tmp_path/"ordinary"
    fresh=tmp_path/"private"
    dxc=tmp_path/"pinned-dxc.exe"
    dxc.touch()
    for p in (sdk,ordinary_sdk,ordinary):p.mkdir()
    tools=pinned_tools(tmp_path/"Visual Studio")
    def write(build,root,actual=tools):
        cfg={**CONFIG,"CMAKE_HOME_DIRECTORY":root,
             "CMAKE_TOOLCHAIN_FILE":root/proof.TOOLCHAIN_FILE}
        write_configure(build,cfg,actual,cached=build==ordinary)
    from whole_film_proof import TOOLCHAIN
    (sdk/TOOLCHAIN).parent.mkdir()
    (sdk/TOOLCHAIN).write_bytes((ROOT/TOOLCHAIN).read_bytes())
    write(ordinary,ordinary_sdk)
    calls=[]
    def configured(args,cwd,timeout):
        calls.append(args)
        assert cwd==sdk and timeout==180
        fresh.mkdir()
        write(fresh,sdk)
    monkeypatch.setattr(proof,"_tool",configured)
    proof.configure_header_runtime(sdk,ordinary_sdk,ordinary,fresh,dxc)
    assert calls==[["cmake","--preset","nw07-release","-B",str(fresh),"-DNW_BUILD_AUDIO=ON",
                    "-DNW_ENFORCE_PINNED_TOOLCHAIN=ON","-DNW_DXC_EXECUTABLE="+str(dxc.resolve())]]
    with pytest.raises(ValueError,match="non-fresh"):
        proof.configure_header_runtime(sdk,ordinary_sdk,ordinary,fresh,dxc)
    shutil.rmtree(fresh)
    foreign=tmp_path/"other-cl.exe"
    foreign.touch()
    def wrong(_args,_cwd,_timeout):
        fresh.mkdir()
        write(fresh,sdk,dict(tools,CMAKE_CXX_COMPILER=foreign))
    monkeypatch.setattr(proof,"_tool",wrong)
    with pytest.raises(ValueError,match="reader-tool-mismatch"):
        proof.configure_header_runtime(sdk,ordinary_sdk,ordinary,fresh,dxc)


def test_loaded_joint_scripts_have_path_specific_raw_lf_policy():
    import subprocess
    import release_samples as rs

    protected=(rs.JOINT_NATIVE_HELPER,"tools/ci/release_sample_delivery.py",
               "tools/ci/release_samples.py","tools/ci/catalog_blobs.py",proof.OVERLAY_GENERATOR)
    # This Git check verifies the real repository's exact paths, not a
    # Python newline conversion. Checkout positive/negative is exercised
    # separately in the synthetic CRLF preflight.
    attrs=subprocess.check_output(["git","-C",str(ROOT),"check-attr","text","eol","--",*protected],text=True)
    assert attrs.splitlines()==[f"{name}: {check}" for name in protected for check in ("text: set","eol: lf")]
    for name in protected:
        assert b"\r" not in (ROOT/name).read_bytes()


def test_joint_source_authority_binds_loaded_catalog_dependency(tmp_path,monkeypatch):
    import release_samples as rs

    names=(rs.JOINT_NATIVE_HELPER,"tools/ci/release_sample_delivery.py",
           "tools/ci/release_samples.py","tools/ci/catalog_blobs.py")
    original={name:("# exact source: "+name+"\n").encode() for name in names}
    for name,raw in original.items():
        path=tmp_path/name
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(raw)
    monkeypatch.setattr(proof,"__file__",str(tmp_path/rs.JOINT_NATIVE_HELPER))
    helper=tmp_path/names[-1]
    monkeypatch.setattr(rs.catalog_blobs,"__file__",str(helper))
    revision="1"*40
    reads=[]
    def exact_blob(root,command,spec):
        assert root==tmp_path and command=="show" and spec.startswith(revision+":")
        name=spec[len(revision)+1:]
        reads.append(name)
        return original[name]
    monkeypatch.setattr(rs,"git",exact_blob)
    proof.require_trusted_helper(tmp_path,revision)
    assert tuple(reads)==names
    helper.write_bytes(original[names[-1]]+b"# changed checkout\n")
    with pytest.raises(ValueError,match="differs from exact shipping source: tools/ci/catalog_blobs.py"):
        proof.require_trusted_helper(tmp_path,revision)
    helper.write_bytes(original[names[-1]])
    foreign=tmp_path/"foreign.py"
    foreign.write_bytes(original[names[-1]])
    monkeypatch.setattr(rs.catalog_blobs,"__file__",str(foreign))
    with pytest.raises(ValueError,match="unexpected loaded catalog blob helper"):
        proof.require_trusted_helper(tmp_path,revision)
    monkeypatch.setattr(rs.catalog_blobs,"__file__",str(helper))
    helper.unlink()
    with pytest.raises(ValueError,match="differs from exact shipping source: tools/ci/catalog_blobs.py"):
        proof.require_trusted_helper(tmp_path,revision)
