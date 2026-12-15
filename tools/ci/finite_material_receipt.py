"""Finite witness checks common to production and independent reception."""
from pathlib import PureWindowsPath
import math
import re
import shutil
import stat
import struct
import time

import finite_material_pixels as pixels
from finite_material_pixels import need
import finite_material_source as source
import focused_native_setup as focused
import nw45_point_shadow_native as sessions
import nwp_package as nwp
from point_shadow_native import source_identity
from point_shadow_reference import digest, encoded
import runner_budget

MIB = 1 << 20
GIB = 1 << 30
MEMORY = 16 * MIB
CLEANUP = 20
ARMS = ("A", "B")
LIMITS = {"runtime": 90, "prepare": 260, "capture": 100, "seal": 30}
PHASES = ("runtime", "reader", "graphics", *ARMS, "capture")


def budget(start_ms, now):
    need(re.fullmatch(r"[0-9]{13}", start_ms or ""), "missing focused job clock")
    elapsed = now - int(start_ms) / 1000
    seconds = min(480, 980 - elapsed)
    need(math.isfinite(elapsed) and elapsed >= 0 and seconds >= 300, "insufficient focused time")
    return elapsed, seconds


def window(cutoff, hard, clock=time.monotonic):
    left = cutoff - clock()
    need(left > 0, "expired phase")
    result = runner_budget.OwnedBuilds(left, left, left, CLEANUP, clock=clock,
                                      hard_end=min(hard, cutoff + CLEANUP))
    result.work_end = min(cutoff, result.work_end)
    return result


