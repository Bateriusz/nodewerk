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

READINESS = {
    # GPU starts only after both immutable inputs are admitted.
    "gpu": ("gpu-runtime", {"gpu": ("native-artifacts", "windows-native-proofs"), "canonical": ("windows-production",)}),
    "generated": ("generated-runtime", {"generated": ("generated-artifacts", "windows-native-proofs")}),
}


def readiness_timeline(executed):
    """Report actual scheduling lag, not setup or download duration."""
    reports = {}
    marker_plans = set()
    # Select one layout from executed provider jobs, never from whichever
    # Ready markers happen to survive. A successful markerless split owner
    # must not let a legacy receipt substitute for its missing evidence.
    split = any(names[0] in executed
                for _, required in READINESS.values() for names in required.values()
                if len(names) == 2)
    for family, (consumer, required) in READINESS.items():
        if consumer not in executed:
            continue
        target = executed[consumer]
        roles = {}
        for role, names in required.items():
            pattern = rf"Ready {role} ([a-f0-9]{{64}}) [1-9][0-9]* [a-f0-9]{{64}}"
            markers = []
            for name in names:
                for step in executed.get(name, {}).get("steps", []):
                    if step.get("conclusion") == "success" and step["name"].startswith(f"Ready {role} "):
                        match = re.fullmatch(pattern, step["name"])
                        if not match:
                            raise ValueError(f"malformed readiness marker for {role}")
                        markers.append((name, step, match[1]))
            if len(markers) != 1:
                raise ValueError(f"missing unique successful readiness marker for {role}")
            name, step, plan = markers[0]
            producer = executed[name]
            expected = names[0] if split else names[-1]
            if name != expected:
                raise ValueError(f"mixed readiness producer layouts: {role} marker on {name}; expected {expected}")
            marker_plans.add(plan)
            if len(marker_plans) != 1:
                raise ValueError("readiness markers belong to different plans")
            try:
                completed = step["completed_at"]
                duration(producer["started_at"], completed)
                duration(completed, producer["completed_at"])
                roles[role] = {
                    "producer": name,
                    "marker_finished": completed,
                    "producer_finished": producer["completed_at"],
                    "marker_to_consumer_start_seconds": duration(completed, target["started_at"]),
                    "producer_end_minus_consumer_start_seconds": (
                        moment(producer["completed_at"]) - moment(target["started_at"])
                    ).total_seconds(),
                }
            except (TypeError, ValueError) as exc:
                raise ValueError(f"invalid readiness timeline for {role}") from exc
        last = max((x["marker_finished"] for x in roles.values()), key=moment)
        reports[family] = {
            "consumer": consumer, "consumer_started": target["started_at"],
            "consumer_finished": target["completed_at"],
            "last_marker_to_consumer_start_seconds": duration(last, target["started_at"]),
            "required_roles": roles,
        }
    return reports


def measure(run, listing):
    jobs=listing["jobs"]
    if (run.get("status")!="completed" or run.get("conclusion")!="success" or
        not re.fullmatch("[a-f0-9]{40}",run["head_sha"]) or type(run.get("run_attempt")) is not int or
        run["run_attempt"]<1 or type(listing.get("total_count")) is not int or
        len(jobs)!=listing["total_count"] or not jobs or len({j["id"] for j in jobs})!=len(jobs)):
        raise ValueError("unsuccessful run or incomplete/duplicated jobs (combine all API pages)")
    if any(type(j.get("run_attempt")) is not int or j.get("run_id")!=run["id"] or j.get("run_attempt")!=run["run_attempt"]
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
    executed = {job["name"]: job for job in jobs if job["conclusion"] == "success"}
    if identity and len(executed) != sum(j["conclusion"] == "success" for j in jobs):
        raise ValueError("duplicate successful CI job display name")
    readiness = readiness_timeline(executed) if identity else {}
    return {**identity,"run":run["html_url"],"run_id":run["id"],"trigger":run.get("event"),
            "head":run["head_sha"],"attempt":run["run_attempt"],"jobs":rows,"readiness":readiness,
            "skipped_jobs":sorted(j["name"] for j in jobs if j["conclusion"]=="skipped"),
            "first_job_queue_seconds":duration(start,first),"elapsed_seconds":duration(start,end),
            "longest_job_seconds":max(j["seconds"] for j in rows),"runner_minutes":round(sum(j["seconds"] for j in rows)/60,2)}

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--run",type=Path,required=True);p.add_argument("--jobs",type=Path,required=True);a=p.parse_args()
    print(json.dumps(measure(json.loads(a.run.read_text()),json.loads(a.jobs.read_text())),indent=2))
