"""Export selected actual production, including independent builds and native oracle crops."""
import argparse
from functools import partial
import json
import hashlib
import os
from pathlib import Path
import shutil
import sys
import tempfile
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ci.profiling import stage
import nw13_physical_film as handoff
import nw13_physical_inspection as inspection
import nw13_evidence as evidence
from ci import native_budget, native_build, release_inputs, runner_budget
import subprocess

def require_no_reference(root):
    refs = root / "reference"
    if refs.exists() or refs.is_symlink():
        raise ValueError("build-only production must not contain CPU references")


def qualify(repo, revision, source, out, dest, *, derived_graph=False, build_only=False):
    """Admit only the native profile, never a small peer/inspection stand-in."""
    record=handoff.json_object((out/handoff.INSPECTION_INPUT).read_bytes())
    tree=subprocess.check_output(["git","rev-parse",revision+"^{tree}"],cwd=repo,text=True).strip()
    if (record!=evidence.seal_bundle(record) or record.get("format")!="nw13.inspection-build"
            or record.get("revision")!=revision or record.get("tree")!=tree
            or record.get("hosted_execution")!="not_run" or record.get("render_size")!=[1920,1080]
            or record.get("image_reference")!=(handoff.BUILD_ONLY if build_only else handoff.CROPS)
            or set(record["arms"])!=set(handoff.ARMS)):
        raise ValueError("not a complete independent native Full HD build")
    if build_only:require_no_reference(out)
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
    for t in () if build_only else ticks:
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

def verify_role(role,t,plan,*,build_only=False):
    report=handoff.json_object((role/"build.json").read_bytes())
    if (report!=evidence.seal_bundle(report) or report["revision"]!=plan["revision"] or report["tree"]!=plan["tree"]
            or report.get("image_reference")!=(handoff.BUILD_ONLY if build_only else handoff.CROPS)
            or report.get("render_size")!=[1920,1080]
            or report["measured_sources"]["production"]["path"]!=t["manifest"]
            or set(report["arms"])!=set(handoff.ARMS)):
        raise ValueError("wrong selected native role provenance")
    if build_only:require_no_reference(role)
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
    for tick in () if build_only else report["ticks"]:
        for i,(x0,y0,x1,y1) in enumerate(handoff.crop_layout([1920,1080])):
            handoff.read_frame(handoff.member(role,handoff.crop_name(tick,i)),[x1-x0,y1-y0])

def verify_set(plan,root,*,build_only=False):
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
        if build_only:verify_role(role,t,plan,build_only=True)
        else:verify_role(role,t,plan)
    for item in ("nodewerk-player.exe","build.json"):
        if handoff.sha(handoff.member(root,item))!=handoff.sha(handoff.member(root,roles[0]["directory"]+"/"+item)):
            raise ValueError("invalid default runnable role")

def build_native_target(repo, root, target, template, dxc, revision, *, build_only=False):
    path = target["manifest"]
    out = repo / "build/film-native" / target["id"]
    derived = target["graph_authority"] == "derived-from-tracked-json"
    with stage(f"production.target.{target['id']}"):
        mode = {"build_only": True} if build_only else {}
        inspection.build(repo, Path(path), out, template, dxc, revision, derived_graph=derived, **mode)
        with stage("production.qualify-and-attach"):
            role = root / "targets" / target["id"]
            qualify(repo, revision, path, out, role, derived_graph=derived, **mode)
            attach_inputs(repo, revision, target, role)


def owned_identity(repo, plan):
    """Only the current authenticated candidate branch uses the owned route."""
    import product_plan
    revision, tree = (subprocess.check_output(["git", "rev-parse", ref], cwd=repo, text=True).strip()
                      for ref in ("HEAD", "HEAD^{tree}"))
    run, attempt = (os.environ.get(name, "") for name in ("GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT"))
    if (sys.platform != "win32" or os.environ.get("GITHUB_ACTIONS") != "true"
            or os.environ.get("NATIVE_OWNED") != "true"
            or os.environ.get("GITHUB_EVENT_NAME") != "workflow_dispatch"
            or revision != os.environ.get("GITHUB_SHA") or revision != plan["revision"]
            or tree != plan["tree"] or plan["delivery"] == "none"
            or not run.isdecimal() or not attempt.isdecimal() or int(run) < 1 or int(attempt) < 1
            or product_plan.digest({k: v for k, v in plan.items() if k != "id"}) != plan["id"]):
        raise ValueError("owned native export requires the exact hosted candidate and attempt")
    return {"revision": revision, "tree": tree, "plan": plan["id"], "run": run, "attempt": attempt}


