"""Fixture-only owned export and independent static verification. No PE is executed."""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys

def configured_artifact_pe(artifacts,expected):
    """Pure closed File API metadata selection; never opens PDB bytes."""
    if not (type(expected) is str and re.fullmatch(r"(?:[a-zA-Z0-9_-]+/)*[a-zA-Z0-9_-]+\.exe",expected)
            and type(artifacts) is list and 1<=len(artifacts)<=2):
        raise RuntimeError("foreign configured executable artifact roster")
    # File API v2 emits paths with forward slashes. Explicit comparison to the
    # already-admitted relative role rejects absolute, alias and traversal paths.
    pdb=expected[:-4]+".pdb"
    permitted={expected,pdb}
    paths=set()
    for entry in artifacts:
        if not (type(entry) is dict and set(entry)=={"path"} and type(entry["path"]) is str
                and entry["path"] in permitted and entry["path"] not in paths):
            raise RuntimeError("foreign or duplicate configured artifact metadata")
        paths.add(entry["path"])
    if expected not in paths:
        raise RuntimeError("missing exact configured executable artifact")
    return Path(expected)


# Script-only: importing pure model selection into the timing owner does not
# run worker startup, mutate sys.path, or load any project/compiler module.
if __name__=="__main__":
    # Check isolated stdlib startup before allowing only this fixture and repo tools.
    base=Path(sys.base_prefix).resolve(strict=True)
    tag="python"+str(sys.version_info.major)+str(sys.version_info.minor)
    allowed={base,base/"Lib",base/"DLLs",base/(tag+".zip")}
    if not (sys.flags.isolated and sys.flags.no_site and sys.flags.dont_write_bytecode
            and sys.flags.ignore_environment and sys.prefix==sys.base_prefix and
            Path(sys.executable).resolve(strict=True).parent==base and sys.version_info[:2]==(3,12)
            and "site" not in sys.modules and 0<len(sys.path)<=len(allowed)
            and all(p and Path(p).resolve() in allowed for p in sys.path)
            and len({Path(p).resolve() for p in sys.path})==len(sys.path)
            and not any((base/x).exists() or (base/x).is_symlink() for x in ("python._pth",tag+"._pth"))):
        raise RuntimeError("foreign isolated asset interpreter startup")
    HERE = Path(__file__).resolve().parent
    REPO_ROOT = HERE.parents[2]
    sys.path[:0] = [str(HERE), str(REPO_ROOT/"tools"), str(REPO_ROOT/"tools/ci")]
    from owner import SOURCE, TWO_ARM, need, normal, python_chain, read
    import film_pe
    import nw03_compiler as compiler
    import nw06_retained
    import nw06_retained_v12_program as retained
    import nw06_retained_composition_v12_layout as retained_layout
    import nw11_pe_dependencies as pe_deps
    import nw20_composition as composition
    import nw20_whole_film as whole
    import nwp_package as nwp
    import nwp_raster_grouped as stencils
    import offline_shader_pack
    import production_distribution as distribution
    import retained_sampling_shader_verify as sampled

EXTENT = (1920,1080)
STAMP_NAMES = ("film_assets.h","film_assets.rc","film.nwp")
MANIFEST = {"film_assets.h","film_assets.rc","film.nwp","composition.json","film_profile_stats.json"}
PE_MAX = 96*1024**2
NWP_MAX = 16*1024**2


def fact(path, cap=PE_MAX):
    data = read(path,cap)
    return dict(bytes=len(data),sha256=sha256(data).hexdigest())


def typed_lower(document, film, atlas, extent, *, observer=False):
    """Same typed leaf compiler, selected by this fixture's neutral source only."""
    need(not observer and extent == EXTENT,"foreign neutral selected lowering")
    children=whole.raster_inputs(film)
    def leaf(child, size):
        signatures=[(n.operator_id,n.version) for n in child.nodes.values()
                    if n.operator_id.startswith("nw.render.") and n.operator_id!="nw.render.present"]
        need(signatures==[("nw.render.retained_passes","16.0.0")],"foreign neutral renderer")
        return retained._lower_typed_transport(child,nw06_retained.read(child),size)
    need(bool(children),"expected retained neutral children")
    return whole._lower_raster_program(document,film,atlas,extent,children,_verified_leaf=leaf)


def read_neutral(root):
    for name,value in SOURCE.items():
        need(fact(root/name,16384)["sha256"]==value,"foreign neutral graph or score")
    return compiler.load_graph(root/"master.nwgraph")


