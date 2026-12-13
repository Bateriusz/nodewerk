"""Rendezvous at a concrete consumer; never use an artifact from another attempt."""
import argparse
import json
import os
import re
import time
import random
from email.utils import parsedate_to_datetime
from http.client import IncompleteRead
from urllib.error import HTTPError,URLError
from urllib.request import Request,urlopen

PRODUCER={"cpu-oracle":"cpu-reference","capability-probe":"windows-native-proofs",
          "generated":"windows-native-proofs","gpu":"windows-native-proofs","canonical":"windows-production",
          "release-template":"windows-production","local-capability-probe":"windows-production",
          "neutral-common-reader":"windows-native-raster-base"}
PREFIX={"cpu-oracle":"cpu-oracle","capability-probe":"capability-probe","generated":"nw01-runtime-smoke-inputs",
        "gpu":"nw11-executables","canonical":"canonical-proof",
        "release-template":"release-template","local-capability-probe":"local-capability-probe",
        "neutral-common-reader":"neutral-common-reader"}
def can_wait(jobs,attempt,producer):
    live=[j for j in jobs if j["name"].split(" / ")[-1]==producer and j.get("run_attempt")==attempt]
    if len(live)==1 and live[0].get("status") in ("in_progress","queued","waiting","pending","requested"):return
    if not live and attempt==1:return  # initial scheduler enumeration can be eventually consistent
    raise ValueError(f"Current attempt has no active {producer} publishing the required artifact. Use Re-run all jobs, not Re-run failed jobs.")

def marker(role,jobs,*,run_id,attempt,plan_id):
    """Positive admission needs the exact producer's successful step AND GitHub's archive receipt."""
    producer=PRODUCER[role]
    owners=[j for j in jobs if j.get("run_id")==run_id and j.get("run_attempt")==attempt and j["name"].split(" / ")[-1]==producer]
    if len(owners)>1:raise ValueError("duplicate producer in attempt")
    if not owners:return None
    owner=owners[0]
    if owner.get("conclusion") not in (None,"success"):
        raise ValueError(f"{producer} failed/cancelled: refusing early runtime")
    start=f"Ready {role} {plan_id} "
    markers=[s["name"][len(start):] for s in owner.get("steps",[]) if s["name"].startswith(start) and s.get("conclusion")=="success"]
    if not markers:return None
    if len(markers)!=1:raise ValueError("ambiguous producer receipt")
    match=re.fullmatch(r"([1-9][0-9]*) ([0-9a-f]{64})",markers[0])
    if not match:raise ValueError("invalid producer artifact ID/digest receipt")
    return match.groups()

def authenticated(role,jobs,artifacts,*,run_id,attempt,plan_id):
    attested=marker(role,jobs,run_id=run_id,attempt=attempt,plan_id=plan_id)
    if not attested:return None
    identifier,digest=attested
    name=f"{PREFIX[role]}-{attempt}-{plan_id}-{digest}"
    candidates=[a for a in artifacts if str(a["id"])==identifier]
    if not candidates:return None  # API may lag briefly after finalization
    if (len(candidates)!=1 or candidates[0].get("name")!=name or candidates[0].get("expired") is not False
            or candidates[0].get("workflow_run",{}).get("id")!=run_id
            or not re.fullmatch("sha256:[0-9a-f]{64}",candidates[0].get("digest",""))):
        raise ValueError("stale/foreign artifact does not equal authenticated upload receipt")
    return {"id":identifier,"name":name,"digest":digest}

