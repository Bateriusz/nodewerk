"""Finite Bunt proof controls; synthetic protocol/receipts are not GPU evidence."""
from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
import struct
import subprocess
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"tools/ci"),str(ROOT/"tools")]
import bunt_film_native as native
import nw03_compiler as compiler
import nw20_composition as composition


def test_bunt_finite_comparison_owns_actual_sources_and_two_declared_edits():
    film=composition.read(compiler.load_graph(ROOT/"fixtures/release-samples/candytron-bunt-mixed/candytron-bunt-mixed.nwgraph"))
    actual=(ROOT/"samples/candytron-opening/bunt.nwgraph").read_bytes()
    stock=(ROOT/"fixtures/release-samples/joint-material-layers/stock.nwgraph").read_bytes()
    native.check_sources(film,actual,stock)
    clips=list(film.clips);clips[3]=replace(clips[3],local_start=0)
    with pytest.raises(ValueError,match="source clock"):
        native.check_sources(replace(film,clips=tuple(clips)),actual,stock)
    clips=list(film.clips);clips[2]=replace(clips[2],graph=clips[0].graph)
    with pytest.raises(ValueError,match="declared box scale"):
        native.check_sources(replace(film,clips=tuple(clips)),actual,stock)
    with pytest.raises(ValueError,match="unchanged SDF"):
        native.check_sources(film,actual,stock+b"\n")
    assert dict(zip(native.MIXED,native.MAPPING,strict=True))[206542]==("a",60000)
    assert native.NATIVE_FRAME_COUNT==sum(map(len,native.DIRECT.values()))+len(native.MIXED)==19


@pytest.mark.parametrize("version",["1.8.2407.7","1.8.2407.12"])
def test_bunt_direct_stock_replay_matches_ordinary_graph_derived_export(tmp_path,monkeypatch,version):
    import nw05_export as export
    import nw05_optimizer as optimizer
    import nwp_package as nwp
    from test_nw03_package_contract import make_dxil_container
    source=ROOT/"fixtures/release-samples/joint-material-layers/stock.nwgraph"
    document=compiler.load_graph(source);optimized=optimizer.optimize_graph(document)
    monkeypatch.setattr(compiler,"resolve_dxc",lambda _:Path(__file__))
    monkeypatch.setattr(compiler,"query_dxc_version",lambda _:version)
    monkeypatch.setattr(compiler,"compile_generated_shader",lambda *a,**kw:{
        "blob":make_dxil_container(),"measured_dxc_version":version})
    # Execute the ordinary standalone package route, including its post-compiler
    # graph packing. The DXIL is explicitly structural, never native evidence.
    raw,model,_=export._compile_profile_package(optimized,tmp_path/"stock.nwp",
        profile_id=nwp.COMMON_PROFILE_ID,requirements_digest=nwp.COMMON_REQUIREMENTS_DIGEST,
        generation_modes=export._generation_mode_map(optimized,export.ExportSettings(byte_ceiling=None)),
        dxc_executable=None,optimization="O2",cache_dir=None,allow_unpinned_dxc=False,allow_test_payloads=True)
    assert model.resources[0].size_bytes==256
    assert any(p.name=="nw05.panel.half_extents" for p in model.parameters)
    image=export.embed_package(b"structural PE envelope only",raw,b"{}")
    replay=native.direct_program(source,image,allow_dev=True)
    assert replay["package_sha256"]==native.sha(raw) and len(replay["shaders"])==3
    wrong=replace(model,parameters=[p for p in model.parameters if p.name!="nw05.panel.half_extents"])
    with pytest.raises(ValueError,match="ordinary lowering"):
        native.direct_program(source,export.embed_package(b"structural",nwp.encode_package(wrong),b"{}"),allow_dev=True)
    unlisted=replace(model.capability,toolchain_dxc_version="1.8.2407.99",toolchain_identity="dxc:1.8.2407.99")
    unlisted=replace(unlisted,profile_fingerprint=unlisted.computed_profile_fingerprint())
    wrong=replace(model,capability=unlisted)
    with pytest.raises(ValueError,match="genuine pinned Windows DXIL"):
        native.direct_program(source,export.embed_package(b"structural",nwp.encode_package(wrong),b"{}"),allow_dev=True)


