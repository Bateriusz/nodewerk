"""Five full-resolution comparisons at the two real Theta cuts and an interior tick."""
from functools import lru_cache, partial
import hashlib
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
import struct
import time

import bunt_film_native as native
import joint_material_native as reader
import release_samples as rs

SLUG="theta"
ROLE="theta-wormhole-direct-linked-rgba.v1"
PROOF_FILE="theta-splice-native.zip"
FRAME_COUNT=10
SOURCE_FILES={"generation11":"generation11.nwgraph","wormhole":"wormhole.nwgraph"}
DIRECT={"generation11":(333913,960000),"wormhole":(0,500869,626085)}
PAIRS=((333913,"generation11",333913),(333914,"wormhole",0),(834783,"wormhole",500869),
       (959999,"wormhole",626085),(960000,"generation11",960000))
STILLS={"834783":"stills/theta-834783.png"}
EXTENT=(native.WIDTH,native.HEIGHT)
ENTRY_OVERLAY="flash_opening_release"
CROSS_OVERLAY="flash_cross_cut"
OVERLAYS={333914:ENTRY_OVERLAY,959999:CROSS_OVERLAY,960000:CROSS_OVERLAY}
WHITE_BASELINES={(role,local) for tick,role,local in PAIRS if tick in OVERLAYS}
HELPER=rs.THETA_NATIVE_HELPER


def need(condition,message):
    if not condition:
        raise ValueError("Theta splice: "+message)


def proof():
    return native.RasterFilmProof(SLUG,ROLE,PROOF_FILE,SOURCE_FILES,STILLS,FRAME_COUNT,collect,check_capture)


def trust(root,revision):
    native.require_trusted_helper(root,revision)
    path=root/HELPER
    need(path.is_file() and not path.is_symlink() and Path(__file__).resolve()==path.resolve() and
         path.read_bytes()==rs.git(root,"show",revision+":"+HELPER),"unexpected capture helper")


def direct_project(source, folder):
    """Stage the exact Generation 11 leaf on its own full local clock."""
    import nw03_compiler as compiler
    import nw13_audio
    import nw13_film
    import nwp_package as nwp

    child=compiler.load_graph(source)
    roots=compiler._reachable_shader_roots(child)
    need(source.name==SOURCE_FILES["generation11"] and len(roots)==1 and
         roots[0].operator_id==nw13_film.OPERATOR,"wrong direct film source")
    admitted,dispatch,_=nw13_film.admit_film(child,roots[0])
    scene=admitted[3]
    end=scene.duration_ticks
    need(dispatch.extent==EXTENT and scene.film_screen_layers and end==1001740,
         "unexpected Generation 11 layers, extent or local clock")

    # An ordinary composition requires a score of exactly the visual duration.
    # This silent direct clock is private to the proof. Only the master owns titles.
    score={"format":nw13_audio.FORMAT,"version":2,"tick_rate_hz":48000,"duration_ticks":end,
           "instruments":[{"id":"clock","gain":0}],
           "tracks":[{"id":"marker","bus":"music","notes":[{"instrument":"clock","tick":0,
                      "duration":24,"frequency_millihz":330000,"velocity":0}]}]}
    digest=native.sha(nw13_audio.compile_to_nwas(score))
    (folder/source.name).write_bytes(source.read_bytes())
    (folder/"clock.song.json").write_bytes(json.dumps(score).encode())
    graph=folder/"direct.nwgraph"
    graph.write_bytes(f"""nwgraph 1
profile {nwp.COMMON_PROFILE_ID} {nwp.COMMON_REQUIREMENTS_DIGEST}
node clock nw.film.clock@1.0.0 frequency=initialization residency=logical
node start nw.film.clip_begin@1.0.0 frequency=initialization residency=logical
node child nw.film.clip@1.0.0 frequency=initialization residency=logical
  param production {source.name}
  param duration {end}
  param local_start 0
  param label "Generation 11"
  input previous start.out
node titles nw.film.title_begin@1.0.0 frequency=initialization residency=logical
node score nw.film.score@1.0.0 frequency=initialization residency=logical
  param source clock.song.json
  param sha256 {digest}
node direct nw.film.compose@1.0.0 frequency=initialization residency=logical
  input clock clock.out
  input clips child.out
  input titles titles.out
  input score score.out
""".encode())
    return graph


