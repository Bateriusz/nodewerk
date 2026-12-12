"""NW-54 candidate execution: parent-plan-bound sharding and exact union.

Not an Actions authorization or a replacement for the stock gate. The caller
must independently authenticate each producer/output/archive before passing
its local directory. Do not run these commands against historical delivery.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import tempfile
import time

from windows_parallel_topology import partition, AFFINITY

MANIFEST = "nw54-shard.json"
SCHEMA = "nodewerk.nw54.shard.v1"
CONFIG_SCHEMA = "nodewerk.nw54.execution.v1"
VARIANT = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
NUM = re.compile(r"[1-9][0-9]{0,19}")
SHA = re.compile(r"[0-9a-f]{40}")
HASH = re.compile(r"[0-9a-f]{64}")
ROLES = ("native", "samples")


def need(ok, problem):
    if not ok:
        raise ValueError(problem)


def matches(regex, value):
    return isinstance(value, str) and regex.fullmatch(value) is not None


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def read(path):
    def pairs(items):
        result = dict(items)
        need(len(result) == len(items), "duplicate JSON key")
        return result
    try:
        return json.loads(path.read_bytes(), object_pairs_hook=pairs)
    except RecursionError as exc:
        raise ValueError("invalid JSON nesting") from exc


def file_hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def regular(path):
    return isinstance(path, Path) and path.is_file() and not path.is_symlink() and not getattr(path, "is_junction", lambda:False)()


def directory(path):
    return path.is_dir() and not path.is_symlink() and not getattr(path, "is_junction", lambda:False)()


def inventory(root):
    need(directory(root) and root.resolve() == root.absolute(), "unsafe shard root")
    result = {}
    folded = set()
    for path in sorted(root.rglob("*")):
        need(not path.is_symlink() and not getattr(path, "is_junction", lambda:False)(),
             "linked shard member")
        rel = path.relative_to(root).as_posix()
        need(rel.casefold() not in folded and not any(
             not re.fullmatch(r"[a-zA-Z0-9._-]+", part) or part in (".","..") or part.endswith(".")
             or re.fullmatch(r"(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?",part,re.I)
             for part in PurePosixPath(rel).parts), "unsafe or aliased shard member")
        folded.add(rel.casefold())
        if directory(path):
            continue
        need(regular(path), "non-regular shard member")
        if rel != MANIFEST:
            result[rel] = file_hash(path)
    need(bool(result), "empty shard payload")
    return result


def configuration(plan, variant, native_shards, sample_shards, outer, ninja):
    """Derive exact work from the full plan; do not rewrite its id or authority."""
    need(matches(VARIANT, variant) and variant != "stock", "invalid variant")
    need(plan["delivery"] == "none" and plan["event"] in ("pull_request","workflow_dispatch")
         and not plan.get("docs_only") and not plan.get("routing_error")
         and not plan["jobs"].get("windows-nw23-proof")
         and plan["jobs"].get("windows-python-harness-a") is True
         and plan["jobs"].get("windows-native-raster-base") is True
         and all(plan["jobs"].get(name) is True for name in
                 ("windows-production","windows-authoring","windows-release-samples","windows-native-proofs"))
         and plan["groups"].get("native") is True,
         "unsupported source route: retain stock workflow")
    need(matches(SHA,plan["revision"]) and matches(SHA,plan["tree"]) and matches(HASH,plan["id"]),
         "invalid parent identity")
    need(type(outer) is int and outer in (1,2) and type(ninja) is int and ninja in (1,2,4),
         "unsupported stock production policy")
    native = partition([x["id"] for x in plan["targets"]], native_shards)
    samples = partition(list(plan["release_samples"]), sample_shards, AFFINITY)
    # Do not advertise a saturated worker-factor contrast for mixed-cap rows.
    return dict(schema=CONFIG_SCHEMA, variant=variant, source=plan["revision"], tree=plan["tree"],
                plan=plan["id"], native=native["shards"], samples=samples["shards"],
                requested=dict(native=native_shards,samples=sample_shards,outer=outer,ninja=ninja),
                saturated_native=all(len(s)>=outer for s in native["shards"]),
                sample_outer=1, execution_authorized=False)


def checked_config(plan, config):
    need(type(config) is dict and type(config.get("requested")) is dict,"invalid configuration")
    r=config["requested"]
    expected=configuration(plan,config["variant"],r["native"],r["samples"],r["outer"],r["ninja"])
    need(canonical(config)==canonical(expected),"configuration differs from full plan")
    return expected


def shard_view(plan, config, role, index):
    config=checked_config(plan,config)
    need(role in ROLES and type(index) is int and 0<=index<len(config[role]),"invalid shard index")
    units=config[role][index]
    result=deepcopy(plan)
    if role=="native":
        result["targets"]=[t for t in plan["targets"] if t["id"] in units]
        need(len(result["targets"])==len(units),"wrong native view")
    else:
        result["release_samples"]={k:v for k,v in plan["release_samples"].items() if k in units}
        need(len(result["release_samples"])==len(units),"wrong sample view")
    # Only for direct function calls AFTER full parent check; never pass the
    # reduced view to product_plan.check or publish it as an authenticated plan.
    return result


def scope(plan, config, role, index):
    view=shard_view(plan,config,role,index)
    run,attempt=(os.environ.get(k,"") for k in ("GITHUB_RUN_ID","GITHUB_RUN_ATTEMPT"))
    need(matches(NUM,run) and matches(NUM,attempt),"missing exact attempt")
    return dict(schema=SCHEMA,configuration=digest(config),variant=config["variant"],
                source=plan["revision"],tree=plan["tree"],plan=plan["id"],run=run,attempt=attempt,
                role=role,shard=index,units=config[role][index],
                inputs=digest(view["targets"] if role=="native" else view["release_samples"]))


def seal(root, plan, config, role, index):
    record=dict(scope=scope(plan,config,role,index),files=inventory(root))
    with (root/MANIFEST).open("x",encoding="utf-8") as out:
        json.dump(record,out,sort_keys=True,indent=2)
        out.write("\n")
    return digest(record)


def verify_shard(root, plan, config, role, index, expected):
    need(matches(HASH,expected),"missing independently authenticated payload digest")
    record=dict(scope=scope(plan,config,role,index),files=inventory(root))
    need(regular(root/MANIFEST) and canonical(read(root/MANIFEST))==canonical(record)
         and digest(record)==expected,"stale, foreign or altered shard")
    return record


def build_shard(plan, config, role, index, repo, output, dxc, template=None):
    from product_plan import check
    check(plan)
    view=shard_view(plan,config,role,index)
    need(os.name=="nt" and regular(dxc),"requires pinned real Windows tools")
    need(not output.exists() and not output.is_symlink(),"output must be fresh")
    started=time.monotonic()
    print("NW54 START",role,index,config[role][index],flush=True)
    if role=="native":
        import native_production as native
        stock=repo/"build/current-production"
        need(regular(template) and not stock.exists() and not stock.is_symlink() and
             output != stock and stock not in output.parents, "fresh native build and verified template required")
        need(output.parent.is_dir(),"missing output parent")
        p=config["requested"]
        native.build_native_set(repo,view,template,dxc,plan["revision"],
                                requested_workers=str(p["outer"]),requested_jobs=str(p["ninja"]),
                                build_only=True)
        stock.rename(output)
    else:
        import release_sample_delivery as samples
        samples.run("preflight",view,repo,output)
        samples.run("build",view,repo,output,dxc)
    result=seal(output,plan,config,role,index)
    print("NW54 END",role,index,round(time.monotonic()-started,6),result,flush=True)
    return result


def expected_samples(view):
    import release_samples as rs
    targets=view["release_samples"]
    names={slug+"-fhd.zip" for slug in targets}
    if rs.JOINT_FIXTURE in targets:
        names.add(rs.JOINT_FIXTURE+"-native.zip")
    for slug in (rs.BUNT_FIXTURE,"theta"):
        if slug in targets:
            import bunt_film_native as bunt
            names.add(bunt.proof_for(slug).archive)
    return names


def assemble(plan, config, role, roots, expected, output, repo):
    """Independent exact union of already authenticated local shard payloads.

    A digest in a user-supplied JSON file is not proof of Actions custody.
    Future static job outputs and exact-attempt archive transport are a
    separate required boundary. This function never emits a stock receipt.
    """
    from product_plan import check
    from payload import bind
    check(plan)
    config=checked_config(plan,config)
    need(role in ROLES and type(roots) is list and type(expected) is list
         and len(roots)==len(expected)==len(config[role])
         and len({p.resolve() for p in roots})==len(roots)
         and len(set(expected))==len(expected),"missing, duplicate or wrong shard inventory")
    need(not output.exists() and not output.is_symlink(),"aggregate output must be fresh")
    output.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        dest=Path(temp)/"aggregate"
        dest.mkdir()
        if role=="native":
            (dest/"targets").mkdir()
            import native_production as native
        for index,(root,sha) in enumerate(zip(roots,expected,strict=True)):
            record=verify_shard(root,plan,config,role,index,sha)
            view=shard_view(plan,config,role,index)
            if role=="native":
                # Keep independent target/arm verification, no cross-shard
                # copying of the default executable or production index.
                native.verify_set(view,root,build_only=True)
                need({p.name for p in root.iterdir()}=={"targets","production-index.json",
                     "nodewerk-player.exe","build.json",MANIFEST},"unexpected native shard members")
                for t in view["targets"]:
                    shutil.copytree(root/"targets"/t["id"],dest/"targets"/t["id"])
            else:
                files=set(record["files"])
                need(files==expected_samples(view),"missing or foreign sample or native proof")
                for name in sorted(files):
                    target=dest/name
                    need(not target.exists(),"sample belongs to multiple shards")
                    shutil.copyfile(root/name,target)
        if role=="native":
            native.assemble(plan,dest)
            native.verify_set(plan,dest,build_only=True)
            record=bind(dest,plan,"native-common")
        else:
            import release_samples as rs
            import release_sample_delivery as samples
            need({p.name for p in dest.iterdir()}==expected_samples(plan),"wrong complete sample inventory")
            record=bind(dest,plan,rs.ROLE)
            (dest/"ci-payload.json").write_text(json.dumps(record,sort_keys=True,indent=2)+"\n",encoding="utf-8")
            samples.run("verify",plan,repo,dest)
        # Reconstruct the ordinary payload only after full existing checks.
        if role=="native":
            (dest/"ci-payload.json").write_text(json.dumps(record,sort_keys=True,indent=2)+"\n",encoding="utf-8")
        need(not output.exists() and not output.is_symlink(),"aggregate destination changed")
        dest.rename(output)
    return digest(record)


def main():
    from product_plan import check
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("command",choices=("describe","build","assemble"))
    p.add_argument("--variant")
    p.add_argument("--native-shards",type=int)
    p.add_argument("--sample-shards",type=int)
    p.add_argument("--outer",type=int,default=2)
    p.add_argument("--ninja",type=int,default=2)
    p.add_argument("--config",type=Path)
    p.add_argument("--role",choices=ROLES)
    p.add_argument("--index",type=int)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--dxc",type=Path)
    p.add_argument("--template",type=Path)
    p.add_argument("--shard",type=Path,action="append")
    p.add_argument("--digest",action="append")
    a=p.parse_args()
    plan=json.loads(os.environ["PLAN"])
    check(plan)
    if a.command=="describe":
        value=configuration(plan,a.variant,a.native_shards,a.sample_shards,a.outer,a.ninja)
        with a.out.open("x",encoding="utf-8") as out:
            json.dump(value,out,sort_keys=True,indent=2)
        return
    config=checked_config(plan,read(a.config))
    if a.command=="build":
        result=build_shard(plan,config,a.role,a.index,Path.cwd(),a.out.absolute(),a.dxc,a.template)
    else:
        result=assemble(plan,config,a.role,a.shard,a.digest,a.out.absolute(),Path.cwd())
    print("NW54 payload digest:",result,flush=True)
    if "GITHUB_OUTPUT" in os.environ:
        with open(os.environ["GITHUB_OUTPUT"],"a") as out:
            print("digest="+result,file=out)


if __name__=="__main__":
    main()
