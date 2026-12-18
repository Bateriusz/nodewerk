"""Bound the neutral same-frame Common witness to real scheduled inputs.

The native command uses the stock fenced PackagePlayer capture protocol. The
prepared-word result below is a deterministic check of consumed inputs, not
a readback of the private prepared UAV. Run this file only from trusted source.
"""
from contextlib import contextmanager
from dataclasses import dataclass, replace
from fractions import Fraction
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import zipfile

import film_pe
import nwp_package
import release_samples as rs

WIDTH, HEIGHT = 1920, 1080
FRAME_BYTES = WIDTH * HEIGHT * 16
POINTS = tuple((x,y) for y in (527,553) for x in (100,479,480,959,960,1600))
STOCK, PROJECTED, LAYERS, BOTH, DONOR, RETURN = range(6)
ARMS = (STOCK, PROJECTED, LAYERS, BOTH, RETURN)
EXPECTED_DEMANDS = (
    (PROJECTED,"FilmPrepare",5),(PROJECTED,"FilmRefit",6),(PROJECTED,"CSMain",4),(LAYERS,"CSMain",7),
    (BOTH,"FilmPrepare",11),(BOTH,"FilmRefit",12),(BOTH,"CSMain",10),
    (RETURN,"FilmPrepare",17),(RETURN,"FilmRefit",18),(RETURN,"CSMain",16),
)
CUES = tuple((2000*i, 2000*(i+1), 400 if i==RETURN else 200) for i in range(6))
LOCAL = (600, 1500)
FEATURES = ((), ("projected_surface",), ("screen_layers",),
            ("projected_surface", "screen_layers"), (), ("projected_surface", "screen_layers"))
SCORE_SHA = "bf44bd3a2c13f93e7068c71c48b1ac47c88cd4cc27169f689421a7c12b834c9e"
ATLAS_SHA = "ff7122e27d43eea840e26d26b20ede27a0bd6f82e383cb6d5d67496b89f369be"
BASE = (52480, 46080, 51200)
OFFSETS = ((128, 128, 128), (2176, -1920, 1152), (-3968, 4224, -1920))


def need(condition, reason):
    if not condition:
        raise ValueError(reason)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def f32(value):
    return struct.unpack("<f",struct.pack("<f",value))[0]


def global_tick(cue, local):
    start,end,offset = CUES[cue]
    tick = start+local-offset
    need(start<=tick<end,"local tick is outside the selected cue")
    return tick


RETURNS = tuple(global_tick(RETURN,t) for t in LOCAL)
# Exercise a backward seek from the distinct second B occurrence to an earlier
# stock cue and then forward to the B return, while every capture path is unique.
SEQUENCE = tuple(global_tick(c,t) for c in (STOCK,PROJECTED,LAYERS,BOTH) for t in LOCAL
                 if (c,t)!=(STOCK,LOCAL[1])) + (
                     RETURNS[1],global_tick(STOCK,LOCAL[1]),RETURNS[0])


def q8(local):
    """Derive expected codes independently in rational and separated FP32."""
    need(local in LOCAL,"unfrozen sample tick")
    left,beg= (0,0) if local<1200 else (1,1200)
    alpha=Fraction(local-beg,1200)
    rational = tuple((b+Fraction(x)+(y-x)*alpha)/256
                     for b,x,y in zip(BASE,OFFSETS[left],OFFSETS[left+1],strict=True))
    gaps=tuple(min(code-math.floor(code),math.ceil(code)-code) for code in rational)
    need(all(1<code<255 for code in rational) and min(gaps)>Fraction(1,64),
         "fixture on Q8/clamp boundary")
    rounded=[]
    for base,a,b in zip(BASE,OFFSETS[left],OFFSETS[left+1],strict=True):
        x,y=f32(a/65536),f32(b/65536)
        value=f32(f32(x+f32(f32(float(alpha))*f32(y-x)))+f32(base/65536))
        rounded.append(f32(value*256))
    exact=tuple(map(math.floor,rational))
    need(tuple(map(math.floor,rounded))==exact and
         all(abs(Fraction(v)-q)<gap for v,q,gap in zip(rounded,rational,gaps,strict=True)),
         "binary32 factor crosses rational code bin")
    return exact, float(min(gaps))


def check_sources(film):
    """Verify exact shared editable text except the two authored feature keys."""
    import nw03_compiler as compiler
    need(tuple((c.start,c.end,c.local_start) for c in film.clips)==CUES and
         film.credit is None and not film.titles and sha(film.score)==SCORE_SHA and film.end==12000,
         "unexpected fixture clock, overlay or score")
    baselines={}
    feature_values={}
    for i in ARMS:
        clip=film.clips[i]
        # Check all non-feature authored inputs, including graph topology and
        # exact linked scene text, before trusting a numerical or byte control.
        prefix="  param production "
        lines=clip.graph.splitlines(keepends=True)
        positions=[j for j,line in enumerate(lines) if line.startswith(prefix)]
        need(len(positions)==1,"one authored production is required per arm")
        pos=positions[0]
        prod=json.loads(json.loads(lines.pop(pos)[len(prefix):]))
        declared={k:prod.pop(k) for k in FEATURES[BOTH] if k in prod}
        need(tuple(declared)==FEATURES[i],"wrong authored feature arm")
        for key,value in declared.items():
            same=feature_values.setdefault(key,value)
            need(value==same,"feature data differs between active arms: "+key)
        baselines[i]=(pos,lines,prod)
        child,errors=compiler.parse_graph_text(clip.graph,source_name=clip.target)
        need(child is not None and not errors,"invalid linked fixture graph")
    need(all(v==baselines[STOCK] for v in baselines.values()) and
         film.clips[BOTH].sources==film.clips[RETURN].sources,
         "matched arms do not share stock authored source and offset B child")
    want={"version":1,"layers":[{"blend":"multiply","rect_q16":[0,0,32768,65536],
                                "base_rgb_q16":list(BASE),"offset_track":{"interpolation":"linear",
                                "keys":[{"tick":1200*i,"value_q16":list(v)} for i,v in enumerate(OFFSETS)]}}]}
    need(feature_values["screen_layers"]==want,"authored keyed multiply does not match frozen oracle")


