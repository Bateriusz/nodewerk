"""Summarize observed Actions jobs. Inputs are immutable run/jobs API JSON; never extrapolate."""
import argparse
import json
from datetime import datetime
from pathlib import Path

def seconds(a,b):return (datetime.fromisoformat(b.replace("Z","+00:00"))-datetime.fromisoformat(a.replace("Z","+00:00"))).total_seconds()
def measure(run,jobs):
    if run.get("conclusion")!="success" or not jobs or any(j["run_id"]!=run["id"] for j in jobs):raise ValueError("unqualified or foreign run")
    jobs=[j for j in jobs if j["conclusion"]!="skipped"]
    if not jobs or any(j["conclusion"]!="success" for j in jobs):raise ValueError("incomplete job coverage")
    rows=[{"name":j["name"],"url":j["html_url"],"started":j["started_at"],"finished":j["completed_at"],
        "seconds":seconds(j["started_at"],j["completed_at"]),"stages":[{"name":s["name"],"seconds":seconds(s["started_at"],s["completed_at"])} for s in j["steps"] if s.get("started_at") and s.get("completed_at")]} for j in jobs]
    return {"run":run["html_url"],"head":run["head_sha"],"attempt":run["run_attempt"],"jobs":rows,
        "first_job_queue_seconds":seconds(run["created_at"],min(j["started_at"] for j in jobs)),
        "elapsed_seconds":seconds(run["created_at"],max(j["completed_at"] for j in jobs)),
        "runner_minutes":round(sum(j["seconds"] for j in rows)/60,2)}
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--run",type=Path,required=True);p.add_argument("--jobs",type=Path,required=True);a=p.parse_args()
    print(json.dumps(measure(json.loads(a.run.read_text()),json.loads(a.jobs.read_text())["jobs"]),indent=2))