def test_bunt_stream_compares_all_bytes_and_rejects_nonfinite_pixels(tmp_path):
    width,height=257,256
    pixel=struct.pack("<4f",.25,.5,.75,1)
    raw=pixel*(width*height)
    direct=tmp_path/"direct.rgba32f";actual=tmp_path/"actual.rgba32f"
    direct.write_bytes(raw);actual.write_bytes(raw)
    result=native.scan_frame(actual,baseline=direct,width=width,height=height)
    assert result=={"bytes":len(raw),"sha256":native.sha(raw),"finite_opaque_pixels":width*height,
                    "nonblack_pixels":width*height}
    changed=bytearray(raw);changed[65536*16+3]^=1;actual.write_bytes(changed)
    with pytest.raises(native.FrameMismatch) as failure:
        native.scan_frame(actual,baseline=direct,width=width,height=height)
    assert failure.value.offset==65536*16+3
    for offset,word in ((23*16,0x7f800000),(65536*16+4,0x7fc00000),(65537*16+12,0x3f7fffff)):
        changed=bytearray(raw);struct.pack_into("<I",changed,offset,word);actual.write_bytes(changed)
        with pytest.raises(ValueError,match="nonfinite or transparent"):
            native.scan_frame(actual,width=width,height=height)
    actual.write_bytes(raw[:-1])
    with pytest.raises(ValueError,match="extent"):
        native.scan_frame(actual,width=width,height=height)


def test_bunt_derived_still_has_declared_conversion_and_checked_png(tmp_path,monkeypatch):
    monkeypatch.setattr(native,"WIDTH",2);monkeypatch.setattr(native,"HEIGHT",1)
    raw=tmp_path/"frame.rgba32f";png=tmp_path/"frame.png"
    raw.write_bytes(struct.pack("<8f",0,.5,1,1,-1,2,.25,1))
    record=native.derive_png(raw,png,2,1)
    image=png.read_bytes();native.check_png(image)
    assert record["sha256"]==native.sha(image) and record["bytes"]==len(image)
    changed=bytearray(image);changed[-5]^=1
    with pytest.raises(ValueError,match="CRC"):
        native.check_png(changed)
    with pytest.raises(ValueError,match="end"):
        native.check_png(image+b"extra")


