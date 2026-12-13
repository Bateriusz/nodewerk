"""Bind an exact native payload to its Git tree and plan before any consumer executes it."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
from release_samples import ROLE as EDITABLE_SAMPLES_ROLE, SHARD_ROLES
from product_plan import (BOUNDED_LOFT_ROLE, COMMON_READER_ROLE, FILM_DXR_ROLE, POINT_SHADOW_ROLE,
                          RETAINED_GEOMETRY_ROLE, RETAINED_GROUPS_ROLE, RETAINED_SAMPLING_ROLE,
                          SECTION_LOFT_ROLE, WHOLE_FILM_ROLE, check, digest)
FILE = "ci-payload.json"
NW23_ATTEMPT_ROLES={"nw23-dxr-windows-input.v1","nw23-dxr-verified-comparison.v1"}
def inventory(root):
    if not root.is_dir() or root.is_symlink(): raise ValueError("missing or linked artifact root")
    files={}
    for p in sorted(root.rglob("*")):
        if p.is_symlink(): raise ValueError("linked payload member")
        name=p.relative_to(root).as_posix()
        if name!=FILE and p.is_file():
            with p.open("rb") as f: files[name]=hashlib.file_digest(f,"sha256").hexdigest()
    if not files: raise ValueError("empty artifact")
    return files
def bind(root,plan,role):
    record={"version":1,"source":plan["revision"],"tree":plan["tree"],"plan":plan["id"],"configuration":role,
            "files":inventory(root)}
    if role in NW23_ATTEMPT_ROLES | {SECTION_LOFT_ROLE,BOUNDED_LOFT_ROLE,COMMON_READER_ROLE,RETAINED_GEOMETRY_ROLE, RETAINED_GROUPS_ROLE,POINT_SHADOW_ROLE,RETAINED_SAMPLING_ROLE,WHOLE_FILM_ROLE,FILM_DXR_ROLE,EDITABLE_SAMPLES_ROLE,*SHARD_ROLES.values()}:
        run,attempt=(os.environ.get(name,"") for name in ("GITHUB_RUN_ID","GITHUB_RUN_ATTEMPT"))
        if any(not re.fullmatch(r"[1-9][0-9]{0,19}",value) for value in (run,attempt)):
            raise ValueError("immutable payload requires an exact run and attempt")
        record.update(run=run,attempt=attempt)
    if role in {RETAINED_GEOMETRY_ROLE, RETAINED_GROUPS_ROLE, POINT_SHADOW_ROLE, RETAINED_SAMPLING_ROLE}:
        repository = os.environ.get("GITHUB_REPOSITORY", "")
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
            raise ValueError("immutable retained payload requires an exact repository")
        record["repository"] = repository
    return record
def main():
    p=argparse.ArgumentParser();p.add_argument("mode",choices=["seal","verify"]);p.add_argument("role");p.add_argument("directory",type=Path);p.add_argument("--expected");a=p.parse_args()
    plan=json.loads(os.environ["PLAN"]);check(plan); record=bind(a.directory,plan,a.role); name=a.directory/FILE; sha=digest(record)
    if a.mode=="seal":
        if name.exists(): raise ValueError("already sealed")
        name.write_text(json.dumps(record,indent=2,sort_keys=True)+"\n",encoding="utf-8")
        with open(os.environ["GITHUB_OUTPUT"],"a") as f: print("digest="+sha,file=f)
    elif not a.expected or sha!=a.expected or json.loads(name.read_text(encoding="utf-8"))!=record:
        raise ValueError("payload identity, source, configuration or SHA-256 mismatch")
if __name__=="__main__": main()