def validate_film(film):
    need((film.width,film.height,film.rate,film.score_end,film.end)==(*EXTENT,48000,3000,3000)
         and [(c.label,c.start,c.end,c.local_start) for c in film.clips]==
             [("open",0,1000,0),("peer",1000,2000,0),("return",2000,3000,0)]
         and film.clips[0].sources==film.clips[2].sources and film.clips[0].sources!=film.clips[1].sources
         and not film.titles and not film.credit and film.glare is None,
         "unexpected neutral film chronology or closure")


def stamp(folder):
    files = {path.name for path in folder.iterdir()}
    need(files in (MANIFEST, MANIFEST|{"build-seal.txt"}),"unexpected neutral export roster")
    payload = b"".join((fact(folder/name, NWP_MAX)["sha256"] + "\n").encode() for name in STAMP_NAMES)
    need(len(payload)==195, "neutral asset seal width")
    return payload


def typed_inventory(film,model,lowered,document,arm):
    params,roots,init=lowered[1],whole.program_roots(lowered[4]),lowered[2]
    need(not stencils.stencil_fingerprints(params,roots,init)
         and not stencils.stencil_fingerprints(model.parameters,model.root_signatures,model.initialization)
         and not any(p.type==stencils.STENCIL_TYPE for p in model.parameters)
         and not any(r.name==stencils.STENCIL_NAME for r in model.resources)
         and not any(b.name==stencils.STENCIL_NAME for r in model.root_signatures for b in r.bindings)
         and not any(s.entry_point==stencils.STENCIL_ENTRY for s in model.shaders),
         "neutral fixture unexpectedly demands RPT5")
    seen=[p for p in model.parameters if p.type=="retained_procedural_tables_v1"]
    if arm=="ordinary":
        need(not seen and not any(r.name==retained_layout.PROCEDURAL_TABLES_NAME for r in model.resources)
             and not any(b.name==retained_layout.PROCEDURAL_TABLES_NAME for r in model.root_signatures for b in r.bindings)
             and not any(r.binding_slot==retained_layout.PROCEDURAL_TABLES_SLOT
                         and r.pass_family=="compute.nw06.retained_init_v12_tables" for r in model.resources),
             "ordinary neutral fixture contains a typed role")
        return []
    _, exact=sampled._typed_rdl12_neutral_demands(document,film,model,lowered,EXTENT)
    need(len(seen)==len(exact)==4 and len({d.resource for d in exact})==4
         and len({d.shader.shader_id for d in exact})==4,"typed neutral source needs exactly four relocated roles")
    return [dict(owner=d.table, resource=d.resource, root=d.root, slot=d.shader.shader_id,
                 hlsl_sha256=d.code.hlsl_sha256, actual_dxil_sha256=d.windows_dxil_sha256)
            for d in exact]


