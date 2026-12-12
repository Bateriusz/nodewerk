"""Pure NW-54 resource-fixture policy; does not read Win32, admit runners or launch."""
from __future__ import annotations

from fractions import Fraction

from tools.ci import native_build_limits


OBSERVATION = "nodewerk-windows-native-resource-fixture-v1"
REQUEST = "nodewerk-windows-native-resource-request-v1"
RESULT = "nodewerk-windows-native-resource-review-v1"
GIB = 1024**3
MASK = 2**64 - 1
MEMORY_KEYS = ("physical_total", "physical_available", "process_commit_available", "job_commit_available")
CAPTURE_KEYS = ("schema", "platform", "python", "process_id", "sequence", "system_groups", "process_groups",
                "host_logical", "system_mask", "process_mask", "default_cpu_ids", "default_group_masks",
                "system_cpu_sets", "job", "memory")


class InvalidObservation(ValueError):
    """Input is malformed or internally contradictory, not merely absent."""


class UnavailableObservation(ValueError):
    """A valid observation reported an unavailable or unsupported resource."""


def require(condition, problem, exc=InvalidObservation):
    if not condition:
        raise exc(problem)


def closed(obj, keys):
    return type(obj) is dict and set(obj) == set(keys)


def integer(value, low, high):
    return type(value) is int and low <= value <= high


def query(obj, name):
    require(closed(obj, ("status", "values")) and obj["status"] in ("present", "absent", "error"),
            f"invalid {name} query envelope")
    values = obj["values"]
    if obj["status"] == "error":
        require(values is None, f"{name} error must not claim returned values")
        raise UnavailableObservation(f"{name} query failed")
    require(type(values) is list and bool(values) == (obj["status"] == "present"),
            f"{name} status does not match returned values")
    require(len(values) <= 64, f"too many {name} values for one group")
    return values


def logical_ids(mask):
    return {cpu for cpu in range(64) if mask & (1 << cpu)}


def group_ids(value, name):
    if value is None:
        raise UnavailableObservation(f"{name} discovery failed")
    require(type(value) is list and 1 <= len(value) <= 64
            and all(integer(v, 0, 65535) for v in value) and len(value) == len(set(value)),
            f"invalid {name} inventory")
    return set(value)


def eligible_ids(observation):
    """Interpret documented single-group affinity and CPU-set observations."""
    system_groups = group_ids(observation["system_groups"], "system processor group")
    process_groups = group_ids(observation["process_groups"], "process processor group")
    require(process_groups <= system_groups, "process group is outside the observed system groups")
    if len(system_groups) != 1 or process_groups != system_groups:
        raise UnavailableObservation("multi-group or unresolved Windows affinity")
    group = next(iter(system_groups))

    system, process = observation["system_mask"], observation["process_mask"]
    if system is None or process is None or observation["host_logical"] is None:
        raise UnavailableObservation("process/system affinity or logical count unavailable")
    require(integer(system, 1, MASK) and integer(process, 1, MASK) and process & ~system == 0
            and integer(observation["host_logical"], 1, 64)
            and system.bit_count() == observation["host_logical"],
            "inconsistent single-group affinity or host logical count")
    eligible = logical_ids(process)

    ids = query(observation["default_cpu_ids"], "default CPU set IDs")
    masks = query(observation["default_group_masks"], "default CPU set masks")
    rows = query(observation["system_cpu_sets"], "system CPU set inventory")
    require(all(integer(item, 0, 2**32 - 1) for item in ids) and len(ids) == len(set(ids)),
            "invalid default CPU set IDs")
    if masks:
        require(len(masks) == 1 and closed(masks[0], ("group", "mask"))
                and type(masks[0]["group"]) is int and masks[0]["group"] == group
                and integer(masks[0]["mask"], 1, MASK) and masks[0]["mask"] & ~system == 0,
                "invalid single-group default CPU set mask")
    if not rows:
        require(not ids and not masks, "defaults cannot refer to an empty CPU set inventory")
        return sorted(eligible)

    indexed = {}
    logical = set()
    for row in rows:
        require(closed(row, ("id", "group", "logical", "allocated", "allocated_to_target"))
                and integer(row["id"], 0, 2**32 - 1)
                and type(row["group"]) is int and row["group"] == group
                and integer(row["logical"], 0, 63)
                and type(row["allocated"]) is bool and type(row["allocated_to_target"]) is bool
                and (not row["allocated_to_target"] or row["allocated"])
                and row["id"] not in indexed and row["logical"] not in logical,
                "invalid or duplicate system CPU set row")
        indexed[row["id"]] = row
        logical.add(row["logical"])
    require(logical == logical_ids(system) and set(ids) <= indexed.keys(),
            "incomplete system CPU set inventory or unresolved default IDs")
    if ids and masks:
        require({indexed[i]["logical"] for i in ids} == logical_ids(masks[0]["mask"]),
                "default CPU-set IDs disagree with group masks")
    if ids:
        eligible &= {indexed[i]["logical"] for i in ids}
    if masks:
        eligible &= logical_ids(masks[0]["mask"])
    eligible -= {v["logical"] for v in indexed.values() if v["allocated"] and not v["allocated_to_target"]}
    if not eligible:
        raise UnavailableObservation("no logical processors satisfy affinity and CPU sets")
    return sorted(eligible)