def prepared_words(scene, local):
    """Fixture-specific source model of FilmPrepare's packed 16-word header.

    Refuse to generalize this dyadic fixture calculation to other camera
    shapes. Scene NFS bytes themselves are separately exact matched.
    """
    header=struct.unpack_from("<30I",scene)
    need(header[:2]==(0x3153464e,1) and header[21]==1 and local in LOCAL,
         "not the bounded NFS1 camera witness")
    shot=struct.unpack_from("<4I13f4I",scene,header[20])
    need(shot[:4]==(0,2400,0,0) and shot[18:]==(2,0,0) and
         shot[4:13]==(0.,0.,3.,0.,0.,0.,0.,1.,0.),
         "unexpected packed camera topology")
    p=header[11]+20*shot[17]
    a,b=(struct.unpack_from("<I3fI",scene,p+20*i) for i in range(2))
    need(a[:4]==(0,0.,0.,3.) and b==(2400,0.,0.,3.125,2),"unexpected packed eye track")
    t=Fraction(local,2400)
    ease=t*t*(3-2*t)
    z=float(Fraction(3)+Fraction(1,8)*ease)
    need(f32(z)==z,"fixture camera no longer exactly representable")
    return struct.unpack("<16I",struct.pack("<13f3I",0.,0.,z,*shot[7:17],local,local,0))


def bindings(model):
    """Bind the witness to actual commands, SRV, UAV, entry, shape and clock."""
    need(sha(model.audio_song)==SCORE_SHA,"wrong fixture score")
    shaders={s.shader_id:s for s in model.shaders}
    tables={p.parameter_id:p.value for p in model.parameters if p.type=="film_scene_v1"}
    atlases=[p for p in model.parameters if p.type=="film_overlay_v1"]
    need(set(tables)==set(range(16,22)) and len(atlases)==1 and sha(atlases[0].value)==ATLAS_SHA and
         all(tables[16+i]==tables[16] for i in ARMS),"wrong matched scene or empty atlas bytes")
    resource=next((r for r in model.resources if r.resource_id==7),None)
    need(resource is not None and resource.usage=="uav" and resource.binding_slot==1 and
         resource.format=="DXGI_FORMAT_R32_UINT","missing shared prepared UAV")
    rows=[]
    for pos,ins in enumerate(model.frame):
        if ins.opcode=="frame.select_cue":
            rows.append([])
        need(bool(rows),"frame has instructions outside cue")
        rows[-1].append((ins.opcode,tuple(o.value for o in ins.operands)))
    need(len(rows)==6,"wrong cue count")
    result=[]
    for i,program in enumerate(rows):
        first=1+3*i
        prep,refit,primary=first+1,first+2,first
        stage=("FilmPrepare","FilmRefit","CSMain","FilmCompose")
        slots=(prep,refit,primary,19)
        groups=(1,1,1)
        refit_shape=(5 if i==DONOR else 3,1,1)
        raster=(240,135,1)
        barrier=("frame.barrier",(4,7))
        expected=[("frame.select_cue",CUES[i]),("frame.set_timeline",(1,0)),
                  ("frame.set_root_signature",(1,)),("frame.set_root_constants",(0,1,4)),
                  ("frame.set_descriptor_table",(1,"cbv_srv_uav",2)),
                  ("frame.set_descriptor_table",(2,"cbv_srv_uav",16+i)),
                  ("frame.set_descriptor_table",(3,"cbv_srv_uav",7)),barrier,
                  ("frame.dispatch",(*groups,prep)),barrier,("frame.dispatch",(*refit_shape,refit)),
                  barrier,("frame.dispatch",(*raster,primary)),("frame.global_clock",()),
                  ("frame.set_root_signature",(1,)),("frame.set_root_constants",(0,1,4)),
                  ("frame.set_descriptor_table",(1,"cbv_srv_uav",2)),
                  ("frame.set_descriptor_table",(2,"cbv_srv_uav",8)),
                  ("frame.barrier",(4,2)),("frame.dispatch",(*raster,19)),("frame.present",(2,))]
        need(program==expected,"unexpected actual prepared/primary schedule or binding")
        records=tuple(shaders.get(s) for s in slots)
        need(all(s is not None and s.entry_point==e and s.target=="cs_6_0"
                 and s.root_signature_id==1 and (s.thread_group_x,s.thread_group_y,s.thread_group_z)==(8,8,1)
                 for s,e in zip(records,stage,strict=True)),"wrong scheduled DXIL entry or shape")
        result.append(records)
    need(len({result[i][2].blob for i in ARMS})==4 and result[BOTH][2].blob==result[RETURN][2].blob,
         "fixture primaries do not distinguish four arms or reuse B")
    return result,tables


def common_anchor(model):
    """Cross-arm bytes MUST be checked after independent P/B role replay."""
    rows,tables=bindings(model)
    for k in (0,1):
        need(all(rows[i][k].blob==rows[PROJECTED][k].blob for i in ARMS),
             "sealed "+rows[PROJECTED][k].entry_point+" differs from common matched anchor")
    for t in LOCAL:
        values=tuple(prepared_words(tables[16+i],t) for i in ARMS)
        need(all(v==values[0] for v in values),"different prepared camera/time input words")
    # This anchor is compared to decoded JSON: make decimal tick names
    # strings here so both sides sort identically across the wire.
    return {"scene_sha256":sha(tables[16]), "anchors":{s.entry_point:sha(s.blob) for s in rows[PROJECTED][:2]},
            "prepared_camera_input_words":{str(t):prepared_words(tables[16+PROJECTED],t) for t in LOCAL},
            "dispatch_slots":[tuple(s.shader_id for s in row) for row in rows]}


def wrong_packages(model, *, allow_dev=False):
    """Genuine same-entry substitutions, preserving the actual package schedule."""
    rows,_=bindings(model)
    donor=rows[DONOR][0]
    need(donor.blob!=rows[PROJECTED][0].blob,"no different genuine Prepare donor")
    for label, pairs in (("prepare-both-stock-arms",((rows[STOCK][0],donor),(rows[LAYERS][0],donor))),
                         ("projected-only-main",((rows[BOTH][2],rows[PROJECTED][2]),)),
                         ("layer-only-main",((rows[BOTH][2],rows[LAYERS][2]),))):
        records=list(model.shaders)
        for old,new in pairs:
            need(replace(old,shader_id=new.shader_id,blob=new.blob)==new and old.blob!=new.blob,
                 "substitution does not preserve scheduled role metadata")
            records[old.shader_id-1]=replace(old,blob=new.blob)
        mutant=nwp_package.decode_package(nwp_package.encode_package(replace(model,shaders=records)),allow_dev=allow_dev)
        need(replace(mutant,shaders=model.shaders)==model,"shader negative changed other package data")
        yield label,mutant


