from fractions import Fraction
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "ci"))
import portable_cpu as cpu


V2 = "29 23 0:26 / /sys/fs/cgroup rw,nosuid,nodev - cgroup2 cgroup rw\n"
V1 = "34 23 0:26 / /sys/fs/cgroup/cpu rw,nosuid,nodev - cgroup cgroup rw,cpu,cpuacct\n"


def fake_read(entries):
    def read(path):
        name = str(path)
        if name not in entries:
            raise FileNotFoundError(path)
        return entries[name]
    return read


def capacity(allowed, cores=None, quotas=()):
    return cpu.result(allowed, cores, list(quotas), platform="test", method="observed", model="test")


@pytest.mark.parametrize("workers", [1, 2, 4, 8])
def test_vcpu_cardinality_preserves_allocated_worker_number(workers):
    outcome = capacity(set(range(workers)))
    assert outcome["workers"] == workers
    assert outcome["vcpu_count"] == workers
    assert outcome["physical_cores"] is None


def test_nested_v2_quota_and_effective_affinity_intersection():
    read = fake_read({"/sys/fs/cgroup/cgroup.controllers": "cpu io memory",
                      "/sys/fs/cgroup/parent/cpu.max": "150000 100000",
                      "/sys/fs/cgroup/parent/ci/cpu.max": "max 100000"})
    variant, bounds = cpu.linux_bounds("0::/parent/ci\n", V2, read)
    assert variant == "v2" and bounds == [Fraction(3, 2)]
    assert capacity({1, 3, 5, 7}, quotas=bounds)["workers"] == 1
    assert capacity({1, 3, 5, 7}, quotas=[Fraction(5, 2)])["workers"] == 2
    assert capacity({9}, quotas=[Fraction(1, 3)])["workers"] == 1
    assert capacity({9}, quotas=[Fraction(8)])["workers"] == 1


def test_v1_explicit_cpu_controller_owns_hybrid_bound():
    read = fake_read({
        "/sys/fs/cgroup/cpu/cpu.cfs_quota_us": "400000",
        "/sys/fs/cgroup/cpu/cpu.cfs_period_us": "100000",
        "/sys/fs/cgroup/cpu/slice/cpu.cfs_quota_us": "200000",
        "/sys/fs/cgroup/cpu/slice/cpu.cfs_period_us": "100000",
        "/sys/fs/cgroup/cpu/slice/ci/cpu.cfs_quota_us": "-1",
        "/sys/fs/cgroup/cpu/slice/ci/cpu.cfs_period_us": "100000",
    })
    mode, bounds = cpu.linux_bounds("2:cpu,cpuacct:/slice/ci\n0::/separate\n", V1 + V2, read)
    assert mode == "v1" and bounds == [2, 4]
    assert capacity(set(range(8)), quotas=bounds)["workers"] == 2


def test_partial_ancestry_and_incomplete_limits_fail_closed():
    with pytest.raises(cpu.UnsupportedCPU, match="ancestry"):
        cpu.linux_bounds("0::/parent/ci\n", V2.replace(" / /sys/", " /parent /sys/"), fake_read({}))
    with pytest.raises(cpu.UnsupportedCPU, match="quota interface"):
        cpu.linux_bounds("0::/parent/ci\n", V2, fake_read({}))
    with pytest.raises(cpu.UnsupportedCPU, match="period"):
        cpu.linux_bounds("0::/parent/ci\n", V2,
                         fake_read({"/sys/fs/cgroup/parent/ci/cpu.max": "max 0"}))


def test_smt_only_collapses_consistent_observable_siblings():
    directory = Path("/sys/devices/system/cpu")
    values = {}
    for index, package, core, siblings in ((0, 0, 0, "0,4"), (4, 0, 0, "0,4"),
                                            (6, 1, 0, "2,6")):
        path = directory / f"cpu{index}/topology"
        values[str(path / "physical_package_id")] = str(package)
        values[str(path / "core_id")] = str(core)
        values[str(path / "thread_siblings_list")] = siblings
    own = {0, 4, 6}
    detected = cpu.linux_cores(own, fake_read(values))
    assert capacity(own, detected)["physical_cores"] == 2
    assert capacity(own, detected)["workers"] == 2
    values[str(directory / "cpu4/topology/thread_siblings_list")] = "4"
    assert cpu.linux_cores(own, fake_read(values)) is None
    assert capacity(own)["workers"] == 3


def test_allocation_receipt_cannot_overstate_detected_effective_quota():
    facts = capacity({0, 1, 2, 3}, quotas=[Fraction(5, 2)])
    cpu.validate_record(facts, platform="test")
    with pytest.raises(cpu.UnsupportedCPU, match="effective quota"):
        cpu.validate_record({**facts, "workers": 4}, platform="test")
    with pytest.raises(cpu.UnsupportedCPU, match="allocated CPU ID"):
        cpu.validate_record({**facts, "cpu_ids": [0, 0, 2, 3]}, platform="test")


def test_missing_child_quota_requires_proven_absent_delegation():
    path = "/sys/fs/cgroup"
    entries = {
        path + "/cgroup.controllers": "cpu io memory",
        path + "/parent/cpu.max": "150000 100000",
        path + "/parent/cgroup.subtree_control": "io memory",
        path + "/parent/ci/cgroup.controllers": "io memory",
    }
    result = cpu.linux_bounds("0::/parent/ci\n", V2, fake_read(entries))
    assert result == ("v2", [Fraction(3, 2)])
    entries[path + "/parent/cgroup.subtree_control"] += " cpu"
    with pytest.raises(cpu.UnsupportedCPU, match="quota interface"):
        cpu.linux_bounds("0::/parent/ci\n", V2, fake_read(entries))
    entries[path + "/parent/ci/cgroup.controllers"] = "cpu io memory"
    with pytest.raises(cpu.UnsupportedCPU, match="quota interface"):
        cpu.linux_bounds("0::/parent/ci\n", V2, fake_read(entries))


def test_platform_not_activated_fails_without_inspecting_linux_capacity(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr(cpu, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(cpu, "linux_capacity", lambda: pytest.fail("unsupported platform reached Linux detector"))
    with pytest.raises(cpu.UnsupportedCPU, match="no reviewed allocation detector for darwin"):
        cpu.capacity()
    windows = cpu.windows_record(0xff, 0xff, (0, 0), model="Windows VM")
    assert windows["workers"] == windows["vcpu_count"] == 8
    cpu.validate_record(windows, platform="windows")
    limited = cpu.windows_record(0xf, 0xff, (5, 2500), model="Windows VM")
    assert limited["workers"] == 2 and limited["vcpu_count"] == 4
    assert limited["quota"] == ["2"]
    cpu.validate_record(limited, platform="windows")
    assert cpu.windows_record(0xff, 0xff, (17, (7500 << 16) | 1000), model="VM")["workers"] == 6
    with pytest.raises(cpu.UnsupportedCPU, match="not a hard bound"):
        cpu.windows_record(0xf, 0xf, (3, 5), model="VM")
    monkeypatch.setattr(cpu, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(cpu, "windows_capacity", lambda: windows)
    assert cpu.capacity() == windows
