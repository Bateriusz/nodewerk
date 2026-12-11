"""Authenticated fixed historical downloads and final immutable artifact readback."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import urllib.error
import urllib.parse
import urllib.request
import zipfile

import retained_pso_batch as batch
from retained_pso_batch import PYTHON_BYTES,PYTHON_SHA,PYTHON_URL
from retained_pso_collect import inventory

def context():
    from development import context as actual_context
    return actual_context()

REPO="Bateriusz/nodewerk"
API="https://api.github.com/repos/"+REPO
MAX_ZIP=256*1024**2

def need(ok,msg):
    if not ok:raise ValueError(msg)

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):return None

def api(path,token):
    need(path.startswith("/") and not path.startswith("//") and not any(c in path for c in "?#"),"unexpected API path")
    req=urllib.request.Request(API+path,headers={"Authorization":"Bearer "+token,
        "Accept":"application/vnd.github+json","X-GitHub-Api-Version":"2022-11-28","User-Agent":"nodewerk-diagnostics"})
    return urllib.request.build_opener(NoRedirect).open(req,timeout=30)

def metadata(path,token):
    with api(path,token) as r:
        raw=r.read(1024**2+1)
        need(len(raw)<=1024**2,"metadata too large")
        return json.loads(raw)

def stream(response,path,maximum,expected_size=None,expected_sha=None):
    digest=hashlib.sha256();count=0
    with path.open("xb") as f:
        while chunk:=response.read(1024*1024):
            count+=len(chunk)
            need(count<=maximum,"download exceeds bound")
            digest.update(chunk);f.write(chunk)
    result=digest.hexdigest()
    need(expected_size is None or count==expected_size,"download extent differs")
    need(expected_sha is None or result==expected_sha,"download digest differs")
    return count,result

def download_artifact(id_,token,path,size,digest):
    need(type(id_) is int and id_>0,"invalid artifact ID")
    # GitHub's authenticated endpoint redirects to a short-lived signed URL.
    # Do not forward the read-only token to the storage host.
    try:
        response=api(f"/actions/artifacts/{id_}/zip",token)
    except urllib.error.HTTPError as error:
        need(error.code in (301,302,303,307,308),"artifact download failed")
        location=error.headers.get("Location","")
        target=urllib.parse.urlsplit(location)
        need(target.scheme=="https" and target.hostname and not target.username and not target.password,
             "invalid artifact storage redirect")
        response=urllib.request.build_opener(NoRedirect).open(
            urllib.request.Request(location,headers={"User-Agent":"nodewerk-diagnostics"}),timeout=60)
    with response:
        return stream(response,path,min(size,MAX_ZIP),size,digest)

def acquire(args,token):
    identity=context()
    need(identity.get("profile")==batch.PROFILE and identity.get("pr_number",0)>0,"wrong diagnostic acquisition route")
    directory=args.archives.resolve();directory.mkdir(parents=True,exist_ok=False)
    for role,pin in batch.ARCHIVES.items():
        m=metadata(f"/actions/artifacts/{pin.artifact}",token)
        # Bind metadata and exact bytes with the existing historical verifier.
        path=directory/(role+".zip")
        download_artifact(pin.artifact,token,path,pin.size,pin.sha256)
        batch.verify_archive(pin,m,path)
        (directory/(role+".json")).write_text(json.dumps(m,sort_keys=True),encoding="utf-8")
    # The official CPython archive is pinned by independently verified bytes.
    with urllib.request.build_opener(NoRedirect).open(PYTHON_URL,timeout=60) as response:
        stream(response,args.python_zip,PYTHON_BYTES,PYTHON_BYTES,PYTHON_SHA)

def verify_zip(path,bundle,expected,manifest_entry=None):
    """Check actual uploaded bytes against the already independently verified closure."""
    need(manifest_entry is not None,"independent manifest pin required")
    members={**expected,"manifest.json":manifest_entry}
    seen=set();total=0
    with zipfile.ZipFile(path) as z:
        need(len(z.infolist())<=4096,"uploaded archive inventory exceeds bound")
        for info in z.infolist():
            name=info.orig_filename
            need(name==info.filename and "\\" not in name and not name.startswith("/") and
                 all(x not in ("",".","..") for x in name.split("/")) and name in members,
                 "unexpected uploaded member")
            need(name not in seen and not info.is_dir() and stat.S_IFMT(info.external_attr>>16) in (0,stat.S_IFREG)
                 and not (info.flag_bits&1),"nonordinary uploaded member")
            seen.add(name);total+=info.file_size
            expected_row=members[name]
            need(info.file_size==expected_row["bytes"] and total<=MAX_ZIP+1024**2,"uploaded expansion differs")
            digest=hashlib.sha256()
            with z.open(info) as r:
                count=0
                while data:=r.read(1024*1024):
                    count+=len(data);need(count<=info.file_size,"uploaded member exceeds extent")
                    digest.update(data)
            need(count==info.file_size and digest.hexdigest()==expected_row["sha256"],"uploaded member bytes differ")
        need(seen==set(members),"uploaded member inventory incomplete")

def verified_closure(bundle,receipt_path,pin,identity):
    raw=receipt_path.read_bytes()
    need(re.fullmatch(r"[0-9a-f]{64}",pin or "") and hashlib.sha256(raw).hexdigest()==pin,"independent receipt pin differs")
    r=json.loads(raw)
    need(r["role"]=="independently-verified-diagnostic-closure" and r["identity"]==identity,"independent receipt role/run differs")
    mraw=(bundle/"manifest.json").read_bytes()
    need(r["manifest"]=={"sha256":hashlib.sha256(mraw).hexdigest(),"bytes":len(mraw)},"verified manifest changed after replay")
    m=json.loads(mraw)
    need(m["identity"]==identity and m["files"]==r["files"]==inventory(bundle),"verified payload closure changed")
    return r

def prepublish(args):
    verified_closure(args.bundle.resolve(),args.closure,args.closure_sha256,context())
    print("NW191 independent closure unchanged before publication",flush=True)

def readback(args,token):
    identity=context()
    need(identity.get("profile")==batch.PROFILE and identity.get("pr_number",0)>0,"wrong diagnostic readback route")
    m=metadata(f"/actions/artifacts/{args.artifact}",token)
    digest=args.digest.removeprefix("sha256:")
    name=f"retained-pso-diagnostics-{identity['source_sha']}-attempt-{identity['run_attempt']}"
    need(re.fullmatch(r"[0-9a-f]{64}",digest) and m["id"]==args.artifact and m["name"]==name
         and m["digest"]=="sha256:"+digest and m["expired"] is False,"uploaded artifact identity differs")
    run=m["workflow_run"]
    need(run["id"]==int(identity["run_id"]) and run["head_sha"]==identity["source_sha"]
         and run["head_branch"]==identity["source_ref"].removeprefix("refs/heads/")
         and run["repository_id"]==batch.REPOSITORY_ID and run["head_repository_id"]==batch.REPOSITORY_ID,
         "uploaded artifact run/source differs")
    pr=metadata(f"/pulls/{identity['pr_number']}",token)
    need(pr["state"]=="open" and pr["head"]["sha"]==identity["source_sha"]
         and pr["head"]["repo"]["full_name"]==REPO and pr["base"]["ref"]=="main"
         and pr["base"]["sha"]==identity["base_sha"],"candidate changed during diagnostic delivery")
    bundle=args.bundle.resolve()
    closure=verified_closure(bundle,args.closure,args.closure_sha256,identity)
    download_artifact(args.artifact,token,args.download,m["size_in_bytes"],digest)
    verify_zip(args.download,bundle,closure["files"],closure["manifest"])
    result={"role":"verified-diagnostic-artifact-not-qualification","artifact":args.artifact,
            "sha256":digest,"run":identity["run_id"],"attempt":identity["run_attempt"],"source":identity["source_sha"],
            "manifest_sha256":closure["manifest"]["sha256"]}
    print(json.dumps(result,sort_keys=True),flush=True)
    with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a",encoding="utf-8") as f:
        f.write("### Verified retained PSO diagnostic artifact\n\n")
        f.write(f"[Download artifact {args.artifact}](https://github.com/{REPO}/actions/runs/{identity['run_id']}/artifacts/{args.artifact})\n\n")
        f.write("Exact published ZIP was read back and checked. This is diagnostic delivery, not physical PASS.\n\n")
        f.write("```json\n"+json.dumps(result,indent=2,sort_keys=True)+"\n```\n")

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("command",choices=("acquire","prepublish","readback"))
    parser.add_argument("--archives",type=Path)
    parser.add_argument("--python-zip",type=Path)
    parser.add_argument("--bundle",type=Path)
    parser.add_argument("--download",type=Path)
    parser.add_argument("--artifact",type=int)
    parser.add_argument("--digest")
    parser.add_argument("--closure",type=Path)
    parser.add_argument("--closure-sha256")
    args=parser.parse_args()
    if args.command=="prepublish":
        prepublish(args);return
    token=os.environ.pop("NW_DIAGNOSTIC_READ_TOKEN","")
    need(bool(token),"read-only artifact token missing")
    (acquire if args.command=="acquire" else readback)(args,token)
if __name__=="__main__":main()