def compare_pixels(rows):
    """Apply the independent arithmetic/clamp witness to labeled RGB samples."""
    need(set(rows)==set(SEQUENCE),"wrong fixture sample timeline")
    worst=0.; margins=[]; background=[]; clamp=[]; changed=[]; gaps=[]; codes={}
    for local in LOCAL:
        onearm=[rows[global_tick(c,local)] for c in ARMS]
        need(all(set(arm)==set(POINTS) for arm in onearm),"unexpected exact readback sample grid")
        code,gap=q8(local)
        codes[local]=code; gaps.append(gap)
        for p in POINTS:
            color=[arm[p] for arm in onearm]
            need(all(len(v)==4 and v[3]==1.0 and all(math.isfinite(x) for x in v) for v in color),
                 "nonfinite or nonopaque RGBA sample")
            s,pj,l,b,_=color
            apply=p[0]<960
            for before,after in ((s,l),(pj,b)):
                target=tuple(max(0.,min(1.,a))*q/255 for a,q in zip(before[:3],code,strict=True)) if apply else before[:3]
                delta=max(abs(x-y) for x,y in zip(target,after[:3],strict=True))
                head=min(min(a,1-a) for a in (*before[:3],*after[:3]))
                need(delta<=2e-6 and head>0.,f"wrong multiply or clamp headroom at {local}, {p}")
                worst=max(worst,delta); clamp.append(head)
                if apply and p[0] in (479,480,959):
                    changed.append(max(abs(x-y) for x,y in zip(before[:3],after[:3],strict=True)))
            difference=max(abs(x-y) for x,y in zip(l[:3],b[:3],strict=True))
            if p[0]==100 or (local==600 and p[0]==1600):
                need(difference<=2e-6 and max(abs(x-y) for x,y in zip(s[:3],pj[:3],strict=True))<=2e-6,
                     "projected material changed matched geometry-miss RGB")
                background.append(difference)
            elif p[0] in (479,480,959,960):
                need(difference>.02,"projected material is not visible after multiply")
                margins.append(difference)
    need(min(changed)>.02 and len(set(codes.values()))==2,"no visible keyed multiply")
    return {"q8":codes,"q8_min_boundary_distance":min(gaps), "min_clamp_headroom":min(clamp),
            "max_rgb_error":worst,"min_visible_projection":min(margins),
            "max_background_difference":max(background), "min_visible_layer":min(changed),
            "sampled_alpha":1.0}


def verify_captures(sequence, fresh):
    need(sequence.fence_retired is True and list(sequence.frames)==list(SEQUENCE) and len(fresh)==len(LOCAL),
         "wrong fixture sequence or missing retired fence")
    for local,one in zip(LOCAL,fresh,strict=True):
        ret=global_tick(RETURN,local)
        need(one.fence_retired is True and one.adapter==sequence.adapter and list(one.frames)==[ret] and
             one.frames[ret]==sequence.frames[ret]==sequence.frames[global_tick(BOTH,local)],
             "fresh/post-seek/canonical combined readback mismatch")
    need(sequence.frames[RETURNS[0]][1]!=sequence.frames[RETURNS[1]][1],"two timings rendered the same frame")
    return {**compare_pixels({t:f[0] for t,f in sequence.frames.items()}),"fresh_and_reentry_equal":True}


PROOF_FILE = "joint-material-layers-native.zip"
RECEIPT = "receipt.json"
READER = "nodewerk-studio-preview.exe"
JOB = "windows-release-samples"
ROLE = "joint-material-layers-headless-rgba.v2"
BUILD_SETTINGS = {"CMAKE_GENERATOR":"Ninja", "CMAKE_BUILD_TYPE":"MinSizeRel",
                  "NW_BUILD_PROFILE":"release","NW_ENABLE_DLSS":"OFF",
                  "NW_ENFORCE_PINNED_TOOLCHAIN":"ON","NW_USE_INBOX_UCRT":"ON",
                  "NW_ACTIVE_TOOLCHAIN_ID":"msvc-ltcg"}
TOOLCHAIN_FILE = "cmake/toolchains/msvc-x64.cmake"
OVERLAY_GENERATOR = "tools/nw08_authoring_runtime_overlay.py"
OVERLAY = ("package_player.h","package_player.cpp")
HEADERS = ("compute_fixture_dxil.h","display_fixture_dxil.h")
DERIVED = {**{f"generated/{n}":f"shaders/generated/{n}" for n in HEADERS},
           **{f"overlay/{n}":f"generated/nw08-authoring-runtime/{n}" for n in OVERLAY}}
BUILD_FILES = ("CMakeLists.txt","CMakePresets.json","src/studio/CMakeLists.txt",TOOLCHAIN_FILE,OVERLAY_GENERATOR,
               "tools/offline_shader_pack.py","tools/nodewerkc.py","tools/nw05_export.py","tools/film_executable.py",
               "benchmarks/toolchain-manifest.v1.json","tools/ci/release_sample_delivery.py",rs.JOINT_NATIVE_HELPER)
# Superset of the tracked local CMake/Ninja build source inputs, not a
# substitute for validating the generated files or the actual PE bytes.
BUILD_TREE = tuple(dict.fromkeys((*BUILD_FILES,*rs.PINNED_SETUP_INPUTS,
                                 ".gitattributes","cmake","include","src","shaders")))
ADAPTER = ("adapter_vendor_id","adapter_device_id","adapter_subsystem_id",
           "adapter_luid_low","adapter_luid_high","adapter_is_software",
           "driver_version","windows_build_number")
STAGES = {"freeze ordinary ZIP","prepare stock reader","capture stock sessions","record proof"}
BUILD_CHECKS = {"reader-cache-binding","reader-tool-metadata","reader-tool-mismatch"}
FAILURES = {"ValueError","RuntimeError","OSError","FileNotFoundError","PermissionError",
            "CalledProcessError","TimeoutExpired","BadZipFile","JSONDecodeError",*BUILD_CHECKS}


class ReaderBuildCheck(ValueError):
    """Fixed diagnostic ID only: no host paths or command output in receipts."""
    def __init__(self, check):
        self.check=check
        super().__init__(check)


def _build_check(condition, check):
    if not condition:
        raise ReaderBuildCheck(check)


