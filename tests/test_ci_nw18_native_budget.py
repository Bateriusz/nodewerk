"""Hosted lane policy/pressure telemetry, with no change to legacy proof gates."""
from pathlib import Path
import json
import sys
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci")]
from ci import native_budget
from ci.profiling import record_to
import native_production
import nw13_artifact_measure as film
import product_plan


@pytest.mark.parametrize(("workers", "jobs"), [(1, 1), (1, 2), (1, 4), (2, 1), (2, 2)])
def test_nominal_budget_and_preflight_select_exact_requested_pair(monkeypatch, workers, jobs):
    monkeypatch.setattr(native_budget, "host_sample", lambda: native_budget.HostSample(
        4, 16 * native_budget.GIB, 10 * native_budget.GIB,
    ))
    p = native_budget.select(workers, jobs, independent_tasks=7)
    assert (p.requested_workers, p.requested_jobs) == (p.workers, p.jobs) == (workers, jobs)
    assert p.workers * p.jobs <= 4


@pytest.mark.parametrize(("workers", "jobs"), [(2, 4), (3, 1), (4, 1), (6, 2), (1, 0), (1, 8), (True, 2), (1, True)])
def test_budget_rejects_bad_request_even_with_a_single_target(monkeypatch, workers, jobs):
    monkeypatch.setattr(native_budget, "host_sample", lambda: pytest.fail("invalid inputs queried host"))
    with pytest.raises(ValueError):
        native_budget.select(workers, jobs, independent_tasks=1)


@pytest.mark.parametrize("host", [
    native_budget.HostSample(None),
    native_budget.HostSample(3, 16 * native_budget.GIB, 10 * native_budget.GIB),
    native_budget.HostSample(4, 12 * native_budget.GIB, 10 * native_budget.GIB),
    native_budget.HostSample(4, 16 * native_budget.GIB, 6 * native_budget.GIB),
])
def test_only_expanded_1x4_is_gated_on_confirmed_host_headroom(monkeypatch, host):
    monkeypatch.setattr(native_budget, "host_sample", lambda: host)
    assert native_budget.select(2, 2, independent_tasks=7).workers == 2
    assert native_budget.select(1, 2, independent_tasks=7).workers == 1
    with pytest.raises(ValueError, match="select 1x2 or 2x1"):
        native_budget.select(1, 4, independent_tasks=1)


def test_profile_reports_requested_effective_and_sampled_pressure_without_paths(tmp_path, monkeypatch):
    G = native_budget.GIB
    values = iter([native_budget.HostSample(4, 16*G, 11*G, (0, 0, 0)),
                   native_budget.HostSample(4, 16*G, 10*G, (20, 20, 0)),
                   native_budget.HostSample(4, 16*G, 9*G, (40, 90, 30))])
    monkeypatch.setattr(native_budget, "host_sample", lambda: next(values))
    policy = native_budget.select(2, 2, independent_tasks=1)
    target = tmp_path / "profile.jsonl"
    with record_to(target), native_budget.observe(policy, name="production.build-policy"):
        pass
    row, = [json.loads(line) for line in target.read_text().splitlines()]
    assert (row["requested_outer_workers"], row["effective_outer_workers"]) == (2, 1)
    assert row["requested_build_jobs"] == row["effective_build_jobs"] == row["nominal_ninja_slots"] == 2
    assert row["requested_nominal_ninja_slots"] == 4
    assert row["logical_cpus"] == 4 and row["ram_total_bytes"] == 16*G
    assert row["ram_available_at_admission_bytes"] == 11*G and row["min_available_ram_bytes"] == 9*G
    assert row["ram_available_at_start_bytes"] == 10*G
    assert row["peak_sampled_host_cpu_percent"] == 80 and row["host_samples"] == 2
    assert str(tmp_path) not in target.read_text()


