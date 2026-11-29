"""Summarize a complete, attempt-specific GitHub run/jobs API export (not an estimate)."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re

def moment(s):
    dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("timestamps must have a time zone")
    return dt.astimezone(timezone.utc)

def duration(a,b):
    n=(moment(b)-moment(a)).total_seconds()
    if n<0:
        raise ValueError("negative duration")
    return n

def measure(run, listing):
    jobs=listing["jobs"]
    if (run.get("status")!="completed" or run.get("conclusion")!="success" or
        not re.fullmatch("[a-f0-9]{40}",run["head_sha"]) or type(run.get("run_attempt")) is not int or
        run["run_attempt"]<1 or type(listing.get("total_count")) is not int or
        len(jobs)!=listing["total_count"] or not jobs or len({j["id"] for j in jobs})!=len(jobs)):
        raise ValueError("unsuccessful run or incomplete/duplicated jobs (combine all API pages)")
    if any(j.get("run_id")!=run["id"] or j.get("run_attempt")!=run["run_attempt"]
           or j.get("head_sha")!=run["head_sha"] or j.get("status")!="completed"
           or j.get("conclusion") not in ("success","skipped") for j in jobs):
        raise ValueError("foreign run/attempt/head or unqualified job")
    # created_at is the original creation on retries, not the second attempt's start.
    start=run["created_at"] if run["run_attempt"]==1 else run["run_started_at"]
    rows=[]
    for j in jobs:
        if j["conclusion"]=="skipped":continue
        steps=[]
        for s in j["steps"]:
            if s.get("conclusion")=="skipped":continue
            if s.get("conclusion")!="success" or not s.get("started_at") or not s.get("completed_at"):
                raise ValueError("incomplete/failed executed stage")
            steps.append({"name":s["name"],"seconds":duration(s["started_at"],s["completed_at"])})
        rows.append({"id":j["id"],"name":j["name"],"url":j["html_url"],"runner_labels":j.get("labels",[]),
                     "started":j["started_at"],"finished":j["completed_at"],"seconds":duration(j["started_at"],j["completed_at"]),"stages":steps})
    if not rows:raise ValueError("no executed jobs")
    first=min(rows,key=lambda r:moment(r["started"]))["started"]
    end=max(rows,key=lambda r:moment(r["finished"]))["finished"]
    identity={}
    if run.get("path")==".github/workflows/ci.yml" and run.get("name")=="Continuous Integration":
        anchors=[match.groups() for j in rows if j["name"]=="ci-verdict" for s in j["stages"]
                 if (match:=re.fullmatch(r"Qualified ([a-f0-9]{40}) tree ([a-f0-9]{40})",s["name"]))]
        if len(anchors)!=1:raise ValueError("missing unique verified tested checkout and tree from successful verdict")
        identity=dict(zip(("tested_source","tested_tree"),anchors[0]))
    return {**identity,"run":run["html_url"],"head":run["head_sha"],"attempt":run["run_attempt"],"jobs":rows,
            "skipped_jobs":sorted(j["name"] for j in jobs if j["conclusion"]=="skipped"),
            "first_job_queue_seconds":duration(start,first),"elapsed_seconds":duration(start,end),
            "longest_job_seconds":max(j["seconds"] for j in rows),"runner_minutes":round(sum(j["seconds"] for j in rows)/60,2)}

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--run",type=Path,required=True);p.add_argument("--jobs",type=Path,required=True);a=p.parse_args()
    print(json.dumps(measure(json.loads(a.run.read_text()),json.loads(a.jobs.read_text())),indent=2))