def capture_receipt():
    """Sentinel hashes model receipt relations only, never actual readbacks."""
    adapter=dict(adapter_vendor_id=0x1414,adapter_device_id=0x8c,adapter_subsystem_id=0,
                 adapter_luid_low=1,adapter_luid_high=-1,adapter_is_software=True,
                 driver_version="protocol-test-only",windows_build_number=1)
    hashes={role:native.sha(role.encode()) for role in (*native.DIRECT,"mixed")}
    reader=native.sha(b"reader-protocol-unit")
    direct={(role,tick):native.sha(f"sentinel/{role}/{tick}".encode()) for role,ticks in native.DIRECT.items() for tick in ticks}
    mapped=dict(zip(native.MIXED,native.MAPPING,strict=True))
    sessions=[];captures={}
    for role,ticks in (*native.DIRECT.items(),("mixed",native.MIXED)):
        events=[dict(event="ready",adapter_identity_queried=True,package_sha256=hashes[role],**adapter)]
        events += [dict(event="rendered",ok=True,tick=t,capture=True,stats=True,exit_code=0) for t in ticks]
        events += [dict(event="shutdown",ok=True,fence_retired=True,session_renders=len(ticks))]
        rows=[]
        for tick in ticks:
            child,local=mapped[tick] if role=="mixed" else (role,tick)
            row=dict(tick=tick,bytes=native.FRAME_BYTES,sha256=direct[child,local],
                     finite_opaque_pixels=native.WIDTH*native.HEIGHT,nonblack_pixels=0 if (child,local)==("a",174541) else 1)
            rows.append(row);captures[role,tick]=row
        stats={**adapter,"adapter_identity_queried":True,"fence_retired":True,"package_sha256":hashes[role],
               "session_renders":len(ticks),"width":native.WIDTH,"height":native.HEIGHT}
        sessions.append(dict(events=events,captures=rows,stats=stats,package_sha256=hashes[role],elapsed_ms=100))
    eligibility={**captures["a",30000],"package_sha256":hashes["a"],"reader_sha256":reader,
                 "checked_before_next_render":True,"elapsed_ms":50,"stats":{**sessions[0]["stats"],"session_renders":1}}
    body=dict(sessions=sessions,adapter=adapter,frames_submitted=19,frames_captured=19,eligibility=eligibility,
              capture_bytes_total=19*native.FRAME_BYTES,raw_scratch_bound_bytes=native.MAX_RAW_BYTES,
              comparisons=[dict(tick=t,direct=list(mapped[t]),bytes_compared=native.FRAME_BYTES,equal=True,
                                sha256=direct[mapped[t]]) for t in native.MIXED],
              stills={str(t):dict(bytes=70,sha256=native.sha(str(t).encode()),
                                 conversion="RGBA32F RGB clamped to [0,1], rounded to RGB8; lossless PNG") for t in native.STILLS})
    return body,hashes,reader


def test_bunt_receipt_requires_complete_local_clock_controls_and_first_frame():
    body,hashes,reader=capture_receipt()
    result=native.check_capture(body,hashes,reader)
    assert result["frames"]==19 and result["direct_linked_comparisons"]==10
    mutations=(
        lambda b:b["eligibility"].update(checked_before_next_render=False),
        lambda b:b["eligibility"].update(reader_sha256="0"*64),
        lambda b:b.update(frames_captured=18),
        lambda b:b["comparisons"][-2].update(direct=["a",206542]),
        lambda b:b["sessions"][-1]["captures"][-2].update(sha256="0"*64),
        lambda b:b["sessions"][0]["events"][-1].update(fence_retired=False),
        lambda b:b["sessions"][1]["captures"][0].update(sha256=b["sessions"][0]["captures"][1]["sha256"]),
        lambda b:b["stills"].pop("60000"),
    )
    for change in mutations:
        wrong=deepcopy(body);change(wrong)
        with pytest.raises(ValueError):native.check_capture(wrong,hashes,reader)


