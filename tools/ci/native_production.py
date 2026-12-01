"""Export selected actual production, including independent builds and native oracle crops."""
import argparse
from concurrent.futures import FIRST_EXCEPTION, ThreadPoolExecutor, wait
from contextlib import ExitStack
from contextvars import copy_context
from threading import Event
import json
import hashlib
import os
from pathlib import Path
import shutil
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ci.profiling import stage
import nw03_compiler
import nw05_export
import nw13_physical_film as handoff
import nw13_physical_inspection as inspection
import nw13_evidence as evidence
from ci import release_inputs
import subprocess

def qualify(repo, revision, source, out, dest, *, derived_graph=False):
    """Admit only the native profile, never a small peer/inspection stand-in."""
    record=handoff.json_object((out/handoff.INSPECTION_INPUT).read_bytes())
    tree=subprocess.check_output(["git","rev-parse",revision+"^{tree}"],cwd=repo,text=True).strip()
    if (record!=evidence.seal_bundle(record) or record.get("format")!="nw13.inspection-build"
            or record.get("revision")!=revision or record.get("tree")!=tree
            or record.get("hosted_execution")!="not_run" or record.get("render_size")!=[1920,1080]
            or record.get("image_reference")!=handoff.CROPS or set(record["arms"])!=set(handoff.ARMS)):
        raise ValueError("not a complete independent native Full HD build")
    sources=record["measured_sources"]
    if set(sources)!={"production","graph","song"} or sources["production"]["path"]!=source:
        raise ValueError("unexpected native authored source")
    checked={}
    definition=handoff.json_object(handoff.source_bytes(repo,revision,source))
    derivation=None
    if derived_graph:
        import nw13_artifact_measure as measurement
        graph_name,graph_bytes,derivation=measurement._derived_graph_source(repo,definition,revision)
        if sources["graph"]["path"]!=graph_name or record.get("graph_derivation")!=derivation:
            raise ValueError("foreign generated graph provenance")
    elif "graph_derivation" in record:
        raise ValueError("unexpected generated graph provenance")
    for name, item in sources.items():
        raw=graph_bytes if name=="graph" and derived_graph else handoff.source_bytes(repo,revision,item["path"])
        if handoff.digest(raw)!=handoff.hash_value(item["sha256"]):raise ValueError("foreign native source")
        checked[name]=raw
    if (definition["rendering"]["work_profile"]!=handoff.NATIVE_PROFILE
            or [definition["rendering"][k] for k in ("width","height")]!=[1920,1080]
            or any(definition[k]!=sources[k]["path"] for k in ("graph","song"))):
        raise ValueError("wrong native production graph/song or admission profile")
    ticks=record["ticks"]
    if (not isinstance(ticks,list) or not 1<=len(ticks)<=32 or sorted(set(ticks))!=ticks
            or any(type(t)!=int or not 0<=t<=0xffffffff for t in ticks) or not set(definition["fixed_ticks"])<=set(ticks)):
        raise ValueError("missing native proof ticks")
    dest.mkdir()
    for name, raw in checked.items():handoff.copy_member(dest,"source/"+sources[name]["path"],raw)
    for item in (derivation or {}).values():
        raw=handoff.source_bytes(repo,revision,item["path"])
        if handoff.digest(raw)!=handoff.hash_value(item["sha256"]):raise ValueError("foreign graph derivation input")
        handoff.copy_member(dest,"source/"+item["path"],raw)
    song=handoff.hash_value(sources["song"]["nwas_sha256"])
    identity=("executable_sha256","package_sha256","manifest_file_sha256","dependency_identities")
    if any(record["arms"]["common"][k]!=record["arms"]["fallback"][k] for k in identity):
        raise ValueError("Common/Fallback independent builds differ")
    for arm,path in handoff.ARMS.items():
        obs=record["arms"][arm]
        if obs.get("measurement_status")!="built_only" or obs.get("revision")!=revision:raise ValueError("invalid arm provenance")
        desc={"link_manifest_sha256":obs["manifest_sha256"],"song_sha256":song}
        for role,f,key in (("executable",handoff.PLAYER,"executable_sha256"),("manifest","link-manifest.json","manifest_file_sha256"),("package","common.nwp","package_sha256")):
            payload=handoff.member(out,path+"/"+f).read_bytes()
            if handoff.digest(payload)!=handoff.hash_value(obs[key]):raise ValueError("arm hash mismatch")
            desc[role]="arms/"+arm+"/"+f;desc[role+"_sha256"]=obs[key]
            handoff.copy_member(dest,desc[role],payload)
        handoff.arm_bytes(dest,arm,desc,song,[1920,1080],revision,
                          sampled_history=handoff.sampled_history_declared(definition))
        if handoff.pe.forbidden(handoff.pe.imports(dest/desc["executable"])):raise ValueError("non-inbox native dependency")
    for t in ticks:
        for i,(x0,y0,x1,y1) in enumerate(handoff.crop_layout([1920,1080])):
            item=handoff.crop_name(t,i); file=handoff.member(out,item)
            handoff.read_frame(file,[x1-x0,y1-y0])
            handoff.copy_member(dest,item,file.read_bytes())
    shutil.copy2(dest/"arms"/"common"/handoff.PLAYER,dest/"nodewerk-player.exe")
    shutil.copy2(out/handoff.INSPECTION_INPUT,dest/"build.json")


