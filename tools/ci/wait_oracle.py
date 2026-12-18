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

PRODUCER={"cpu-oracle":"cpu-reference","capability-probe":"native-artifacts",
          "generated":"generated-artifacts","gpu":"native-artifacts","canonical":"windows-production",
          "release-template":"windows-production","local-capability-probe":"windows-production",
          "neutral-common-reader":"windows-native-raster-base"}
# The legacy workflow job ID is legacy-native-producer, but the provider
# displays its original windows-native-proofs name on historical plans.
LEGACY_PRODUCERS=dict.fromkeys(("capability-probe","generated","gpu"),"windows-native-proofs")
PREFIX={"cpu-oracle":"cpu-oracle","capability-probe":"capability-probe","generated":"nw01-runtime-smoke-inputs",
        "gpu":"nw11-executables","canonical":"canonical-proof",
        "release-template":"release-template","local-capability-probe":"local-capability-probe",
        "neutral-common-reader":"neutral-common-reader"}
def producers(role):
    names=(PRODUCER[role],)
    if role in LEGACY_PRODUCERS:names=(*names,LEGACY_PRODUCERS[role])
    return names

def can_wait(jobs,attempt,producer):
    names=(producer,) if isinstance(producer,str) else tuple(producer)
    active={"in_progress","queued","waiting","pending","requested"}
    live=[j for j in jobs if j["name"].split(" / ")[-1] in names and j.get("run_attempt")==attempt
          and j.get("status") in active]
    if len(live)==1:return
    if not live and attempt==1 and not any(j.get("run_attempt")==attempt and
            j["name"].split(" / ")[-1] in names for j in jobs):
        return  # only genuinely undiscovered owners get discovery grace
    raise ValueError(f"Current attempt has no active {'/'.join(names)} publishing the required artifact. Use Re-run all jobs, not Re-run failed jobs.")


def observe(role, jobs, attempt, plan, watches, seen, now):
    names=producers(role)
    # A skipped alternative layout can appear before the real producer. Use the
    # actual plan when available; absence of its key denotes legacy source.
    if role in LEGACY_PRODUCERS and "jobs" in plan:
        names=(PRODUCER[role],) if PRODUCER[role] in plan["jobs"] else (LEGACY_PRODUCERS[role],)
    rows=[j for j in jobs if j.get("run_attempt")==attempt and j["name"].split(" / ")[-1] in names]
    active=[j for j in rows if j.get("conclusion")!="skipped"]
    if len(active)>1:
        raise ValueError("ambiguous readiness owner")
    prior=seen.get(role)
    if not active:
        if prior or attempt!=1 or rows and len(names)==1:
            raise ValueError("required producer disappeared, skipped or missing; use Re-run all jobs")
        watches.setdefault(role, now+120)
        return
    owner=active[0]
    if prior and prior != owner["id"]:
        raise ValueError("required producer identity changed")
    if prior is None:
        watches.pop(role,None)
    seen[role]=owner["id"]
    if owner.get("status")=="completed":
        if owner.get("conclusion")!="success":
            raise ValueError("required producer failed/cancelled or skipped")
        watches.setdefault(role, now+90)
    elif owner.get("status") not in {"queued","waiting","pending","requested","in_progress"} or owner.get("conclusion") is not None:
        raise ValueError("required producer failed/cancelled or state is inconsistent")
    else:
        can_wait(active,attempt,names)

def marker(role,jobs,*,run_id,attempt,plan_id):
    """Positive admission needs the exact producer's successful step AND GitHub's archive receipt."""
    candidates=producers(role)
    owners=[j for j in jobs if j.get("run_id")==run_id and type(j.get("run_attempt")) is int
            and j["run_attempt"]==attempt>0 and j["name"].split(" / ")[-1] in candidates]
    if not owners:return None
    start=f"Ready {role} {plan_id} "
    attested=[]
    for owner in owners:
        if owner.get("conclusion") not in (None,"success","skipped"):
            raise ValueError(f"{owner['name']} failed/cancelled: refusing early runtime")
        markers=[s["name"][len(start):] for s in owner.get("steps",[]) if s["name"].startswith(start) and s.get("conclusion")=="success"]
        if markers:attested.append((owner,markers))
    if not attested:return None
    if len(attested)!=1:raise ValueError("ambiguous producer receipt")
    owner,markers=attested[0]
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