def export_generation11(source, output, dxc):
    import film_executable
    import nw05_export

    # The outer owner retains the editable wrapper and the actual CMake root
    # until all child processes and output pipes have retired.
    stage=output.parent/"project"
    stage.mkdir()
    graph=direct_project(source,stage)
    film_executable.link(graph,output,output.with_suffix(".export"),build_directory=output.parent/"build",
        export_options={"settings":nw05_export.ExportSettings(byte_ceiling=None),"dxc_executable":str(dxc)},
        report_path=None)


def _private_template(scratch,template):
    """Retain the template and its exact inherited configuration, including its SDK toolchain."""
    import nw05_export as export

    original=export._template_build_configuration(template)
    root=export._cmake_build_root_from_template(template)
    toolchain=scratch/"sdk"/reader.TOOLCHAIN_FILE
    need(native.filehash(toolchain)==native.filehash(Path(original["CMAKE_TOOLCHAIN_FILE"])),
         "Wormhole toolchain differs from shipping SDK")
    # Keep the whole cache. Only rebind the source-owned path. Pinned external
    # tools and the inherited profile must resolve to the original values.
    directory=scratch/"template"
    local=directory/template.relative_to(root)
    local.parent.mkdir(parents=True)
    shutil.copyfile(template,local)
    cache=(root/"CMakeCache.txt").read_bytes().splitlines(keepends=True)
    for i,line in enumerate(cache):
        if line.startswith(b"CMAKE_TOOLCHAIN_FILE:"):
            cache[i]=line.split(b"=",1)[0]+b"="+toolchain.as_posix().encode()+b"\n"
    (directory/"CMakeCache.txt").write_bytes(b"".join(cache))
    need(export._template_build_configuration(local)=={**original,"CMAKE_TOOLCHAIN_FILE":str(toolchain)}
         and native.filehash(local)==native.filehash(template),"private Wormhole template or profile changed")
    return local


def _digest_environment(scratch,revision):
    """Keep any admitted current-attempt helper with the checkout that authenticates it."""
    keys=("NW_CI_SHARED_DIGEST_HELPER","NW_CI_SHARED_DIGEST_SHA256","NW_CI_SHARED_DIGEST_SOURCE")
    if sys.platform!="win32" or not any(os.environ.get(key) for key in keys):
        return {}
    path,digest,source=(os.environ.get(key,"") for key in keys)
    binary=Path(path)
    need(source==revision and binary.is_absolute() and binary.is_file() and not binary.is_symlink(),
         "missing or foreign current-attempt digest helper")
    local=scratch/"nw_graph_cli.exe"
    shutil.copyfile(binary,local)
    need(native.filehash(local)==digest,"current-attempt digest helper changed")
    return dict(zip(keys,(str(local),digest,source),strict=True))


def _direct_exports(scratch,sources,dxc,roles,template,shared):
    from ci import runner_budget

    shipping=scratch/"sdk"
    # Reserve retirement inside the existing 360-second export allowance.
    owner=runner_budget.OwnedBuilds(340,120,340,20)

    def export(role,slots,family):
        stage=scratch/role
        stage.mkdir()
        source=stage/SOURCE_FILES[role]
        shutil.copyfile(sources/source.name,source)
        output=stage/(role+".exe")
        env=runner_budget.child_environment(slots)
        for key in ("PYTHONPATH","PYTHONHOME"):
            env.pop(key,None)
        env.update(shared,TEMP=str(stage),TMP=str(stage),TMPDIR=str(stage),PYTHONDONTWRITEBYTECODE="1")
        args=[sys.executable,"-B",str(shipping/native.HELPER),"_export-direct","--source",str(source),
              "--output",str(output),"--dxc",str(dxc)]
        if role=="wormhole":
            args.extend(["--template",str(template),"--build",str(stage/"build")])
        owner.call("theta/"+role,family,args,cwd=shipping,env=env,phase="build")
        return role,output

    tasks=[("theta/"+role,"theta",partial(export,role)) for role in roles]
    report=runner_budget.run_independent_owned(tasks,owner=owner,total=runner_budget.hosted_build_slots())
    paths=dict(report.require_success())
    need(set(paths)==set(roles),"incomplete direct export pair")
    images={role:path.read_bytes() for role,path in paths.items()}
    need(native.direct_payload("generation11",images["generation11"])[0]==
         (paths["generation11"].with_suffix(".export")/"film.nwp").read_bytes(),
         "direct film differs from its ordinary package")
    return images