def job_limit(job, host_logical):
    """Use an immediate-job rate as a necessary bound, never total allocation."""
    require(closed(job, ("membership", "immediate_query", "flags", "value"))
            and job["membership"] in ("outside", "inside", "error")
            and job["immediate_query"] in ("not-applicable", "sampled", "error"),
            "invalid Job Object observation")
    membership, state, flags, value = (job[k] for k in ("membership", "immediate_query", "flags", "value"))
    if membership == "error":
        require(state == "not-applicable" and flags is None and value is None,
                "unavailable Job membership must not claim a rate")
        raise UnavailableObservation("Job Object membership unavailable")
    if membership == "outside":
        require(state == "not-applicable" and flags is None and value is None,
                "unjobbed observation cannot declare an immediate Job rate")
        return {"scope": "no-job-observed-in-process", "mode": "not-applicable", "upper": None}
    if state != "sampled":
        require(state == "error" and flags is None and value is None, "invalid unavailable Job rate")
        raise UnavailableObservation("immediate Job CPU-rate query failed")
    require(integer(flags, 0, 31) and integer(value, 0, 2**32 - 1), "invalid Job flags or value")
    # winnt.h: ENABLE=1, WEIGHT_BASED=2, HARD_CAP=4, NOTIFY=8, MIN_MAX_RATE=16.
    mode = flags & ~8
    rate = None
    label = "disabled"
    if mode == 0:
        require(flags == value == 0, "disabled Job rate claims controls")
    elif mode == (1 | 4):
        require(1 <= value <= 10000, "invalid hard Job rate")
        label, rate = "hard-cap", value
    elif mode == (1 | 16):
        low, high = value & 0xffff, value >> 16
        require(1 <= low <= high <= 10000, "invalid min/max Job rate")
        label, rate = "min-max-ceiling", high
    elif mode == (1 | 2):
        require(1 <= value <= 9, "invalid weighted Job rate")
        label = "weight-not-capacity"
    elif mode == 1:
        require(1 <= value <= 10000, "invalid soft Job rate")
        label = "soft-rate-not-hard-cap"
    else:
        raise InvalidObservation("unsupported Job rate flags")
    # The immediate cap is relative to a possibly narrower parent. The
    # system-size interpretation is only an optimistic necessary ceiling.
    return {"scope": "ancestor-unresolved", "mode": label,
            "upper": Fraction(host_logical * rate, 10000) if rate is not None else None}


def memory(observation):
    values = observation["memory"]
    require(closed(values, MEMORY_KEYS) and all(v is None or integer(v, 0, 2**63 - 1) for v in values.values()),
            "invalid physical or commit memory observations")
    require(values["physical_total"] is None or values["physical_total"] > 0,
            "reported physical total cannot be zero")
    require(values["physical_available"] is None or values["physical_total"] is None
            or values["physical_available"] <= values["physical_total"], "physical free exceeds system total")
    require(observation["job"]["membership"] != "outside" or values["job_commit_available"] is None,
            "unjobbed observation cannot claim Job commit headroom")
    return values