# Bound DNS, TLS, redirects and the complete (possibly slow) body, not
# merely each individual socket read. The worker performs one fixed GET;
# it cannot launch descendants. No credential appears in argv or output.
def _metadata_worker():
    import base64
    import sys
    from urllib.request import build_opener, HTTPRedirectHandler
    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self,*args):
            return None
    wire=sys.stdin.buffer.read(32769)
    if len(wire)>32768:
        raise ValueError("oversized metadata request")
    spec=json.loads(wire)
    if not re.fullmatch(r"https://api\.github\.com/repos/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/actions/(?:runs/[0-9]+/attempts/[0-9]+/jobs\?per_page=100&page=[0-9]+|artifacts/[0-9]+)",spec["url"]):
        raise ValueError("unexpected metadata endpoint")
    allowed={"authorization","accept","user-agent","if-none-match","cache-control"}
    if any(k.lower() not in allowed or not isinstance(v,str) or "\n" in v or "\r" in v
           for k,v in spec["headers"].items()):
        raise ValueError("unexpected metadata headers")
    request=Request(spec["url"],headers=spec["headers"])
    try:
        try:
            response=build_opener(NoRedirect()).open(request,timeout=spec["timeout"])
        except HTTPError as error:
            response=error
        with response:
            status=response.code
            # An error body is used only to classify transient rate errors.
            limit=16*1024*1024 if status==200 else 2048
            raw=response.read(limit+1)
            if status==200 and len(raw)>limit:raise ValueError("oversized metadata response")
            keep=("Date","Age","ETag","Retry-After","X-RateLimit-Remaining","X-RateLimit-Reset")
            record={"status":status,"headers":{k:response.headers[k] for k in keep if k in response.headers},
                    "body":base64.b64encode(raw[:limit]).decode("ascii")}
    except (URLError,TimeoutError,ConnectionError,IncompleteRead,OSError):
        record={"transport":"unavailable"}
    sys.stdout.write(json.dumps(record))


def _managed_exchange(command, wire, end):
    import subprocess
    # Reserve actual time to kill and reap even when a server trickles bytes.
    remaining=end-time.monotonic()
    if remaining<=0.05:raise ValueError("readiness deadline before metadata admission")
    retire=min(2.0,remaining/4)
    env={k:v for k,v in os.environ.items() if k not in
         {"GH_TOKEN","GITHUB_TOKEN","GITHUB_ENV","GITHUB_OUTPUT","ACTIONS_RUNTIME_TOKEN","ACTIONS_ID_TOKEN_REQUEST_TOKEN"}}
    process=subprocess.Popen(command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,env=env)
    try:
        data,_=process.communicate(wire,timeout=max(0.,end-retire-time.monotonic()))
    except BaseException as error:
        process.kill()
        try:
            process.communicate(timeout=max(0.,end-time.monotonic()))
        except subprocess.TimeoutExpired as stuck:
            raise ValueError("metadata worker retirement unconfirmed at readiness deadline") from stuck
        if isinstance(error,subprocess.TimeoutExpired):
            raise URLError("complete metadata exchange timed out") from error
        raise
    if time.monotonic()>=end:raise ValueError("readiness deadline before returning metadata")
    if process.returncode:raise ValueError("invalid or oversized provider metadata response")
    return data


def _bounded_open(request,timeout,end):
    import base64
    import io
    import sys
    from pathlib import Path
    wire=json.dumps({"url":request.full_url,"headers":dict(request.header_items()),"timeout":timeout}).encode()
    if len(wire)>32768:raise ValueError("oversized metadata request")
    raw=_managed_exchange([sys.executable,"-I",str(Path(__file__).resolve()),"--metadata-get"],
                          wire,min(end,time.monotonic()+timeout))
    record=json.loads(raw)
    if "transport" in record:raise URLError("provider metadata unavailable")
    body=io.BytesIO(base64.b64decode(record["body"],validate=True))
    body.headers=record["headers"]
    if record["status"]!=200:
        raise HTTPError(request.full_url,record["status"],"provider metadata",body.headers,body)
    return body