def check_package(document,film,folder,arm):
    raw=read(folder/"film.nwp", NWP_MAX)
    model=nwp.decode_package(raw,allow_dev=False)
    atlas=whole.overlay_atlas(film,EXTENT)
    lower=typed_lower if arm=="rgt1" else whole.lower_program
    lowered=lower(document,film,atlas,EXTENT)
    res,params,init,frames,roots,codes,peak=lowered
    roots=whole.program_roots(roots)
    need((list(model.resources),list(model.parameters),list(model.initialization),list(model.frame),
          list(model.root_signatures),model.audio_song)==(res,params,init,frames,roots,film.score)
         and len(model.shaders)==len(codes),"delivered package differs from independently lowered neutral source")
    root_ids=whole.shader_root_ids(init)
    fingerprint=dict(graph=document.semantic_identity().digest,dxil=distribution.pinned_dxc_version(model.capability),
        optimization="O2",scenes=[c.sources for c in film.clips],
        shaders=[(x.hlsl_sha256,x.entry_point,x.target) for x in codes],
        overlay_sha256=sha256(atlas).hexdigest(),score_sha256=sha256(film.score).hexdigest())
    # Match the ordinary compiler's actual versioned fingerprint, not a seal
    # asserted by whatever package happened to be linked.
    rgr1,proto=distribution._verified_retained_fingerprints(params,init,roots)
    for k,v in (("retained_geometry_recipes_v1",rgr1),("retained_prototypes_v1",proto),
                ("retained_composition_tables_v1",distribution._verified_composition_fingerprints(params)),
                ("retained_procedural_compositions_v1",distribution._verified_procedural_compositions(params))):
        if v:
            fingerprint[k]=v
    need(model.capability.compiler_fingerprint=="sha256:v1:"+sha256(nwp.canonical_json_bytes(fingerprint)).hexdigest(),
         "foreign shader-source fingerprint")
    by_slot=[]
    for i, (actual, source) in enumerate(zip(model.shaders,codes,strict=True),1):
        need(nwp.ShaderRecord(i,source.entry_point,source.target,actual.blob,root_ids[i],
                              source.family,*source.thread_group)==actual,"wrong actual shader slot descriptor")
        dxil=offline_shader_pack.validate_dxil_container(actual.blob,allow_test_container=False,
                                                         reject_debug_reflection=True)
        need(dxil.get("shader_model")==source.target and not dxil.get("is_test_container"),
             "expected genuine pinned DXC release shader")
        by_slot.append([i,source.hlsl_sha256,sha256(actual.blob).hexdigest()])
    roles=typed_inventory(film,model,lowered,document,arm)
    manifest=json.loads(read(folder/"composition.json",64*1024))
    package_sha=sha256(raw).hexdigest()
    cue=[{"label":c.label,"begin":c.start,"end":c.end,"local_begin":c.local_start,"source_sha256":c.sources}
         for c in film.clips]
    need(manifest["delivery_state"]=="whole-film-package" and manifest["package_sha256"]==package_sha
         and manifest["package_bytes"]==len(raw) and manifest["render_extent"]==list(EXTENT)
         and manifest["score_sha256"]==fingerprint["score_sha256"] and manifest["score_end"]==film.score_end
         and manifest["presentation_end"]==film.end and manifest["clips"]==cue and manifest["executable_bytes"]==0
         and manifest["semantic_digest"]==film.digest and manifest["shader_specializations"]==len(codes),
         "neutral compiler facts differ from exact program and score")
    header=read(folder/"film_assets.h",32768).decode("ascii")
    need(header.count('constexpr char filmPackageSha256[]="'+package_sha+'";')==1
         and header.count('constexpr char scoreSha256[]="'+fingerprint["score_sha256"]+'";')==1
         and header.count("constexpr unsigned scoreEnd=3000;")==1
         and header.count("constexpr unsigned presentationEnd=3000;")==1
         and all(header.count("{100,"+str(c.start)+","+str(c.end)+",0,"+json.dumps(c.label)+"}")==1
                 for c in film.clips),"foreign generated package-bound cue header")
    rc='#pragma code_page(65001)\n100 RCDATA "'+(folder/"film.nwp").resolve().as_posix()+'"\n'
    need(read(folder/"film_assets.rc",8192)==rc.encode(),"RC is not bound to its own unique package")
    return raw,dict(package=dict(bytes=len(raw),sha256=package_sha),source=film.digest,
                    score=fingerprint["score_sha256"],cue=cue,actual_slots=by_slot,typed=roles,
                    compiler_fingerprint=model.capability.compiler_fingerprint)


def replies(directory, name):
    """Select actual CMake File API replies, with bounded uniquely named members."""
    reply=normal(directory/".cmake/api/v1/reply",True)
    index,=sorted(reply.glob("index-*.json"))
    def member(filename):
        need(type(filename) is str and re.fullmatch(r"[a-zA-Z0-9_.-]+\.json",filename)
             and not filename.startswith("."),"foreign File API reply path")
        return json.loads(read(reply/filename,2*1024**2))
    info=member(index.name)
    codemodel=member(info["reply"]["codemodel-v2"]["jsonFile"])
    toolchains=member(info["reply"]["toolchains-v1"]["jsonFile"])
    need(len(codemodel["configurations"])==1,"unexpected multi-configuration graph")
    config,=codemodel["configurations"]
    match,=[x for x in config["targets"] if x["name"]==name]
    return member(match["jsonFile"]), toolchains


