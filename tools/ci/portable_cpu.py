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


def windows_record(mask: int, system_mask: int, rate: tuple[int, int] | None, *, model: str):
    """Interpret one processor group's process affinity and visible Job CPU cap.

    A Job Object's hard rate is a fraction of total system capacity, not
    the already affinity-restricted subset. Intersect the two constraints.
    Do not infer the effective allocation from the processor model.
    """
    if mask <= 0 or system_mask <= 0 or mask & ~system_mask:
        raise UnsupportedCPU("invalid Windows process/system affinity masks")
    allowed = {i for i in range(mask.bit_length()) if mask & (1 << i)}
    bounds = []
    method = "GetProcessAffinityMask"
    if rate is not None:
        flags, value = rate
        method += "+JobObjectCpuRate"
        if flags & 1:
            if flags & 4 and not flags & 16:  # ENABLE | HARD_CAP
                cap = value
            elif flags & 16 and not flags & 4:  # ENABLE | MIN_MAX_RATE
                cap = value >> 16
            else:
                raise UnsupportedCPU("Windows Job Object CPU allocation is not a hard bound")
            if not 0 < cap <= 10000:
                raise UnsupportedCPU("invalid Windows Job Object CPU rate")
            bounds.append(Fraction(system_mask.bit_count() * cap, 10000))
    return result(allowed, None, bounds, platform="windows", method=method+"+vcpu", model=model)


def windows_capacity():
    import ctypes
    from ctypes import wintypes
    import platform as host_platform

    try:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        kernel.GetActiveProcessorGroupCount.restype = wintypes.WORD
        kernel.GetProcessAffinityMask.argtypes = [
            wintypes.HANDLE, ctypes.POINTER(ctypes.c_size_t), ctypes.POINTER(ctypes.c_size_t)]
        kernel.GetProcessAffinityMask.restype = wintypes.BOOL
        kernel.IsProcessInJob.argtypes = [wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.BOOL)]
        kernel.IsProcessInJob.restype = wintypes.BOOL
        kernel.QueryInformationJobObject.argtypes = [
            wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
        kernel.QueryInformationJobObject.restype = wintypes.BOOL
        if kernel.GetActiveProcessorGroupCount() != 1:
            raise UnsupportedCPU("Windows multiple processor groups require an explicit allocation detector")
        process = kernel.GetCurrentProcess()

        def observe():
            mask, system = ctypes.c_size_t(), ctypes.c_size_t()
            if not kernel.GetProcessAffinityMask(process, ctypes.byref(mask), ctypes.byref(system)):
                raise UnsupportedCPU("cannot query Windows process affinity")
            member = wintypes.BOOL()
            if not kernel.IsProcessInJob(process, None, ctypes.byref(member)):
                raise UnsupportedCPU("cannot query Windows Job Object membership")
            rate = None
            if member.value:
                data = (wintypes.DWORD * 2)()
                if not kernel.QueryInformationJobObject(None, 15, ctypes.byref(data), ctypes.sizeof(data), None):
                    raise UnsupportedCPU("cannot query visible Windows Job Object CPU rate")
                rate = tuple(data)
            return mask.value, system.value, rate

        first = observe()
        if first != observe():
            raise UnsupportedCPU("Windows CPU allocation changed during observation")
        return windows_record(*first, model=os.environ.get("PROCESSOR_IDENTIFIER") or
                              host_platform.processor() or "unknown")
    except (AttributeError, OSError) as exc:
        raise UnsupportedCPU(f"Windows CPU allocation is not observable: {exc}") from exc


def capacity():
    try:
        if sys.platform == "linux":
            return linux_capacity()
        if sys.platform == "win32":
            return windows_capacity()
        raise UnsupportedCPU(f"no reviewed allocation detector for {sys.platform}")
    except OSError as err:
        raise UnsupportedCPU(f"unable to inspect allocated CPU capacity: {err}") from err
