"""Non-gating, exact-source experiment; never promotes a CI configuration."""
import argparse
from hashlib import file_digest
import json
import math
import os
from pathlib import Path
import statistics
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import product_plan as pp
from ci import native_budget

PAIRS = ("1x1", "1x2", "1x4", "2x1", "2x2")
REPEATS = (1, 2)


def identity(plan):
    return {"source": plan["revision"], "tree": plan["tree"], "plan": plan["id"],
            "targets": sorted(t["id"] for t in plan["targets"]),
            "run": os.environ["GITHUB_RUN_ID"], "attempt": os.environ["GITHUB_RUN_ATTEMPT"]}


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, sort_keys=True, indent=2) + "\n", encoding="utf-8")


def sha(path):
    with path.open("rb") as f:
        return file_digest(f, "sha256").hexdigest()


def sample(plan, args):
    pair = os.environ["NW_BENCH_PAIR"]
    repeat = int(os.environ["NW_BENCH_REPEAT"])
    if pair not in PAIRS or repeat not in REPEATS or not plan["targets"]:
        raise ValueError("invalid or empty benchmark sample")
    workers, jobs = map(int, pair.split("x"))
    host = native_budget.host_sample()
    slots = native_budget.windows_cpu_slots()
    allowed = native_budget.select_auto(independent_tasks=len(plan["targets"]))
    record = dict(identity(plan), pair=pair, repeat=repeat, status="inadmissible",
                  host=dict(cpus=host.logical_cpus, slots=slots, ram=host.ram_total_bytes,
                            image=os.environ.get("ImageVersion"), os=os.environ.get("ImageOS")),
                  free_ram=host.ram_available_bytes, dxc=sha(args.dxc),
                  cmake=subprocess.check_output(["cmake", "--version"], text=True).splitlines()[0],
                  ninja=subprocess.check_output(["ninja", "--version"], text=True).strip())
    # No oversubscription experiment on a runner which cannot admit the pair.
    if workers * jobs > allowed.workers * allowed.jobs or workers > len(plan["targets"]):
        write(args.output, record)
        return
    template = Path("build/nw07-release/staging/procedural_image_player/nw_procedural_image_player.exe")
    record["status"] = "failed"
    start = time.monotonic()
    try:
        subprocess.run([sys.executable, "tools/ci/profile_command.py", "tools/ci/native_production.py", "native",
                        "--template", str(template), "--dxc", str(args.dxc), "--revision", plan["revision"],
                        "--build-only"], check=True)
        record["seconds"] = time.monotonic() - start
        # The production CLI already independently verifies every selected target.
        subprocess.run([sys.executable, "tools/ci/native_production.py", "verify-set", "--root",
                        "build/current-production", "--build-only"], check=True)
        record["status"] = "verified"
    finally:
        write(args.output, record)


def compare_records(plan, rows, matrix_result):
    expected = identity(plan)
    by_pair = {p: [] for p in PAIRS}
    seen = set()
    for row in rows:
        key = (row["pair"], row["repeat"])
        if (any(row.get(k) != v for k, v in expected.items()) or key[0] not in PAIRS
                or key[1] not in REPEATS or key in seen):
            raise ValueError("foreign, stale or duplicate sample")
        seen.add(key)
        by_pair[key[0]].append(row)
    result = dict(expected, samples=rows, medians={}, recommendation=None)
    matched = [r for r in rows if r["status"] == "verified"]
    signature = lambda r: (r["host"], r["dxc"], r["cmake"], r["ninja"])
    comparable = (bool(matched) and all(signature(r) == signature(matched[0]) for r in matched)
                  and all(matched[0]["host"].values()))
    if comparable:
        for pair, group in by_pair.items():
            if len(group) == len(REPEATS) and all(r["status"] == "verified" for r in group):
                times = [r["seconds"] for r in group]
                if not all(type(t) in (float, int) and math.isfinite(t) and t > 0 for t in times):
                    raise ValueError("invalid measured duration")
                result["medians"][pair] = statistics.median(times)
    complete = len(seen) == len(PAIRS)*len(REPEATS) and matrix_result == "success"
    eligible = {p for p,g in by_pair.items() if any(r["status"] != "inadmissible" for r in g)}
    if (complete and comparable and eligible and eligible == set(result["medians"])
            and len(eligible) >= 2 and "1x1" in eligible):
        result["recommendation"] = min(result["medians"], key=result["medians"].get)
    result["complete"] = complete
    result["comparable"] = comparable
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("sample", "compare"))
    parser.add_argument("--dxc", type=Path)
    parser.add_argument("--root", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    plan = json.loads(os.environ["PLAN"])
    pp.check(plan)
    if args.command == "sample":
        sample(plan, args)
    else:
        rows = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(args.root.rglob("result.json"))]
        report = compare_records(plan, rows, os.environ["MATRIX_RESULT"])
        write(args.output, report)
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            print("## Native Windows budget experiment (not a CI verdict)", file=f)
            print("| Configuration | Median verified export seconds |", file=f)
            print("|---|---:|", file=f)
            for pair, seconds in sorted(report["medians"].items()):
                print(f"| {pair} | {seconds:.2f} |", file=f)
            print(f"\nRecommendation: {report['recommendation'] or 'insufficient comparable evidence'}", file=f)
            print("No automatic policy promotion; queue/provisioning and other CI owners are outside this experiment.", file=f)


if __name__ == "__main__":
    main()
