"""Promote no code: trusted default-branch dispatch verifies the exact existing Actions ZIP(s).

The GitHub API, not a status file inside a contributor archive, anchors the run,
checkout, attempt, artifact ID and SHA-256. No untrusted Git, Python, ZIP member
or self-hosted hardware is executed here. Large handoffs are hashed as streams.
"""
import argparse
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.parse import urlparse
BASE="https://api.github.com"
class NoCredentialRedirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        if urlparse(newurl).scheme!="https": raise ValueError("insecure redirect")
        out=super().redirect_request(req,fp,code,msg,headers,newurl)
        if out and urlparse(req.full_url).netloc!=urlparse(newurl).netloc:out.remove_header("Authorization")
        return out
def names(profile,sha):
    return {"production":["current-production-"+sha],"film-small":["nw13-film-physical-"+sha],
        "film-inspection":["nw13-film-inspection-physical-"+sha],"film-native":["nw14-film-native-physical-"+sha],
        "compact":["nw10-clean-system-transfer",*["nw10-correctness-transfer-"+x for x in ("ada","ada-packed","blackwell","blackwell-packed")]],
        "gpu":["nw11-validation-"+kind+"-"+slug+"-"+sha for kind in ("bundle","trust") for slug in ("mesh","ray-query")],
        "work-graphs":["nw13-work-graph-physical-"+sha,"work-graph-trust-"+sha],"audio":["audio-physical-inputs-"+sha],
        "examples":["nw09-examples-"+sha],"clean-system":["nw01-clean-system-deploy-"+sha]}[profile]
def time(s):return datetime.fromisoformat(s.replace("Z","+00:00"))
def qualify(repo,run,jobs,commit,source,profile):
    if (not re.fullmatch(r"[0-9a-f]{40}",source) or commit.get("sha")!=source or not re.fullmatch("[0-9a-f]{40}",commit["tree"]["sha"])
            or run["repository"]["full_name"]!=repo or run.get("head_repository",{}).get("full_name")!=repo or run["conclusion"]!="success"):
        raise ValueError("unqualified revision, source repository or failed run")
    if not jobs or any(j.get("run_id")!=run["id"] or j.get("run_attempt")!=run["run_attempt"] for j in jobs):
        raise ValueError("wrong attempt or incomplete jobs")
    steps=lambda j:{s["name"] for s in j.get("steps",[]) if s.get("conclusion")=="success"}
    if profile=="clean-system":
        if not (run["head_sha"]==source and run["head_branch"]=="main"
                and (run["path"],run["event"]) in {(".github/workflows/hardware-validation.yml","workflow_dispatch"),
                    (".github/workflows/ci.yml","workflow_dispatch"),(".github/workflows/ci.yml","push")}
                and any(j["name"]=="Physical Windows 11 x64 GPU Evidence & CleanSystem Package" and j["conclusion"]=="success"
                    and {"Run NW-01 Full physical-evidence validation","Upload NW-01 clean-system deployment","Enforce verified Full baseline"}<=steps(j) for j in jobs)):
            raise ValueError("CleanSystem needs the existing exact trusted physical Full run; delivery cannot start a physical campaign")
    else:
        prs=run.get("pull_requests",[])
        if (run["path"]!=".github/workflows/ci.yml" or run["event"]!="pull_request" or len(prs)!=1
                or prs[0]["base"]["ref"]!="main" or prs[0]["head"]["sha"]!=run["head_sha"]
                or [p["sha"] for p in commit.get("parents",[])]!=[prs[0]["base"]["sha"],run["head_sha"]]
                or not any(j["name"]=="ci-verdict" and j["conclusion"]=="success" and f"Qualified {source} tree {commit['tree']['sha']}" in steps(j) for j in jobs)):
            raise ValueError("source must be the verified PR synthetic merge SHA of a successful current-attempt ci-verdict")
    return commit["tree"]["sha"]
def main():
    p=argparse.ArgumentParser();p.add_argument("--source",required=True);p.add_argument("--profile",required=True);p.add_argument("--run",required=True,type=int);a=p.parse_args()
    if not re.fullmatch("[0-9a-f]{40}",a.source):raise ValueError("full tested revision required")
    if a.run<1:raise ValueError("supply a successful exact source run ID; no physical job will be started")
    repo=os.environ["GITHUB_REPOSITORY"];token=os.environ["GH_TOKEN"];opener=build_opener(NoCredentialRedirect)
    def open_api(path):
        return opener.open(Request(BASE+"/repos/"+repo+path,headers={"Authorization":"Bearer "+token,"Accept":"application/vnd.github+json","User-Agent":"nodewerk-ci-delivery"}),timeout=120)
    def get(path):
        with open_api(path) as f:return json.load(f)
    def all_items(path,key):
        items=[];n=1
        while True:
            d=get(path+f"?per_page=100&page={n}");items.extend(d[key]);n+=1
            if len(items)>=d["total_count"]:break
            if not d[key]:raise ValueError("truncated GitHub API listing")
        return items
    run=get(f"/actions/runs/{a.run}");at=run["run_attempt"]
    jobs=all_items(f"/actions/runs/{a.run}/attempts/{at}/jobs","jobs")
    commit=get("/git/commits/"+a.source)
    tree=qualify(repo,run,jobs,commit,a.source,a.profile)
    items=all_items(f"/actions/runs/{a.run}/artifacts","artifacts");records=[]
    for name in names(a.profile,a.source):
        matching=[i for i in items if i["name"]==name and not i["expired"] and time(i["created_at"])>=time(run["run_started_at"])]
        if len(matching)!=1:raise ValueError(f"missing unique current-attempt artifact {name}; use a reviewed PR's deliver label or its original qualified artifact")
        x=matching[0]; h=hashlib.sha256()
        if x.get("workflow_run",{}).get("id")!=a.run or not re.fullmatch("sha256:[0-9a-f]{64}",x.get("digest","")):raise ValueError("missing independent GitHub receipt")
        with open_api(f"/actions/artifacts/{int(x['id'])}/zip") as f:
            for chunk in iter(lambda:f.read(1024*1024),b""):h.update(chunk)
        if "sha256:"+h.hexdigest()!=x["digest"]:raise ValueError("downloaded archive differs from API digest")
        records.append({"name":name,"id":x["id"],"sha256":h.hexdigest(),"url":f"https://github.com/{repo}/actions/runs/{a.run}/artifacts/{x['id']}"})
    receipt={"source":a.source,"tree":tree,"profile":a.profile,"run":a.run,"attempt":at,"physical_execution":"not_triggered","artifacts":records}
    Path("delivery-receipt.json").write_text(json.dumps(receipt,indent=2)+"\n")
    with open(os.environ["GITHUB_STEP_SUMMARY"],"a") as f:
        for x in records:print(f"- [{x['name']}]({x['url']}): `{x['sha256']}`",file=f)
if __name__=="__main__":main()