class Api:
    """Serial conditional GitHub reads, bounded by the job's total monotonic deadline."""
    def __init__(self,repo,token,end,*,provider_clock=False,hard_io=False):
        self.base=f"https://api.github.com/repos/{repo}"
        self.token=token;self.end=end;self.cached={}
        self.provider_clock=provider_clock;self.server_now=None;self.hard_io=hard_io or provider_clock
    def pause(self,seconds):
        if seconds>=self.end-time.monotonic():raise ValueError("GitHub API retry exceeds this readiness deadline; re-run all jobs when capacity returns")
        time.sleep(seconds)
    def remaining(self):
        seconds = self.end - time.monotonic()
        if seconds <= 0:
            raise ValueError("GitHub API readiness deadline reached")
        return seconds

    def get(self,path,*,allow_missing=False):
        etag,prior=self.cached.get(path,(None,None))
        url=self.base+path
        for failure in range(7):
            headers={"Authorization":"Bearer "+self.token,"Accept":"application/vnd.github+json","User-Agent":"nodewerk-ci-transfer"}
            if self.provider_clock:
                headers["Cache-Control"]="no-cache, no-store"
            elif etag:
                headers["If-None-Match"]=etag
            remaining = self.remaining()
            try:
                request=Request(url,headers=headers)
                timeout=min(20,remaining)
                with (_bounded_open(request,timeout,self.end) if self.hard_io else
                      urlopen(request,timeout=timeout)) as response:
                    if self.provider_clock:
                        h=response.headers
                        if h.get("Age","0")!="0" or h.get("Date") is None:
                            raise ValueError("missing or cached Actions provider clock")
                        stamp=parsedate_to_datetime(h["Date"])
                        if stamp.tzinfo is None or abs(stamp.timestamp()-time.time())>5:
                            raise ValueError("stale or future Actions provider clock")
                        self.server_now=max(self.server_now or 0,stamp.timestamp()+1)
                    body=json.load(response);tag=getattr(response,"headers",{}).get("ETag")
                self.remaining()
                if tag:self.cached[path]=(tag,body)
                else:self.cached.pop(path,None)
                return body
            except HTTPError as exc:
                if (exc.code == 304 and etag and not self.provider_clock) or (exc.code == 404 and allow_missing):
                    exc.close()
                    self.remaining()
                    return prior if exc.code == 304 else None
                with exc:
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
    def jobs(self, run, attempt):
        page_size = 100
        prefix = f"/actions/runs/{run}/attempts/{attempt}/jobs?per_page={page_size}&page="
        for delay in (2, 4, None):
            items, seen = [], set()
            total = None
            page = 1
            while True:
                data = self.get(f"{prefix}{page}")
                if (type(data) is not dict or type(data.get("total_count")) is not int or
                        data["total_count"] < 0 or type(data.get("jobs")) is not list):
                    raise ValueError("malformed Actions job inventory")
                rows = data["jobs"]
                ids = set()
                for job in rows:
                    if (type(job) is not dict or type(job.get("id")) is not int or
                            job["id"] <= 0 or type(job.get("name")) is not str):
                        raise ValueError("malformed job identity in Actions inventory")
                    if type(job.get("run_id")) is not int or job["run_id"] != run:
                        raise ValueError("foreign job in attempt listing")
                    if "run_attempt" in job and (type(job["run_attempt"]) is not int or job["run_attempt"] <= 0):
                        raise ValueError("malformed job run_attempt in Actions inventory")
                    ids.add(job["id"])
                if total is None:
                    total = data["total_count"]
                if (data["total_count"] != total or len(rows) != min(page_size, total - len(items)) or
                        len(ids) != len(rows) or seen.intersection(ids)):
                    break
                items.extend(rows)
                seen.update(ids)
                if len(items) == total:
                    return items
                page += 1
            if delay is None:
                raise ValueError("incomplete Actions job inventory after bounded fresh retries")
            # A later response must not revalidate pages from the discarded snapshot.
            for path in tuple(self.cached):
                if path.startswith(prefix):
                    del self.cached[path]
            self.pause(delay + random.uniform(0.2, 2.0))