class Api:
    """Serial conditional GitHub reads, bounded by the job's total monotonic deadline."""
    def __init__(self,repo,token,end):
        self.base=f"https://api.github.com/repos/{repo}"
        self.token=token;self.end=end;self.cached={}
    def pause(self,seconds):
        if seconds>=self.end-time.monotonic():raise ValueError("GitHub API retry exceeds this readiness deadline; re-run all jobs when capacity returns")
        time.sleep(seconds)
    def get(self,path,*,allow_missing=False):
        etag,prior=self.cached.get(path,(None,None))
        url=self.base+path
        for failure in range(7):
            headers={"Authorization":"Bearer "+self.token,"Accept":"application/vnd.github+json","User-Agent":"nodewerk-ci-transfer"}
            if etag:headers["If-None-Match"]=etag
            remaining=self.end-time.monotonic()
            if remaining<=0:raise ValueError("GitHub API readiness deadline reached")
            try:
                with urlopen(Request(url,headers=headers),timeout=min(20,remaining)) as response:
                    body=json.load(response);tag=getattr(response,"headers",{}).get("ETag")
                    if tag:self.cached[path]=(tag,body)
                    else:self.cached.pop(path,None)
                    return body
            except HTTPError as exc:
                with exc:
                    if exc.code==304 and etag:return prior
                    if exc.code==404 and allow_missing:return None
                    h=exc.headers;msg=exc.read(2048).decode(errors="replace").lower()
                limited=exc.code==429 or (exc.code==403 and (h.get("Retry-After") is not None or h.get("X-RateLimit-Remaining")=="0" or "rate limit" in msg))
                if not limited and exc.code not in (408,500,502,503,504):raise
                delay=min(60.,2.**failure)
                retry=h.get("Retry-After")
                if retry:
                    try:delay=max(delay,float(retry))
                    except ValueError:
                        try:delay=max(delay,parsedate_to_datetime(retry).timestamp()-time.time())
                        except (TypeError,ValueError,OverflowError):retry=None
                if h.get("X-RateLimit-Remaining")=="0" and h.get("X-RateLimit-Reset"):
                    try:delay=max(delay,float(h["X-RateLimit-Reset"])-time.time()+1)
                    except (TypeError,ValueError):delay=max(delay,60.)
                elif limited and not retry:
                    delay=max(delay,60*2**failure)
            except (URLError,TimeoutError,ConnectionError,IncompleteRead):
                delay=min(60.,2.**failure)
            if failure==6:raise ValueError("GitHub Actions API temporarily unavailable after bounded retries")
            self.pause(delay+random.uniform(0.2,2.0))
    def jobs(self,run,attempt):
        items=[];page=1
        while True:
            data=self.get(f"/actions/runs/{run}/attempts/{attempt}/jobs?per_page=100&page={page}")
            items.extend(data["jobs"])
            if len(items)>=data["total_count"]:return items
            if not data["jobs"]:raise ValueError("incomplete Actions job inventory")
            page+=1

def main():
    p=argparse.ArgumentParser();p.add_argument("roles",nargs="*",choices=None);roles=p.parse_args().roles or ["cpu-oracle"]
    if roles not in (["cpu-oracle"],["capability-probe"],["generated"],["gpu","canonical"],
                     ["canonical"],["release-template"],["local-capability-probe"],["neutral-common-reader"]):raise ValueError("unknown fixed handoff")
    plan=json.loads(os.environ["PLAN"]);repo=os.environ["GITHUB_REPOSITORY"];run_id=int(os.environ["GITHUB_RUN_ID"])
    attempt=int(os.environ["GITHUB_RUN_ATTEMPT"])
    runtime=roles in (["generated"],["gpu","canonical"])
    end=time.monotonic()+(2700 if runtime else 600)
    api=Api(repo,os.environ["GH_TOKEN"],end)
    missing_since={};artifacts={};unchanged=0;prev=None
    while time.monotonic()<end:
        jobs=api.jobs(run_id,attempt)
        if any(j.get("run_id")!=run_id for j in jobs):raise ValueError("foreign job in attempt listing")
        ready={};state=[]
        for role in roles:
            args={"run_id":run_id,"attempt":attempt,"plan_id":plan["id"]}
            attested=marker(role,jobs,**args)
            if attested:
                identifier=attested[0]
                if identifier not in artifacts:
                    value=api.get("/actions/artifacts/"+identifier,allow_missing=True)
                    if value:artifacts[identifier]=value
                if identifier in artifacts:
                    found=authenticated(role,jobs,[artifacts[identifier]],**args)
                    if not found:raise ValueError("direct artifact response ID disagrees with producer receipt")
                    ready[role]=found;continue
            producer=PRODUCER[role]
            live=[j for j in jobs if j.get("run_attempt")==attempt and j["name"].split(" / ")[-1]==producer]
            state.append((role,[(j.get("status"),[(s["name"],s.get("status")) for s in j.get("steps",[]) if s.get("status")=="in_progress"]) for j in live]))
            if not live and attempt==1 and time.monotonic()-missing_since.setdefault(role+"/schedule",time.monotonic())>120:
                raise ValueError("required initial producer never appeared in the attempt")
            if len(live)==1 and live[0].get("conclusion")=="success":
                if time.monotonic()-missing_since.setdefault(role,time.monotonic())<90:continue
            can_wait(jobs,attempt,producer)
        if len(ready)==len(roles):
            with open(os.environ["GITHUB_OUTPUT"],"a") as f:
                for role,row in ready.items():
                    for k,v in row.items():print(f"{role}_{k}={v}" if runtime else f"{k}={v}",file=f)
            return
        unchanged=min(unchanged+1,3) if state==prev else 0
        prev=state
        # One conditional job-list request per poll, no archive listing.
        # Fetch an exact artifact ID only once its originating step has attested it.
        api.pause(min(60 if runtime else 35,(25 if runtime else 12)*1.4**unchanged)+random.uniform(0.,3.))
    raise ValueError(f"current-attempt {roles} not published before deadline; use Re-run all jobs")
if __name__=="__main__":main()