def require_trusted_helper(root, revision):
    """The actual loaded helper is checkout code identical to the shipping tree."""
    path=root/rs.JOINT_NATIVE_HELPER
    need(Path(__file__).resolve()==path.resolve(),"unexpected loaded joint fixture helper")
    catalog_helper="tools/ci/catalog_blobs.py"
    need(Path(rs.catalog_blobs.__file__).resolve()==(root/catalog_helper).resolve(),
         "unexpected loaded catalog blob helper")
    for name in (rs.JOINT_NATIVE_HELPER,"tools/ci/release_sample_delivery.py","tools/ci/release_samples.py",catalog_helper):
        owned=root/name
        need(owned.is_file() and not owned.is_symlink() and owned.read_bytes()==rs.git(root,"show",revision+":"+name),
             "joint orchestrator differs from exact shipping source: "+name)


def reader_sources(root,revision,*,checkout=None):
    rows=rs.git(root,"ls-tree","-rz",revision,"--",*BUILD_TREE)
    index={}
    for entry in filter(None,rows.split(b"\0")):
        meta,name=entry.split(b"\t",1)
        mode,kind,oid=meta.decode("ascii").split()
        path=name.decode("ascii")
        need(mode in ("100644","100755") and kind=="blob" and path not in index,
             "nonordinary reader build source")
        if checkout is not None:
            actual=checkout/path
            need(actual.is_file() and not actual.is_symlink(),"missing reader build source")
            blob=actual.read_bytes()
            # Per-byte Git identity avoids comparing checkout files after
            # language/text normalization.
            object_id=hashlib.sha1(b"blob "+str(len(blob)).encode()+b"\0"+blob).hexdigest()
            need(object_id==oid,"shipping reader build source changed: "+path)
        index[path]=[mode,oid]
    need(set(BUILD_FILES).issubset(index),"incomplete stock reader build closure")
    return {"files":len(index),"sha256":sha(json.dumps(index,sort_keys=True,separators=(",",":")).encode())}


def _cache_entries(build, keys, check):
    cache=build/"CMakeCache.txt"
    _build_check(cache.is_file() and not cache.is_symlink(),check)
    entries={}
    for line in cache.read_text(encoding="utf-8").splitlines():
        m=re.fullmatch(r"(\w+):\w+=(.*)",line)
        if m and m[1] in keys:
            _build_check(m[1] not in entries,check)
            entries[m[1]]=m[2]
    return entries


def _cache(build, values, paths):
    paths={**paths,"CMAKE_CACHEFILE_DIR":build}
    check="reader-cache-binding"
    entries=_cache_entries(build,values.keys()|paths.keys(),check)
    _build_check(all(entries.get(k)==v for k,v in values.items()) and
                 all(k in entries and Path(entries[k]).is_absolute() and
                     Path(entries[k]).resolve()==v.resolve() for k,v in paths.items()),check)


def _cmake_version(sdk):
    # Shipping source closure, and the ordinary setup input hash, are checked
    # before use. Pin the exact metadata path instead of globbing stale files.
    from whole_film_proof import TOOLCHAIN
    manifest=rs.load((sdk/TOOLCHAIN).read_bytes())
    dependencies=manifest.get("pinned_dependencies") if type(manifest) is dict else None
    _build_check(type(dependencies) is dict and "cmake_version" in dependencies,"reader-tool-metadata")
    return dependencies["cmake_version"]


def _compiler_paths(build, cmake_version):
    # The pinned MSVC toolchain sets cl and link as *normal* CMake variables.
    # CMake's compiler/binutils discovery need not cache them. Its generated
    # CXX platform file holds the resolved values used by the Ninja rules.
    # Read only exact literal lines, never include or evaluate this file.
    cc,link,ninja="CMAKE_CXX_COMPILER","CMAKE_LINKER","CMAKE_MAKE_PROGRAM"
    observed_link="CMAKE_CXX_COMPILER_LINKER"
    version_keys=tuple("CMAKE_CACHE_"+k+"_VERSION" for k in ("MAJOR","MINOR","PATCH"))
    check="reader-tool-metadata"
    _build_check(type(cmake_version) is str and re.fullmatch(r"\d+\.\d+\.\d+",cmake_version),check)
    entries=_cache_entries(build,{cc,link,ninja,*version_keys},check)
    _build_check(tuple(entries.get(k) for k in version_keys)==tuple(cmake_version.split(".")),check)
    cmake_dir=build/"CMakeFiles"
    platform=cmake_dir/cmake_version/"CMakeCXXCompiler.cmake"
    _build_check(platform.is_file() and not any(p.is_symlink() for p in (cmake_dir,platform.parent,platform)),check)
    names="|".join((cc,link,observed_link))
    prefix=re.compile(rf"^\s*set\(\s*({names})(?=\s|\))",re.IGNORECASE)
    literal=re.compile(rf'set\(({names}) "([^"\\;$<>|&]*)"\)')
    generated={}
    for line in platform.read_text(encoding="utf-8").splitlines():
        if prefix.match(line):
            m=literal.fullmatch(line)
            _build_check(m is not None and m[1] not in generated,check)
            generated[m[1]]=m[2]
    _build_check({cc,link}<=generated.keys() and ninja in entries,check)

    def effective(path):
        tool=Path(path)
        # No PATH lookup or unverified aliases: all configured tools must be
        # named by their resolved executable path.
        _build_check(tool.is_absolute() and tool.is_file(),check)
        return tool.resolve()

    result={cc:effective(generated[cc]),link:effective(generated[link]),ninja:effective(entries[ninja])}
    _build_check(all(effective(entries[k])==result[k] for k in (cc,link) if k in entries)
                 and (not generated.get(observed_link) or effective(generated[observed_link])==result[link]),
                 "reader-tool-mismatch")
    return result


def _tool(args,cwd,timeout):
    # Fixed trusted toolchain commands only. Do not copy native stderr, paths,
    # environment or compile commands into a public proof receipt.
    subprocess.run(args,cwd=cwd,check=True,timeout=timeout)


@contextmanager
def exact_reader_sdk(root,sdk,revision,private):
    """Reuse the PR SDK. Never use a regular push/schedule checkout to read or build."""
    if sdk.resolve()!=root.resolve():
        need(rs.git(sdk,"rev-parse","HEAD").decode().strip()==revision,"reader checkout is not shipping source")
        reader_sources(root,revision,checkout=sdk)
        yield sdk,False
        return
    exact=private/"shipping-sdk"
    rs.git(root,"-c","core.autocrlf=false","worktree","add","--detach",str(exact),revision)
    try:
        need(rs.git(exact,"rev-parse","HEAD").decode().strip()==revision,"reader checkout is not shipping source")
        reader_sources(root,revision,checkout=exact)
        yield exact,True
    finally:
        rs.git(root,"worktree","remove","--force",str(exact))