def assemble(plan,root):
    from payload import inventory
    from product_plan import digest
    if not root.is_dir() or (root/"production-index.json").exists():raise ValueError("invalid new native role set")
    roles=[]
    for target in plan["targets"]:
        role=root/"targets"/target["id"]
        roles.append({"target":target,"directory":"targets/"+target["id"],"inventory":digest(inventory(role))})
    if not roles:raise ValueError("no registered native production")
    primary=root/roles[0]["directory"]
    for item in ("nodewerk-player.exe","build.json"):shutil.copy2(primary/item,root/item)
    handoff.write_json(root/"production-index.json",{"revision":plan["revision"],"tree":plan["tree"],"roles":roles})

def blob_id(raw):
    return hashlib.sha1(b"blob "+str(len(raw)).encode()+bytes(1)+raw).hexdigest()

def attach_inputs(repo,revision,target,role):
    for path,oid in target["inputs"].items():
        raw=handoff.source_bytes(repo,revision,path)
        if blob_id(raw)!=oid:raise ValueError("wrong selected source Git blob")
        if not (role/"source"/path).exists():handoff.copy_member(role,"source/"+path,raw)

def verify_authorship(root,t):
    sources=root/"source"
    doc=handoff.json_object(handoff.member(sources,t["manifest"]).read_bytes())
    if t["graph_authority"] in ("imported","derived-from-tracked-json"):
        import nw13_film
        geometry=handoff.json_object(handoff.member(sources,doc["geometry"]).read_bytes())
        scene=handoff.json_object(handoff.member(sources,doc["scene"]).read_bytes())
        expected=nw13_film.import_graph(geometry,scene,doc,source_name=doc["graph"]).encode()
        actual=handoff.member(sources,doc["graph"]).read_bytes().replace(b"\r\n",b"\n")
        if actual!=expected:raise ValueError("tracked graph differs from independent scene/geometry regeneration")
    elif t["graph_authority"]!="authored-graph-with-reference-only-scene-and-geometry":
        raise ValueError("unregistered graph authority")