def main():
    p=argparse.ArgumentParser();p.add_argument("roles",nargs="*",choices=None);roles=p.parse_args().roles or ["cpu-oracle"]
    if roles not in (["cpu-oracle"],["capability-probe"],["generated"],["gpu","canonical"],
                     ["canonical"],["release-template"],["local-capability-probe"],["neutral-common-reader"]):raise ValueError("unknown fixed handoff")
    plan=json.loads(os.environ["PLAN"]);repo=os.environ["GITHUB_REPOSITORY"];run_id=int(os.environ["GITHUB_RUN_ID"])
    attempt=int(os.environ["GITHUB_RUN_ATTEMPT"])
    runtime=roles in (["generated"],["gpu","canonical"])
    end=time.monotonic()+(2700 if runtime else 600)
    api=Api(repo,os.environ["GH_TOKEN"],end,hard_io=True)
    # Bound even the first inventory request; individual HTTP retries and sleeps
    # use Api.end, not a separate unbounded retry budget.
    watches={r:time.monotonic()+120 for r in roles} if attempt==1 else {}
    seen={};receipts={};artifacts={};unchanged=0;prev=None
    def clamp():
        api.end=min((end,*watches.values()))
        api.remaining()
    while time.monotonic()<end:
        clamp()
        jobs=api.jobs(run_id,attempt)
        clamp()
        if any(j.get("run_id")!=run_id for j in jobs):raise ValueError("foreign job in attempt listing")
        ready={};state=[]
        for role in roles:
            args={"run_id":run_id,"attempt":attempt,"plan_id":plan["id"]}
            observe(role,jobs,attempt,plan,watches,seen,time.monotonic())
            clamp()
            eligible=[j for j in jobs if j["id"]==seen.get(role)]
            attested=marker(role,eligible,**args)
            if role in receipts and receipts[role]!=attested:
                raise ValueError("attested readiness marker disappeared or changed")
            if attested:
                receipts[role]=attested
                identifier=attested[0]
                watches.setdefault(role,time.monotonic()+90)
                clamp()
                if identifier not in artifacts:
                    value=api.get("/actions/artifacts/"+identifier,allow_missing=True)
                    if value:artifacts[identifier]=value
                clamp()
                if identifier in artifacts:
                    found=authenticated(role,eligible,[artifacts[identifier]],**args)
                    if not found:raise ValueError("direct artifact response ID disagrees with producer receipt")
                    clamp()
                    ready[role]=found
                    watches.pop(role,None)
                    continue
            state.append((role,[(j.get("status"),[(s["name"],s.get("status")) for s in j.get("steps",[]) if s.get("status")=="in_progress"]) for j in eligible]))
        clamp()
        if len(ready)==len(roles):
            api.remaining()
            with open(os.environ["GITHUB_OUTPUT"],"a") as f:
                for role,row in ready.items():
                    for k,v in row.items():print(f"{role}_{k}={v}" if runtime else f"{k}={v}",file=f)
            return
        unchanged=min(unchanged+1,3) if state==prev else 0
        prev=state
        # One conditional job-list request per poll, no archive listing.
        # Fetch an exact artifact ID only once its originating step has attested it.
        delay=min(60 if runtime else 35,(25 if runtime else 12)*1.4**unchanged)+random.uniform(0.,3.)
        # Wait to the actual bound, rather than cutting a 90s grace short at
        # the previous polling interval. The next iteration rejects exhaustion.
        time.sleep(min(delay,api.remaining()))
    raise ValueError(f"current-attempt {roles} not published before deadline; use Re-run all jobs")
def historical_production():
    """Workflow-owned old-layout barrier; then the old source oracle runs."""
    run=int(os.environ["GITHUB_RUN_ID"]);attempt=int(os.environ["GITHUB_RUN_ATTEMPT"])
    plan=json.loads(os.environ["PLAN"])
    if "native-artifacts" in plan["jobs"] or not plan["jobs"].get("gpu-ready"):
        raise ValueError("historical producer gate requires the selected old layout")
    end=time.monotonic()+2700
    discovery=time.monotonic()+120
    api=Api(os.environ["GITHUB_REPOSITORY"],os.environ["GH_TOKEN"],end,hard_io=True)
    identity=None
    while True:
        api.end=end if identity else min(end,discovery)
        jobs=api.jobs(run,attempt)
        api.remaining()
        owners=[j for j in jobs if j["name"].split(" / ")[-1]=="windows-production"
                and j.get("run_attempt")==attempt]
        if not owners and not identity and attempt==1:
            time.sleep(min(10,api.remaining()))
            continue
        if len(owners)!=1:raise ValueError("missing or ambiguous historical production owner")
        job=owners[0]
        if job.get("head_sha")!=os.environ["GITHUB_SHA"] or identity not in (None,job["id"]):
            raise ValueError("foreign historical production owner")
        identity=job["id"];api.end=end
        if job.get("status")=="completed" and job.get("conclusion")=="success":
            api.remaining()
            return
        if job.get("conclusion") is not None:raise ValueError("unsuccessful historical production owner")
        can_wait(owners,attempt,"windows-production")
        time.sleep(min(25,api.remaining()))


if __name__=="__main__":
    import sys
    if sys.argv[1:]==["--metadata-get"]:_metadata_worker()
    elif sys.argv[1:]==["--historical-production"]:historical_production()
    else:main()
