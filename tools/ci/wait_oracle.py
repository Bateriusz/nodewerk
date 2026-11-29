"""Rendezvous at a concrete consumer; never use an artifact from another attempt."""
import argparse
import json
import os
import re
import time
from urllib.request import Request,urlopen

PRODUCER={"cpu-oracle":"cpu-reference","capability-probe":"windows-native-proofs"}
def choose(items,prefix,run_id):
    matching=[a for a in items if a["name"].startswith(prefix) and not a["expired"]]
    if not matching:return None
    if len(matching)!=1:raise ValueError("ambiguous current-attempt payload")
    a=matching[0];digest=a["name"].removeprefix(prefix)
    if a.get("workflow_run",{}).get("id")!=run_id or not re.fullmatch("[0-9a-f]{64}",digest):
        raise ValueError("wrong payload run/digest")
    return a["name"],digest

def can_wait(jobs,attempt,producer):
    live=[j for j in jobs if j["name"].split(" / ")[-1]==producer and j.get("run_attempt")==attempt]
    if len(live)==1 and live[0].get("status") in ("in_progress","queued","waiting","pending","requested"):return
    if not live and attempt==1:return  # initial scheduler enumeration can be eventually consistent
    raise ValueError(f"Current attempt has no active {producer} publishing the required artifact. Use Re-run all jobs, not Re-run failed jobs.")

def main():
    p=argparse.ArgumentParser();p.add_argument("role",choices=PRODUCER,nargs="?",default="cpu-oracle");role=p.parse_args().role
    plan=json.loads(os.environ["PLAN"]);repo=os.environ["GITHUB_REPOSITORY"];run_id=int(os.environ["GITHUB_RUN_ID"])
    attempt=int(os.environ["GITHUB_RUN_ATTEMPT"]);prefix=f"{role}-{attempt}-{plan['id']}-"
    base=f"https://api.github.com/repos/{repo}/actions/runs/{run_id}"
    def listing(path,key):
        items=[];page=1
        while True:
            req=Request(base+path+f"?per_page=100&page={page}",headers={"Authorization":"Bearer "+os.environ["GH_TOKEN"],"Accept":"application/vnd.github+json","User-Agent":"nodewerk-ci-transfer"})
            with urlopen(req,timeout=20) as response:d=json.load(response)
            items.extend(d[key])
            if len(items)>=d["total_count"]:return items
            if not d[key]:raise ValueError("incomplete Actions inventory")
            page+=1
    end=time.monotonic()+600
    while time.monotonic()<end:
        result=choose(listing("/artifacts","artifacts"),prefix,run_id)
        if result:
            with open(os.environ["GITHUB_OUTPUT"],"a") as f:print(f"name={result[0]}\ndigest={result[1]}",file=f)
            return
        can_wait(listing(f"/attempts/{attempt}/jobs","jobs"),attempt,PRODUCER[role])
        time.sleep(10)
    raise ValueError(f"current-attempt {role} was not available within 10m; use Re-run all jobs")
if __name__=="__main__":main()