def capture(observation):
    require(closed(observation, CAPTURE_KEYS) and observation["schema"] == OBSERVATION
            and observation["platform"] == "win32" and observation["python"] == "CPython 3.12"
            and integer(observation["process_id"], 1, 2**32 - 1)
            and integer(observation["sequence"], 0, 2**32 - 1), "not a versioned Windows 3.12 fixture")
    return {"ids": eligible_ids(observation),
            "job": job_limit(observation["job"], observation["host_logical"]),
            "memory": memory(observation)}


def budget(request):
    require(closed(request, ("schema", "kind", "outer", "ninja", "independent_work",
                             "allow_unresolved_ancestors", "reserve_bytes", "ram_per_worker", "commit_per_worker"))
            and request["schema"] == REQUEST and request["kind"] == "native-cpu-build"
            and type(request["allow_unresolved_ancestors"]) is bool
            and integer(request["independent_work"], 1, 10_000)
            and integer(request["reserve_bytes"], GIB, 2**60)
            and all(integer(request[k], 1, 2**60) for k in ("ram_per_worker", "commit_per_worker")),
            "request is not a reviewed native CPU-build fixture")
    # Existing stock/native policy remains the floor and owns its prior routes.
    native_build_limits.validate_dimensions(request["outer"], request["ninja"])


def review(request, before, after):
    budget(request)
    policy = {"outer": request["outer"], "ninja": request["ninja"]}
    slots = policy["outer"] * policy["ninja"]

    def result(matches, reason, details=None):
        return {"schema": RESULT, "enabled": False, "source": "unverified-local-fixture",
                "claim": "no stock or hosted allocation evidence; no launch authorized",
                "requested": policy, "fixture_fit": matches, "reason": reason,
                "effective_if_fixture_fits": policy.copy() if matches else None, "observed": details}

    try:
        first, second = capture(before), capture(after)
    except UnavailableObservation as failure:
        return result(False, str(failure))
    require(before["process_id"] == after["process_id"] and after["sequence"] == before["sequence"] + 1,
            "resource samples do not describe the same adjacent process observations")
    stable_fields = set(CAPTURE_KEYS) - {"sequence", "memory"}
    if any(before[k] != after[k] for k in stable_fields):
        return result(False, "CPU allocation observations changed between samples")
    slots_visible = len(first["ids"])
    job = first["job"]
    bound = job["upper"]
    details = {"host_logical": before["host_logical"], "eligible_logical_ids": first["ids"],
               "job_scope": job["scope"], "immediate_rate_mode": job["mode"],
               "immediate_rate_optimistic_upper": str(bound) if bound is not None else None,
               "nominal_nested_slots": slots}
    if policy["outer"] > request["independent_work"]:
        return result(False, "not enough independent work for the requested outer workers", details)
    if slots > slots_visible or bound is not None and slots > bound:
        return result(False, "requested nested slots exceed observed affinity or immediate Job ceiling", details)
    if job["scope"] == "ancestor-unresolved" and (not request["allow_unresolved_ancestors"] or slots > 2):
        return result(False, "unknown ancestor quota excludes this requested policy", details)
    minima = {}
    for key in MEMORY_KEYS:
        pair = first["memory"][key], second["memory"][key]
        if key == "job_commit_available":
            # Losing visibility cannot erase an already observed constraint.
            minima[key] = min((v for v in pair if v is not None), default=None)
        else:
            minima[key] = None if None in pair else min(pair)
    details["minimum_observed_bytes"] = minima
    if any(minima[k] is None for k in MEMORY_KEYS if k != "job_commit_available"):
        return result(False, "physical or process commit headroom unavailable", details)
    reserve = request["reserve_bytes"]
    ram = reserve + policy["outer"] * request["ram_per_worker"]
    commit = reserve + policy["outer"] * request["commit_per_worker"]
    job_commit = minima["job_commit_available"]
    if (minima["physical_available"] < ram or minima["process_commit_available"] < commit
            or job_commit is not None and job_commit < commit):
        return result(False, "insufficient physical or commit headroom for requested policy", details)
    if policy["ninja"] == 4 and (minima["physical_total"] < 14 * GIB or minima["physical_available"] < 8 * GIB):
        return result(False, "1x4 does not meet the existing 14 GiB total / 8 GiB available memory floor", details)
    return result(True, "fits only the supplied fixture; no allocation or stock-host claim", details)