def verify_role(role,t,plan):
    report=handoff.json_object((role/"build.json").read_bytes())
    if (report!=evidence.seal_bundle(report) or report["revision"]!=plan["revision"] or report["tree"]!=plan["tree"]
            or report.get("image_reference")!=handoff.CROPS or report.get("render_size")!=[1920,1080]
            or report["measured_sources"]["production"]["path"]!=t["manifest"]
            or set(report["arms"])!=set(handoff.ARMS)):
        raise ValueError("wrong selected native role provenance")
    for path,oid in t["inputs"].items():
        if blob_id(handoff.member(role,"source/"+path).read_bytes())!=oid:raise ValueError("missing/wrong registered native dependency")
    verify_authorship(role,t)
    doc=handoff.json_object(handoff.member(role,"source/"+t["manifest"]).read_bytes())
    derived=t["graph_authority"]=="derived-from-tracked-json"
    sources=report["measured_sources"]
    if set(sources)!={"production","graph","song"} or any(
            sources[k]["path"]!=doc[k] for k in ("graph","song")):
        raise ValueError("wrong native graph/song identity")
    if derived:
        expected={}
        for kind in ("geometry","scene"):
            path=doc[kind];raw=handoff.member(role,"source/"+path).read_bytes()
            if t["inputs"].get(path)!=blob_id(raw):raise ValueError("derived input not in selected Git blobs")
            expected[kind]={"path":path,"sha256":"sha256:"+handoff.digest(raw)}
        if report.get("graph_derivation")!=expected or doc["graph"] in t["inputs"]:
            raise ValueError("wrong derived graph provenance")
    elif "graph_derivation" in report:
        raise ValueError("unexpected derived graph provenance")
    for kind,source in sources.items():
        raw=handoff.member(role,"source/"+source["path"]).read_bytes()
        if handoff.digest(raw)!=handoff.hash_value(source["sha256"]):raise ValueError("foreign packaged native source")
        if not (derived and kind=="graph") and t["inputs"].get(source["path"])!=blob_id(raw):
            raise ValueError("source not in selected Git blobs")
    if doc["id"]!=t["id"] or not set(doc["fixed_ticks"])<=set(report["ticks"]):raise ValueError("wrong production ID/ticks")
    song=handoff.hash_value(report["measured_sources"]["song"]["nwas_sha256"])
    for arm,obs in report["arms"].items():
        spec={"link_manifest_sha256":obs["manifest_sha256"],"song_sha256":song}
        for key,name,hashed in (("executable",handoff.PLAYER,"executable_sha256"),("package","common.nwp","package_sha256"),("manifest","link-manifest.json","manifest_file_sha256")):
            spec[key]=f"arms/{arm}/{name}";spec[key+"_sha256"]=obs[hashed]
        handoff.arm_bytes(role,arm,spec,song,[1920,1080],plan["revision"],
                          sampled_history=handoff.sampled_history_declared(doc))
    if handoff.sha(role/"nodewerk-player.exe")!=handoff.hash_value(report["arms"]["common"]["executable_sha256"]):
        raise ValueError("wrong native runnable executable")
    for tick in report["ticks"]:
        for i,(x0,y0,x1,y1) in enumerate(handoff.crop_layout([1920,1080])):
            handoff.read_frame(handoff.member(role,handoff.crop_name(tick,i)),[x1-x0,y1-y0])

def verify_set(plan,root):
    from payload import inventory
    from product_plan import digest
    def ordinary_directory(path):
        if (path.resolve()!=path or path.is_symlink() or getattr(path,"is_junction",lambda:False)()
                or not path.is_dir()):
            raise ValueError(f"missing or linked production artifact directory: {path}")
        return path
    # The Actions CLI commonly receives build/delivered relative to checkout.
    # Make it absolute without following links; do not hide links in any parent.
    root=ordinary_directory(root.absolute())
    targets=ordinary_directory(root/"targets")
    index=handoff.json_object(handoff.member(root,"production-index.json").read_bytes())
    roles=index["roles"]
    if (index["revision"]!=plan["revision"] or index["tree"]!=plan["tree"]
            or [r["target"] for r in roles]!=plan["targets"] or not roles
            or {p.name for p in targets.iterdir()}!={r["target"]["id"] for r in roles}):
        raise ValueError("native production role set/source does not match plan")
    for r in roles:
        t=r["target"];name="targets/"+t["id"]
        if r["directory"]!=name:raise ValueError("unexpected native artifact role path")
        role=ordinary_directory(root/name)
        if r["inventory"]!=digest(inventory(role)):raise ValueError("wrong per-role file hash")
        verify_role(role,t,plan)
    for item in ("nodewerk-player.exe","build.json"):
        if handoff.sha(handoff.member(root,item))!=handoff.sha(handoff.member(root,roles[0]["directory"]+"/"+item)):
            raise ValueError("invalid default runnable role")

