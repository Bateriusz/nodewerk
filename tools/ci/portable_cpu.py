"""Determine integer CI worker capacity; uncertainty is not serial success."""
from __future__ import annotations

from fractions import Fraction
import os
from pathlib import Path, PurePosixPath
import re
import sys


class UnsupportedCPU(ValueError):
    pass


def result(allowed, cores, bounds, *, platform, method, model):
    if not allowed or (cores is not None and set(allowed) != set(cores)):
        raise UnsupportedCPU("no reliable allocated CPU set")
    capacity = len(allowed) if cores is None else len(set(cores.values()))
    capped = min([Fraction(capacity), *bounds])
    if capped <= 0:
        raise UnsupportedCPU("nonpositive CPU allocation")
    return {"platform": platform, "method": method, "model": model,
            "cpu_ids": sorted(allowed), "vcpu_count": len(allowed),
            "physical_cores": capacity if cores is not None else None,
            "quota": [str(x) for x in bounds], "workers": max(1, capped.numerator // capped.denominator)}


def validate_record(record, *, platform):
    keys = {"platform", "method", "model", "cpu_ids", "vcpu_count", "physical_cores",
            "quota", "workers"}
    if (not isinstance(record, dict) or set(record) != keys or record["platform"] != platform
            or not all(isinstance(record[k], str) and record[k] for k in ("method", "model"))
            or not isinstance(record["cpu_ids"], list)
            or not all(type(cpu) is int and cpu >= 0 for cpu in record["cpu_ids"])
            or not isinstance(record["quota"], list)
            or not all(isinstance(x, str) and re.fullmatch(r"[1-9][0-9]*(?:/[1-9][0-9]*)?", x)
                       for x in record["quota"])
            or type(record["workers"]) is not int or type(record["vcpu_count"]) is not int):
        raise UnsupportedCPU("malformed runner allocation receipt")
    ids = record["cpu_ids"]
    if ids != sorted(set(ids)) or not ids or record["vcpu_count"] != len(ids):
        raise UnsupportedCPU("invalid allocated CPU ID inventory")
    physical = record["physical_cores"]
    if physical is not None and (type(physical) is not int or not 1 <= physical <= len(ids)):
        raise UnsupportedCPU("inconsistent physical CPU topology")
    effective = min(Fraction(physical if physical is not None else len(ids)),
                    *(Fraction(x) for x in record["quota"])) if record["quota"] else (
                        Fraction(physical if physical is not None else len(ids)))
    if record["workers"] != max(1, effective.numerator // effective.denominator):
        raise UnsupportedCPU("pytest allocation receipt does not account for effective quota")


def _unescape(text: str) -> str:
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), text)


def _absolute(value: str) -> PurePosixPath:
    path = PurePosixPath(value)
    if not path.is_absolute() or ".." in path.parts:
        raise UnsupportedCPU("malformed cgroup path")
    return path


def _memberships(text: str):
    resources = {}
    for line in text.splitlines():
        fields = line.split(":", 2)
        if len(fields) != 3 or not fields[0].isdigit():
            raise UnsupportedCPU("malformed cgroup membership")
        number, controllers, path = fields
        mode = "v1" if "cpu" in controllers.split(",") else (
            "v2" if number == "0" and not controllers else None)
        if mode:
            if mode in resources:
                raise UnsupportedCPU("ambiguous cgroup membership")
            resources[mode] = _absolute(path)
    return resources


def _mounts(text: str):
    for line in text.splitlines():
        left, sep, right = line.partition(" - ")
        first, rest = left.split(), right.split()
        if not sep or len(first) < 6 or len(rest) < 3:
            raise UnsupportedCPU("malformed mount metadata")
        if rest[0] == "cgroup2":
            mode = "v2"
        elif rest[0] == "cgroup" and "cpu" in rest[2].split(","):
            mode = "v1"
        else:
            continue
        yield mode, _absolute(_unescape(first[3])), _absolute(_unescape(first[4]))


def _fraction(quota: str, period: str, unlimited: str):
    if not re.fullmatch(r"[1-9][0-9]{0,18}", period):
        raise UnsupportedCPU("invalid CPU quota period")
    if quota == unlimited:
        return None
    if not re.fullmatch(r"[1-9][0-9]{0,18}", quota):
        raise UnsupportedCPU("invalid CPU quota")
    return Fraction(int(quota), int(period))


def linux_bounds(membership, mountinfo, read):
    memberships = _memberships(membership)
    # On a hybrid machine the explicit v1 controller owns CPU; cgroup2 by
    # itself may coexist solely to represent unrelated resource memberships.
    mode = "v1" if "v1" in memberships else "v2"
    if mode not in memberships:
        raise UnsupportedCPU("no observable CPU cgroup hierarchy")
    current = memberships[mode]
    candidates = [mount for mount in _mounts(mountinfo) if mount[0] == mode]
    whole = {prefix for _, base, prefix in candidates if str(base) == "/"}
    if len(whole) != 1:
        raise UnsupportedCPU("CPU cgroup ancestry is incomplete or ambiguous")
    mount, = whole
    quotas = []
    for rel in (current, *current.parents):
        absolute = Path(str(mount / rel.relative_to("/")))
        if mode == "v2":
            try:
                fields = read(absolute / "cpu.max").split()
            except FileNotFoundError:
                # A v2 child can exist without a local CPU interface: the
                # parent's CPU limit still applies. Prove absent delegation
                # from both metadata views before moving to that parent.
                try:
                    available = read(absolute / "cgroup.controllers").split()
                    if rel == PurePosixPath("/") and "cpu" in available:
                        continue
                    if (rel != PurePosixPath("/") and "cpu" not in available
                            and "cpu" not in read(absolute.parent / "cgroup.subtree_control").split()):
                        continue
                except FileNotFoundError:
                    pass
                raise UnsupportedCPU("CPU quota interface is not visible") from None
            if len(fields) != 2:
                raise UnsupportedCPU("invalid cgroup v2 CPU quota")
            cap = _fraction(*fields, "max")
        else:
            cap = _fraction(read(absolute / "cpu.cfs_quota_us").strip(),
                            read(absolute / "cpu.cfs_period_us").strip(), "-1")
        if cap is not None:
            quotas.append(cap)
    return mode, quotas


def _cpu_list(text: str) -> set[int]:
    values = set()
    for part in text.strip().split(","):
        m = re.fullmatch(r"([0-9]{1,6})(?:-([0-9]{1,6}))?", part)
        if not m:
            raise UnsupportedCPU("invalid processor list")
        a, b = int(m[1]), int(m[2] or m[1])
        if b < a or b - a > 65_535:
            raise UnsupportedCPU("invalid processor range")
        values.update(range(a, b + 1))
    return values


def linux_cores(allowed, read):
    cores, siblings = {}, {}
    for cpu in allowed:
        directory = Path(f"/sys/devices/system/cpu/cpu{cpu}/topology")
        core = tuple(read(directory / field).strip() for field in ("physical_package_id", "core_id"))
        if not all(re.fullmatch(r"[0-9]{1,7}", value) for value in core):
            return None
        cores[cpu] = core
        siblings[cpu] = _cpu_list(read(directory / "thread_siblings_list")) & allowed
    for cpu in allowed:
        if siblings[cpu] != {other for other in allowed if cores[other] == cores[cpu]}:
            return None
    return cores


def linux_capacity():
    def read(path):
        return Path(path).read_text(encoding="utf-8", errors="strict")

    allowed = os.sched_getaffinity(0)
    membership = read("/proc/self/cgroup")
    mountinfo = read("/proc/self/mountinfo")
    mode, bounds = linux_bounds(membership, mountinfo, read)
    info = read("/proc/cpuinfo")
    model = re.search(r"(?m)^model name\s*:\s*(.+)$", info)
    dmi = ""
    for field in ("product_name", "sys_vendor"):
        try:
            dmi += read(Path("/sys/class/dmi/id") / field).strip() + " "
        except OSError:
            pass
    virtual = bool(re.search(r"(?mi)^(?:flags|features)\s*:.*\bhypervisor\b", info)
                   or re.search(r"\b(virtual|qemu|kvm|xen|vmware|amazon ec2|google compute)\b", dmi, re.I)
                   or Path("/sys/hypervisor/type").is_file())
    try:
        cores = None if virtual else linux_cores(allowed, read)
    except (OSError, UnsupportedCPU):
        cores = None
    if (allowed != os.sched_getaffinity(0) or membership != read("/proc/self/cgroup")
            or (mode, bounds) != linux_bounds(read("/proc/self/cgroup"), read("/proc/self/mountinfo"), read)):
        raise UnsupportedCPU("CPU restrictions changed while observing allocation")
    return result(allowed, cores, bounds, platform="linux",
                  method=f"sched_getaffinity+cgroup-{mode}+" + ("physical" if cores else "vcpu"),
                  model=model[1].strip() if model else "unknown")


def windows_observed_job_bound(system_slots, eligible_slots, flags, value):
    """Use a relative visible cap only when all possible parent rates agree on N."""
    if not 1 <= eligible_slots <= system_slots:
        raise UnsupportedCPU("inconsistent Windows process/system allocation")
    # winnt.h: ENABLE=1, WEIGHT_BASED=2, HARD_CAP=4, NOTIFY=8, MIN_MAX_RATE=16.
    mode = flags & ~8
    cap = None
    if mode == (1 | 4) and 1 <= value <= 10_000:
        cap = Fraction(system_slots * value, 10_000)
    elif mode == (1 | 16):
        floor, ceiling = value & 0xffff, value >> 16
        if not 1 <= floor <= ceiling <= 10_000:
            raise UnsupportedCPU("malformed Windows job min/max rate")
        cap = Fraction(system_slots * ceiling, 10_000)
    elif not (mode == 0 and value == 0 or mode == (1 | 2) and 1 <= value <= 9):
        raise UnsupportedCPU("malformed or unsupported Windows job CPU rate")
    if eligible_slots == 1:
        return [cap] if cap is not None else []
    if cap is not None and cap < 2:
        return [cap]  # At most one after integer flooring for every positive parent grant.
    raise UnsupportedCPU("Windows job ancestor CPU restrictions cannot establish the allocated worker count")



def windows_capacity():
    # Import only on Windows. The hosted supported topology is deliberately
    # one processor group, with currently observable process and CPU-set data.
    import ctypes as c
    from ctypes import wintypes as W
    import struct

    dll = c.WinDLL("kernel32", use_last_error=True)
    uintptr = c.c_size_t
    P = c.POINTER
    dword, word, boolean = W.DWORD, W.WORD, W.BOOL

    def bind(name, returns, *args):
        try:
            fn = getattr(dll, name)
        except AttributeError as err:
            raise UnsupportedCPU(f"Windows CPU API unavailable: {name}") from err
        fn.argtypes = args
        fn.restype = returns
        return fn

    current = bind("GetCurrentProcess", W.HANDLE)()
    groups = bind("GetActiveProcessorGroupCount", word)
    affinity_mask = bind("GetProcessAffinityMask", boolean, W.HANDLE, P(uintptr), P(uintptr))
    in_job = bind("IsProcessInJob", boolean, W.HANDLE, W.HANDLE, P(boolean))
    query_job = bind("QueryInformationJobObject", boolean, W.HANDLE, c.c_int,
                     W.LPVOID, dword, P(dword))

    class GroupAffinity(c.Structure):
        _fields_ = [("mask", uintptr), ("group", word), ("reserved", word * 3)]

    process_sets = bind("GetProcessDefaultCpuSets", boolean, W.HANDLE, P(dword), dword, P(dword))
    process_masks = bind("GetProcessDefaultCpuSetMasks", boolean, W.HANDLE, P(GroupAffinity),
                         word, P(word))
    system_sets = bind("GetSystemCpuSetInformation", boolean, W.LPVOID, dword, P(dword),
                       W.HANDLE, dword)

    def read_query(fn, element, count_type, *prefix):
        count = count_type()
        c.set_last_error(0)
        ok = fn(*prefix, None, 0, c.byref(count))
        if not ok and (c.get_last_error() != 122 or not count.value):
            raise UnsupportedCPU("Windows CPU set query failed")
        if count.value == 0:
            return []
        if count.value > 65_535:
            raise UnsupportedCPU("Windows CPU set query is unexpectedly large")
        requested = count.value
        array = (element * requested)()
        if not fn(*prefix, array, requested, c.byref(count)) or count.value != requested:
            raise UnsupportedCPU("Windows CPU sets changed during observation")
        return list(array)

    def observe():
        if groups() != 1:
            raise UnsupportedCPU("unverified Windows processor-group topology")
        effective, system = uintptr(), uintptr()
        if not affinity_mask(current, c.byref(effective), c.byref(system)) or effective.value == 0:
            raise UnsupportedCPU("Windows process affinity unavailable")
        assigned_job = boolean()
        if not in_job(current, None, c.byref(assigned_job)):
            raise UnsupportedCPU("Windows job membership unobservable")
        rate = None
        if assigned_job.value:
            # NULL returns the associated job, not an independently proven
            # root. Interpret only observations that determine N regardless
            # of any narrower positive grant by ancestors.
            raw, returned = (dword * 2)(), dword()
            if (not query_job(None, 15, c.byref(raw), c.sizeof(raw), c.byref(returned))
                    or returned.value != c.sizeof(raw)):
                raise UnsupportedCPU("Windows job CPU restriction is unreadable")
            rate = tuple(raw)
        selected = set(read_query(process_sets, dword, dword, current))
        masks = read_query(process_masks, GroupAffinity, word, current)
        if len(masks) > 1 or any(mask.group != 0 or mask.reserved[:] != [0, 0, 0] for mask in masks):
            raise UnsupportedCPU("unsupported Windows CPU-set mask topology")
        needed = dword()
        c.set_last_error(0)
        ok = system_sets(None, 0, c.byref(needed), current, 0)
        if ok or c.get_last_error() != 122 or not 32 <= needed.value <= 1_048_576:
            raise UnsupportedCPU("cannot size Windows system CPU set metadata")
        metadata = c.create_string_buffer(needed.value)
        if not system_sets(metadata, len(metadata), c.byref(needed), current, 0) or needed.value != len(metadata):
            raise UnsupportedCPU("Windows system CPU set metadata is incomplete")
        found = set()
        cores = {}
        offset = 0
        while offset < needed.value:
            if offset + 8 > needed.value:
                raise UnsupportedCPU("truncated Windows CPU set header")
            size, kind = struct.unpack_from("<II", metadata, offset)
            if size < 8 or offset + size > needed.value:
                raise UnsupportedCPU("invalid Windows CPU set entry")
            if kind == 0:
                if size < 32:
                    raise UnsupportedCPU("invalid Windows CPU set topology entry")
                cpu_id, group, index, core = struct.unpack_from("<IHBB", metadata, offset + 8)
                flags = metadata[offset + 19][0]
                if group != 0 or cpu_id in found or index >= 8 * c.sizeof(uintptr):
                    raise UnsupportedCPU("ambiguous Windows CPU set topology")
                found.add(cpu_id)
                choice = not selected or cpu_id in selected
                allocated_elsewhere = flags & 2 and not flags & 4
                bit = 1 << index
                if choice and not allocated_elsewhere and effective.value & bit and (
                        not masks or masks[0].mask & bit):
                    if index in cores:
                        raise UnsupportedCPU("duplicate Windows logical processor index")
                    cores[index] = core
            offset += size
        if not selected <= found:
            raise UnsupportedCPU("process default CPU sets cannot be resolved")
        bounds = windows_observed_job_bound(system.value.bit_count(), len(cores), *rate) if rate else []
        return cores, bounds, rate

    effective, bounds, rate = observe()
    if (effective, bounds, rate) != observe():
        raise UnsupportedCPU("Windows processor eligibility changed during observation")
    # Hypervisor/opaque topology is intentionally labeled vCPU on hosted
    # Windows. CPU-set core labels there don't assert host physical cores.
    method = "single-group-affinity+system-and-default-cpu-sets+vcpu"
    if rate is not None:
        method += "+observed-job-bounds-prove-one"
    return result(set(effective), None, bounds, platform="windows",
                  method=method,
                  model=os.environ.get("PROCESSOR_IDENTIFIER", "unknown"))


def capacity():
    try:
        if sys.platform == "linux":
            return linux_capacity()
        if sys.platform == "win32":
            return windows_capacity()
        raise UnsupportedCPU(f"no reviewed allocation detector for {sys.platform}")
    except OSError as err:
        raise UnsupportedCPU(f"unable to inspect allocated CPU capacity: {err}") from err
