"""Reviewed, explicit on-demand demo validation selection.

Discovery/ownership still cover the entire collection. Only the closed
source-controlled selectors below can remove a collected node from hosted
engine execution. New tests are mandatory unless explicitly reviewed.
"""
from pathlib import Path
import portable_partition as partition

ROOT = Path(__file__).resolve().parents[2]
POLICY = ROOT / "ci/demo-validation.v1.json"
SCHEMA = "nodewerk-demo-validation-v1"


def reason_for(node, policy):
    path = node.split("::", 1)[0]
    function = node.split("[", 1)[0]
    # Optional sample modules are intentionally open-ended. A reviewed
    # required test function is not: new parameter IDs must remain mandatory
    # until that exact collected node is explicitly enrolled.
    selectors = [(policy["modules"], path)]
    if node in policy["required_nodes"]:
        selectors.extend(((policy["functions"], function), (policy["nodes"], node)))
    matches = [table[key] for table, key in selectors if key in table]
    if len(matches) > 1:
        raise ValueError(f"overlapping demo selectors: {node}")
    return matches[0] if matches else None


def load(path=POLICY):
    value = partition.read_json(path)
    if (type(value) is not dict or set(value) != {"schema", "modules", "functions", "nodes", "required_nodes"}
            or value["schema"] != SCHEMA):
        raise ValueError("invalid demo validation policy schema")
    for kind in ("modules", "functions", "nodes"):
        rows = value[kind]
        if type(rows) is not dict or not all(type(k) is str and type(v) is str and v.strip()
                                                for k, v in rows.items()):
            raise ValueError("invalid demo selector or reason")
        for key in rows:
            if kind == "modules":
                if not key.startswith("samples/") or "::" in key or not partition.valid_node(key+"::test_example"):
                    raise ValueError("demo module must be an exact sample test path")
            elif (not partition.valid_node(key) or not key.startswith("tests/")
                  or (kind == "functions" and ("[" in key or "::" not in key))):
                raise ValueError("demo selector must be an exact test function or node")
    retired = value["required_nodes"]
    if (type(retired) is not list or not all(partition.valid_node(n) for n in retired)
            or len(retired) != len(set(retired)) or retired != sorted(retired)
            or any(not reason_for(n, value) for n in retired)):
        raise ValueError("invalid reviewed on-demand node inventory")
    # Required exact node/function selectors must have historical members.
    if (set(value["functions"]) - {n.split("[", 1)[0] for n in retired}
            or set(value["nodes"]) - set(retired)):
        raise ValueError("unaccounted demo selector")
    return value


def classify(collected, required_engine, policy=None):
    value = load() if policy is None else policy
    nodes = list(collected)
    required = list(required_engine)
    if len(nodes) != len(set(nodes)) or len(required) != len(set(required)):
        raise ValueError("duplicate demo/engine inventory")
    if set(required) & set(value["required_nodes"]):
        raise ValueError("required engine and on-demand inventories overlap")
    missing = (set(required) | set(value["required_nodes"])) - set(nodes)
    if missing:
        raise ValueError(f"missing reviewed engine or demo nodes: {sorted(missing)[:8]}")
    deferred = {node: reason for node in nodes if (reason := reason_for(node, value))}
    if set(required) & deferred.keys():
        raise ValueError("a required engine node was deferred")
    if set(value["required_nodes"]) - deferred.keys():
        raise ValueError("reviewed demo node was not deferred")
    if partition.CHECKER_NODE in deferred:
        raise ValueError("mandatory native capability checker cannot be deferred")
    return dict(sorted(deferred.items()))


def required_engine(root=ROOT):
    return (root / "ci/required-portable-nodes.txt").read_text(encoding="utf-8").splitlines()


if __name__ == "__main__":
    # Explicit, locally runnable reproduction commands remain available.
    # This lists reviewed function/node selectors, not a new acceptance gate.
    import json
    value = load()
    print(json.dumps({"modules": value["modules"], "functions": value["functions"],
                      "nodes": value["nodes"]}, indent=2, sort_keys=True))