def test_bunt_native_failure_stops_before_requesting_the_second_frame(tmp_path,monkeypatch):
    reader=tmp_path/"protocol_only.py"
    reader.write_text('''import hashlib,json,sys
from pathlib import Path
assert "--observe-native-failure" in sys.argv
package=Path(sys.argv[sys.argv.index("--package")+1])
stats=Path(sys.argv[sys.argv.index("--stats-json")+1])
print(json.dumps(dict(event="ready",package_sha256=hashlib.sha256(package.read_bytes()).hexdigest(),
 adapter_identity_queried=True,adapter_vendor_id=1,adapter_device_id=1,adapter_subsystem_id=0,
 adapter_luid_low=1,adapter_luid_high=0,adapter_is_software=True,driver_version="unit-test-only",windows_build_number=1)),flush=True)
for line in sys.stdin:
 print(line.strip(),file=sys.stderr,flush=True)
 if line.startswith("render "):
  stats.write_text(json.dumps(dict(fence_retired=False,session_renders=1,width=1920,height=1080,
   frame_instructions=["frame.draw_indexed_instanced_indirect"],runtime_cpu_submit_ms=5001.25)))
  print('NW_PLAYER_DIAGNOSTICS=[{"code":"ExecutionFenceTimeout","stage":"renderAtTick","message":"protocol simulation only"}]',file=sys.stderr,flush=True)
  print(json.dumps(dict(event="render-failed",ok=False,tick=int(line.split()[1]),exit_code=50,device_removed=False)),flush=True)
 elif line.strip()=="quit":
  print("NW_NATIVE_FENCE=stage:shutdown_wait target:1 exit:0 post:1 unit_only:1",file=sys.stderr,flush=True)
  break
''')
    package=tmp_path/"protocol_only.txt";package.write_text("Not a native package")
    real_popen=subprocess.Popen
    monkeypatch.setattr(native.subprocess,"Popen",lambda argv,**kw:real_popen([sys.executable,*argv],**kw))
    receipt={"sessions":[],"frames_submitted":0,"frames_captured":0}
    folder=tmp_path/"capture"
    with pytest.raises(ValueError,match="native render/readback failed") as failure:
        native._capture_session(reader,package,native.DIRECT["a"],folder,receipt,
                                lambda *a:pytest.fail("a failed frame cannot reach comparison"))
    assert receipt["frames_submitted"]==1 and receipt["frames_captured"]==0
    stderr=(folder/"stderr.log").read_text().splitlines()
    assert stderr[0]=="render 30000" and stderr[-2]=="quit" and len(stderr)==4
    assert stderr[-1].startswith("NW_NATIVE_FENCE=stage:shutdown_wait ")
    files,diagnostics=native._failure_diagnostics(tmp_path,failure.value,receipt)
    assert diagnostics["session"]=={"package_sha256":native.filehash(package),"return_code":0}
    assert "native render/readback failed" in diagnostics["message"]
    assert json.loads(files["failure/events.json"])[-1]=={
        "event":"render-failed","ok":False,"tick":30000,"exit_code":50,"device_removed":False}
    assert json.loads(files["failure/stats.json"])["fence_retired"] is False
    assert b'"code":"ExecutionFenceTimeout"' in files["failure/stderr.log"]
    assert b"NW_NATIVE_FENCE=stage:shutdown_wait target:1 exit:0 post:1 unit_only:1" in files["failure/stderr.log"]
    # This subprocess models the failure protocol only. Its exact observations
    # must survive archive delivery after the producer's temporary files vanish.
    body={**native.base_receipt({}),"outcome":"failed","ordinary":{},"reader":None,"direct":None,
          "stage":"capture stock sessions","failure":"ValueError","diagnostics":diagnostics,
          "progress":{"frames_submitted":1,"frames_captured":0,"adapter":receipt["adapter"],
                      "session_ms":[receipt["sessions"][0]["elapsed_ms"]]},
          "first_pair":{},"first_mismatch":None}
    archive=tmp_path/native.PROOF_FILE
    native._archive(archive,body,files)
    import shutil
    shutil.rmtree(folder)
    delivered,observations=native.read_proof(archive)
    native.check_failure(delivered,observations,{})
    assert observations==files
    changed={**observations,"failure/stats.json":b'{"fence_retired":true}'}
    with pytest.raises(ValueError,match="diagnostic bytes differ"):
        native.check_failure(delivered,changed,{})