def _reconstruct(scratch,sources,images,shared):
    """Read the complete result only after the compiler, CLI and output streams retire."""
    from ci import runner_budget

    sdk=scratch/"sdk"
    stage=scratch/"replay"
    stage.mkdir()
    for role,image in images.items():
        (stage/(role+".exe")).write_bytes(image)
    result=stage/"programs.json"
    argv=[sys.executable,"-B",str(sdk/native.HELPER),"_direct-program","--slug",SLUG,
          "--sources",str(sources),"--images",str(stage),"--result",str(result)]
    if set(images)=={"generation11"}:
        argv.append("--generation11-only")
    env={k:os.environ[k] for k in ("PATH","SystemRoot","LANG","LC_ALL") if k in os.environ}
    env.update(shared,TEMP=str(stage),TMP=str(stage),TMPDIR=str(stage),PYTHONDONTWRITEBYTECODE="1")
    if sys.platform=="win32":
        for key in ("VCToolsInstallDir","VCINSTALLDIR","VCToolsVersion","WindowsSdkDir",
                    "WindowsSDKVersion","INCLUDE","LIB","GITHUB_ACTIONS"):
            if key in os.environ:
                env[key]=os.environ[key]
        owner=runner_budget.OwnedBuilds(100,100,100,20)
        owner.call("theta/direct-program",owner.family(),argv,cwd=sdk,env=env,phase="build")
    else:
        from ci.linux_owned import Command, LinuxOwner
        LinuxOwner(100,20).run([Command("theta/direct-program",argv,sdk,env,100)],workers=1)
    need(result.is_file() and not result.is_symlink(),"missing direct source result")
    programs=rs.load(result.read_bytes())
    need(type(programs) is dict and set(programs)==set(images),"wrong independently lowered direct programs")
    for role,image in images.items():
        need(programs[role]["exe_sha256"]==native.sha(image) and
             programs[role]["source_sha256"]==native.filehash(sources/SOURCE_FILES[role]),
             "direct source or image changed during reconstruction")
    return programs


def direct_proof(root,revision,sources,*,images=None,dxc=None,template=None):
    """One exact checkout outside the capture, release and receiver cleanup scopes."""
    focused=images is None and template is None
    roles=("generation11",) if focused else tuple(SOURCE_FILES)
    need((images is None and dxc is not None) or
         (images is not None and set(images)==set(roles) and dxc is None and template is None),
         "wrong direct proof inputs")
    scratch=Path(tempfile.mkdtemp(prefix="theta-direct-")).resolve()
    sdk=scratch/"sdk"
    try:
        rs.git(root,"-c","core.autocrlf=false","worktree","add","--detach","--",str(sdk),revision)
        need(rs.git(sdk,"rev-parse","HEAD").decode().strip()==revision,"wrong direct checkout")
        frozen=sdk/"samples/theta"
        for role in roles:
            name=SOURCE_FILES[role]
            need((sources/name).read_bytes()==(frozen/name).read_bytes()==rs.git(root,"show",revision+":samples/theta/"+name),
                 "direct source differs from exact shipping child")
        shared=_digest_environment(scratch,revision)
        if images is None:
            local=None if focused else _private_template(scratch,template)
            images=_direct_exports(scratch,frozen,dxc,roles,local,shared)
        programs=_reconstruct(scratch,frozen,images,shared)
    except BaseException:
        print("Theta direct proof failed, retaining private checkout and scratch",scratch,flush=True)
        raise
    else:
        rs.git(root,"worktree","remove","--force",str(sdk))
        shutil.rmtree(scratch)
        return images,programs