def configure_header_runtime(sdk,ordinary_sdk,ordinary_runtime,runtime,dxc):
    """Same-source native only: configure pinned header inputs, no extra EXE."""
    from whole_film_proof import CONFIG
    paths=lambda tree:{"CMAKE_HOME_DIRECTORY":tree,"CMAKE_TOOLCHAIN_FILE":tree/TOOLCHAIN_FILE}
    _cache(ordinary_runtime,CONFIG,paths(ordinary_sdk))
    need(dxc.is_file() and not runtime.exists(),"missing pinned DXC or non-fresh private header build")
    _tool(["cmake","--preset","nw07-release","-B",str(runtime),"-DNW_BUILD_AUDIO=ON",
           "-DNW_ENFORCE_PINNED_TOOLCHAIN=ON","-DNW_DXC_EXECUTABLE="+str(dxc.resolve())],sdk,180)
    _cache(runtime,CONFIG,paths(sdk))
    version=_cmake_version(sdk)
    _build_check(_compiler_paths(runtime,version)==_compiler_paths(ordinary_runtime,version),"reader-tool-mismatch")


def build_reader(root,sdk,revision,runtime,build,*,validation=False):
    started=time.monotonic_ns()
    need(rs.git(sdk,"rev-parse","HEAD").decode().strip()==revision,"reader checkout is not shipping source")
    require_trusted_helper(root,revision)
    closure=reader_sources(root,revision,checkout=sdk)
    from whole_film_proof import CONFIG
    paths={"CMAKE_HOME_DIRECTORY":sdk,"CMAKE_TOOLCHAIN_FILE":sdk/TOOLCHAIN_FILE}
    _cache(runtime,CONFIG,paths)
    dxc=Path(_cache_entries(runtime,{"NW_DXC_EXECUTABLE"},"reader-cache-binding").get("NW_DXC_EXECUTABLE",""))
    need(dxc.is_absolute() and dxc.is_file() and sha(dxc.read_bytes())==FIXED_DXC_EXE,
         "fixed header DXC does not match the independently qualified producer")
    need(not build.exists(),"stock reader build path is not fresh")
    _tool(["cmake","--build",str(runtime),"--target","nw_offline_shaders","nw_offline_display_shader",
           "--parallel","2"],sdk,180)
    settings=({**BUILD_SETTINGS,"CMAKE_BUILD_TYPE":"Debug","NW_BUILD_PROFILE":"dev"}
              if validation else BUILD_SETTINGS)
    flags=[f"-D{k}={v}" for k,v in settings.items() if k not in ("CMAKE_GENERATOR","NW_ACTIVE_TOOLCHAIN_ID")]
    _tool(["cmake","-S",str(sdk/"src/studio"),"-B",str(build),"-G","Ninja",*flags,
           "-DCMAKE_TOOLCHAIN_FILE="+str(sdk/TOOLCHAIN_FILE),"-DNW_STUDIO_ROOT="+str(sdk),
           "-DNW_STUDIO_RUNTIME_BUILD_DIR="+str(runtime)],sdk,180)
    _cache(build,settings,{**paths,"CMAKE_HOME_DIRECTORY":sdk/"src/studio",
                 "NW_STUDIO_ROOT":sdk,"NW_STUDIO_RUNTIME_BUILD_DIR":runtime})
    version=_cmake_version(sdk)
    _build_check(_compiler_paths(build,version)==_compiler_paths(runtime,version),"reader-tool-mismatch")
    _tool(["cmake","--build",str(build),"--target","nodewerk-studio-preview","--parallel","2"],sdk,180)
    files={}
    for name,p in reader_files(runtime,build).items():
        need(p.is_file() and not p.is_symlink(),"missing stock reader build output")
        files[name]=p.read_bytes()
    need(reader_sources(root,revision,checkout=sdk)==closure,"reader sources changed while building")
    return (files,closure,(time.monotonic_ns()-started)//1_000_000)


def reader_files(runtime,build):
    return {READER:build/READER,**{name:(runtime if name.startswith("generated/") else build)/relative
                                 for name,relative in DERIVED.items()}}


def _sha(value):
    return isinstance(value,str) and re.fullmatch(r"[a-f0-9]{64}",value) is not None


def _integer(value,low,high):
    return type(value) is int and low<=value<=high


def _exact(value):
    return json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False)


def _events(events,stats,ticks,digest,*,extent=None):
    extent=(WIDTH,HEIGHT) if extent is None else extent
    need(type(extent) in (tuple,list) and len(extent)==2 and
         all(_integer(axis,2,8192) for axis in extent),"invalid stock capture extent")
    need(type(events) is list and len(events)==len(ticks)+2 and all(type(e) is dict for e in events),
         "wrong stock render event count")
    ready,*renders,retired=events
    need(set(ready)=={"event","adapter_identity_queried","package_sha256",*ADAPTER} and
         ready["event"]=="ready" and ready["adapter_identity_queried"] is True and
         ready["package_sha256"]==digest,"stock reader ready/package identity mismatch")
    adapter={k:ready[k] for k in ADAPTER}
    need(type(adapter["adapter_is_software"]) is bool and type(adapter["driver_version"]) is str and
         _integer(adapter["windows_build_number"],1,2**32-1) and
         _integer(adapter["adapter_luid_high"],-2**31,2**31-1) and
         all(_integer(adapter[k],0,2**32-1) for k in ADAPTER[:4]),
         "invalid observed stock adapter identity")
    need(type(stats) is dict and _exact(stats)==_exact({
         **adapter,"adapter_identity_queried":True,"fence_retired":True,"package_sha256":digest,
         "session_renders":len(ticks),"width":extent[0],"height":extent[1]}),
         "stock final stats do not bind adapter, package, extent, renders and retired wait")
    need(_exact(renders)==_exact([{"event":"rendered","ok":True,"tick":t,"capture":True,"stats":True,"exit_code":0}
                                 for t in ticks]),"wrong or unsuccessful stock render/readback acknowledgement")
    need(_exact(retired)==_exact({"event":"shutdown","ok":True,"fence_retired":True,"session_renders":len(ticks)}),
         "missing successful headless retirement")
    return adapter