def owned_task(repo, plan, request):
    """One private reference or independent export; never publishes a role."""
    identity = owned_identity(repo, plan)
    request = request.absolute()
    work = request.parent
    if work.resolve() != work or work.is_symlink() or getattr(work, "is_junction", lambda: False)():
        raise ValueError("foreign native export scratch root")
    row = handoff.json_object(handoff.member(work, request.name).read_bytes())
    name, target = row["task"], row["target"]
    if (row["identity"] != identity or target != work.name
            or handoff.relative_name(target) != target or "/" in target
            or target not in {item["id"] for item in plan["targets"]}
            or request.name != name + ".request.json"):
        raise ValueError("foreign native export request")
    source = handoff.member(work, "prepared.json")
    prepared = handoff.json_object(source.read_bytes())
    if (handoff.sha(source) != row["prepared"] or prepared["target"] != target
            or not prepared["native"] or prepared["record"]["revision"] != identity["revision"]
            or prepared["record"]["tree"] != identity["tree"]):
        raise ValueError("foreign prepared native export inputs")
    inspection.verify_prepared(work, prepared)
    permitted = inspection.export_names(prepared)
    if prepared["record"]["image_reference"] == handoff.CROPS:
        permitted = ("reference", *permitted)
    if name not in permitted:
        raise ValueError("unselected native export operation")
    output = (repo / "build/film-native" / target).absolute()
    if not output.is_dir() or output.resolve() != output:
        raise ValueError("missing owned native export output")
    template, dxc = Path(row["template"]), Path(row["dxc"])
    result = work / (name + ".result.json")
    if result.exists():
        raise ValueError("native export result must be fresh")
    # Each child copies and checks the same immutable helper; its shader
    # cache, CMake tree and process Job remain private to this build.
    with native_build.controlled_exports(repo, template, dxc, "production.verify-shared-digest-helper",
                                         build_jobs=runner_budget.build_slots()):
        if name == "reference":
            inspection.render_reference(prepared, work, output)
            value = None
        else:
            value = inspection.export_one(prepared, work, output, template, dxc, name)
    inspection.verify_prepared(work, prepared)
    handoff.write_json(result, {"request": handoff.sha(request), "identity": identity,
                                "target": target, "task": name, "value": value})


def owned_helper(repo, template, scratch, owner, slots):
    """Reuse the current producer's helper or build it once in the local template."""
    import nw05_export
    from nw03_compiler import _ci_shared_digest_binary
    build = nw05_export._cmake_build_root_from_template(template)
    facts = release_inputs.configuration(build)
    source = _ci_shared_digest_binary()
    if source is None:
        source = build / "nw_graph_cli.exe"
        if not source.is_file():
            cmake = Path(release_inputs.cache_entries(build)["CMAKE_COMMAND"][1])
            if not cmake.is_absolute() or not cmake.is_file() or cmake.name.lower() != "cmake.exe":
                raise ValueError("missing pinned native helper build tool")
            owner.call("production/shared-digest", owner.family(),
                       [str(cmake), "--build", str(build), "--target", "nw_graph_cli",
                        "--parallel", str(slots)], cwd=repo, env=runner_budget.child_environment(slots),
                       phase="build")
    if facts != release_inputs.configuration(build):
        raise ValueError("native release template changed during helper preparation")
    if not source.is_file() or source.is_symlink():
        raise ValueError("missing verified native graph helper")
    helper = scratch / "nw_graph_cli.exe"
    shutil.copyfile(source, helper)
    if handoff.sha(helper) != handoff.sha(source):
        raise ValueError("native helper changed during private copy")
    return helper


