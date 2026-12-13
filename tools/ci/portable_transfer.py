"""Authenticate immutable attempt-bound portable roles before opening any archives."""
from __future__ import annotations

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile
import time
from zipfile import ZipFile

from tools.ci import portable_lane as lane
from tools.ci import portable_partition as partition
from wait_oracle import Api

HEX = re.compile(r"[0-9a-f]{64}")
ID = re.compile(r"[1-9][0-9]{0,19}")
LIMIT = 48 * 1024 * 1024
AGGREGATE = "portable-contracts"
ANCILLARY = "portable-ancillary"
AGG_FILES = {"junit.xml", "receipt.json"}


def assert_state(needs, roles):
    failed = [f"{role}: required=True, actual={needs.get(role, {}).get('result', 'missing')}"
              for role in roles if needs.get(role, {}).get("result") != "success"]
    if failed:
        lane.product_plan.report_failed_operations(needs)
        raise ValueError("; ".join(failed))


def prefix(identity):
    entry = identity["workflow"].split("@", 1)[0].split("/")[-1]
    if entry == "artifact-delivery.yml":
        profile = lane.product_plan.facts()[4]
        return ("native-cpu-reference / " if profile == "film-native" else "deliver / ")
    if entry in {"qualification-artifacts.yml", "rtx-artifacts.yml"}:
        return "candidate / "
    if entry == "ci.yml":
        return ""
    raise ValueError("unrecognized portable orchestration workflow")


def job_name(role, prefix_name):
    # A reusable shard adds one caller-job component. The direct producer,
    # ancillary and aggregate names remain unchanged. Bind the complete name,
    # not a loose suffix that could admit another job's evidence.
    suffix = role + " / " + role if role in partition.ROLES else role
    return prefix_name + suffix


def current_job(role, identity, jobs, prefix_name):
    owners = [job for job in jobs if job.get("name") == job_name(role, prefix_name)]
    job = owners[0] if len(owners) == 1 else {}
    if (job.get("run_id") != int(identity["run"])
            or job.get("run_attempt") != int(identity["attempt"])
            or job.get("status") != "completed"
            or job.get("conclusion") != "success"):
        raise ValueError(f"{role}: no unique successful producer in current attempt")
    return job


def attestation(role, data, identity, jobs, prefix_name):
    # Both fixed direct job outputs and independently observed exact attempt
    # metadata must agree with the dynamic step name after successful upload.
    wanted = {"upload_id": ID, "archive_sha": HEX, "payload_sha": HEX}
    binding = {key: data.get(key) for key in wanted}
    if any(not isinstance(v, str) or not wanted[k].fullmatch(v) for k, v in binding.items()):
        raise ValueError(f"{role}: direct immutable upload outputs missing or malformed")
    job = current_job(role, identity, jobs, prefix_name)
    step = ("Attest portable upload " + role + " " + identity["run"] + " " + identity["attempt"]
            + " " + " ".join(binding[key] for key in wanted))
    success = [s for s in job.get("steps", [])
               if s.get("name") == step and s.get("status") == "completed" and s.get("conclusion") == "success"]
    uploaded = [s for s in job.get("steps", [])
                if s.get("name") == "Upload immutable portable " + role and
                s.get("status") == "completed" and s.get("conclusion") == "success"]
    if len(success) != 1 or len(uploaded) != 1 or not uploaded[0]["number"] < success[0]["number"]:
        raise ValueError(f"{role}: no exact successful named upload attestation in current attempt")
    return binding


def verify_metadata(role, binding, metadata, identity):
    if (metadata.get("id") != int(binding["upload_id"])
            or metadata.get("name") != lane.artifact_name(role, identity)
            or metadata.get("expired") is not False
            or metadata.get("digest") != "sha256:" + binding["archive_sha"]
            or metadata.get("workflow_run", {}).get("id") != int(identity["run"])
            or type(metadata.get("size_in_bytes")) is not int
            or not 1 <= metadata["size_in_bytes"] <= LIMIT):
        raise ValueError(f"{role}: unexpected immutable artifact metadata")


def unpack(archive, target, expected, digest):
    if archive.stat().st_size > LIMIT or lane.sha(archive) != digest:
        raise ValueError("portable archive digest or size differs from authenticated upload")
    with ZipFile(archive) as files:
        members = files.infolist()
        if (len(members) != len(expected) or {m.filename for m in members} != expected
                or sum(m.file_size for m in members) > LIMIT or any(
                    m.is_dir() or stat.S_ISLNK(m.external_attr >> 16) or m.flag_bits & 1 for m in members)):
            raise ValueError("portable archive has invalid or foreign members")
        target.mkdir(parents=True, exist_ok=False)
        for item in members:
            with files.open(item) as source, (target / item.filename).open("xb") as dest:
                shutil.copyfileobj(source, dest)


def download_exact(role, binding, identity, output, expected):
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as d:
        archive = Path(d) / "artifact.zip"
        with archive.open("xb") as sink:
            subprocess.run(["gh", "api", f"repos/{identity['repository']}/actions/artifacts/"
                            f"{binding['upload_id']}/zip"], stdout=sink, check=True, timeout=45)
        unpack(archive, output, expected, binding["archive_sha"])


