"""Resolve an authored runnable and all of its declared source identities from a single Git tree."""
import json
import re
from pathlib import Path, PurePosixPath
import subprocess

ROOT=Path(__file__).resolve().parents[2]
REGISTRY="ci/production-targets.v1.json"

def safe(p):
    if not isinstance(p,str) or not p or any(x in p for x in ("\\",":","\0")) or p!=PurePosixPath(p).as_posix() or p.startswith("/") or ".." in PurePosixPath(p).parts:
        raise ValueError("unsafe production path")
    return p

def select(paths, root=ROOT, rev="HEAD"):
    def git(*args):
        return subprocess.check_output(["git",*args],cwd=root)
    index={}
    for row in git("ls-tree","-rz",rev).split(b"\0"):
        if row:
            item,path=row.split(b"\t",1);mode,kind,oid=item.decode().split()
            if mode=="100644" and kind=="blob":index[path.decode()]=oid
    def read(path):
        if safe(path) not in index:raise ValueError(f"untracked, symlinked or missing production input: {path}")
        return json.loads(git("cat-file","blob",index[path]))
    registry=read(REGISTRY)
    if registry["version"]!=1:raise ValueError("unknown production registry version")
    native={};refs=set(registry["reference_sources"])
    for identifier,rule in registry["native"].items():
        if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,62}",identifier) or identifier.endswith(".") or identifier.split(".")[0] in {"con","prn","aux","nul",*[f"com{i}" for i in range(1,10)],*[f"lpt{i}" for i in range(1,10)]}:
            raise ValueError("invalid portable production identifier")
        path=rule["manifest"];doc=read(path)
        if doc.get("id")!=identifier or doc.get("format")!="nw13.production" or doc.get("rendering",{}).get("work_profile")!="production-v1":
            raise ValueError(f"invalid registered native production: {path}")
        authority=rule.get("graph_authority")
        if authority not in ("imported","authored-graph-with-reference-only-scene-and-geometry"):
            raise ValueError("declare whether JSON inputs generate the graph or are reference metadata")
        roles={path:"production-manifest",safe(doc["graph"]):"runtime-graph",safe(doc["song"]):"runtime-song",
               safe(doc["geometry"]):"import-geometry" if authority=="imported" else "reference-metadata",
               safe(doc["scene"]):"import-scene" if authority=="imported" else "reference-metadata"}
        for extra in rule.get("additional_inputs",[]):
            if not isinstance(extra,dict) or set(extra)!={"path","role"} or extra["role"]!="reference-metadata" or safe(extra["path"]) in roles:
                raise ValueError("additional inputs must explicitly be reference-metadata until a runtime adapter consumes them")
            roles[extra["path"]]=extra["role"]
        if any(p not in index for p in roles):raise ValueError(f"missing tracked dependency for {identifier}")
        native[identifier]={"id":identifier,"manifest":path,"inputs":{p:index[p] for p in sorted(roles)},
                            "graph_authority":authority,"input_roles":roles}
    default=registry["current"]
    if default not in native:raise ValueError("current native target is not registered")
    all_inputs={p for item in native.values() for p in item["inputs"]}
    for path in index.keys()-all_inputs:
        if path.endswith(".production.json") and (path not in refs or read(path).get("rendering",{}).get("work_profile")=="production-v1"):
            raise ValueError(f"register new production before publishing a runnable: {path}")
    for path in paths:
        if path not in all_inputs|refs and (path.startswith("productions/") or path.endswith((".nwgraph",".song.json",".production.json"))):
            raise ValueError(f"unregistered authored input (add target or explicitly classify reference): {path}")
    hit=[k for k,v in native.items() if set(paths)&set(v["inputs"])]
    # Include each overlapping native consumer, including changes to inputs shared by
    # two different productions. Only the primary entry gets the legacy root launcher.
    selected=sorted(hit or native,key=lambda k:(k!=default,k))
    targets=[native[k] for k in selected]
    return targets,set().union(*(set(v["inputs"]) for v in targets))-refs