def test_bunt_failed_envelope_remains_failed_and_rejects_stale_attempt(tmp_path,monkeypatch):
    ident={"source":"1"*40,"source_tree":"2"*40,"qualified_merge":"3"*40,"qualified_tree":"4"*40,
           "plan":"5"*64,"run":"42","attempt":"2"}
    body={**native.base_receipt(ident),"outcome":"failed","ordinary":None,"reader":None,"direct":None,
          "stage":"freeze ordinary ZIP","failure":"ValueError",
          "diagnostics":native._failure_diagnostics(tmp_path,ValueError("ordinary source failure"),{})[1],
          "progress":{"frames_submitted":0,"frames_captured":0,"adapter":None,"session_ms":[]},
          "first_pair":{},"first_mismatch":None}
    monkeypatch.setattr(native,"require_trusted_helper",lambda *args:None)
    archive=tmp_path/native.PROOF_FILE
    native._archive(archive,body,{})
    with pytest.raises(ValueError,match="selected Bunt native collection failed"):
        native.verify(ROOT,ident,{},archive,{},b"",tmp_path,tmp_path,None)
    with pytest.raises(ValueError,match="run identity differs"):
        native.verify(ROOT,{**ident,"attempt":"3"},{},archive,{},b"",tmp_path,tmp_path,None)
    with pytest.raises(ValueError,match="missing selected Bunt native proof"):
        native.read_proof(tmp_path/"missing.zip")
    # Oversized failures remain bounded, explicitly partial observations; they
    # cannot consume the receipt or raw-frame budget or become passing proof.
    errors=tmp_path/"errors.log"
    limit=native.DIAGNOSTIC_FILES["stderr"][1]
    errors.write_bytes(b"first native diagnostic\n"+b"x"*limit)
    capture={"failure_session":{"package_sha256":"a"*64,"return_code":50,"events":[],
                                "stats":tmp_path/"missing-stats.json","stderr":errors}}
    files,diagnostics=native._failure_diagnostics(tmp_path,ValueError(str(tmp_path)+"/native "+"x"*8192),capture)
    assert str(tmp_path) not in diagnostics["message"] and diagnostics["message_truncated"]
    assert len(diagnostics["message"].encode())==native.FAILURE_MESSAGE_BYTES
    assert len(files["failure/stderr.log"])==limit
    assert diagnostics["files"]["stderr"]["observed_bytes"]==errors.stat().st_size>limit
    bounded={**body,"diagnostics":diagnostics}
    native.check_failure(bounded,files,None)
    malformed=deepcopy(bounded);malformed["diagnostics"]["message"]+="x"
    with pytest.raises(ValueError,match="malformed Bunt failure diagnostics"):
        native.check_failure(malformed,files,None)


def test_bunt_missing_malformed_failed_and_stale_proof_preserve_ordinary_peers(tmp_path,monkeypatch,capsys):
    from contextlib import nullcontext
    from zipfile import BadZipFile
    import release_sample_delivery as delivery
    import solid_surface_shader_verify as strict

    rs=native.rs
    slugs=(rs.BUNT_FIXTURE,rs.JOINT_FIXTURE,rs.POSTLIGHT_FIXTURE)
    output=tmp_path/"selected";output.mkdir()
    for slug in slugs:(output/(slug+"-fhd.zip")).write_bytes(b"ordinary peer "+slug.encode())
    (output/"ci-payload.json").write_text("{}")
    before={slug:(output/(slug+"-fhd.zip")).read_bytes() for slug in slugs}
    ident={"source":"1"*40,"qualified_merge":"2"*40,"attempt":"2"}
    seen=[]
    monkeypatch.setattr(delivery,"identity",lambda *a:ident)
    monkeypatch.setattr(delivery,"toolchain",lambda *a:{})
    monkeypatch.setattr(strict,"SolidSurfaceReplay",lambda:nullcontext(None))
    monkeypatch.setattr(delivery,"verify_one",lambda _r,slug,*a,**kw:seen.append(slug) or ("image",{},"digest"))
    monkeypatch.setattr(delivery,"freeze_joint",lambda *a,**kw:({},b"raw",{}))
    monkeypatch.setattr(native.reader_contract,"verify",lambda *a:seen.append("joint verified") or {"outcome":"passed"})
    monkeypatch.setattr(delivery,"freeze_bunt",lambda *a,**kw:({},b"raw"))
    monkeypatch.setattr(native,"require_trusted_helper",lambda *a:None)
    archive=output/native.PROOF_FILE
    body={**native.base_receipt(ident),"outcome":"failed","ordinary":None,"reader":None,"direct":None,
          "stage":"freeze ordinary ZIP","failure":"ValueError",
          "diagnostics":native._failure_diagnostics(tmp_path,ValueError("ordinary source failure"),{})[1],
          "progress":{"frames_submitted":0,"frames_captured":0,"adapter":None,"session_ms":[]},
          "first_pair":{},"first_mismatch":None}
    for kind,error,reason in (("missing",ValueError,"missing selected Bunt"),
                              ("malformed",BadZipFile,"File is not a zip"),
                              ("stale",ValueError,"run identity differs"),
                              ("failed",ValueError,"selected Bunt native collection failed")):
        seen.clear();archive.unlink(missing_ok=True)
        if kind=="malformed":archive.write_bytes(b"not a ZIP")
        elif kind!="missing":
            record=deepcopy(body)
            if kind=="stale":record["identity"]["attempt"]="1"
            native._archive(archive,record,{})
        with pytest.raises(error,match=reason):
            delivery.run("verify",{"release_samples":{s:{} for s in slugs}},ROOT,output)
        assert seen==[*sorted(slugs),"joint verified"]
        assert 'Joint Windows headless RGBA: {"outcome": "passed"}' in capsys.readouterr().out
        assert {slug:(output/(slug+"-fhd.zip")).read_bytes() for slug in slugs}==before