def verify_aggregate(folder, data, identity, expected_producers):
    receipt = folder / "receipt.json"
    if lane.sha(receipt) != data["payload_sha"]:
        raise ValueError("portable aggregate receipt does not match the immutable upload")
    envelope = partition.read_json(receipt)
    raw = {"schema", "identity", "partition", "producers", "nodes", "junit_sha256"}
    if (not isinstance(envelope, dict) or set(envelope) != raw or envelope["schema"] != lane.FORMAT
            or envelope["identity"] != identity or envelope["producers"] != expected_producers
            or not isinstance(envelope["partition"], str) or not HEX.fullmatch(envelope["partition"])
            or type(envelope["nodes"]) is not int or envelope["nodes"] < 1
            or envelope["junit_sha256"] != lane.sha(folder / "junit.xml")):
        raise ValueError("portable aggregate is stale, foreign or incomplete")


def timing_report(jobs, identity, prefix_name):
    def wall(timestamp):
        return datetime.fromisoformat(timestamp.replace("Z", "+00:00"))

    def start(role):
        return wall(owned[role]["started_at"])

    def finish(role):
        return wall(owned[role]["completed_at"])

    def elapsed(later, earlier):
        return round(max(0, (later - earlier).total_seconds()), 3)

    roles = ("plan", ANCILLARY, *lane.NEW_JOBS, AGGREGATE)
    owned = {role: current_job(role, identity, jobs, prefix_name) for role in roles}
    dependencies = {ANCILLARY: ("plan",), lane.PREP: ("plan",),
                    **{role: (lane.PREP,) for role in partition.ROLES},
                    AGGREGATE: (ANCILLARY, *lane.NEW_JOBS)}
    intervals = {}
    runner_seconds = 0.0
    for role, required in dependencies.items():
        runtime = elapsed(finish(role), start(role))
        runner_seconds += runtime
        intervals[role] = {"runner_seconds": runtime,
                           "wait_after_dependencies_seconds": elapsed(
                               start(role), max(finish(job) for job in required))}
        steps = owned[role].get("steps", [])
        intervals[role]["setup_compile_steps_seconds"] = {
            step["name"]: elapsed(wall(step["completed_at"]), wall(step["started_at"]))
            for step in steps if step.get("started_at") and step.get("completed_at")
            and any(token in step.get("name", "") for token in (
                "checkout", "Set up job", "Install pinned", "Build exact same-job", "Compile "))
        }
    return {"runner_seconds": round(runner_seconds, 3),
            "planner_to_portable_aggregate_seconds": elapsed(finish(AGGREGATE), start("plan")),
            "wait_definition": "start after latest prerequisite completion; includes dispatch and queue",
            "lanes": intervals}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--mode", choices=("prepare", "shards", "final"), required=True)
    p.add_argument("--output", type=Path, required=True)
    argv = p.parse_args()
    roles = (lane.PREP,) if argv.mode == "prepare" else lane.NEW_JOBS
    required = (*roles, AGGREGATE) if argv.mode == "final" else roles
    needs = json.loads(os.environ["PORTABLE_NEEDS"])
    assert_state(needs, ("plan", *required, *((ANCILLARY,) if argv.mode != "prepare" else ())))
    plan = lane.actual_plan()
    identity = lane.run_context(plan)
    api = Api(identity["repository"], os.environ["GH_TOKEN"], time.monotonic() + 45)
    jobs = api.jobs(int(identity["run"]), int(identity["attempt"]))
    if argv.mode != "prepare":
        ancillary = current_job(ANCILLARY, identity, jobs, prefix(identity))
        marker = f"Attest portable ancillary {identity['run']} {identity['attempt']}"
        if sum(step.get("name") == marker and step.get("status") == "completed" and
               step.get("conclusion") == "success" for step in ancillary.get("steps", [])) != 1:
            raise ValueError("portable ancillary contract has no current-attempt completion step")
    bound = {role: attestation(role, needs[role]["outputs"], identity, jobs, prefix(identity))
             for role in required}
    if len({v["upload_id"] for v in bound.values()}) != len(bound):
        raise ValueError("portable producer roles alias one immutable artifact")
    verified = {}
    for role, sealed in bound.items():
        # Exactly one immutable metadata read by ID, not mutable name search.
        row = api.get("/actions/artifacts/" + sealed["upload_id"])
        verify_metadata(role, sealed, row, identity)
        verified[role] = sealed
    if argv.mode == "final":
        sealed = verified.pop(AGGREGATE)
        download_exact(AGGREGATE, sealed, identity, argv.output, AGG_FILES)
        verify_aggregate(argv.output, sealed, identity, verified)
        # Telemetry never changes validated evidence; missing API timestamps are
        # explicitly unobserved, not advantage or a new qualification gate.
        try:
            measurements = timing_report(jobs, identity, prefix(identity))
        except (KeyError, ValueError) as err:
            measurements = {"status": "times unobserved", "reason": str(err)}
        lane.write(argv.output / "timing-report.json", measurements)
        with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf-8") as stream:
            print("Portable timing (not total integration time):", file=stream)
            print("```json", file=stream)
            print(json.dumps(measurements, indent=2, sort_keys=True), file=stream)
            print("```", file=stream)

    else:
        for role, sealed in verified.items():
            target = argv.output / role
            download_exact(role, sealed, identity, target, lane.FILES[role] | {"manifest.json"})
            lane.authenticate_folder(target, role, identity, sealed["payload_sha"])
        lane.outputs(producers=partition.canonical(verified).decode("ascii"))


if __name__ == "__main__":
    main()