def _occurrence(tick):
    for i,(start,end,offset) in enumerate(CUES):
        if start<=tick<end:
            return [i,tick-start+offset]
    raise ValueError("unrecognized sampled cue")


@dataclass(frozen=True)
class Capture:
    frames: dict
    adapter: dict
    fence_retired: bool


def _checked_session(body,ticks,digest):
    need(type(body) is dict and set(body)=={"elapsed_ms","events","stats","captures"} and
         _integer(body["elapsed_ms"],0,360000+30000),"invalid stock session receipt")
    adapter=_events(body["events"],body["stats"],ticks,digest)
    rows=body["captures"]
    need(type(rows) is list and len(rows)==len(ticks),"incorrect readback count")
    frames={}
    for tick,row in zip(ticks,rows,strict=True):
        need(type(row) is dict and set(row)=={"tick","cue","bytes","sha256","finite_opaque_pixels","samples"} and
             _integer(row["finite_opaque_pixels"],WIDTH*HEIGHT,WIDTH*HEIGHT) and
             _exact(row["tick"])==_exact(tick) and _exact(row["cue"])==_exact(_occurrence(tick)) and
             row["bytes"]==FRAME_BYTES and _sha(row["sha256"]) and type(row["samples"]) is list and
             len(row["samples"])==len(POINTS),"invalid sample frame coverage or occurrence")
        values={}
        for p,point in zip(POINTS,row["samples"],strict=True):
            need(type(point) is list and len(point)==3 and _exact(point[:2])==_exact(list(p)) and
                 type(point[2]) is list and len(point[2])==4 and
                 all(_integer(v,0,2**32-1) for v in point[2]),"invalid RGBA32F point words")
            color=struct.unpack("<4f",struct.pack("<4I",*point[2]))
            need(color[3]==1.0 and all(math.isfinite(x) for x in color),
                 "nonfinite or transparent readback")
            values[p]=color
        frames[tick]=(values,row["sha256"])
    return Capture(frames,adapter,True)


def _scan_rgba32f(stream,width,height,points):
    """Hash and check the same bounded stream; keep only the frozen sample words."""
    pixel=struct.Struct("<4f")
    count=width*height
    words={}
    digest=hashlib.sha256()
    for start in range(0,count,65536):
        n=min(65536,count-start)  # at most 1 MiB scratch
        block=stream.read(n*pixel.size)
        need(len(block)==n*pixel.size,"incomplete stock RGBA32F")
        digest.update(block)
        for r,g,b,a in pixel.iter_unpack(block):
            if a!=1.0 or not (math.isfinite(r) and math.isfinite(g) and math.isfinite(b)):
                raise ValueError("full-frame RGBA32F is nonfinite or not opaque")
        for x,y in points:
            offset=y*width+x-start
            if 0<=offset<n:
                words[x,y]=list(struct.unpack_from("<4I",block,offset*pixel.size))
    need(not stream.read(1) and len(words)==len(points),"unexpected RGBA32F extent")
    return {"sha256":digest.hexdigest(),"finite_opaque_pixels":count,
            "samples":[[x,y,words[x,y]] for x,y in points]}


def _collect_session(reader,nwp,digest,ticks,folder):
    started=time.monotonic_ns()
    target=folder/"stats.json"
    proc=subprocess.run([str(reader),"--package",str(nwp),"--session","--allow-software-adapter",
                         "--width",str(WIDTH),"--height",str(HEIGHT),"--stats-json",str(target),
                         "--capture-dir",str(folder)],cwd=reader.parent,
                        input="".join(f"render {t}\n" for t in ticks)+"quit\n",
                        capture_output=True,text=True,timeout=360,check=True)
    stats=rs.load(target.read_bytes())
    # Whitelist the non-private stock statistics that are actually consumed.
    stat_keys=(*ADAPTER,"adapter_identity_queried","fence_retired","package_sha256",
               "session_renders","width","height")
    need(type(stats) is dict and set(stat_keys)<=set(stats),"missing stock statistics")
    body={"elapsed_ms":(time.monotonic_ns()-started)//1_000_000,
          "events":[rs.load(line) for line in proc.stdout.splitlines() if line.strip()],
          "stats":{k:stats[k] for k in stat_keys},"captures":[]}
    _events(body["events"],body["stats"],ticks,digest)
    need({p.name for p in folder.iterdir()}=={"stats.json",*(f"tick_{t}.rgba32f" for t in ticks)},
         "unexpected stock capture inventory")
    for tick in ticks:
        p=folder/f"tick_{tick}.rgba32f"
        need(p.is_file() and not p.is_symlink() and p.stat().st_size==FRAME_BYTES,"incomplete stock RGBA32F")
        with p.open("rb") as f:
            measured=_scan_rgba32f(f,WIDTH,HEIGHT,POINTS)
        body["captures"].append({"tick":tick,"cue":_occurrence(tick),"bytes":FRAME_BYTES,**measured})
    _checked_session(body,ticks,digest)
    return body


def _session_proof(body,digest):
    need(type(body) is list and len(body)==3,"wrong native session inventory")
    sequence=_checked_session(body[0],SEQUENCE,digest)
    fresh=tuple(_checked_session(run,(t,),digest) for t,run in zip(RETURNS,body[1:],strict=True))
    adapter=sequence.adapter
    warp=(adapter["adapter_is_software"] and
          (adapter["adapter_vendor_id"],adapter["adapter_device_id"])==(0x1414,0x8c))
    verified=verify_captures(sequence,fresh)
    verified["q8"]={str(t):list(code) for t,code in verified["q8"].items()}
    return {**verified,"adapter":adapter,
            "adapter_label":"Microsoft WARP" if warp else "observed Windows D3D12 adapter",
            "producer_checked_finite_opaque_pixels":WIDTH*HEIGHT*(len(SEQUENCE)+len(RETURNS)),
            "capture_bytes_total":FRAME_BYTES*(len(SEQUENCE)+len(RETURNS)),
            "capture_bytes_peak":FRAME_BYTES*len(SEQUENCE)}