def executable(directory,target,source_dir,cl,configuration):
    model, compilers=replies(directory,target)
    chain,=[c for c in compilers["toolchains"] if c["language"]=="CXX"]
    need(model["name"]==target and model["type"]=="EXECUTABLE"
         and Path(chain["compiler"]["path"]).resolve()==cl and chain["compiler"]["id"]=="MSVC",
         "foreign native target/actual compiler association")
    relative=("nw295-bin/" if target in ("nw295_neutral_film_ordinary","nw295_neutral_film_rgt1") else "")+target+".exe"
    pe=normal(directory/configured_artifact_pe(model["artifacts"],relative))
    need(pe.is_relative_to(directory) and pe.suffix.lower()==".exe","foreign PE location")
    native=read(pe,PE_MAX)
    offset=int.from_bytes(native[0x3c:0x40],"little")
    need(native[:2]==b"MZ" and offset+26<len(native) and native[offset:offset+6]==b"PE\0\0\x64\x86"
         and native[offset+24:offset+26]==b"\x0b\x02","native PE does not attest AMD64 PE32+")
    imports=pe_deps.imports(pe)
    need(not pe_deps.forbidden(imports),"foreign Release dynamic runtime dependency")
    cache=read(directory/"CMakeCache.txt",2*1024**2).decode("utf-8-sig")
    values={k.split(":",1)[0]:v for line in cache.splitlines()
            if not line.startswith(("#","//")) and "=" in line for k,v in [line.split("=",1)]}
    need(Path(values["CMAKE_HOME_DIRECTORY"]).resolve()==source_dir and values["CMAKE_GENERATOR"]=="Ninja"
         and values["CMAKE_BUILD_TYPE"]==configuration,
         "foreign native configure/compiler source identity")
    return pe,native,model,imports,values


def action_graph(runtime,target,model,folder):
    # File API resolves the actual CXX include/define/link profiles. Ninja's
    # generated edges then prove the RC input and own NWP file dependency,
    # including the custom producer/guard dependency before main compiles.
    cxx,=[x for x in model["compileGroups"] if x["language"]=="CXX"]
    inc={Path(x["path"]).resolve() for x in cxx.get("includes",[])}
    defines={x["define"] for x in cxx.get("defines",[])}
    compile_flags=" ".join(x["fragment"] for x in cxx.get("compileCommandFragments",[])).upper().split()
    link=" ".join(x["fragment"] for x in model["link"]["commandFragments"])
    need(folder in inc and "NW_GENERIC_FILM=1" in defines and "/GL" in compile_flags
         and all(opt in link.upper().split() for opt in ("/LTCG","/GUARD:CF","/CGTHREADS:1"))
         and all(n in link.lower() for n in ("nw_wasapi_output.lib","nw_player_bootstrap.lib",
                                             "nw_package_player_diagnostic.lib","gdi32.lib")),
         "fixture leaves do not have the genuine authored link contract")
    graph=read(runtime/"build.ninja",8*1024**2).decode().replace("$\n","")
    graph=graph.replace("$: ",": ").replace("$:",":").replace("$ "," ").replace("\\","/")
    path=lambda t:t.as_posix().casefold()
    rows=[line.casefold() for line in graph.splitlines() if line.startswith("build ")]
    main_obj=f"cmakefiles/{target.lower()}.dir/src/cube/main.cpp.obj"
    rc_obj=[s for s in rows if s.startswith(f"build cmakefiles/{target.lower()}.dir/")
            and ".res:" in s and "rc_compiler" in s]
    need(len(rc_obj)==1 and path(folder/"film_assets.rc") in rc_obj[0]
         and path(folder/"film.nwp") in rc_obj[0]
         and any(line.startswith("build "+main_obj+":") and f"cmake_object_order_depends_target_{target}" in line
                 for line in rows)
         and any(line.startswith(f"build cmake_object_order_depends_target_{target}:")
                 and f"{target}_assets" in line for line in rows)
         and any("custom_command" in line and all(path(folder/n) in line for n in STAMP_NAMES) for line in rows),
         "Ninja graph lacks exact GENERATED/RC/leaf dependency ownership")
    log=read(runtime/".ninja_log",8*1024**2).decode()
    need(log.splitlines()[0] in ("# ninja log v5","# ninja log v6","# ninja log v7"),"unrecognized real build log")
    # Read exact native outputs observed by Ninja, not a reconstructed link.
    relative=[]
    for line in log.splitlines()[1:]:
        cols=line.split("\t")
        if len(cols)==5 and cols[3].replace("\\","/").casefold().startswith(f"cmakefiles/{target.lower()}.dir/"):
            relative.append(cols[3])
    objects=[d for d in relative if d.casefold().endswith(".obj") and d.casefold().endswith("main.cpp.obj")]
    resources=[d for d in relative if d.casefold().endswith(".res")]
    need(len(set(objects))==len(set(resources))==1,"unique package-leaf object and RC output not observed")
    return dict(object=fact(runtime/objects[-1]),resource=fact(runtime/resources[-1]))


