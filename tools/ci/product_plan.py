"""Static product groups, exact source selection and final Actions verdict. No scheduler."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

import changed_scope as impact
import production_targets

SHA = re.compile(r"[0-9a-f]{40}")
PROFILES = ("none", "production", "film-small", "film-inspection", "film-native", "compact", "gpu", "work-graphs", "audio", "examples")
GROUPS = ("portable", "cpu", "release", "canonical", "studio", "geometry", "compact", "gpu", "work_graphs", "core", "film", "inspection", "native")
JOBS = {"portable-contracts": ("portable",), "cpu-reference": ("cpu",),
        "windows-production": ("release",), "windows-native-proofs": ("core","gpu","work_graphs"),
        "generated-runtime": ("core",), "gpu-runtime": ("gpu",)}
DOC_SUFFIXES = {".md", ".rst", ".txt"}

def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()

def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

def make(event, paths, revision, tree, base, profile="none", *, bad_diff=None):
    if not SHA.fullmatch(revision) or not SHA.fullmatch(tree) or profile not in PROFILES:
        raise ValueError("invalid checkout identity or profile")
    targets,native_inputs=production_targets.select(paths)
    target_inputs=set().union(*(set(t["inputs"]) for t in targets))
    result = impact.classify(event, paths, impact.DEFAULT_MAP,production_inputs=target_inputs)
    if bad_diff or result.full_regression:
        targets,_=production_targets.select([])
    scopes = set(result.scopes)
    docs = result.docs_only and not bad_diff
    if bad_diff or not docs and not scopes: scopes = set(impact.SCOPES)
    groups = {"portable": not docs, "cpu": "nw13" in scopes,
              "canonical": bool(scopes & {"nw07","nw08a","nw10","nw11"}),
              "studio": "nw08" in scopes, "geometry": "nw08a" in scopes,
              "compact":"nw10" in scopes, "core":"nw01" in scopes,
              "gpu":"nw11" in scopes, "film":"nw13" in scopes, "inspection":"nw13" in scopes,
              "native":"nw13" in scopes, "work_graphs":"nw13" in scopes and
              (result.full_regression or bool(scopes & {"core","nw01","nw11"}) or any("work_graph" in p or "work-graph" in p for p in paths))}
    # A content-only iteration on the native production changes neither the historical small
    # graph nor the 320x180 inspection graph. Its own export, independent builds/crops and
    # the full portable suite remain mandatory. A shared song/scene is *not* isolated.
    if event == "pull_request" and paths and set(paths) <= native_inputs and not bad_diff and not result.fail_safe and not result.full_regression:
        groups["native"]=True
        groups.update(cpu=False, film=False, inspection=False, work_graphs=False)
    # An explicitly registered target outside the old fixture layout still needs its native export.
    if set(paths)&target_inputs:groups["native"]=True
    if profile != "none":
        if event not in ("workflow_dispatch", "pull_request"):
            raise ValueError("delivery requires explicit dispatch")
        # Delivery shares producers, not the full historical package matrix.
        if event == "workflow_dispatch": groups = {k: False for k in groups}
        groups["portable"] = True
        for k in {"production":["native"], "film-small":["film","cpu"], "film-inspection":["inspection"],
                "film-native":["native"], "gpu":["gpu","canonical"], "work-graphs":["work_graphs"],
                "compact":["compact","canonical"], "audio":["core"], "examples":["core"]}[profile]:
            groups[k] = True
    groups["release"] = any(groups[k] for k in ("canonical","studio","geometry","compact","film","inspection","native"))
    jobs = {j:any(groups[k] for k in keys) for j,keys in JOBS.items()}
    jobs.update({"gpu-bundles":profile=="gpu","verify-delivered-gpu":profile=="gpu"})
    record = {"version":1,"revision":revision,"tree":tree,"base":base,"event":event,"delivery":profile,
              "targets":targets,"groups":groups,"jobs":jobs,"paths":list(paths),"reasons":result.reasons,"docs_only":docs,
              "routing_error":bad_diff or result.error}
    record["id"]=digest(record)
    return record

def check(plan):
    actual=dict(plan); wanted=actual.pop("id")
    if digest(actual)!=wanted or plan["version"]!=1 or set(plan["groups"])!=set(GROUPS):
        raise ValueError("invalid plan")
    if set(plan["jobs"]) != set(JOBS)|{"gpu-bundles","verify-delivered-gpu"}:
        raise ValueError("unknown/missing owner")
    recomputed=make(plan["event"],plan["paths"],plan["revision"],plan["tree"],plan["base"],plan["delivery"],bad_diff=plan["routing_error"])
    if recomputed["targets"]!=plan["targets"]:raise ValueError("selected production inputs disagree with exact checkout")
    if git("rev-parse","HEAD")!=plan["revision"] or git("rev-parse","HEAD^{tree}")!=plan["tree"]:
        raise ValueError("checkout not the planned revision/tree")

def verdict(plan, needs):
    if needs.get("plan",{}).get("result")!="success" or set(needs)!={"plan",*plan["jobs"]}:
        raise ValueError("missing, failed or unexpected job")
    for name, required in plan["jobs"].items():
        state=needs[name]["result"]
        if state!=("success" if required else "skipped"):
            raise ValueError(f"{name}: required={required}, actual={state}")
        if required and name!="gpu-bundles" and name!="verify-delivered-gpu":
            receipt=needs[name].get("outputs",{}).get("receipt")
            if receipt!=digest([plan["id"],name,plan["revision"],plan["tree"]]):
                raise ValueError(f"{name}: missing or stale completion receipt")

def main():
    p=argparse.ArgumentParser(); p.add_argument("command",choices=["plan","check","receipt","verdict"]); p.add_argument("--job")
    args=p.parse_args()
    if args.command=="plan":
        rev=git("rev-parse","HEAD"); tree=git("rev-parse","HEAD^{tree}")
        expected=os.environ["EXPECTED_SHA"]; base=os.environ.get("BASE_SHA") or None
        if not SHA.fullmatch(expected) or rev!=expected: raise ValueError("checkout must equal requested full SHA")
        event=os.environ["EVENT"]; paths=[]; err=None
        if event=="pull_request":
            try:
                if base!=git("rev-parse","HEAD^1"): raise ValueError("ambiguous PR merge base")
                paths=impact.git_changed_paths(base,rev)
            except (ValueError,RuntimeError,subprocess.CalledProcessError) as exc: err=str(exc)
        profile=os.environ.get("PROFILE") or "none"
        if event=="pull_request":
            # Only the deliberate label event requests extra hosted artifacts. It never
            # narrows the ordinary exact-source integration groups or runs hardware.
            profile=profile.removeprefix("deliver:") if profile.startswith("deliver:") else "none"
            if profile not in PROFILES: profile="none"
        plan=make(event,paths,rev,tree,base,profile,bad_diff=err)
        with open(os.environ["GITHUB_OUTPUT"],"a") as f:
            print("plan="+json.dumps(plan,separators=(",",":"),ensure_ascii=True),file=f)
        with open(os.environ["GITHUB_STEP_SUMMARY"],"a",encoding="utf-8") as f:
            print(f"Tested `{rev}` / tree `{tree}`; delivery `{plan['delivery']}`",file=f)
            for name,value in plan["groups"].items(): print(f"- {name}: {value}",file=f)
        return
    plan=json.loads(os.environ["PLAN"]); check(plan)
    if args.command=="receipt":
        if not plan["jobs"].get(args.job): raise ValueError("unexpected receipt")
        with open(os.environ["GITHUB_OUTPUT"],"a") as f: print("receipt="+digest([plan["id"],args.job,plan["revision"],plan["tree"]]),file=f)
    if args.command=="verdict": verdict(plan,json.loads(os.environ["NEEDS"]))
if __name__=="__main__": main()