def capture(reader,reader_sha,raw,nwp_sha,work):
    need(sys.platform=="win32","actual Windows PackagePlayer is required")
    need(sha(raw)==nwp_sha and sha(reader.read_bytes())==reader_sha,
         "unmatched sealed NWP or stock reader before capture")
    with tempfile.TemporaryDirectory(prefix="capture-",dir=work) as directory:
        folder=Path(directory)
        nwp=folder/"embedded.nwp"
        nwp.write_bytes(raw)
        output=[]
        for i,ticks in enumerate((SEQUENCE,*((t,) for t in RETURNS))):
            need(sha(nwp.read_bytes())==nwp_sha and sha(reader.read_bytes())==reader_sha,
                 "sealed capture input changed between headless sessions")
            with tempfile.TemporaryDirectory(prefix=f"case-{i}-",dir=folder) as case:
                output.append(_collect_session(reader,nwp,nwp_sha,ticks,Path(case)))
        need(sha(nwp.read_bytes())==nwp_sha and sha(reader.read_bytes())==reader_sha,
             "sealed capture input changed after headless sessions")
        _session_proof(output,nwp_sha)
        return output


def base_receipt(ident):
    return {"version":2,"role":ROLE,"job":JOB,"identity":ident}


def ordinary_identity(zip_sha,image,fields):
    raw=film_pe.embedded_package(image)
    need(_sha(zip_sha) and fields["executable_sha256"]==sha(image) and
         fields["package_sha256"]==sha(raw),"wrong frozen ordinary ZIP/EXE/NWP")
    info=common_anchor(nwp_package.decode_package(raw,allow_dev=False))
    return {"zip_sha256":zip_sha,"exe_sha256":sha(image),"package_sha256":sha(raw)},raw,info


def _reader_record(files,closure,cfg,elapsed_ms,inbox):
    from whole_film_proof import EXE_LIMIT, PACKAGE_LIMIT
    need(set(files)=={READER,*DERIVED} and 0<len(files[READER])<=EXE_LIMIT and
         all(0<len(files[name])<=PACKAGE_LIMIT for name in DERIVED),"unbounded or incomplete reader build outputs")
    return {"source_closure":closure,"toolchain":cfg,"cmake":BUILD_SETTINGS,"inbox_imports":inbox,
            "outputs":{p:{"bytes":len(b),"sha256":sha(b)} for p,b in sorted(files.items())},
            "build_elapsed_ms":elapsed_ms}


# Separate Windows release-template artifact 16107704852, not the joint
# envelope. See the fixture README for provenance / requalification. These
# two fixed programs have no includes. Qualify changes to their inputs from
# the ordinary template, not by accepting new self-reported header hashes.
FIXED_HEADER_INPUTS="1268e63b633d74846a4118f4e63079aeb8a0e35ba4acab56730bc4d5f7e0e272"
FIXED_HEADER_SHA={
    "generated/compute_fixture_dxil.h":"dd2020d6b7422d91f55f1d48e77b50c2ec65631b0efee3f7457634b8d663dc13",
    "generated/display_fixture_dxil.h":"6ed54148a54c84145313c3c8fe56e903c356066d7679473d932f40bcbf6abb08",
}
FIXED_DXC_EXE="a0ea17e77bca8eaf8d5da7758c9821db478c066d5ebcc6cdc5ca20f838200b5a"


def _fixed_header_inputs(root,revision):
    def source(path):
        return rs.git(root,"show",revision+":"+path)
    recipe={p:sha(source(p)) for p in ("shaders/compute_fixture.hlsl","shaders/display_fixture.hlsl",
                                        "cmake/CompileShaders.cmake","tools/offline_shader_pack.py")}
    # Include the target/entry/profile/symbol declarations, not other films
    # or unrelated targets in the root CMake file. An unknown shape fails closed.
    calls=re.findall(rb"(?m)^nw_add_offline_compute_shader\(\n[ \t]+(?:nw_offline_shaders|nw_offline_display_shader)\n[^()]*?^\)",
                     source("CMakeLists.txt"))
    need(len(calls)==2,"unknown fixed reader header target definitions")
    recipe["fixed-targets"]=sha(b"\n".join(calls))
    recipe["dxc"]=rs.load(source("benchmarks/toolchain-manifest.v1.json"))["pinned_dependencies"]["dxc_version"]
    recipe["dxc_archive"]=rs.load(source("tools/nw01/toolchain-sources.json"))["dxc"]
    return sha(_exact(recipe).encode())


def _verify_fixed_headers(root,revision,files):
    need(_fixed_header_inputs(root,revision)==FIXED_HEADER_INPUTS,
         "fixed reader header recipe differs from independently qualified shipping inputs")
    need(all(sha(files[name])==digest for name,digest in FIXED_HEADER_SHA.items()),
         "fixed reader header differs from the independently qualified Windows release template")


def _verify_overlay(root,revision,files,work):
    # Recompute the deterministic controlled overlay using the trusted
    # generator and the exact shipping Git blobs. Not Windows recompilation.
    import nw08_authoring_runtime_overlay as overlay
    script=root/OVERLAY_GENERATOR
    need(Path(overlay.__file__).resolve()==script.resolve() and
         script.read_bytes()==rs.git(root,"show",revision+":"+OVERLAY_GENERATOR),
         "reader overlay generator is not the exact shipping source")
    work.mkdir()
    dest=work/"src/player"
    dest.mkdir(parents=True)
    for name in OVERLAY:
        (dest/name).write_bytes(rs.git(root,"show",revision+":src/player/"+name))
    overlay.generate(work,work/"expected")
    need(all((work/"expected"/name).read_bytes()==files["overlay/"+name] for name in OVERLAY),
         "controlled reader overlay is not generated from the shipping source")


def _archive_bytes(path,body,files):
    data=(json.dumps(body,sort_keys=True,indent=2,allow_nan=False)+"\n").encode()
    from whole_film_proof import RECEIPT_LIMIT
    need(len(data)<=RECEIPT_LIMIT,"oversized bounded native receipt")
    with zipfile.ZipFile(path,"x",compression=zipfile.ZIP_STORED) as z:
        z.writestr(RECEIPT,data)
        for name,content in sorted(files.items()):
            z.writestr(name,content)


def read_proof(path):
    from whole_film_proof import EXE_LIMIT,PACKAGE_LIMIT,RECEIPT_LIMIT
    need(path.is_file() and not path.is_symlink(),"missing selected joint native proof envelope")
    limits={RECEIPT:RECEIPT_LIMIT,READER:EXE_LIMIT,**{n:PACKAGE_LIMIT for n in DERIVED}}
    with zipfile.ZipFile(path) as z:
        members=z.infolist()
        need(len(members)==len({i.filename for i in members}) and
             all(i.filename in limits and 0<i.file_size<=limits[i.filename] and
                 i.compress_type==zipfile.ZIP_STORED and not i.flag_bits&1 and not i.is_dir() and
                 (i.external_attr>>16)&0o170000 in (0,0o100000) for i in members) and
             RECEIPT in {i.filename for i in members},"invalid separate joint proof envelope inventory")
        doc=rs.load(z.read(RECEIPT))
        files={i.filename:z.read(i) for i in members if i.filename!=RECEIPT}
    return doc,files