def generation11_program(source, model, version):
    """Independently lower the original child, including the empty compositor."""
    import nw03_compiler as compiler
    import nw20_composition
    import nw20_whole_film as whole
    import nwp_package as nwp
    from dataclasses import replace

    with tempfile.TemporaryDirectory() as stage:
        document=compiler.load_graph(direct_project(source,Path(stage)))
        film=nw20_composition.read(document)
        need(len(film.clips)==1 and not film.titles and film.credit is None and
             film.end==film.score_end==1001740 and
             (film.clips[0].start,film.clips[0].end,film.clips[0].local_start)==(0,film.end,0)
             and film.clips[0].graph.encode()==source.read_bytes(),"wrong isolated Generation 11 source or clock")
        atlas=whole.overlay_atlas(film,EXTENT)
        resources,params,init,frame,selected,generated,_=whole.lower_program(document,film,atlas,EXTENT)
    roots=whole.program_roots(selected)
    ids=whole.shader_root_ids(init)
    need(len(model.shaders)==len(generated),"direct Generation 11 shader count differs from source")
    shaders=[nwp.ShaderRecord(i,s.entry_point,s.target,actual.blob,ids[i],s.family,*s.thread_group)
             for i,(s,actual) in enumerate(zip(generated,model.shaders,strict=True),1)]
    fingerprint={"graph":film.digest,"dxil":version,"optimization":"O2","scenes":[film.clips[0].sources],
                 "shaders":[(s.hlsl_sha256,s.entry_point,s.target) for s in generated],
                 "overlay_sha256":native.sha(atlas),"score_sha256":native.sha(film.score)}
    cap=nwp.CapabilityRecord(**nwp.derive_capability_requirements(resources,init,frame,shaders,roots),
        toolchain_dxc_version=version,toolchain_identity="dxc:"+version,
        compiler_fingerprint="sha256:v1:"+native.sha(nwp.canonical_json_bytes(fingerprint)),
        emitted_shader_targets=tuple(sorted({s.target for s in generated})),
        required_init_instructions=tuple(sorted({op.opcode for op in init})),
        required_frame_instructions=tuple(sorted({op.opcode for op in frame})))
    cap=replace(cap,profile_fingerprint=cap.computed_profile_fingerprint())
    return nwp.NwpPackage(cap,resources,init,frame,params,shaders,roots,
                          audio_song=film.score,flags=1|nwp.AUDIO_EXTENSION_FLAG),generated


def check_sources(film):
    """Bind direct ticks to source roles; authenticate the three unit-white overlays."""
    import nw20_composition
    need((film.width,film.height)==EXTENT,"wrong master extent")
    for tick,role,local in PAIRS:
        active=[c for c in film.clips if c.start<=tick<c.end]
        need(len(active)==1 and active[0].target==SOURCE_FILES[role] and
             tick-active[0].start+active[0].local_start==local,"wrong source cue or local tick")
        titles=[t for t in film.titles if t.start<=tick<t.end]
        overlay=OVERLAYS.get(tick)
        if overlay is not None:
            need(len(titles)==1,"expected exactly the existing white overlay")
            t=titles[0]
            expected=((333914,417392,0,0) if overlay==ENTRY_OVERLAY else
                      (876522,1085218,(960000-876522)/(1085218-876522),
                       (1001740-876522)/(1085218-876522)))
            need((t.node,t.start,t.end,t.fade_in,t.fade_out,t.asset["id"])==
                 (overlay,*expected,"uniform_screen_white"),"entry or cross-cut overlay timing changed")
            # FilmCompose quantizes its smoothstep alpha to one of 256 UNORM
            # levels. At the final pre-cut tick the fade has not mathematically
            # ended, but is already decisively inside the unit-alpha bin.
            u=(tick-t.start)/(t.end-t.start)
            v=u/t.fade_in if u<t.fade_in else (1-u)/(1-t.fade_out) if u>t.fade_out else 1.
            need(int(255*v*v*(3-2*v)+.5)==255,"expected fully white title reference")
            rect,mask=nw20_composition.title_output_pixels(t,EXTENT)
            need(rect==(0,0,*EXTENT) and mask==b"\xff"*(EXTENT[0]*EXTENT[1]),"title overlay must cover every pixel")
        else:
            need(not titles,"unexpected overlay at comparison tick")
    first=film.clips[:3]
    need(tuple((c.start,c.end,c.local_start) for c in first)==((0,333914,0),(333914,960000,0),(960000,1001740,960000))
         and first[0].graph==first[2].graph,"cut or repeated neighbor differs")
    return {role:hashlib.sha256(next(c.graph for c in first if c.target==name).encode()).hexdigest()
            for role,name in SOURCE_FILES.items()}