def test_bunt_archive_freeze_binds_actual_child_hashes_and_rejects_replaced_zip(tmp_path,monkeypatch,capsys):
    import zipfile
    import release_sample_delivery as delivery
    import nodewerkc
    from test_nw03_package_contract import make_dxil_container
    from test_nw20_cube_delivery import pe

    rs=native.rs;slug=rs.BUNT_FIXTURE
    # Real source/optimizer/linker/decoders with explicitly synthetic DXIL and
    # PE envelopes. This checks archive identity, not Windows execution.
    monkeypatch.setattr(compiler,"resolve_dxc",lambda _:Path(__file__))
    monkeypatch.setattr(compiler,"query_dxc_version",lambda _:"1.8.2407.7")
    monkeypatch.setattr(compiler,"compile_generated_shader",lambda shader,*a,**kw:{
        "blob":make_dxil_container(shader_type={"cs_6_0":5,"vs_6_0":1,"ps_6_0":0}[shader.target]),
        "measured_dxc_version":"1.8.2407.7"})
    monkeypatch.setattr(delivery,"windows_imports",lambda _:["KERNEL32.dll"])
    target=rs.catalog(ROOT)[slug];source=tmp_path/"source"
    delivery.stage_sources(ROOT,target,source)
    assets=tmp_path/"export"
    assert nodewerkc.main(["export",str(source/(slug+".nwgraph")),str(assets),"--allow-unpinned-dxc"])==0
    capsys.readouterr()
    raw=(assets/"film.nwp").read_bytes();image=pe(raw)
    report=json.loads((assets/"composition.json").read_bytes())
    report.update(executable_sha256=native.sha(image),executable_bytes=len(image),
                  delivery_state="whole-film-executable",native_assets_verified=True)
    film=delivery.composition(source,slug,target)
    fields=delivery.describe(slug,target,film,image,report)
    ident={"source":rs.git(ROOT,"rev-parse","HEAD").decode().strip(),"qualified_merge":"2"*40,
           "source_tree":"3"*40,"qualified_tree":"4"*40,"run":"42","attempt":"2","plan":"5"*64}
    cfg=delivery.toolchain(ROOT,"HEAD")
    receipt=delivery.receipt(slug,target,ident,fields,cfg,["KERNEL32.dll"])
    archive=tmp_path/(slug+"-fhd.zip")
    members={slug+".exe":image,"composition.json":json.dumps(report).encode(),"receipt.json":json.dumps(receipt).encode(),
             "OPEN.md":delivery.GUIDE.format(slug).encode(),
             **{"editable/"+row["name"]:rs.git(ROOT,"cat-file","blob",row["blob"]) for row in target["inputs"].values()}}
    with zipfile.ZipFile(archive,"w",compression=zipfile.ZIP_STORED) as zipped:
        for name,value in members.items():zipped.writestr(name,value)
    frozen,unmodified=delivery.freeze_bunt(ROOT,target,ident,archive,tmp_path/"freeze",cfg)
    assert unmodified==raw and frozen["package_sha256"]==native.sha(raw)
    assert frozen["direct_source_sha256"]=={role:native.sha((source/name).read_bytes()) for role,name in native.SOURCE_FILES.items()}
    verified=(image,fields,frozen["zip_sha256"])
    archive.write_bytes(b"another ordinary artifact")
    with pytest.raises(ValueError,match="ZIP changed"):
        delivery.freeze_bunt(ROOT,target,ident,archive,tmp_path/"verify",cfg,verified=verified)