def build_owned_native_set(repo, plan, template, dxc, revision, *, build_only=False):
    """One measured owner for all selected independent arms and CPU references."""
    from nw03_compiler import _verified_nw02_executable
    repo, template, dxc = (path.resolve() for path in (repo, template, dxc))
    identity = owned_identity(repo, plan)
    if revision != identity["revision"]:
        raise ValueError("foreign native export revision")
    slots = runner_budget.hosted_build_slots()
    # Same containment policy as the current Production Demos owner.
    # This is not a wall-clock performance target or a render allowance.
    owner = runner_budget.OwnedBuilds(2400, 180, 1200, 20)
    scratch = Path(tempfile.mkdtemp(prefix="nw56-native-")).resolve()
    root = repo / "build/current-production"
    try:
        (root / "targets").mkdir(parents=True)
        helper = owned_helper(repo, template, scratch, owner, slots)
        with _verified_nw02_executable(helper, scratch) as (binary, helper_hash):
            shared = {"NW_CI_SHARED_DIGEST_HELPER": str(binary),
                      "NW_CI_SHARED_DIGEST_SHA256": helper_hash,
                      "NW_CI_SHARED_DIGEST_SOURCE": revision, "PYTHONUNBUFFERED": "1"}
            tasks, prepared_targets, requests = [], {}, []
            for target in plan["targets"]:
                identifier = target["id"]
                if handoff.relative_name(identifier) != identifier or "/" in identifier:
                    raise ValueError("invalid native target name")
                work = scratch / identifier
                work.mkdir()
                output = repo / "build/film-native" / identifier
                output.mkdir(parents=True)
                with stage("production.prepare." + identifier):
                    prepared, _, _ = inspection.prepare(repo, Path(target["manifest"]), work,
                        template, dxc, revision,
                        derived_graph=target["graph_authority"] == "derived-from-tracked-json",
                        build_only=build_only)
                    if not prepared["native"] or prepared["target"] != identifier:
                        raise ValueError("native preparation differs from the selected target")
                    handoff.write_json(work / "prepared.json", prepared)
                prepared_targets[identifier] = (target, work, output, prepared)
                names = inspection.export_names(prepared)
                if not build_only:
                    names = ("reference", *names)
                for name in names:
                    request = work / (name + ".request.json")
                    row = {"identity": identity, "target": identifier, "task": name,
                           "prepared": handoff.sha(work / "prepared.json"),
                           "template": str(template), "dxc": str(dxc)}
                    handoff.write_json(request, row)
                    request_hash = handoff.sha(request)
                    label = identifier + "/" + name
                    def action(child_slots, family, request=request, label=label):
                        env = runner_budget.child_environment(child_slots)
                        env.update(shared)
                        owner.call(label, family, [sys.executable, "-u",
                            str(repo / "tools/ci/profile_command.py"),
                            str(repo / "tools/ci/native_production.py"),
                            "owned-task", "--request", str(request)],
                            cwd=repo, env=env, phase="build")
                    tasks.append((label, "native-production", action))
                    requests.append((identifier, name, request, request_hash))
            # Flatten independent work across targets AND arms. No nested
            # build pools and no shared shader cache or generated player.
            # Two heavy owners is the existing reviewed memory ceiling.
            # As with native_budget.select_auto, keep identical Ninja/LTCG
            # allocations for all reproducibility arms on odd-sized hosts.
            workers = 2 if slots >= 2 and slots % 2 == 0 else 1
            runner_budget.run_independent_owned(tasks, owner=owner, max_workers=workers,
                                                total=slots).require_success()
            results = {identifier: {} for identifier in prepared_targets}
            for identifier, name, request, request_hash in requests:
                observed = handoff.json_object(handoff.member(request.parent, name + ".result.json").read_bytes())
                if (handoff.sha(request) != request_hash
                        or set(observed) != {"request", "identity", "target", "task", "value"}
                        or observed["request"] != request_hash or observed["identity"] != identity
                        or observed["target"] != identifier or observed["task"] != name):
                    raise ValueError("foreign or changed independent native export result")
                if name != "reference":
                    results[identifier][name] = observed["value"]
                elif observed["value"] is not None:
                    raise ValueError("unexpected CPU reference result")
            # Validate every independent comparison before any delivery
            # index is created. The retained per-target proof still reopens
            # the original source and the actual embedded bytes below.
            for identifier, (target, work, output, prepared) in prepared_targets.items():
                inspection.verify_prepared(work, prepared)
                inspection.finish(prepared, output, results[identifier])
                with stage("production.qualify-and-attach"):
                    role = root / "targets" / identifier
                    qualify(repo, revision, target["manifest"], output, role,
                            derived_graph=target["graph_authority"] == "derived-from-tracked-json",
                            build_only=build_only)
                    attach_inputs(repo, revision, target, role)
        with stage("production.assemble-and-verify"):
            assemble(plan, root)
            verify_set(plan, root, build_only=build_only)
    except BaseException:
        print(f"Native production failed; quarantined scratch: {scratch}", flush=True)
        raise
    else:
        shutil.rmtree(scratch)


