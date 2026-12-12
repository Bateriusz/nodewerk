"""Conservative hosted native build policy and optional host-level telemetry."""
from contextlib import contextmanager
from dataclasses import dataclass
import ctypes
from ctypes import wintypes
import os
from threading import Event, Thread

from ci.native_build_limits import DEFAULT_JOBS, validate_dimensions
from ci.profiling import stage

GIB = 1024**3


class _Memory(ctypes.Structure):
    _fields_ = [
        ("length", wintypes.DWORD), ("load", wintypes.DWORD),
        ("total", ctypes.c_uint64), ("available", ctypes.c_uint64),
        ("page_total", ctypes.c_uint64), ("page_available", ctypes.c_uint64),
        ("virtual_total", ctypes.c_uint64), ("virtual_available", ctypes.c_uint64),
        ("extended_available", ctypes.c_uint64),
    ]


@dataclass(frozen=True)
class HostSample:
    logical_cpus: int | None
    ram_total_bytes: int | None = None
    ram_available_bytes: int | None = None
    cpu_times: tuple[int, int, int] | None = None


def host_sample():
    cpu_count = os.cpu_count()
    if os.name != "nt":
        # This is intentionally Windows host telemetry, not a Linux estimate
        # of the resource envelope of a cross-compiled player.
        return HostSample(cpu_count)
    total = available = cpu_times = None
    try:
        kernel = ctypes.windll.kernel32
        memory = _Memory(length=ctypes.sizeof(_Memory))
        if kernel.GlobalMemoryStatusEx(ctypes.byref(memory)) and memory.total:
            total, available = int(memory.total), int(memory.available)
        times = [wintypes.FILETIME() for _ in range(3)]
        if kernel.GetSystemTimes(*(ctypes.byref(t) for t in times)):
            cpu_times = tuple((int(t.dwHighDateTime) << 32) + int(t.dwLowDateTime) for t in times)
    except (AttributeError, OSError):
        # A collection failure must not invalidate previously qualified
        # baseline policies or suppress a real proof failure.
        pass
    return HostSample(cpu_count, total, available, cpu_times)


@dataclass(frozen=True)
class ExportPolicy:
    requested_workers: int
    requested_jobs: int
    workers: int
    jobs: int
    host: HostSample

    def summary(self):
        return (f"requested={self.requested_workers}x{self.requested_jobs}, "
                f"effective={self.workers}x{self.jobs}; host CPU={self.host.logical_cpus}, "
                f"physical RAM bytes={self.host.ram_total_bytes}, "
                f"available RAM bytes={self.host.ram_available_bytes}")


def select(workers, jobs=None, *, independent_tasks):
    jobs = DEFAULT_JOBS if jobs is None else jobs
    validate_dimensions(workers, jobs)
    if independent_tasks < 1:
        raise ValueError("controlled builds require independent work")
    host = host_sample()
    if jobs == 4 and (not host.logical_cpus or host.logical_cpus < 4
                      or not host.ram_total_bytes or host.ram_total_bytes < 14 * GIB
                      or not host.ram_available_bytes or host.ram_available_bytes < 8 * GIB):
        raise ValueError("1x4 needs measured 4 logical CPUs, 14 GiB physical and 8 GiB available RAM "
                         f"(observed CPU={host.logical_cpus}, total={host.ram_total_bytes}, "
                         f"available={host.ram_available_bytes} bytes); select 1x2 or 2x1 on this runner")
    if os.name == "nt" and os.environ.get("GITHUB_ACTIONS") == "true" and workers * jobs > windows_cpu_slots():
        raise ValueError("explicit benchmark exceeds the detected runner CPU allocation")
    return ExportPolicy(workers, jobs, min(workers, independent_tasks), jobs, host)


def windows_cpu_slots():
    """Use the same effective allocation as the hosted pytest/build entry points."""
    from ci import runner_budget
    measured = runner_budget.allocation()["workers"]
    if os.environ.get(runner_budget.ENV) is not None:
        measured = min(measured, runner_budget.build_slots())
    return measured


def select_auto(*, independent_tasks):
    if independent_tasks < 1:
        raise ValueError("controlled builds require independent work")
    host = host_sample()
    slots = windows_cpu_slots()
    # Reserve observed memory per concurrent compiler/linker slot; this is a
    # workload-specific memory bound, not a hard-coded vCPU maximum.
    total = host.ram_total_bytes or 0
    available = host.ram_available_bytes or 0
    slots = max(1, min(slots, 2 * total // (7 * GIB), available // (2 * GIB)))
    # These export arms have at most two independently reviewed build contexts.
    # An odd budget goes to one build rather than leaving a CPU idle.
    workers = 2 if independent_tasks >= 2 and slots % 2 == 0 else 1
    jobs = slots // workers
    return ExportPolicy(workers, jobs, workers, jobs, host)


def busy_percent(old, new):
    if old is None or new is None:
        return None
    idle, kernel, user = (after - before for before, after in zip(old, new, strict=True))
    # Windows kernel ticks include idle: don't count those as work.
    total = kernel + user
    if min(idle, kernel, user) < 0 or not 0 <= idle <= kernel or total == 0:
        return None
    return round(100 * (total - idle) / total, 2)


@contextmanager
def observe(policy, *, name):
    """Report sampled host pressure with the actual proof root, without changing its gate."""
    with stage(name, kind="resource") as row:
        if row is None:
            yield
            return
        stop = Event()
        initial = host_sample()
        previous = initial.cpu_times
        min_ram = initial.ram_available_bytes
        peak_cpu = None
        samples = 1

        def sample():
            nonlocal previous, min_ram, peak_cpu, samples
            current = host_sample()
            busy = busy_percent(previous, current.cpu_times)
            previous = current.cpu_times
            if busy is not None:
                peak_cpu = max(peak_cpu or 0, busy)
            if current.ram_available_bytes is not None:
                min_ram = (current.ram_available_bytes if min_ram is None
                           else min(min_ram, current.ram_available_bytes))
            samples += 1

        def monitor():
            while not stop.wait(1):
                sample()

        monitor_thread = None
        if initial.ram_total_bytes is not None or previous is not None:
            monitor_thread = Thread(target=monitor, name="nw18-resource-sampler", daemon=True)
            try:
                monitor_thread.start()
            except RuntimeError:
                monitor_thread = None
        try:
            yield
        finally:
            if monitor_thread is not None:
                stop.set()
                monitor_thread.join()
                sample()
            row.update(
                requested_outer_workers=policy.requested_workers, requested_build_jobs=policy.requested_jobs,
                effective_outer_workers=policy.workers, effective_build_jobs=policy.jobs,
                requested_nominal_ninja_slots=policy.requested_workers * policy.requested_jobs,
                nominal_ninja_slots=policy.workers * policy.jobs, logical_cpus=policy.host.logical_cpus,
                ram_total_bytes=policy.host.ram_total_bytes,
                ram_available_at_admission_bytes=policy.host.ram_available_bytes,
                ram_available_at_start_bytes=initial.ram_available_bytes,
                min_available_ram_bytes=min_ram, peak_sampled_host_cpu_percent=peak_cpu, host_samples=samples,
            )