def test_theta_release_cut_sources_and_exact_overlay():
    import theta_film_native as theta
    catalog=theta.rs.catalog(ROOT)
    assert set(theta.rs.select(catalog,[theta.HELPER]))=={"theta"}
    master=ROOT/"samples/theta/theta.nwgraph"
    film=composition.read(compiler.load_graph(master))
    assert theta.check_sources(film)=={r:native.filehash(master.parent/n) for r,n in theta.SOURCE_FILES.items()}
    row=film.titles[0]
    for wrong in (replace(row,node="other"),replace(row,fade_in=.1),replace(row,end=row.end-1)):
        with pytest.raises(ValueError,match="entry overlay"):
            theta.check_sources(replace(film,titles=(wrong,*film.titles[1:])))
    clips=tuple(replace(c,local_start=0) if c.node=="generation11_return" else c for c in film.clips)
    with pytest.raises(ValueError,match="local tick"):
        theta.check_sources(replace(film,clips=clips))


def test_theta_release_compares_both_cut_sides_and_overlay_with_first_failure(tmp_path,monkeypatch):
    """Simulated protocol verifies sequencing, comparison and mutations, never GPU execution."""
    import theta_film_native as theta
    w,h=4,2
    monkeypatch.setattr(theta,"EXTENT",(w,h))
    monkeypatch.setattr(native,"FRAME_BYTES",16*w*h)
    monkeypatch.setattr(native.reader_contract,"WIDTH",w)
    monkeypatch.setattr(native.reader_contract,"HEIGHT",h)
    scan=native.scan_frame
    derive=native.derive_png
    monkeypatch.setattr(native,"scan_frame",lambda path,**kw:scan(path,width=w,height=h,**kw))
    monkeypatch.setattr(native,"derive_png",lambda path,output:derive(path,output,w,h))
    theta.uniform_hash.cache_clear()
    adapter=capture_receipt()[0]["adapter"]
    roles=(*theta.DIRECT,"mixed")
    packages={r:tmp_path/(r+".nwp") for r in roles}
    for r,p in packages.items():p.write_text(r)
    hashes={r:native.filehash(p) for r,p in packages.items()}
    observer=tmp_path/"observer";observer.write_bytes(b"protocol-test-only")
    data={("generation11",333913):.25,("generation11",834783):.5,("wormhole",0):0,
          ("wormhole",146086):.75,("wormhole",500868):.0625}
    linked={t:(1 if t==333914 else data[r,l]) for t,r,l in theta.PAIRS}
    def fake(reader,package,ticks,folder,body,on_frame,*,frame_limit):
        folder.mkdir()
        role=package.stem
        assert frame_limit==10 and body.setdefault("adapter",adapter)==adapter
        ready=dict(event="ready",adapter_identity_queried=True,package_sha256=hashes[role],**adapter)
        session=dict(events=[ready],captures=[],package_sha256=hashes[role],elapsed_ms=100)
        body["sessions"].append(session)
        for i,tick in enumerate(ticks,1):
            body["frames_submitted"]+=1
            color=linked[tick] if role=="mixed" else data[role,tick]
            path=folder/f"tick_{tick}.rgba32f";path.write_bytes(struct.pack("<4f",color,color,color,1)*w*h)
            stats={**adapter,"package_sha256":hashes[role],"fence_retired":True,"adapter_identity_queried":True,
                   "width":w,"height":h,"session_renders":i}
            session["events"].append(dict(event="rendered",ok=True,tick=tick,capture=True,stats=True,exit_code=0))
            session["captures"].append(dict(tick=tick,**on_frame(tick,path,20,stats)))
            body["frames_captured"]+=1
            body.pop("first_pending",None)
        session.update(stats=stats)
        session["events"].append(dict(event="shutdown",ok=True,fence_retired=True,session_renders=len(ticks)))
    monkeypatch.setattr(native,"_capture_session",fake)
    try:
        body={}
        theta.collect(observer,packages,tmp_path,tmp_path/"stills",body)
        result=theta.check_capture(body,hashes,native.filehash(observer))
        assert result["frames"]==10 and result["direct_linked_comparisons"]==5
        for wrong in (
            lambda b:b["comparisons"][3].update(direct=["wormhole",500869]),
            lambda b:b["comparisons"][1].update(overlay=None),
            lambda b:b["sessions"][-1]["captures"][1].update(sha256=theta.uniform_hash(0)),
            lambda b:b["eligibility"].update(checked_before_next_render=False),
            lambda b:b["sessions"][-1]["events"][-1].update(fence_retired=False),
        ):
            mutated=deepcopy(body);wrong(mutated)
            with pytest.raises(ValueError):theta.check_capture(mutated,hashes,native.filehash(observer))
        failed=tmp_path/"first-wrong-frame";failed.mkdir()
        linked[333914]=0
        stopped={}
        with pytest.raises(native.FrameMismatch):
            theta.collect(observer,packages,failed,failed/"stills",stopped)
        assert stopped["frames_submitted"]==7 and stopped["frames_captured"]==6
        assert all(p.is_file() for p in stopped["first_pending"])
    finally:
        theta.uniform_hash.cache_clear()


