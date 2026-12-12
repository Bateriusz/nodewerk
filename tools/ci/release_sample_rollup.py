"""Reassemble authenticated release sample shards; the stock verifier is authoritative."""
import argparse
import json
import os
from pathlib import Path
import shutil
import tempfile

import payload
import product_plan as pp
import release_samples as rs

def expected_names(targets, *, demo_native=True):
    names = {slug + "-fhd.zip" for slug in targets}
    if rs.JOINT_FIXTURE in targets:
        names.add(rs.JOINT_FIXTURE + "-native.zip")
    for slug in (rs.BUNT_FIXTURE, "theta"):
        if demo_native and slug in targets:
            import bunt_film_native as bunt
            names.add(bunt.proof_for(slug).archive)
    return names

def merge(plan, needs, a, b, out):
    rs.need(plan["jobs"].get(rs.SHARD_JOB) is True, "release split not selected")
    pp.require_job(plan, needs, rs.JOB)
    pp.require_job(plan, needs, rs.SHARD_JOB)
    ids = [needs[j]["outputs"]["samples_id"] for j in (rs.JOB, rs.SHARD_JOB)]
    rs.need(len(set(ids)) == 2, "aliased release shard artifact IDs")
    rs.need(not out.exists() and not out.is_symlink(), "release union already exists")
    demo_native = plan.get('verification_policy') != pp.HOSTED_VERIFICATION_POLICY
    seen = set()
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as temp:
        stage = Path(temp) / "union"
        stage.mkdir()
        for key, job, root in (("a", rs.JOB, a), ("b", rs.SHARD_JOB, b)):
            expected = expected_names(rs.selected_shard(plan, key), demo_native=demo_native)
            rs.need(root.is_dir() and not root.is_symlink()
                    and {p.name for p in root.iterdir()} == expected | {payload.FILE}
                    and all(p.is_file() and not p.is_symlink() for p in root.iterdir()),
                    "missing or foreign release shard members")
            record = payload.bind(root, plan, rs.SHARD_ROLES[key])
            rs.need(pp.digest(record) == needs[job]["outputs"]["samples"] and
                    json.loads((root / payload.FILE).read_text(encoding="utf-8")) == record,
                    "release shard identity or content differs")
            rs.need(not (seen & expected), "duplicate release shard ownership")
            for name in sorted(expected):
                shutil.copyfile(root / name, stage / name)
            copied = payload.inventory(stage)
            rs.need(all(copied[name] == record["files"][name] for name in expected),
                    "release shard changed during copy")
            seen.update(expected)
        rs.need(seen == expected_names(plan["release_samples"], demo_native=demo_native), "incomplete release union")
        record = payload.bind(stage, plan, rs.ROLE)
        (stage / payload.FILE).write_text(json.dumps(record, indent=2, sort_keys=True) + "\n",
                                          encoding="utf-8")
        stage.rename(out)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("a", "b", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    plan = json.loads(os.environ["PLAN"])
    pp.check(plan)
    merge(plan, json.loads(os.environ["RELEASE_NEEDS"]), args.a, args.b, args.out)

if __name__ == "__main__":
    main()
