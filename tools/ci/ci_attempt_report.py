"""Report actual attempt timing through ci-verdict without changing the product gate."""
import argparse
import json
import os
from pathlib import Path
import time

from benchmark import moment, duration
from wait_oracle import Api
import product_plan as pp


def report(plan, run, jobs, attempt):
    if (run["run_attempt"] != attempt or len({j["id"] for j in jobs}) != len(jobs)
            or any(j["run_id"] != run["id"] or j["run_attempt"] != attempt for j in jobs)):
        raise ValueError("foreign, stale or duplicate attempt job inventory")
    rows = []
    skipped = []
    for job in jobs:
        name = job["name"]
        if name.split(" / ")[-1] in ("ci-performance", "candidate-delivery-receipt"):
            continue
        if job["status"] != "completed":
            raise ValueError("upstream job timing not finalized: " + name)
        if job["conclusion"] == "skipped":
            skipped.append(name)
            continue
        if not job["started_at"] or not job["completed_at"]:
            raise ValueError("missing executed job timestamps")
        stages = [{"name": s["name"], "seconds": duration(s["started_at"], s["completed_at"]),
                   "conclusion": s["conclusion"]} for s in job.get("steps", [])
                  if s.get("conclusion") != "skipped" and s.get("started_at") and s.get("completed_at")]
        rows.append({"name": name, "conclusion": job["conclusion"],
                     "started": job["started_at"], "finished": job["completed_at"],
                     "seconds": duration(job["started_at"], job["completed_at"]),
                     "runner_labels": job.get("labels", []), "stages": stages})
    verdicts = [r for r in rows if r["name"].split(" / ")[-1] == "ci-verdict"]
    if len(verdicts) != 1:
        raise ValueError("no unique completed ci-verdict")
    verdict = verdicts[0]
    preceding = [r for r in rows if r != verdict]
    first = min(rows, key=lambda r: moment(r["started"]))
    last = max(preceding, key=lambda r: moment(r["finished"]))
    start = run["created_at"] if attempt == 1 else run["run_started_at"]
    return {"source": plan["revision"], "tree": plan["tree"], "plan": plan["id"], "run": run["id"],
            "attempt": attempt, "verdict": verdict["conclusion"], "jobs": rows, "skipped": skipped,
            "elapsed_to_verdict_seconds": duration(start, verdict["finished"]),
            "initial_queue_seconds": duration(start, first["started"]),
            "runner_minutes": sum(r["seconds"] for r in rows) / 60,
            "last_upstream_job": last["name"],
            "last_upstream_to_verdict_seconds": duration(last["finished"], verdict["started"]),
            "longest_jobs": sorted(rows, key=lambda r: r["seconds"], reverse=True)[:5]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    plan = json.loads(os.environ["PLAN"])
    pp.check(plan)
    run_id = int(os.environ["GITHUB_RUN_ID"])
    attempt = int(os.environ["GITHUB_RUN_ATTEMPT"])
    api = Api(os.environ["GITHUB_REPOSITORY"], os.environ["GH_TOKEN"], time.monotonic() + 60)
    run = api.get(f"/actions/runs/{run_id}/attempts/{attempt}")
    result = report(plan, run, api.jobs(run_id, attempt), attempt)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
        print("## CI performance (observed, through verdict)", file=f)
        print(f"- Verdict: {result['verdict']}; elapsed: {result['elapsed_to_verdict_seconds']:.0f} s", file=f)
        print(f"- Initial queue: {result['initial_queue_seconds']:.0f} s; total runner minutes: {result['runner_minutes']:.1f}", file=f)
        print(f"- Last upstream completion: {result['last_upstream_job']} (observed bottleneck, not a modeled critical path)", file=f)
        print("| Job | Seconds | Result |", file=f)
        print("|---|---:|---|", file=f)
        for row in result["longest_jobs"]:
            print(f"| {row['name']} | {row['seconds']:.0f} | {row['conclusion']} |", file=f)


if __name__ == "__main__":
    main()