def test_windows_sampler_uses_host_memory_and_keeps_full_64_bit_ticks(monkeypatch):
    G = native_budget.GIB

    def memory(pointer):
        target = pointer._obj
        assert target.length == native_budget.ctypes.sizeof(native_budget._Memory)
        target.total, target.available = 16*G, 9*G
        return True

    def system_times(*pointers):
        for i, pointer in enumerate(pointers):
            pointer._obj.dwHighDateTime = i + 1
            pointer._obj.dwLowDateTime = i + 100
        return True

    monkeypatch.setattr(native_budget, "os", SimpleNamespace(name="nt", cpu_count=lambda: 4))
    monkeypatch.setattr(native_budget.ctypes, "windll", SimpleNamespace(kernel32=SimpleNamespace(
        GlobalMemoryStatusEx=memory, GetSystemTimes=system_times,
    )), raising=False)
    assert native_budget.host_sample() == native_budget.HostSample(
        4, 16*G, 9*G, tuple(((i + 1) << 32) + i + 100 for i in range(3)),
    )
    assert native_budget.busy_percent((0, 0, 0), (89, 80, 10)) is None
    assert native_budget.busy_percent((1, 1, 1), (0, 0, 0)) is None


@pytest.mark.parametrize("lane", ["native", "film"])
def test_real_cli_rejects_oversubscription_before_outputs(tmp_path, monkeypatch, capsys, lane):
    monkeypatch.chdir(tmp_path)
    if lane == "native":
        p = {"revision": "a" * 40, "delivery": "none", "targets": [{"id": "test"}]}
        monkeypatch.setenv("PLAN", json.dumps(p))
        monkeypatch.setenv("NW18_NATIVE_PRODUCTION_WORKERS", "2")
        monkeypatch.setenv("NW18_NATIVE_BUILD_JOBS", "4")
        monkeypatch.setattr(product_plan, "check", lambda actual: None)
        monkeypatch.setattr(sys, "argv", ["native_production.py", "native", "--revision", p["revision"]])
        with pytest.raises(ValueError, match="four nominal Ninja slots"):
            native_production.main()
    else:
        env = {"NW18_FILM_BUILD_WORKERS": "2", "NW18_FILM_BUILD_JOBS": "4"}
        monkeypatch.setattr(film, "os", SimpleNamespace(name="nt", environ=env))
        with pytest.raises(SystemExit) as exc:
            film.main(["--repo-root", str(ROOT), "--template", "player.exe", "--dxc", "dxc.exe",
                       "--output-dir", str(tmp_path / "proof")])
        assert exc.value.code == 1 and "four nominal Ninja slots" in capsys.readouterr().err
    assert not (tmp_path / "build").exists() and not (tmp_path / "proof").exists()


@pytest.mark.parametrize("slots,total,free,tasks,expected", [
    (4, 16, 10, 4, (2, 2)),
    (4, 16, 10, 1, (1, 4)),
    (3, 16, 10, 4, (1, 3)),
    (2, 8, 4, 1, (1, 2)),
    (4, 16, 3, 4, (1, 1)),
    (1, 16, 10, 4, (1, 1)),
])
def test_auto_build_policy_uses_visible_capacity(monkeypatch, slots, total, free, tasks, expected):
    from ci import native_budget as budget
    monkeypatch.setattr(budget, "windows_cpu_slots", lambda: slots)
    monkeypatch.setattr(budget, "host_sample", lambda: budget.HostSample(4, total * budget.GIB, free * budget.GIB))
    policy = budget.select_auto(independent_tasks=tasks)
    assert (policy.workers, policy.jobs) == expected
    # Prove the automatic policy is not capped at four CPU slots.
    monkeypatch.setattr(budget, "windows_cpu_slots", lambda: 8)
    monkeypatch.setattr(budget, "host_sample", lambda: budget.HostSample(8, 32 * budget.GIB, 20 * budget.GIB))
    expanded = budget.select_auto(independent_tasks=2)
    assert (expanded.workers, expanded.jobs) == (2, 4)
    assert budget.select_auto(independent_tasks=1).jobs == 8