def build_native_set(repo, plan, template, dxc, revision, *, requested_workers=None, requested_jobs=None,
                     build_only=False, owned=False):
    if requested_workers not in (None, "1", "2", "auto"):
        raise ValueError("NW18_NATIVE_PRODUCTION_WORKERS must be 1, 2, or auto")
    targets = plan["targets"]
    ids = {item["id"].casefold() for item in targets}
    if not targets or len(ids) != len(targets):
        raise ValueError("invalid or duplicate native production targets")
    if owned:
        if requested_workers != "auto" or requested_jobs != "auto":
            raise ValueError("owned candidate native export requires paired auto allocation")
        return build_owned_native_set(repo, plan, template, dxc, revision, build_only=build_only)
    # Historical explicit delivery keeps its original serial protocol.
    # Current candidate delivery uses the separate owned execution above.
    controlled = requested_workers is not None and plan["delivery"] == "none"
    if requested_jobs is not None and requested_jobs not in ("legacy", "1", "2", "4", "auto"):
        raise ValueError("NW18_NATIVE_BUILD_JOBS must be legacy, 1, 2, 4, or auto")
    if not controlled and requested_jobs not in (None, "legacy"):
        raise ValueError("NW18_NATIVE_BUILD_JOBS requires a controlled ordinary native build")
    if controlled and requested_jobs == "legacy":
        raise ValueError("controlled ordinary native build cannot use legacy CMake jobs")
    if requested_workers == "auto" or requested_jobs == "auto":
        if not controlled or requested_workers != "auto" or requested_jobs not in (None, "auto"):
            raise ValueError("auto requires a paired ordinary native build policy")
        policy = native_budget.select_auto(independent_tasks=len(targets))
    else:
        policy = (native_budget.select(int(requested_workers), int(requested_jobs) if requested_jobs else None,
                                       independent_tasks=len(targets)) if controlled else None)

    root = repo / "build/current-production"
    (root / "targets").mkdir(parents=True)

    def build_one(target):
        if build_only:build_native_target(repo, root, target, template, dxc, revision, build_only=True)
        else:build_native_target(repo, root, target, template, dxc, revision)

    workers = policy.workers if policy else 1
    summary = (f"controlled, CMake --parallel {policy.jobs}; {policy.summary()}"
               if policy else "legacy, CMake defaults")
    print(f"[NW18] offline native production: {workers} worker(s), {len(targets)} planned target(s); {summary}",
          flush=True)
    if policy:
        with native_budget.observe(policy, name="production.build-policy"):
            with native_build.controlled_exports(repo, template, dxc, "production.verify-shared-digest-helper",
                                                  build_jobs=policy.jobs):
                with stage("production.controlled-workers"):
                    native_build.bounded_exports((partial(build_one, target) for target in targets), workers=workers)
    else:
        with stage("production.legacy-serial"):
            for target in targets:
                build_one(target)

    # The published registry and payload are assembled in plan order, not
    # completion order, only after every selected target finished and qualified.
    with stage("production.assemble-and-verify"):
        assemble(plan, root)
        if build_only:verify_set(plan, root, build_only=True)
        else:verify_set(plan, root)


def main():
    import product_plan
    p=argparse.ArgumentParser();p.add_argument("profile",choices=["inspection","native","verify-set","stage-native","owned-task"])
    p.add_argument("--template",type=Path);p.add_argument("--dxc",type=Path);p.add_argument("--revision")
    p.add_argument("--root",type=Path);p.add_argument("--probe",type=Path);p.add_argument("--python-root",type=Path)
    p.add_argument("--presentmon",type=Path);p.add_argument("--presentmon-license",type=Path)
    p.add_argument("--build-only",action="store_true",help="verify native builds without CPU reference crops")
    p.add_argument("--owned",action="store_true")
    p.add_argument("--request",type=Path)
    args=p.parse_args();repo=Path.cwd()
    plan=json.loads(os.environ["PLAN"])
    if args.profile=="owned-task":
        if args.request is None or args.owned or args.build_only:
            p.error("owned-task requires its internal request")
        owned_task(repo, plan, args.request)
        return
    if args.request is not None or (args.owned and args.profile!="native"):
        p.error("owned mode is only for current native exports")
    product_plan.check(plan)
    mode={"build_only":True} if args.build_only else {}
    if args.profile=="verify-set":verify_set(plan,args.root,**mode);return
    if args.build_only and args.profile!="native":p.error("--build-only is only for native builds and verification")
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
                     requested_workers=os.environ.get("NW18_NATIVE_PRODUCTION_WORKERS"),
                     requested_jobs=os.environ.get("NW18_NATIVE_BUILD_JOBS"),owned=args.owned,**mode)

if __name__=="__main__":main()