def build_pinned_digest_helper(repo, template, dxc, private_root):
    """Build the real graph CLI with the same pinned host toolchain as the release template."""
    source = nw05_export._cmake_build_root_from_template(template)
    entries = release_inputs.cache_entries(source)

    def require_tool(value, name):
        exe = Path(value)
        if not exe.is_absolute() or exe.name.lower() != name or not exe.is_file():
            raise ValueError(f"release template has no pinned absolute {name} executable")
        return exe

    def cache_value(key):
        return entries.get(key, ("", ""))[1]

    cmake = require_tool(cache_value("CMAKE_COMMAND"), "cmake.exe")
    ninja = require_tool(cache_value("CMAKE_MAKE_PROGRAM"), "ninja.exe")
    dxc = require_tool(dxc, "dxc.exe")
    vc = Path(os.environ.get("VCToolsInstallDir", ""))
    if not vc.is_absolute() or not vc.is_dir():
        raise ValueError("the pinned MSVC environment is not active")
    owned_bin = vc / "bin/Hostx64/x64"
    cxx_candidate = Path(cache_value("CMAKE_CXX_COMPILER"))
    link_candidate = Path(cache_value("CMAKE_LINKER"))
    cxx = require_tool(cxx_candidate if cxx_candidate.is_absolute() else owned_bin / "cl.exe", "cl.exe")
    link = require_tool(link_candidate if link_candidate.is_absolute() else cxx.parent / "link.exe", "link.exe")
    if not all(exe.resolve().is_relative_to(vc.resolve()) for exe in (cxx, link)):
        raise ValueError("release compiler/linker does not belong to the selected pinned MSVC toolset")

    expected = release_inputs.configuration(source)
    for key, exe in (("CMAKE_CXX_COMPILER", cxx), ("CMAKE_LINKER", link),
                     ("CMAKE_MAKE_PROGRAM", ninja), ("NW_DXC_EXECUTABLE", dxc)):
        with exe.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected["tools"][key]:
                raise ValueError(f"private NW-02 helper {key} disagrees with the verified release tools")

    # The tracked MSVC toolchain file resolves cl/link by name. Give it only the
    # already approved directories as the higher-priority candidates, and
    # verify the effective CMake settings / executables again before linking.
    env = dict(os.environ)
    priority = [str(p.parent) for p in (cxx, link, ninja, dxc, cmake)]
    env["PATH"] = os.pathsep.join([*dict.fromkeys(priority), env.get("PATH", "")])
    build = private_root / "build"
    subprocess.run([str(cmake), "--preset", "nw07-release", "-S", str(repo), "-B", str(build),
                    f"-DCMAKE_MAKE_PROGRAM:FILEPATH={ninja}", f"-DNW_DXC_EXECUTABLE:FILEPATH={dxc}"],
                   cwd=private_root, env=env, check=True, timeout=120)
    if release_inputs.configuration(build) != expected:
        raise ValueError("private NW-02 helper configuration disagrees with the verified release template")
    subprocess.run([str(cmake), "--build", str(build), "--target", "nw_graph_cli", "--parallel", "2"],
                   cwd=private_root, env=env, check=True, timeout=240)
    return build / "nw_graph_cli.exe"


def build_native_target(repo, root, target, template, dxc, revision):
    path = target["manifest"]
    out = repo / "build/film-native" / target["id"]
    derived = target["graph_authority"] == "derived-from-tracked-json"
    with stage(f"production.target.{target['id']}"):
        inspection.build(repo, Path(path), out, template, dxc, revision, derived_graph=derived)
        with stage("production.qualify-and-attach"):
            role = root / "targets" / target["id"]
            qualify(repo, revision, path, out, role, derived_graph=derived)
            attach_inputs(repo, revision, target, role)