def main():
    task,root,work,dxc=sys.argv[1:]
    root,work,dxc=Path(root),Path(work),Path(dxc)
    need(root==REPO_ROOT and work.name.startswith("nw295-neutral-")
         and os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("NW_CI_CPU_SLOTS")=="2"
         and sys.platform=="win32" and not os.environ.get("NODEWERK_NW03_TEST_DIGEST"),
         "fixture child requires the private stock owner")
    normal(root,True)
    normal(work,True)
    normal(dxc)
    helper=normal(work/"runtime/nw_graph_cli.exe")
    seal=json.loads(read(work/"verified-producer.json",128*1024))
    need(set(seal)=={"nw02","python","dxc"} and set(seal["dxc"])=={"dxc","dxcompiler.dll","dxil.dll"},
         "foreign already-retired tool producer")
    dxc_bytes={"dxc":dxc,"dxcompiler.dll":dxc.parent/"dxcompiler.dll","dxil.dll":dxc.parent/"dxil.dll"}
    def verify_producer():
        need(fact(helper)==seal["nw02"] and python_chain()==seal["python"] and
             {k:fact(p,256*1024**2) for k,p in dxc_bytes.items()}==seal["dxc"],
             "foreign already-sealed NW02, Python or approved sibling compiler runtime")
    verify_producer()
    original=seal["nw02"]
    with compiler._verified_nw02_executable(helper,work,expected_hash=original["sha256"]):
        document=read_neutral(work/"source")
        film=composition.read(document)
        validate_film(film)
        if task=="export":
            for arm in TWO_ARM:
                folder=work/"assets"/arm
                options=dict(dxc=str(dxc),cache_dir=work/"private-release-dxc",optimization="O2",
                             allow_unpinned_dxc=False,byte_ceiling=NWP_MAX,observe_source=None,
                             render_profile="1080p",generic_assets=True,validate_read=validate_film)
                if arm=="ordinary":
                    whole.export(document,folder,**options)
                else:
                    whole._export_program(document,folder,lowering=typed_lower,**options)
                _, evidence=check_package(document,film,folder,arm)
                with (folder/"build-seal.txt").open("xb") as stream:
                    stream.write(stamp(folder))
            verify_producer()
            return
        need(task=="inspect","unknown neutral child role")
        active=compiler._active_windows_digest_tools()
        need(active is not None, "foreign native MSVC during static proof")
        cl=active[0]
        modes={}
        for arm in TWO_ARM:
            target="nw295_neutral_film_"+arm
            runtime=work/"runtime"
            pe,image,model,imports,_=executable(runtime,target,root,cl,"MinSizeRel")
            folder=work/"assets"/arm
            raw,record=check_package(document,film,folder,arm)
            need(pe==runtime/"nw295-bin"/(target+".exe") and film_pe.embedded_package(image)==raw
                 and stamp(folder)==read(folder/"build-seal.txt",195),
                 "linked PE or package seal belongs to a different leaf")
            modes[arm]=dict(record,pe=fact(pe),imports=imports,**action_graph(runtime,target,model,folder))
        need(all(modes["ordinary"][name]!=modes["rgt1"][name] for name in ("package","pe","object","resource"))
             and modes["ordinary"]["score"]==modes["rgt1"]["score"] and modes["ordinary"]["cue"]==modes["rgt1"]["cue"],
             "independent PE/header/RC targets or shared authored source were substituted")
        probe=work/"probe"
        path,_,model,imports,cache=executable(probe,"nw11_capability_probe",root/"src/nw11",cl,"Release")
        probe_flags=" ".join(x["fragment"] for g in model["compileGroups"]
                             for x in g.get("compileCommandFragments",[])).upper().split()
        need("/MT" in probe_flags and "/MD" not in probe_flags and "/MTD" not in probe_flags
             and [row["path"] for row in model["sources"] if row["path"].endswith(".cpp")]==["capability_probe.cpp"],
             "native probe is not the independent stock Release /MT target")
        studio=work/"studio"
        sp,_,smodel,si,sc=executable(studio,"nodewerk-studio-preview",root/"src/studio",cl,"Release")
        overlay=studio/"generated/nw08-authoring-runtime/package_player.cpp"
        boot,_=replies(studio,"nw08_player_bootstrap")
        includes={Path(i["path"]).resolve() for g in boot["compileGroups"] for i in g.get("includes",[])}
        need(Path(sc["NW_STUDIO_RUNTIME_BUILD_DIR"]).resolve()==work/"runtime"
             and work/"runtime/shaders/generated" in includes,"Studio did not consume genuine root headers")
        verify_producer()
        print(json.dumps(dict(modes=modes,nw02=original,nw11=dict(fact(path),imports=imports),
                              studio=dict(fact(sp),imports=si),studio_overlay=fact(overlay))),flush=True)


if __name__=="__main__":
    main()