def allocate(slots, available):
    need(type(available) is int and available >= 4 * GIB, "missing measured memory headroom")
    need(type(slots) is int and slots > 0, "invalid CPU budget")
    return min(slots, (available - 2 * GIB) // (2 * GIB))


def info(path):
    item = path.lstat()
    need(not stat.S_ISLNK(item.st_mode) and not getattr(path, "is_junction", lambda: False)()
         and not (getattr(item, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT),
         "linked path " + str(path))
    return item


def directory(root):
    root = root.absolute()
    for path in (*reversed(root.parents), root):
        need(stat.S_ISDIR(info(path).st_mode), "nonordinary directory " + str(path))


def bounded(path, limit):
    directory(path.parent)
    item = info(path)
    need(stat.S_ISREG(item.st_mode) and item.st_nlink == 1 and item.st_size <= limit, "file bound " + str(path))
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    need(len(raw) == item.st_size, "member changed during read")
    return raw


def quota(root, *, retained=True):
    """Check transition quotas before descent, including the failure path."""
    directory(root)
    stack, names = [root], set()
    size = files = 0
    while stack:
        path = stack.pop()
        record = info(path)
        key = path.relative_to(root).as_posix().casefold()
        need(key not in names, "case-aliased evidence path")
        names.add(key)
        if stat.S_ISDIR(record.st_mode):
            stack.extend(path.iterdir())
            continue
        need(stat.S_ISREG(record.st_mode) and record.st_nlink == 1, "nonordinary evidence file")
        files += 1
        size += record.st_size
        if path.suffix.casefold() in (".log", ".jsonl"):
            need(record.st_size <= 8 * MIB, "log quota")
        need(size <= 4 * GIB and (not retained or
             (size <= 256 * MIB and record.st_size <= 64 * MIB and files <= 4096)), "disk quota")
    return files, size


def copy_retired(stage, out, *, if_empty=False):
    quota(stage)
    quota(out)
    if any(out.iterdir()):
        if if_empty:
            return
        raise ValueError("finite material: destination must be empty")
    shutil.copytree(stage, out, dirs_exist_ok=True)
    quota(out)


def package(raw):
    """Bound SHDR slots before the general wire decoder touches any blob."""
    need(320 <= len(raw) <= 4 * MIB, "package size")
    header = struct.unpack_from("<8sHHIIIQQIIQQ", raw)
    need(header == (b"NWPKG1\n\0", 1, 0, 64, 1, 0, 64, len(raw), 7, 32, len(raw)-32, 0), "release envelope")
    sections = {}
    for i in range(7):
        name, flags, count, pos, size, reserved = struct.unpack_from("<4sIIQQI", raw, 64 + 32*i)
        need(name not in sections and flags == reserved == 0 and pos >= 288 and pos+size <= len(raw)-32,
             "section bounds")
        sections[name] = (count, pos, size)
    need(set(sections) == {b"CAP ", b"RES ", b"INIT", b"FRAM", b"PARM", b"RSIG", b"SHDR"}, "section inventory")
    count, at, size = sections[b"SHDR"]
    end = at + size
    need(count == 3 and size >= 10 and struct.unpack_from("<HI", raw, at) == (1, 3), "distinct shader slots")
    at += 6
    for _ in range(3):
        need(at + 4 <= end, "missing DXIL length")
        length, = struct.unpack_from("<I", raw, at)
        at += 4 + length
        need(0 < length <= MIB and at <= end, "DXIL bound")
    need(at + 4 <= end and struct.unpack_from("<I", raw, at) == (3,), "shader count")
    model = nwp.decode_package(raw, allow_dev=False)
    cap = model.capability
    need(model.flags == 1 and cap.profile_id == nwp.COMMON_PROFILE_ID and not cap.optional_profile_id
         and cap.toolchain_dxc_version == source.VERSION and cap.toolchain_identity == "dxc:" + source.VERSION,
         "unexpected capabilities")
    source.schedule(model)
    return model


def arm_files(out, arm, roles=None, record=None, *, exports=None):
    folder = out / arm
    quota(folder)
    names = {"source.nwgraph", "roles.json", *(entry + ".hlsl" for entry in source.ENTRIES)}
    if exports is None:
        names.update(("scene.nwp", "build.json"))
        exports = folder
    need({p.name for p in folder.iterdir()} == names, "arm file inventory")
    raw = bounded(exports / "scene.nwp", 4 * MIB)
    model = package(raw)
    graph = bounded(folder / "source.nwgraph", 65536)
    need(graph == source.sources()[arm], "wrong source graph")
    report = focused.read(exports / "build.json")
    ledger = focused.read(folder / "roles.json")
    if record is not None:
        need(encoded(ledger) == encoded(record), "lowering receipt differs")
    need(source_identity(report, graph, model) == ledger["semantic"] and ledger["source"] == digest(graph)
         and report["package"]["sha256"] == digest(raw) and report["package"]["size_bytes"] == len(raw)
         and report["package"]["release"] is True and encoded(ledger["schedule"]) == encoded(source.schedule(model)),
         "ordinary source or package receipt differs")
    for slot, (entry, shader, row, expected) in enumerate(zip(
            source.ENTRIES, model.shaders, report["fixture"]["shaders"], ledger["roles"], strict=True), 1):
        hlsl = bounded(folder / (entry + ".hlsl"), 2 * MIB)
        need(shader.shader_id == row["shader_id"] == slot and entry == shader.entry_point ==
             row["entry_point"] == expected["entry"] and row["cache_hit"] is False
             and row["blob_sha256"] == digest(shader.blob) and row["blob_size"] == len(shader.blob)
             and row["specialization_key"] == expected["specialization"]
             and row["hlsl_sha256"] == expected["hlsl_sha256"] == digest(hlsl)
             and row["target"] == shader.target == "cs_6_0" and row["family"] == shader.family,
             "shader record differs")
        if roles is not None:
            role = roles[slot - 1]
            need(hlsl == role.hlsl.encode() and (shader.thread_group_x, shader.thread_group_y,
                 shader.thread_group_z) == tuple(role.thread_group), "independent source differs")
    return raw, model, ledger, report


def statistics(stats, adapter, package_sha):
    need(focused.guard.adapter_identity(stats, package_sha, None) == adapter, "changed adapter")
    counts = dict(session_renders=1, frames_rendered=1, frames_presented=0, width=64, height=48,
                  engine_upload_bytes=2 * 65536, authoring_executed_init_dispatches=0,
                  authoring_skipped_init_dispatches=0)
    need(all(type(stats[k]) is int and stats[k] == v for k, v in counts.items()) and
         stats["frame_instructions"] == ["frame." + row[0] for row in source.FRAME]
         and stats["fence_retired"] is True and stats["post_initialization_allocation_violation"] is False,
         "frame count, upload, lifecycle or telemetry differs")
    fields = ("engine_descriptor_count", "engine_resource_bytes", "peak_engine_resource_bytes",
              "engine_cumulative_resource_bytes", "package_plan_bytes", "engine_heap_count", "allocation_calls")
    need(all(type(stats[k]) is int and stats[k] > 0 for k in fields), "missing allocation statistics")
    present, peak = stats["engine_resource_bytes"], stats["peak_engine_resource_bytes"]
    need(present <= peak <= stats["engine_cumulative_resource_bytes"] and present % 65536 == peak % 65536 == 0
         and stats["engine_descriptor_count"] <= 16 and stats["package_plan_bytes"] <= MEMORY
         and peak + 131072 + 64 * stats["engine_descriptor_count"] <= MEMORY, "allocation envelope")


def session(out, arm, record, adapter, reader, scratch):
    """Reconstruct the complete launch and re-read the actual Studio artifacts."""
    folder = out / ("frame-" + arm)
    quota(folder)
    path = PureWindowsPath(scratch) / "evidence"
    saved = path / folder.name
    package_sha = digest(bounded(out / arm / "scene.nwp", 4 * MIB))
    argv = [reader, "--package", str(path / arm / "scene.nwp"), "--session", "--allow-software-adapter",
            "--width", "64", "--height", "48", "--stats-json", str(saved / "stats.json"),
            "--capture-dir", str(saved), "--validation", "--software-adapter-only",
            "--memory-budget", str(MEMORY)]
    need(record["command"] == argv and record["captures"][0]["file"] == str(saved / "tick_0.rgba32f"),
         "foreign command, output, or budget")
    transcript = bounded(out / (arm + ".jsonl"), 8 * MIB)
    events = [focused.object_json(line) for line in transcript.splitlines()]
    need(encoded(events) == encoded(record["events"]), "stdout differs from events")
    sessions.require_session(folder, record, original=package_sha, final=package_sha, extent=pixels.EXTENT,
                             ticks=(0,), filenames=("tick_0.rgba32f",), adapter=adapter)
    statistics(focused.read(folder / "stats.json"), adapter, package_sha)
    return pixels.frame(arm, bounded(folder / "tick_0.rgba32f", pixels.FRAME_BYTES))