def _row(color):
    return struct.pack("<4f",color,color,color,1)*EXTENT[0]


@lru_cache(maxsize=2)
def uniform_hash(color):
    digest=hashlib.sha256()
    row=_row(color)
    for _ in range(EXTENT[1]):
        digest.update(row)
    return digest.hexdigest()


def collect(observer,packages,work,stills,receipt):
    need(not receipt and set(packages)=={*DIRECT,"mixed"},"wrong package or initial receipt")
    receipt.update(sessions=[],comparisons=[],stills={},frames_submitted=0,frames_captured=0)
    stills.mkdir()
    baseline={}
    for role,ticks in DIRECT.items():
        def direct(tick,path,elapsed,stats):
            start=time.monotonic_ns()
            data=native.scan_frame(path)
            if role=="generation11" and tick==333913:
                need(data["nonblack_pixels"]>0,"first Generation 11 frame is empty")
                receipt["eligibility"]={"tick":tick,"reader_sha256":native.filehash(observer),
                     "package_sha256":native.filehash(packages[role]),"checked_before_next_render":True,
                     "elapsed_ms":elapsed+(time.monotonic_ns()-start)//1000000,"stats":stats,**data}
            if role=="wormhole" and tick==0:
                need(data["sha256"]==uniform_hash(0),"zero-scale direct entry must be opaque black")
            if (role,tick) in WHITE_BASELINES:
                # The receipt retains the original direct readback stats/hash;
                # the comparison file represents the independently known overlay.
                with path.open("wb") as stream:
                    row=_row(1)
                    for _ in range(EXTENT[1]):
                        stream.write(row)
            if role=="wormhole" and tick==500869:
                need(data["nonblack_pixels"]>0,"interior raster frame is empty")
                receipt["stills"]["834783"]=native.derive_png(path,stills/Path(STILLS["834783"]).name)
            baseline[role,tick]=path
            return data
        native._capture_session(observer,packages[role],ticks,work/role,receipt,direct,frame_limit=FRAME_COUNT)
    mapping={t:(role,local) for t,role,local in PAIRS}
    def linked(tick,path,elapsed,stats):
        role,local=mapping[tick]
        comparison=baseline[role,local]
        receipt["first_pending"]=(path,comparison)
        data=native.scan_frame(path,baseline=comparison)
        receipt["comparisons"].append({"tick":tick,"direct":[role,local],"overlay":OVERLAYS.get(tick),
                                       "bytes_compared":native.FRAME_BYTES,"sha256":data["sha256"]})
        path.unlink()
        return data
    native._capture_session(observer,packages["mixed"],tuple(mapping),work/"mixed",receipt,linked,frame_limit=FRAME_COUNT)
    need(receipt["frames_submitted"]==receipt["frames_captured"]==FRAME_COUNT,"incomplete native observations")


def check_capture(body,hashes,reader_sha):
    fields={"sessions","comparisons","stills","frames_submitted","frames_captured","eligibility","adapter"}
    need(type(body) is dict and set(body)==fields and set(hashes)=={*DIRECT,"mixed"},"invalid capture receipt")
    need(type(body["frames_submitted"]) is int and type(body["frames_captured"]) is int and
         body["frames_submitted"]==body["frames_captured"]==FRAME_COUNT,"wrong frame count")
    rows={}
    sequence=(*DIRECT.items(),("mixed",tuple(t for t,_,_ in PAIRS)))
    need(len(body["sessions"])==len(sequence),"wrong session inventory")
    for (role,ticks),session in zip(sequence,body["sessions"],strict=True):
        need(type(session) is dict and set(session)=={"captures","events","stats","package_sha256","elapsed_ms"} and
             session["package_sha256"]==hashes[role] and reader._integer(session["elapsed_ms"],0,(native.SESSION_SECONDS+30)*1000),
             "invalid source, package or session timing")
        adapter=reader._events(session["events"],session["stats"],ticks,hashes[role])
        need(native.exact(adapter,body["adapter"]),"adapter changed between sessions")
        need(len(ticks)==len(session["captures"]),"incomplete session")
        for tick,row in zip(ticks,session["captures"],strict=True):
            need(type(row) is dict and set(row)=={"tick","bytes","sha256","finite_opaque_pixels","nonblack_pixels"} and
                 all(type(row[k]) is int for k in ("tick","bytes","finite_opaque_pixels","nonblack_pixels")) and
                 row["tick"]==tick and row["bytes"]==native.FRAME_BYTES and row["finite_opaque_pixels"]==EXTENT[0]*EXTENT[1] and
                 reader._integer(row["nonblack_pixels"],0,row["finite_opaque_pixels"]) and reader._sha(row["sha256"]),
                 "invalid whole-frame readback")
            rows[role,tick]=row
    first=rows["generation11",333913]
    eligibility=body["eligibility"]
    need(first["nonblack_pixels"]>0 and type(eligibility) is dict and
         reader._integer(eligibility.get("elapsed_ms"),0,native.SESSION_SECONDS*1000),"missing first-frame eligibility")
    need(native.exact(eligibility,{**first,"reader_sha256":reader_sha,"package_sha256":hashes["generation11"],
         "checked_before_next_render":True,"elapsed_ms":eligibility["elapsed_ms"],
         "stats":{**body["adapter"],"adapter_identity_queried":True,"fence_retired":True,"package_sha256":hashes["generation11"],
                  "session_renders":1,"width":EXTENT[0],"height":EXTENT[1]}}),"first admission does not bind this reader and source")
    comparisons=[]
    for tick,role,local in PAIRS:
        direct=rows[role,local]
        linked=rows["mixed",tick]
        overlay=OVERLAYS.get(tick)
        if overlay:
            if tick==333914:
                need(direct["nonblack_pixels"]==0 and direct["sha256"]==uniform_hash(0),
                     "entry direct must be opaque black")
            need(linked["nonblack_pixels"]==EXTENT[0]*EXTENT[1] and linked["sha256"]==uniform_hash(1),
                 "applied master overlay differs")
        else:
            need(linked["sha256"]==direct["sha256"] and linked["nonblack_pixels"]==direct["nonblack_pixels"],
                 "direct and linked whole-frame readings differ")
        comparisons.append({"tick":tick,"direct":[role,local],"overlay":overlay,
                            "bytes_compared":native.FRAME_BYTES,"sha256":linked["sha256"]})
    need(native.exact(body["comparisons"],comparisons) and rows["wormhole",500869]["nonblack_pixels"]>0,
         "wrong ordered comparisons or missing raster interior")
    need(type(body["stills"]) is dict and set(body["stills"])==set(STILLS),"missing raster interior still")
    still=body["stills"]["834783"]
    need(type(still) is dict and set(still)=={"bytes","sha256","conversion"} and
         reader._integer(still["bytes"],1,EXTENT[0]*EXTENT[1]*3+100000) and reader._sha(still["sha256"]) and
         still["conversion"]=="RGBA32F RGB clamped to [0,1], rounded to RGB8; lossless PNG","invalid interior still")
    return {"frames":FRAME_COUNT,"direct_linked_comparisons":len(PAIRS),"bytes_compared":native.FRAME_BYTES*len(PAIRS),
            "adapter":body["adapter"],"session_ms":[s["elapsed_ms"] for s in body["sessions"]]}