def test_theta_direct_programs_match_ordinary_export_for_both_real_children(tmp_path,monkeypatch):
    import nwp_package as nwp
    import nw05_export as export
    import nw05_optimizer as optimizer
    from test_nw03_package_contract import make_dxil_container
    version="1.8.2407.7"
    monkeypatch.setattr(compiler,"resolve_dxc",lambda _:Path(__file__))
    monkeypatch.setattr(compiler,"query_dxc_version",lambda _:version)
    monkeypatch.setattr(compiler,"compile_generated_shader",lambda *a,**kw:{
        "blob":make_dxil_container(),"measured_dxc_version":version})
    for name,count in (("generation11",3),("wormhole",101)):
        path=ROOT/"samples/theta"/(name+".nwgraph")
        optimized=optimizer.optimize_graph(compiler.load_graph(path))
        raw,model,_=export._compile_profile_package(optimized,tmp_path/(name+".nwp"),
            profile_id=nwp.COMMON_PROFILE_ID,requirements_digest=nwp.COMMON_REQUIREMENTS_DIGEST,
            generation_modes=export._generation_mode_map(optimized,export.ExportSettings(byte_ceiling=None)),
            dxc_executable=None,optimization="O2",cache_dir=None,allow_unpinned_dxc=False,allow_test_payloads=True)
        if name=="wormhole":
            # The raster exporter labels its structural bytecode "test".
            # Exercise the replay's record comparison using the pinned ID but
            # retain the development flag and the explicitly synthetic payload.
            cap=replace(model.capability,toolchain_dxc_version=version,toolchain_identity="dxc:"+version)
            model=replace(model,capability=replace(cap,profile_fingerprint=cap.computed_profile_fingerprint()))
            raw=nwp.encode_package(model)
        record=native.direct_program(path,export.embed_package(b"structural PE",raw,b"{}"),allow_dev=True)
        assert len(record["shaders"])==count and record["source_sha256"]==native.filehash(path)
