"""Independently pinned NW55 reference recipe verification; not DAG approval."""
from pathlib import Path
import json
from windows_parallel_topology import git_blob, OWNER_COUNTS

SOURCE = "e3552881e5ffd788e9cca524d0e57fef42e1f48b"
WORKFLOW = "a83fff18b49db567478354383a3a292f946775ce"
ACTION = "cfa9c7c32898a539d730d81d64154ebf0f33d5e4"
# Frozen after direct comparison to the independently fetched exact SOURCE
# workflow/action, all 189 complete step bodies and original conditions.
# Never recompute this from a changed candidate to make a review test pass.
RECIPE = "17afa1da45a29b6762c69b640f992d69c153b222"
PATH = Path(__file__).resolve().parents[2]/"ci/windows-parallel-runner-recipes.v1.json"


def verify(raw):
    if git_blob(raw)!=RECIPE:
        raise ValueError("runner recipes differ from independently pinned source mapping")
    data=json.loads(raw)
    if (data["source"],data["workflow_blob"],data["action_blob"],data["activation"])!=(SOURCE,WORKFLOW,ACTION,False):
        raise ValueError("wrong reference identity")
    if set(data["roles"])!=set(OWNER_COUNTS) or set(data["stock_steps"])!=set(OWNER_COUNTS):
        raise ValueError("wrong role inventory")
    for owner,count in OWNER_COUNTS.items():
        steps=data["stock_steps"][owner]
        roles=data["roles"][owner]
        if len(steps)!=count or sorted(n for role in roles.values() for n in role["stock_step_numbers"])!=list(range(1,count+1)):
            raise ValueError("wrong original step inventory")
        if any(role["steps"]!=[steps[n-1] for n in role["stock_step_numbers"]] for role in roles.values()):
            raise ValueError("recipe step body differs")
    return data


if __name__=="__main__":
    verify(PATH.read_bytes())
    print("NW54 pinned 189-step recipe: PASS")
