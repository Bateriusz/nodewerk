"""Exact-source full start004 qualification; separately bounded transport and decoded evidence."""
from __future__ import annotations

import argparse
from hashlib import file_digest
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import tempfile
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
REPO = "Bateriusz/nodewerk"
FORMAT = "nodewerk.start004-full-qualification.v1"
RAW_FORMAT = "nodewerk.start004-full-evidence.v1"
TRANSFER_LIMIT = 1024 ** 3
DECODED_LIMIT = 2 * 1024 ** 3
SHA = re.compile(r"[a-f0-9]{40}")
HEX = re.compile(r"[a-f0-9]{64}")
ID = re.compile(r"[1-9][0-9]{0,19}")

def need(ok, problem):
    if not ok:
        raise ValueError(problem)

def read(path):
    def pairs(items):
        result = dict(items)
        need(len(result) == len(items), "duplicate evidence field")
        return result
    return json.loads(path.read_bytes(), object_pairs_hook=pairs)

def sha(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()

def write(path, value):
    with path.open("x", encoding="utf-8") as out:
        json.dump(value, out, sort_keys=True, indent=2)
        out.write("\n")

def git(*args):
    return subprocess.check_output(["git", "-C", str(ROOT), *args], text=True, timeout=30).strip()

def scope_from_environment():
    scope = json.loads(os.environ["NW_START004_FULL_SCOPE"])
    need(type(scope) is dict and set(scope) == {"repository","ref","head","base","merge","tree","pr","run","attempt"}
         and scope["repository"] == REPO and scope["ref"].startswith("refs/heads/")
         and all(type(scope[k]) is str and SHA.fullmatch(scope[k]) for k in ("head","base","merge","tree"))
         and all(type(scope[k]) is str and ID.fullmatch(scope[k]) for k in ("run","attempt"))
         and type(scope["pr"]) is int and 0 <= scope["pr"] <= 9999999999,
         "invalid full qualification scope")
    need((scope["pr"] == 0 and scope["ref"] == "refs/heads/main" and scope["head"] == scope["base"] == scope["merge"])
         or (scope["pr"] > 0 and len({scope[k] for k in ("head","base","merge")}) == 3),
         "invalid full qualification branch identity")
    expected = {"GITHUB_ACTIONS":"true","GITHUB_EVENT_NAME":"workflow_dispatch","GITHUB_REPOSITORY":REPO,
                "GITHUB_REF":scope["ref"],"GITHUB_SHA":scope["head"],"GITHUB_RUN_ID":scope["run"],
                "GITHUB_RUN_ATTEMPT":scope["attempt"],
                "GITHUB_WORKFLOW_REF":REPO+"/.github/workflows/qualification-artifacts.yml@"+scope["ref"]}
    need(all(os.environ.get(k)==v for k,v in expected.items()), "foreign full qualification environment")
    need(git("rev-parse","HEAD")==scope["head"] and git("rev-parse","HEAD^{tree}")==scope["tree"]
         and not git("diff","--name-only","HEAD","--"), "full qualification checkout differs")
    return scope

def frame_name(role, tick, ordinal):
    return role + "/" + ("first-linked.rgba32f" if role == "linked" and ordinal == 0 else f"tick_{tick}.rgba32f")

def sources(folder):
    # Reconstruct the original stock Windows bytes (including its text newline
    # convention); the exact linked peer bytes are emitted by the stock stage.
    import start004_projection_native as s
    from copy import deepcopy
    originals = s.authenticated_sources()
    current = s.current_sources(originals)
    actual = s.parse(current[s.STOCK], s.ROOT / "samples/candytron" / s.STOCK)
    legacy = s.parse(s.legacy_source(), s.LEGACY_REFERENCE)
    white = s.white_scene(legacy)
    s.check_white_scene(legacy, white)
    disabled = deepcopy(white)
    del disabled.nodes["text_material"].params[s.projection.FIELD]
    neutral, edited = s.neutral_documents()
    folder.mkdir()
    paths = {}
    docs = dict(zip(("legacy-color","direct","disabled","neutral","neutral-edited"),
                    (legacy,white,disabled,neutral,edited), strict=True))
    for role, doc in docs.items():
        path = folder / (role+".nwgraph")
        path.write_text(s.compiler.emit_semantic_graph_text(doc), encoding="utf-8", newline="\r\n")
        paths[role] = path
    paths["linked"] = s.stage(folder/"linked", originals, white)
    paths["legacy-color-linked"] = s.stage(folder/"legacy-color-linked", originals, legacy)
    paths["actual-color"] = folder/"actual-color.nwgraph"
    paths["actual-color"].write_bytes(current[s.STOCK])
    paths["actual-color-linked"] = s.stage_current(folder/"actual-color-linked", originals)
    return paths, originals, (actual, legacy, white)

def names():
    import start004_projection_native as s
    from nw55_measurement import PACKAGE_ROLES
    required = {"receipt.json","native-phase-progress.jsonl","start004-guard.json","bunt-guard.json",
                "guard-selftest.json","bunt-receipt.json","toolchain.json","bootstrap-provenance.json","reader.exe"}
    required.update(role+".nwp" for role in PACKAGE_ROLES["start004"])
    required.update("source/"+role+".nwgraph" for role in
                    ("direct","disabled","neutral","neutral-edited","legacy-color","actual-color"))
    for role in ("linked","legacy-color-linked","actual-color-linked"):
        child = s.STOCK if role == "actual-color-linked" else s.NAME
        required.update("source/"+role+"/"+n for n in s.PEERS | {s.MASTER, child})
    for role,ticks in s.ROLES.items():
        required.update(frame_name(role,tick,i) for i,tick in enumerate(ticks))
        required.update(role+"/"+n for n in ("commands.jsonl","stderr.log","stats.json"))
    return required

def file_inventory(root, expected):
    need(root.is_dir() and not root.is_symlink(), "missing evidence directory")
    actual = {}
    total = 0
    for p in root.rglob("*"):
        need(not p.is_symlink(), "linked evidence")
        if p.is_file():
            key=p.relative_to(root).as_posix()
            if key=="manifest.json":
                continue
            need(key in expected, "foreign evidence: "+key)
            size=p.stat().st_size
            need(size<=128*1024*1024, "individual full evidence member exceeds cap")
            total+=size
            need(total<=DECODED_LIMIT, "decoded evidence exceeds independent cap")
            actual[key]={"bytes":size,"sha256":sha(p)}
        else:
            need(p.is_dir(), "nonregular evidence")
    need(set(actual)==expected, "missing exact full evidence members")
    return actual

def stage(scope, scratch):
    import start004_projection_native as s
    full=scratch/"start004-projection-native"
    bunt=scratch/"bunt-raster-native"
    receipt=read(full/"receipt.json")
    br=read(bunt/"receipt.json")
    need(receipt.get("status")=="passed" and br.get("status")=="passed", "stopped proof is not qualification")
    root=scratch/"start004-full-evidence"
    root.mkdir(exist_ok=False)
    mapping={"bunt-receipt.json":bunt/"receipt.json","toolchain.json":bunt/"toolchain.json",
             "bootstrap-provenance.json":bunt/"bootstrap-provenance.json","reader.exe":Path(br["reader"]["path"])}
    for name in ("start004-guard.json","bunt-guard.json","guard-selftest.json"):
        mapping[name]=scratch/name
    for name in sorted(names()):
        source=mapping.get(name,full/name)
        need(source.is_file() and not source.is_symlink(), "missing full evidence: "+name)
        if name.endswith(".rgba32f"):
            extent=s.SMALL if name.startswith("neutral") else s.FHD
            need(source.stat().st_size==extent[0]*extent[1]*16, "wrong decoded raw frame size")
        dest=root/name
        dest.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(source,dest)
    write(root/"manifest.json",{"format":RAW_FORMAT,"scope":scope,"files":file_inventory(root,names())})

def api_json(endpoint):
    return json.loads(subprocess.check_output(["gh","api",endpoint],timeout=45))

def authenticated_download(scope, identifier, archive, prefix, destination, *, transfer_limit, decoded_limit, expected, workflow_heads=None):
    need(ID.fullmatch(identifier or "") and HEX.fullmatch(archive or ""), "invalid immutable artifact outputs")
    endpoint=f"repos/{REPO}/actions/artifacts/{identifier}"
    meta=api_json(endpoint)
    run=meta.get("workflow_run") or {}
    need(meta.get("id")==int(identifier) and meta.get("name")==prefix+"-"+scope["head"]+"-"+scope["run"]+"-"+scope["attempt"]
         and meta.get("expired") is False and meta.get("digest")=="sha256:"+archive
         and run.get("id")==int(scope["run"]) and run.get("head_sha") in (workflow_heads or (scope["head"],))
         and run.get("repository_id")==run.get("head_repository_id")==1451966100
         and type(meta.get("size_in_bytes")) is int and 0<meta["size_in_bytes"]<=transfer_limit,
         "foreign, expired or oversized qualification upload")
    destination.mkdir(exist_ok=False)
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        raw=Path(temp)/"outer.zip"
        # Stream to disk. A bounded archive is checked before decoding any member.
        with raw.open("xb") as out:
            subprocess.run(["gh","api",endpoint+"/zip"],stdout=out,check=True,timeout=240)
        need(raw.stat().st_size<=transfer_limit and sha(raw)==archive,"qualification archive digest or size differs")
        with ZipFile(raw) as z:
            files=z.infolist()
            dirs=[m for m in files if m.is_dir()]
            members=[m for m in files if not m.is_dir()]
            allowed_dirs={str(p)+"/" for name in expected for p in PurePosixPath(name).parents if str(p)!="."}
            need(all(m.filename in allowed_dirs and not stat.S_ISLNK(m.external_attr>>16) for m in dirs)
                 and len({m.filename for m in files})==len(files)
                 and {m.filename for m in members}==expected
                 and sum(m.file_size for m in members)<=decoded_limit
                 and all(m.file_size<=128*1024*1024 for m in members)
                 and all(not stat.S_ISLNK(m.external_attr>>16) and not m.flag_bits&1 for m in members),
                 "unsafe or foreign qualification archive inventory")
            total=0
            for m in members:
                if m.filename.endswith(".rgba32f"):
                    import start004_projection_native as s
                    extent=s.SMALL if m.filename.startswith("neutral") else s.FHD
                    need(m.file_size==extent[0]*extent[1]*16,"wrong advertised raw member size")
                target=destination/m.filename
                target.parent.mkdir(parents=True,exist_ok=True)
                count=0
                with z.open(m) as src,target.open("xb") as dst:
                    while block:=src.read(1024*1024):
                        count+=len(block);total+=len(block)
                        need(count<=m.file_size and total<=decoded_limit,"expanded archive exceeds bound")
                        dst.write(block)
                need(count==m.file_size,"incomplete decoded member")

def verify_guard(root,scope,role,receipt_path):
    guard=read(root/(role+"-guard.json"))
    need(guard.get("role")==role and guard.get("status")=="passed" and guard.get("primary") is None
         and guard.get("cleanup_fault") is None and guard.get("assigned") is True
         and guard.get("bootstrap_handle_closed") is True and guard.get("child_exit_code")==0
         and type(guard.get("active_after_cleanup")) is int and guard["active_after_cleanup"]==0
         and (guard.get("source"),guard.get("run_id"),guard.get("run_attempt"))==(scope["head"],scope["run"],scope["attempt"])
         and guard.get("evidence_sha256",{}).get("receipt.json")==sha(receipt_path),
         "guard did not establish exact bounded retirement: "+role)
    if role=="start004":
        need(guard["evidence_sha256"].get("native-phase-progress.jsonl")==sha(root/"native-phase-progress.jsonl"),
             "full phase trace changed")
    return guard

def verify_packages(root, receipt):
    import start004_projection_native as s
    from nw55_measurement import PACKAGE_ROLES
    models={role:s.nwp.decode_package((root/(role+".nwp")).read_bytes(),allow_dev=False)
            for role in PACKAGE_ROLES["start004"]}
    need(receipt["package_sha256"]=={role:sha(root/(role+".nwp")) for role in models},"full package digest inventory differs")
    with tempfile.TemporaryDirectory() as temp:
        expected=Path(temp)/"source"
        paths,originals,(actual,legacy,white)=sources(expected)
        actual_paths={role:root/"source"/path.relative_to(expected) for role,path in paths.items()}
        for p in expected.rglob("*"):
            if p.is_file():
                need(sha(p)==sha(root/"source"/p.relative_to(expected)),"full staged source differs")
        need(receipt["source_sha256"]=={role:sha(path) for role,path in actual_paths.items()},"full source digests differ")
        generated={}
        for role, path in actual_paths.items():
            if role in ("linked","legacy-color-linked","actual-color-linked"):
                doc=s.compiler.load_graph(path)
                generated[role]=s.linked_model(doc,{"linked":white,"legacy-color-linked":legacy,"actual-color-linked":actual}[role],
                                               originals,models[role],current=(role=="actual-color-linked"))[0]
            else:
                leaf=s.direct_model(actual if role=="actual-color" else s.compiler.load_graph(path),models[role])
                generated[role]=tuple(r.generated for r in leaf.shaders)
        for a,b,entry in (("legacy-color","direct","RasterOutputCS"),("direct","disabled","RasterVS"),
                          ("neutral","neutral-edited","RasterVS"),("legacy-color-linked","linked","RasterOutputCS")):
            s.only_changed_role(models[a],models[b],entry,compiled=True)
        for row in receipt["windows_roles"]+receipt["windows_spatial_roles"]:
            role,i=row["role"],row["shader_id"]
            shader=generated[role][i-1];record=models[role].shaders[i-1]
            need(row["hlsl_sha256"]==shader.hlsl_sha256 and row["windows_dxil_sha256"]==s.sha(record.blob)
                 and HEX.fullmatch(row["checked_ir_sha256"]),"Windows replay receipt role differs from package")
        for role,row in receipt["windows_output_roles"].items():
            i=row["shader_id"]
            need(row["compact"]["hlsl_sha256"]==generated[role][i-1].hlsl_sha256
                 and row["compact"]["windows_dxil_sha256"]==s.sha(models[role].shaders[i-1].blob),
                 "output role replay receipt differs from package")

def verify_frames(root, receipt):
    import start004_projection_native as s
    capture=s.capture
    frames={};comparisons=[]
    for (role,ticks),session in zip(s.ROLES.items(),receipt["sessions"],strict=True):
        extent=s.SMALL if role.startswith("neutral") else s.FHD
        pkg=receipt["package_sha256"][role]
        ev=session["events"]
        adapter=capture.adapter_identity(ev[0],pkg)
        need(adapter==receipt["adapter"],"full adapter changed")
        stats=capture.readback_stats(root/role/"stats.json",adapter,pkg,len(ticks),
                                     offline_frame_wait_ms=s.FENCE_MS,extent=extent)
        need(stats==session["stats"],"retired statistics differ")
        capture.reader_contract._events(ev,{k:v for k,v in stats.items() if k!="offline_frame_wait_ms"},
                                        ticks,pkg,extent=extent)
        journal=(root/role/"commands.jsonl").read_bytes()
        pending,acks,submitted=capture.wait_observation._command_state(journal,s.ROLES,pkg,(root/role/"stderr.log").stat().st_size)
        entries=[json.loads(line) for line in journal.splitlines()]
        need(pending is None and acks==list(ticks) and submitted==len(ticks) and entries[0]["role"]==role
             and entries[-1]=={"event":"quit","kind":"normal"},"wrong full capture journal")
        for i,(tick,frame) in enumerate(zip(ticks,session["captures"],strict=True)):
            name=frame_name(role,tick,i);path=root/name
            data=capture.scan_frame(path,width=extent[0],height=extent[1])
            need(data["nonblack_pixels"]>0,"full raw frame is black")
            if role.startswith("neutral"):
                data.update(s.neutral_pixels(path,role=="neutral-edited"))
            need(frame["path"].replace(chr(92),"/")==name and
                 {k:v for k,v in frame.items() if k not in ("path","ordinal","tick")}==data
                 and frame["ordinal"]==i and frame["tick"]==tick,"full raw receipt differs")
            def compare(other,equal,label):
                reference,hash_value=frames[other]
                first=s.compare_bytes(path,reference,equal=equal,label=label)
                comparisons.append(dict(role=role,ordinal=i,tick=tick,predicate=label,equal=equal,
                                   first_difference=first,bytes=data["bytes"],reference_sha256=hash_value))
            if role in ("direct","disabled"):
                if i%2:compare((role,i-1),role=="disabled",role+" occurrence "+str(i//2))
                if role=="disabled":compare(("direct",i),False,"dynamic versus disabled")
            elif role=="linked":
                compare(("direct",i if i<6 else 0),True,"direct versus linked")
                if i==6:compare(("linked",0),True,"backward repeat")
            elif role=="neutral-edited":compare(("neutral",0),False,"neutral endpoint edit")
            elif role=="actual-color":compare(("direct",0),False,"actual color versus white (v3/v2 cross-version sanity)")
            elif role=="actual-color-linked":compare(("actual-color",0),True,"actual-color direct versus current linked")
            frames[role,i]=(path,data["sha256"])
    need(len(frames)==23 and comparisons==receipt["comparisons"],"full raw comparison inventory differs")
    frozen=[row for row in receipt["negative_controls"] if row.get("mutation")=="frozen-Tick"]
    need(frozen==[dict(mutation="frozen-Tick",occurrence=i,rejected=True) for i in range(3)],"frozen Tick controls absent")

def verify(scope, root):
    import nw55_measurement as measurement
    import nw55_parallel as parallel
    manifest=read(root/"manifest.json")
    need(manifest=={"format":RAW_FORMAT,"scope":scope,"files":file_inventory(root,names())},"full evidence manifest differs")
    r,br=read(root/"receipt.json"),read(root/"bunt-receipt.json")
    need(r.get("format")=="nodewerk.start004-projection-native.full-qualification.v1"
         and r.get("qualification_scope")==scope and r.get("integration_qualification") is False
         and (r.get("revision"),r.get("tree"),r.get("run_id"),r.get("run_attempt"))==(scope["head"],scope["tree"],scope["run"],scope["attempt"])
         and r.get("status")=="passed" and r.get("phase")=="complete"
         and r.get("frames_submitted")==r.get("frames_captured")==23 and len(r["sessions"])==7
         and r.get("work_seconds")==1080 and r.get("measurement_phase_seconds")==360
         and r.get("cleanup_seconds")==30 and r.get("offline_frame_wait_ms")==5000
         and not ({"failure_session","first_pending","reason","failure_type"} & set(r)),
         "full witness did not complete")
    need(br.get("format")=="nodewerk.bunt-raster-native" and br.get("version")==1 and br.get("status")=="passed"
         and br.get("phase")=="complete" and br.get("revision")==scope["head"] and br.get("tree")==scope["tree"]
         and br.get("frames_submitted")==br.get("frames_captured")==30 and len(br["sessions"])==19
         and br["reader"]["observer"]=="PackagePlayer.readbackPresentedOutput"
         and sha(root/"reader.exe")==br["reader"]["sha256"]==r["reader_sha256"]
         and sha(root/"bunt-receipt.json")==r["shared_reader_receipt_sha256"]
         and sha(root/"toolchain.json")==br["toolchain_sha256"]
         and br["adapter"]==r["adapter"],"same-host Bunt reader/proof identity differs")
    tools=read(root/"toolchain.json")
    need(tools["bootstrap_sha256"]==sha(root/"bootstrap-provenance.json")
         and read(root/"bootstrap-provenance.json")["source_commit"]==scope["head"]
         and tools["files"]["dxc.exe"]["sha256"]==r["dxc_sha256"],"full toolchain binding differs")
    verify_guard(root,scope,"bunt",root/"bunt-receipt.json")
    guard=verify_guard(root,scope,"start004",root/"receipt.json")
    parallel.check_completed_timing(r,guard,"start004")
    selftest=read(root/"guard-selftest.json")
    need(selftest["status"]=="passed" and selftest["role"]=="guard-self-test" and
         (selftest["source"],selftest["run_id"],selftest["run_attempt"])==(scope["head"],scope["run"],scope["attempt"]),"missing local containment control")
    measurement.receipt_inventory(r,"start004")
    verify_packages(root,r)
    verify_frames(root,r)
    return {"format":FORMAT,"scope":scope,"status":"verified-full-start004",
            "frames":23,"sessions":7,"bunt_frames":30,"manifest_sha256":sha(root/"manifest.json"),
            "raw_evidence_id":os.environ["FULL_ID"],"raw_archive_sha256":os.environ["FULL_ARCHIVE"].removeprefix("sha256:"),
            "physical_qualification":False}

def require_reused(plan):
    """Authenticate the completed independent verifier, not just a user label."""
    import product_plan as pp
    from wait_oracle import Api
    import time
    pp.check(plan)
    pr=pp.runner_event()["pull_request"]
    identifier=plan["start004_qualification_run"]
    need(type(identifier) is str and ID.fullmatch(identifier), "missing separate qualification run")
    run=api_json(f"repos/{REPO}/actions/runs/{identifier}")
    attempt=run.get("run_attempt")
    need(type(attempt) is int and attempt>0 and run.get("id")==int(identifier)
         and run.get("event")=="workflow_dispatch" and run.get("status")=="completed" and run.get("conclusion")=="success"
         and run.get("workflow_id")==448685262 and str(run.get("path","")).split("@",1)[0]==".github/workflows/qualification-artifacts.yml"
         and run.get("head_sha")==pr["head"]["sha"] and run.get("head_branch")==pr["head"]["ref"]
         and (run.get("repository") or {}).get("id")==1451966100
         and (run.get("head_repository") or {}).get("id")==1451966100,
         "referenced run is not successful exact-source Qualification Artifacts")
    scope={"repository":REPO,"ref":"refs/heads/"+pr["head"]["ref"],"head":pr["head"]["sha"],
           "base":plan["base"],"merge":plan["revision"],"tree":plan["tree"],"pr":pr["number"],
           "run":identifier,"attempt":str(attempt)}
    jobs=Api(REPO,os.environ["GH_TOKEN"],time.monotonic()+60).jobs(int(identifier),attempt)
    owners=[j for j in jobs if j["name"].split(" / ")[-1]=="verify-full"
            and j.get("run_id")==int(identifier) and j.get("run_attempt")==attempt and j.get("conclusion")=="success"]
    need(len(owners)==1,"missing unique independent full qualification verifier")
    marker=re.compile(r"Attest start004 full "+identifier+" "+str(attempt)+r" ([1-9][0-9]{0,19}) (?:sha256:)?([a-f0-9]{64})")
    matches=[m.groups() for step in owners[0]["steps"] if step.get("conclusion")=="success"
             and (m:=marker.fullmatch(step["name"]))]
    need(len(matches)==1,"full qualification verifier did not attest immutable summary")
    summary_id,summary_digest=matches[0]
    with tempfile.TemporaryDirectory() as temp:
        dest=Path(temp)/"summary"
        authenticated_download(scope,summary_id,summary_digest,"start004-full-qualification",dest,
                               transfer_limit=1024*1024,decoded_limit=1024*1024,expected={"qualification.json"})
        result=read(dest/"qualification.json")
        need(result.get("format")==FORMAT and result.get("scope")==scope and result.get("status")=="verified-full-start004"
             and result.get("frames")==23 and result.get("sessions")==7 and result.get("bunt_frames")==30
             and result.get("physical_qualification") is False
             and HEX.fullmatch(result.get("manifest_sha256","")) and ID.fullmatch(result.get("raw_evidence_id",""))
             and HEX.fullmatch(result.get("raw_archive_sha256","")),
             "missing, stale or foreign full qualification receipt")
        raw=api_json(f"repos/{REPO}/actions/artifacts/{result['raw_evidence_id']}")
        need(raw.get("id")==int(result["raw_evidence_id"]) and raw.get("expired") is False
             and raw.get("name")==f"start004-full-evidence-{scope['head']}-{identifier}-{attempt}"
             and raw.get("digest")=="sha256:"+result["raw_archive_sha256"]
             and (raw.get("workflow_run") or {}).get("id")==int(identifier),"full raw evidence no longer retained")
        print("Reused independently verified full start004:",json.dumps(result,sort_keys=True),flush=True)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command",choices=("check","stage","verify","reuse"))
    args=parser.parse_args()
    if args.command=="reuse":
        require_reused(json.loads(os.environ["PLAN"]))
        return
    scope=scope_from_environment()
    scratch=Path(os.environ["RUNNER_TEMP"])
    if args.command=="stage":
        stage(scope,scratch)
    elif args.command=="verify":
        root=scratch/"start004-full-evidence"
        authenticated_download(scope,os.environ["FULL_ID"],os.environ["FULL_ARCHIVE"].removeprefix("sha256:"),
                               "start004-full-evidence",root,transfer_limit=TRANSFER_LIMIT,decoded_limit=DECODED_LIMIT,
                               expected=names()|{"manifest.json"})
        result=verify(scope,root)
        out=scratch/"start004-full-qualified"
        out.mkdir(exist_ok=False)
        write(out/"qualification.json",result)
        print(json.dumps(result,sort_keys=True),flush=True)

if __name__=="__main__":
    main()