def build_parallel_targets(targets, build_one):
    stop = Event()

    def worker(target):
        if stop.is_set():
            return
        try:
            with nw05_export.bounded_ci_native_build():
                build_one(target)
        except BaseException:
            stop.set()
            raise

    pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="native-export")
    try:
        # Copy per submission: workers inherit the verified helper and
        # thread-safe profiler, but no Context may be entered twice.
        futures = [pool.submit(copy_context().run, worker, target) for target in targets]
        done, _ = wait(futures, return_when=FIRST_EXCEPTION)
        for future in futures:
            if future in done:
                future.result()
    finally:
        stop.set()
        # Do not tear down the helper or publish partially built outputs.
        pool.shutdown(wait=True, cancel_futures=True)


def build_native_set(repo, plan, template, dxc, revision, *, requested_workers="1"):
    if requested_workers not in {"1", "2"}:
        raise ValueError("NW18_NATIVE_PRODUCTION_WORKERS must be 1 or 2")
    targets = plan["targets"]
    ids = {item["id"].casefold() for item in targets}
    if not targets or len(ids) != len(targets):
        raise ValueError("invalid or duplicate native production targets")
    root = repo / "build/current-production"
    (root / "targets").mkdir(parents=True)

    def build_one(target):
        build_native_target(repo, root, target, template, dxc, revision)

    parallel = requested_workers == "2" and len(targets) > 1 and plan["delivery"] == "none"
    workers = 2 if parallel else 1
    print(f"[NW18] offline native production: {workers} worker(s), {len(targets)} planned target(s)", flush=True)
    if parallel:
        def build_helper(private_root):
            return build_pinned_digest_helper(repo, template, dxc, private_root)
        with ExitStack() as stack:
            with stage("production.verify-shared-digest-helper"):
                stack.enter_context(nw03_compiler.verified_parallel_digest_helper(build_helper))
            with stage("production.bounded-workers"):
                build_parallel_targets(targets, build_one)
    else:
        with stage("production.serial-worker"):
            for target in targets:
                build_one(target)

    # The published registry and payload are assembled in plan order, not
    # completion order, only after every selected target finished and qualified.
    with stage("production.assemble-and-verify"):
        assemble(plan, root)
        verify_set(plan, root)


def main():
    import product_plan
    p=argparse.ArgumentParser();p.add_argument("profile",choices=["inspection","native","verify-set","stage-native"])
    p.add_argument("--template",type=Path);p.add_argument("--dxc",type=Path);p.add_argument("--revision")
    p.add_argument("--root",type=Path);p.add_argument("--probe",type=Path);p.add_argument("--python-root",type=Path)
    p.add_argument("--presentmon",type=Path);p.add_argument("--presentmon-license",type=Path)
    args=p.parse_args();repo=Path.cwd()
    plan=json.loads(os.environ["PLAN"]);product_plan.check(plan)
    if args.profile=="verify-set":verify_set(plan,args.root);return
    if args.profile=="stage-native":
        destination=repo/"build/nw13-physical-film"
        for i,t in enumerate(plan["targets"]):
            output=destination/("native-physical.zip" if i==0 else f"native-targets/{t['id']}/native-physical.zip")
            rec=handoff.stage(repo=repo,emitted=repo/"build/film-native"/t["id"],probe=args.probe,python_root=args.python_root,
                output=output,revision=plan["revision"],inspection=True,presentmon=args.presentmon,presentmon_license=args.presentmon_license)
            handoff.write_json(output.with_suffix(".receipt.json"),rec)
            print(f"Qualified build-only transfer {t['id']}: {rec['archive_sha256']} / {rec['index_sha256']}")
        return
    if plan["revision"]!=args.revision:raise ValueError("selected production from another revision")
    if args.profile=="inspection":
        inspection.build(repo,Path("fixtures/nw13/hotel_corridor.inspection.production.json"),repo/"build/film-inspection",args.template,args.dxc,args.revision)
        return
    build_native_set(repo, plan, args.template, args.dxc, args.revision,
                     requested_workers=os.environ.get("NW18_NATIVE_PRODUCTION_WORKERS", "1"))

if __name__=="__main__":main()
