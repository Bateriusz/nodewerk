"""Three-frame ordinary integration witness using the authenticated shared NW-55 reader."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import shutil
import tempfile
import time

from tools.ci import start004_preview as preview
import product_plan as pp
import nw55_parallel as parallel
from wait_oracle import Api
import start004_full_qualification as full

small=preview.small
host=preview.host
ROLE="start004-short"
JOB="windows-native-"+ROLE
FORMAT="nodewerk.start004-short-integration.v1"
LIMIT=64*1024*1024
MANIFEST="manifest.json"
need=parallel.need

def scope(plan, digest):
    need(plan["jobs"].get(JOB) is True and parallel.HEX.fullmatch(digest),"unselected short integration witness")
    return dict(head=plan["revision"],tree=plan["tree"],plan=plan["id"],repository=os.environ["GITHUB_REPOSITORY"],
                run=os.environ["GITHUB_RUN_ID"],attempt=os.environ["GITHUB_RUN_ATTEMPT"],reader_digest=digest)

def names():
    return {"receipt.json","sources.json","guard.json","guard-selftest.json","consumer-toolchain.json"} | {
        r+s for r in small.ROLES for s in (".nwgraph",".nwp","-compile.json","-compile.log")} | {
        r+"/"+n for r in small.ROLES for n in preview.ROLE_MEMBERS}

def inventory(root):
    files=full.file_inventory(root,names())
    need(sum(row["bytes"] for row in files.values())<=LIMIT,"short proof exceeds decoded cap")
    return files

def build(plan, scratch, dxc):
    digest=os.environ["NW55_READER_DIGEST"]
    i=scope(plan,digest)
    area=scratch/"nw55-work"/ROLE
    reader,info=parallel.transferred_reader(scratch/"nw55-reader"/"receipt.json",plan["revision"],plan["tree"],dxc)
    os.environ["NW03_PREBUILT_DIGEST_CLI"]=str(scratch/"nw55-reader"/"nw_graph_cli.exe")
    area.mkdir(exist_ok=False)
    receipt=preview.initial(i)
    receipt.update(format=FORMAT,reader_sha256=parallel.sha(reader),producer_adapter=info.get("producer_adapter"))
    old=host._command_deadline
    end,hard=preview.deadline()
    host._command_deadline=end
    try:
        work=Path(tempfile.mkdtemp(dir=scratch,prefix="start004-short-build-"))
        receipt["phase"]="ordinary compile"
        preview.write(area/"receipt.json",receipt)
        packages=preview.ordinary_packages(i,dxc,area,work)
        preview.observe(reader,packages,area,receipt,end,hard)
        need(parallel.same_adapter_class(info.get("producer_adapter"),receipt["adapter"]),"short reader adapter class differs")
        need(time.monotonic()<end,"short witness work deadline expired")
        receipt.update(status="passed",phase="complete")
    except Exception as error:
        receipt.update(status="stopped",reason=str(error)[:2048],failure_type=type(error).__name__)
    finally:
        host._command_deadline=old
        preview.write(area/"receipt.json",receipt)
    need(receipt["status"]=="passed","short witness stopped: "+str(receipt.get("reason","")))

def seal(plan,scratch):
    i=scope(plan,os.environ["NW55_READER_DIGEST"])
    root=scratch/"nw55-work"/ROLE
    for source,name in (("start004-short-guard.json","guard.json"),("guard-selftest.json","guard-selftest.json"),
                        ("consumer-toolchain.json","consumer-toolchain.json")):
        shutil.copyfile(root.parent/source,root/name)
    record={"format":FORMAT,"scope":i,"files":inventory(root)}
    parallel.write(root/MANIFEST,record)
    parallel.output(pp.digest(record))

def verify(plan, scratch):
    needs=json.loads(os.environ["NW55_NEEDS"])
    pp.require_job(plan,needs,JOB)
    pp.require_job(plan,needs,pp.NATIVE_RASTER_BASE)
    base=needs[pp.NATIVE_RASTER_BASE]["outputs"]
    out=needs[JOB]["outputs"]
    i=scope(plan,base["reader_sha"])
    reader=scratch/"reader"
    parallel.fetch(reader,plan,"reader","integration",pp.NATIVE_RASTER_BASE,base["reader_id"],
                   base["reader_archive"],base["reader_sha"])
    info,tools=parallel.validate_reader(reader,plan,"integration")
    jobs=Api(i["repository"],os.environ["GH_TOKEN"],time.monotonic()+45).jobs(int(i["run"]),int(i["attempt"]))
    owners=[j for j in jobs if j["name"].split(" / ")[-1]==JOB and j.get("run_id")==int(i["run"])
            and j.get("run_attempt")==int(i["attempt"]) and j.get("conclusion")=="success"]
    marker="Attest start004 short "+" ".join((i["run"],i["attempt"],out["proof_id"],out["proof_archive"],out["proof_sha"]))
    need(len(owners)==1 and sum(step.get("name")==marker and step.get("conclusion")=="success"
                                for step in owners[0]["steps"])==1,"missing short exact-attempt producer marker")
    root=scratch/"proof"
    # Exact current attempt and immutable marker are checked above. A PR
    # workflow run's head SHA can be the head rather than the tested merge.
    raw=pp.runner_event()
    event_head=raw["pull_request"]["head"]["sha"] if plan["event"]=="pull_request" else i["head"]
    full.authenticated_download(i,out["proof_id"],out["proof_archive"],"start004-short",root,
                               transfer_limit=LIMIT,decoded_limit=LIMIT,expected=names()|{MANIFEST},
                               workflow_heads=(i["head"],event_head))
    record={"format":FORMAT,"scope":i,"files":inventory(root)}
    need(full.read(root/MANIFEST)==record and pp.digest(record)==out["proof_sha"],"short immutable evidence changed")
    r,g=full.read(root/"receipt.json"),full.read(root/"guard.json")
    need(r.get("format")==FORMAT and r.get("scope")==i and r.get("status")=="passed" and r.get("phase")=="complete"
         and r.get("limits")==preview.initial(i)["limits"] and r.get("frames_submitted")==r.get("frames_captured")==len(r["sessions"])==3
         and r.get("reader_sha256")==info["reader"]["sha256"] and r.get("producer_adapter")==info.get("adapter")
         and parallel.same_adapter_class(info.get("adapter"),r["adapter"])
         and not ({"failure_session","first_pending","reason","failure_type"} & set(r)),"short capture did not complete")
    need(g["role"]==ROLE and g["status"]=="passed" and g["primary"] is None and g["cleanup_fault"] is None
         and g["assigned"] is True and g["bootstrap_handle_closed"] is True and g["child_exit_code"]==0
         and type(g["active_after_cleanup"]) is int and g["active_after_cleanup"]==0
         and (g["source"],g["run_id"],g["run_attempt"])==(i["head"],i["run"],i["attempt"])
         and g["hard_seconds"]==850 and g["cleanup_reserve_seconds"]==10
         and g["evidence_sha256"]=={"receipt.json":parallel.sha(root/"receipt.json"),"native-phase-progress.jsonl":None},
         "short Windows containment did not retire")
    selftest=full.read(root/"guard-selftest.json")
    need(selftest["status"]=="passed" and selftest["role"]=="guard-self-test" and
         (selftest["source"],selftest["run_id"],selftest["run_attempt"])==(i["head"],i["run"],i["attempt"]),
         "short containment control missing")
    need(parallel.toolchain_digests(full.read(root/"consumer-toolchain.json"))==parallel.toolchain_digests(tools),
         "short consumer toolchain differs")
    source_bytes,source=small.source_payload({"revision":i["head"],"tree":i["tree"]})
    need(full.read(root/"sources.json")==source,"short source inventory differs")
    data={name:(root/name).read_bytes() for name in names()}
    observed=preview.verify_observations(data,r,source_bytes)
    print("Verified three-frame integration witness, not full or physical qualification:",json.dumps(observed,sort_keys=True),flush=True)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command",choices=("build","seal","verify"))
    parser.add_argument("--dxc",type=Path)
    args=parser.parse_args()
    plan=parallel.plan()
    scratch=Path(os.environ["RUNNER_TEMP"])
    if args.command=="build":
        need(args.dxc is not None,"real Windows DXC required")
        build(plan,scratch,args.dxc.resolve())
    elif args.command=="seal":
        seal(plan,scratch)
    else:
        root=scratch/"start004-short-verification"
        root.mkdir(exist_ok=False)
        verify(plan,root)

if __name__=="__main__":
    main()