def produce(root,sdk,ident,cfg,dest,work,freeze,*,dxc):
    """Called only after all ordinary ZIPs have been produced."""
    from whole_film_proof import windows_imports
    stage="freeze ordinary ZIP"
    archive=dest/PROOF_FILE
    body=base_receipt(ident)
    frozen=None
    with tempfile.TemporaryDirectory(prefix="native-joint-",dir=work) as directory:
        private=Path(directory)
        try:
            require_trusted_helper(root,ident["source"])
            with exact_reader_sdk(root,sdk,ident["source"],private) as (shipping,separate):
                frozen,raw,anchor=freeze(private/"freeze",shipping)
                build=private/"reader"
                ordinary_runtime=work/"shared-pinned-ninja"
                runtime=ordinary_runtime
                stage="prepare stock reader"
                started=time.monotonic_ns()
                if separate:
                    runtime=private/"pinned-header-runtime"
                    configure_header_runtime(shipping,sdk,ordinary_runtime,runtime,dxc)
                files,closure,_=build_reader(root,shipping,ident["source"],runtime,build)
                elapsed_ms=(time.monotonic_ns()-started)//1_000_000
                _verify_fixed_headers(root,ident["source"],files)
                _verify_overlay(root,ident["source"],files,private/"verify-overlay")
                reader=build/READER
                reader_record=_reader_record(files,closure,cfg,elapsed_ms,windows_imports(reader))
                stage="capture stock sessions"
                sessions=capture(reader,reader_record["outputs"][READER]["sha256"],raw,frozen["package_sha256"],private)
                result=_session_proof(sessions,frozen["package_sha256"])
                need(all(p.read_bytes()==files[k] for k,p in reader_files(runtime,build).items()),
                     "reader, fixed headers or overlay changed after native capture")
            stage="record proof"
            ordinary=dest/(rs.JOINT_FIXTURE+"-fhd.zip")
            with ordinary.open("rb") as f:
                need(hashlib.file_digest(f,"sha256").hexdigest()==frozen["zip_sha256"],
                     "frozen ordinary ZIP changed after capture")
            body.update(outcome="passed",ordinary=frozen,reader=reader_record,source_anchor=anchor,
                        sessions=sessions,observations=result)
            _archive_bytes(private/PROOF_FILE,body,files)
        except (ValueError,RuntimeError,OSError,subprocess.CalledProcessError,subprocess.TimeoutExpired,
                zipfile.BadZipFile) as exc:
            # No exception content from the host or subprocess is published.
            # Ordinary ZIPs are never reopened for writing or replaced.
            kind=exc.check if isinstance(exc,ReaderBuildCheck) else type(exc).__name__
            reason=kind if kind in FAILURES else "ValueError"
            failure={**base_receipt(ident),"outcome":"failed","stage":stage,"failure":reason,"ordinary":frozen}
            (private/PROOF_FILE).unlink(missing_ok=True)
            _archive_bytes(private/PROOF_FILE,failure,{})
            print("Joint native collection failed:",stage,reason,flush=True)
        # Copy into the typed payload only the completed separate proof. Temp
        # and build files are private and removed even on handled failure.
        need(not archive.exists() and not archive.is_symlink(),"joint proof destination already exists")
        # Windows runner temp and the workspace may be on different volumes.
        with tempfile.TemporaryDirectory(prefix="joint-publish-",dir=dest.parent) as stage_dir:
            staged=Path(stage_dir)/PROOF_FILE
            shutil.copyfile(private/PROOF_FILE,staged)
            staged.replace(archive)


def verify(root,ident,cfg,archive,frozen,raw,anchor,work):
    """Independent host. Never run the delivered reader PE or fixture code."""
    from whole_film_proof import windows_imports
    require_trusted_helper(root,ident["source"])
    body,files=read_proof(archive)
    expected=base_receipt(ident)
    need(type(body) is dict and all(k in body and _exact(body[k])==_exact(v) for k,v in expected.items()),
         "joint proof source/tree/plan/job/run/attempt differs")
    if body.get("outcome")=="failed":
        need(set(body)==set(expected)|{"outcome","stage","failure","ordinary"} and not files and
             body["stage"] in STAGES and body["failure"] in FAILURES and
             (body["failure"] not in BUILD_CHECKS or body["stage"]=="prepare stock reader") and
             (body["ordinary"] is None if body["stage"]=="freeze ordinary ZIP" else
              _exact(body["ordinary"])==_exact(frozen)),"malformed separate joint failure receipt")
        raise ValueError(f"selected joint native collection failed: {body['stage']} ({body['failure']})")
    need(set(body)==set(expected)|{"outcome","ordinary","reader","source_anchor","sessions","observations"} and
         body["outcome"]=="passed" and _exact(body["ordinary"])==_exact(frozen) and
         sha(raw)==frozen["package_sha256"] and _exact(body["source_anchor"])==_exact(anchor),
         "joint proof does not bind the exact checked ordinary input")
    closure=reader_sources(root,ident["source"])
    record=body["reader"]
    need(type(record) is dict and _integer(record.get("build_elapsed_ms"),0,2**32-1) and
         set(files)=={READER,*DERIVED},"incomplete bounded stock reader proof")
    _verify_fixed_headers(root,ident["source"],files)
    _verify_overlay(root,ident["source"],files,work/"verify-overlay")
    reader=work/READER
    reader.write_bytes(files[READER])
    measured=_reader_record(files,closure,cfg,record["build_elapsed_ms"],windows_imports(reader))
    need(_exact(record)==_exact(measured),"stock reader hash, source, derived inputs or toolchain disagree")
    result=_session_proof(body["sessions"],frozen["package_sha256"])
    need(_exact(body["observations"])==_exact(result),"altered native observations or RGB oracle")
    return {**result,"reader_bytes":len(files[READER]),"reader_elapsed_ms":record["build_elapsed_ms"],
            "headless_session_ms":[case["elapsed_ms"] for case in body["sessions"]]}
