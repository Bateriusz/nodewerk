"""Explicit four-frame neutral RPT7 proof on the ordinary Studio WARP reader.

No player, workflow, compiler or geometry oracle is substituted. The Linux
receiver is separately owned and never builds or compiles a shader. Dispatch
this opt-in proof only after its source/code and current-main prerequisites.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict, replace
from functools import partial
from hashlib import sha256
import json
import math
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import stat
import struct
import sys
from tempfile import mkdtemp
import time

ROOT = Path(__file__).resolve().parents[2]
for _directory in (ROOT / "tools", ROOT / "tools/ci"):
    if str(_directory) not in sys.path:
        sys.path.insert(0, str(_directory))
import rpt7_hierarchy_reference as reference

SELECTOR = "tests/focused_windows_rpt7_hierarchy.py::test_rpt7_hierarchy_post_reload_native"
ROLE = "focused-rpt7-hierarchy.v1"
VERSION = "1.8.2407.7"
MIB, GIB = 1024**2, 1024**3
MEMORY_BUDGET = 16*MIB
WORK, CLEANUP, RUNTIME, PREPARE, NATIVE, SEAL = 480, 20, 90, 240, 120, 30
# focused_native_setup's envelope includes its cleanup reserve. This is the
# same runtime90 + preparation240 + cleanup20, not another setup allowance.
SETUP_ENVELOPE = RUNTIME + PREPARE + CLEANUP
EXTRA_INPUTS = (
    ".gitattributes", "ci/required-portable-nodes.txt",
    "tests/focused_windows_rpt7_hierarchy.py", "tests/test_nw06_raster_hierarchy_native.py",
    "tests/test_nw06_raster_hierarchy.py", "tests/test_nw06_raster_ordered_source.py",
    "tests/test_nw06_indexed_cage.py", "tests/test_nw06_raster_spatial_package.py",
    "tests/test_nw06_raster_package.py", "tests/test_nw03_package_contract.py",
    "tests/test_nw02_graph_semantics.py", "fixtures/nw06/raster-spatial/neutral-filter-a.nwgraph",
)
FRAME_BODY = 112
COUNTS = {"resources": 29, "parameters": 15, "roots": 32, "roles": 63,
          "initialization": 217, "frame": FRAME_BODY + 1, "init_dispatches": 31,
          "compute_pipelines": 35, "graphics_pipelines": 14, "uploads": 7, "draws": 14}
SESSIONS = (("off", "off", "off", ("off",), 30),
            ("hot", "a", "b", ("a", "b-hot"), 60),
            ("cold", "b", "b", ("b-cold",), 30))
OPTIONS = ("-HV", "2021", "-O2", "-Qstrip_reflect", "-Qstrip_debug")


def need(condition, reason):
    if not condition:
        raise ValueError("RPT7 native: " + reason)


def encoded(value):
    return (json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


def save(path, value):
    Path(path).write_bytes(encoded(value))


def read(path, maximum=4*MIB):
    from production_distribution import object_json
    return object_json(regular_bytes(path, maximum))


def ordinary_member(path):
    info = path.lstat()
    need(not stat.S_ISLNK(info.st_mode) and not getattr(path, "is_junction", lambda: False)()
         and not (getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT),
         "linked evidence path: " + str(path))
    return info


def ordinary_directory(path):
    # Check every hop before a walk. A junction can look like a real directory
    # to lstat and is_symlink on Windows.
    for part in (*reversed(path.absolute().parents), path.absolute()):
        need(stat.S_ISDIR(ordinary_member(part).st_mode), "ordinary evidence directory required")


def regular_bytes(path, maximum):
    path = Path(path)
    info = ordinary_member(path)
    need(stat.S_ISREG(info.st_mode) and info.st_size <= maximum, "missing, linked or over-limit file: " + str(path))
    raw = path.read_bytes()
    need(len(raw) == info.st_size, "file size changed during reception: " + str(path))
    return raw


def quota(directory, *, retained):
    """Transition/copy checks, not OS write quotas or Windows RSS limits."""
    directory = Path(directory)
    ordinary_directory(directory)
    total = files = 0
    names = set()
    pending = list(directory.iterdir())
    while pending:
        path = pending.pop()
        info = ordinary_member(path)
        relative = path.relative_to(directory).as_posix()
        need(stat.S_ISDIR(info.st_mode) or (stat.S_ISREG(info.st_mode) and (not retained or info.st_nlink == 1)),
             "nonordinary evidence member: " + relative)
        need(relative.casefold() not in names, "case-aliased evidence member: " + relative)
        names.add(relative.casefold())
        if stat.S_ISDIR(info.st_mode):
            pending.extend(path.iterdir())
        else:
            files += 1
            total += info.st_size
            if path.suffix in (".log", ".jsonl"):
                need(info.st_size <= 8*MIB, "log exceeds 8 MiB: " + relative)
            if retained:
                need(info.st_size <= 64*MIB, "retained member exceeds 64 MiB: " + relative)
    need(total <= (256*MIB if retained else 4*GIB), "evidence disk envelope exceeded")
    need(not retained or files <= 4096, "retained member count exceeds 4096")
    return {"regular_files": files, "regular_bytes": total}


def copy_retired(stage, output):
    # The failure path can encounter a partially copied destination.
    quota(stage, retained=True)
    quota(output, retained=True)
    shutil.copytree(stage, output, dirs_exist_ok=True)


def retain_export(private, packages, variant):
    """Promote only closed CLI outputs within the same private scratch volume."""
    need(variant in reference.VARIANTS, "unknown export owner")
    ordinary_directory(private)
    ordinary_directory(packages)
    files = []
    for suffix, limit in ((".nwp", 16*MIB), ("-build.json", 4*MIB)):
        source = private / (variant+suffix)
        target = packages / source.name
        info = ordinary_member(source)
        need(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and 0 < info.st_size <= limit
             and not target.exists() and not target.is_symlink(), "invalid finalized export: " + source.name)
        files.append((source, target))
    for source, target in files:
        source.rename(target)
    return tuple(target for _, target in files)


def causal_tail(name, result):
    """One bounded console line, with the original merged stream preserved in owners/."""
    if (result.safe_to_release and result.status == "failed" and result.primary is not None
            and result.primary.command == "rpt7/"+name):
        return repr(result.tail[-2048:]).replace("##[", r"\x23#[")
    return None


def phase_owner(cutoff, hard_end, *, clock=time.monotonic):
    import runner_budget
    left = cutoff - clock()
    need(left > 0, "phase expired before admission")
    bounded = runner_budget.OwnedBuilds(left, left, left, CLEANUP, clock=clock,
        hard_end=min(hard_end, cutoff+CLEANUP))
    # (cutoff + CLEANUP) - CLEANUP can round up by one ULP.
    bounded.work_end = min(bounded.work_end, cutoff)
    return bounded


def private_seconds(started_ms, now):
    need(type(started_ms) is str and re.fullmatch(r"[0-9]{13}", started_ms) is not None,
         "missing authenticated focused job start")
    elapsed = now - int(started_ms)/1000
    need(math.isfinite(elapsed) and elapsed >= 0, "invalid focused elapsed time")
    work = min(WORK, 980-elapsed)
    need(work >= 300, "less than 300 seconds remain before new setup")
    return elapsed, work


def environment(directory, slots):
    import runner_budget
    temporary = directory / "tmp"
    temporary.mkdir()
    env = runner_budget.child_environment(slots)
    for key in ("NODEWERK_NW03_TEST_DIGEST", "PYTHONPATH", "PYTHONHOME", "NW_CI_SHARED_DIGEST_HELPER",
                "NW_CI_SHARED_DIGEST_SHA256", "NW_CI_SHARED_DIGEST_SOURCE"):
        env.pop(key, None)
    env.update(TEMP=str(temporary), TMP=str(temporary), TMPDIR=str(temporary), PYTHONDONTWRITEBYTECODE="1")
    return env


def allocation():
    import runner_budget
    from ci.native_budget import host_sample
    host = host_sample()
    ordinary = runner_budget.hosted_build_slots()
    available = host.ram_available_bytes or 0
    need(available >= 4*GIB, "no measured 2 GiB worker plus 2 GiB host headroom")
    slots = min(ordinary, (available-2*GIB)//(2*GIB))
    need(slots >= 1, "no admitted hosted slot")
    return slots, {"host": asdict(host), "ordinary_slots": ordinary, "selected_slots": slots,
                   "host_headroom_bytes": 2*GIB, "bytes_per_slot": 2*GIB,
                   "scope": "scheduling reservation; not a per-process hard RSS limit"}


def package_preflight(raw):
    """Receive SHDR's allocation bounds before the ordinary package decoder."""
    need(type(raw) is bytes and 96 <= len(raw) <= 16*MIB, "NWP exceeds the neutral 16 MiB envelope")
    h = struct.unpack_from("<8sHHIIIQQIIQQ", raw)
    need(h[:5] == (b"NWPKG1\n\x00", 1, 0, 64, 1) and h[5] == h[11] == 0
         and h[6] == 64 and h[7] == len(raw) and h[8:10] == (7, 32)
         and h[10] == len(raw)-32, "not the ordinary seven-section release package")
    sections = {}
    for index in range(7):
        name, flags, count, offset, size, reserved = struct.unpack_from("<4sIIQQI", raw, 64+32*index)
        need(name not in sections and flags == reserved == 0 and offset >= 64+7*32
             and size <= 8*MIB and offset+size <= len(raw)-32, "invalid or over-limit neutral section")
        sections[name] = (count, offset, size)
    need(set(sections) == {b"CAP ", b"RES ", b"INIT", b"FRAM", b"PARM", b"RSIG", b"SHDR"},
         "unexpected neutral section inventory")
    count, at, size = sections[b"SHDR"]
    stop = at+size
    need(count == 63 and size >= 10, "wrong source role count before decode")
    version, unique = struct.unpack_from("<HI", raw, at)
    at += 6
    need(version == 1 and 1 <= unique <= 63, "invalid SHDR unique bank")
    unique_bytes = 0
    for _ in range(unique):
        need(at+4 <= stop, "truncated SHDR blob length")
        length, = struct.unpack_from("<I", raw, at)
        at += 4
        need(0 < length <= 128*1024 and at+length <= stop, "DXIL exceeds 128 KiB or section")
        unique_bytes += length
        at += length
    need(at+4 <= stop and struct.unpack_from("<I", raw, at)[0] == 63
         and unique_bytes+63*128*1024 <= 16*MIB, "decoded shader envelope exceeds 16 MiB")
    return {"package_bytes": len(raw), "shdr_bytes": size, "unique_shader_bytes": unique_bytes,
            "unique_shader_blobs": unique, "decoded_preflight_ceiling": unique_bytes+63*128*1024}


def _operands(instruction):
    return tuple(value.value for value in instruction.operands)


def compile_ledger(report, model, tools):
    """Actual ordinary report + authenticated source-derived compiler options.

The CLI deletes its temporary shader files. These are not claimed to be an
observed per-process command transcript. Source and blob hashes are reported
by the ordinary exporter, compared to the package, then regenerated on Linux.
"""
    from joint_material_native import FIXED_DXC_EXE
    need(tools["dxc"]["sha256"] == FIXED_DXC_EXE, "foreign pinned DXC")
    rows = report["fixture"]["shaders"]
    need(len(rows) == len(model.shaders) == 63, "ordinary report has a different role count")
    unique, result = {}, []
    for row, shader in zip(rows, model.shaders, strict=True):
        wanted = shader.to_dict()
        for field in ("shader_id", "entry_point", "target", "family", "root_signature_id", "thread_group", "blob_size", "blob_sha256"):
            need(row[field] == wanted[field], "ordinary report/package shader differs: " + field)
        need(row["measured_dxc_version"] == VERSION and re.fullmatch(r"[0-9a-f]{64}", row["hlsl_sha256"]),
             "unbound source hash or compiler version")
        triple = (row["hlsl_sha256"], row["entry_point"], row["target"])
        first = unique.setdefault(triple, row["shader_id"])
        args = ["-T", row["target"], "-E", row["entry_point"], *OPTIONS,
                "-Fo", f"raster-{first}.dxil", f"raster-{first}.hlsl"]
        key = {"hlsl_sha256": triple[0], "entry": triple[1], "target": triple[2],
               "options": ["-T", triple[2], "-E", triple[1], *OPTIONS],
               "toolchain": {key: tools[key]["sha256"] for key in ("dxc", "dxcompiler.dll", "dxil.dll")}}
        # Key excludes only the ordinary temporary output/source names.
        result.append({**wanted, "hlsl_sha256": triple[0], "first_unique_shader_id": first,
                       "semantic_compile_key_sha256": sha256(encoded(key)).hexdigest(),
                       "source_bound_dxc_arguments": args})
    return {"roles": result, "ordinary_unique_compile_calls": len(unique),
            "toolchain": tools, "optimization": "O2", "hlsl_version": "2021",
            "custody": "actual ordinary export report; options/relative names bound to the exact exporter source, not a DXC subprocess transcript"}


def allocation_limits(resources, uploads):
    # Headless Studio allocates at most two views per resource (including
    # UAV/SRV and RTV/DSV with SRV), plus the presented-output descriptor.
    descriptors = 2*len(resources) + 1
    need(descriptors <= 256, "pre-render descriptor ceiling exceeds 256")
    need(all(resources[r].kind == "buffer" for r in uploads), "unexpected nonbuffer upload")
    payload = sum(resources[r].size_bytes for r in uploads)
    need(0 < payload <= 65536, "uploads exceed the declared one-slot payload")
    # Seven buffer uploads fit the 64 KiB stride. No history or texture
    # staging in the seven-section neutral package. Two ordinary frame slots.
    return {"descriptor_ceiling": descriptors, "upload_payload_bytes": payload,
            "engine_upload_bytes": 2*65536, "memory_budget_bytes": MEMORY_BUDGET}


def standalone_frame_count(frame):
    """The standalone package appends one presentation to the neutral leaf."""
    import nwp_package as nwp
    present = nwp.Instruction("frame.present", (nwp.InstructionOperand("resource_ref", 2),))
    need(len(frame) == FRAME_BODY + 1 and frame[-1] == present
         and all(i.opcode != "frame.present" for i in frame[:-1]),
         "expected 112 body records and one terminal presentation of resource 2")
    return len(frame)


def package_ledger(path, report_path, tools):
    import nwp_package as nwp
    import nwp_raster_hierarchy as wire
    from offline_shader_pack import validate_dxil_container
    raw = regular_bytes(path, 16*MIB)
    limits = package_preflight(raw)
    model = nwp.decode_package(raw, allow_dev=False, max_total_bytes=16*MIB, max_section_bytes=8*MIB)
    report = read(report_path)
    need(report["format"] == "nw06-build-report" and report["version"] == 1
         and report["package"] == {"size_bytes": len(raw), "sha256": sha256(raw).hexdigest(), "release": True}
         and model.capability.toolchain_dxc_version == VERSION
         and model.capability.toolchain_identity == "dxc:"+VERSION, "ordinary release/report identity differs")
    counts = {"resources": len(model.resources), "parameters": len(model.parameters),
              "roots": len(model.root_signatures), "roles": len(model.shaders),
              "initialization": len(model.initialization), "frame": standalone_frame_count(model.frame)}
    for name, opcode in (("init_dispatches", "init.dispatch"), ("compute_pipelines", "init.create_pipeline"),
                         ("graphics_pipelines", "init.create_graphics_pipeline_state"), ("uploads", "init.upload_resource")):
        counts[name] = sum(i.opcode == opcode for i in model.initialization)
    counts["draws"] = sum(i.opcode == "frame.execute_indirect" for i in model.frame)
    need(counts == COUNTS, "actual package differs from the declared neutral counts")
    tables = [p for p in model.parameters if p.type == wire.TYPE]
    need(len(tables) == 1 and len(tables[0].value) == 2128, "wrong RPT7 table extent")
    table = wire.decode(tables[0].value)
    need(tuple(table.header[4:11]) == (3, 6, 4, 6, 5, 3, 14) and table.header[32:] == (3, 2, 0, 0)
         and table.viewport == (0, 0, 96, 64) and table.denominator == (6, 2, 12), "wrong RPT7 rev2 domain")
    need(all(row[3] <= 104 and row[4] == 156 for row in table.prototypes)
         and tuple(row[5] for row in table.prototypes) == (2, 2, 3), "neutral cage bounds/version differ")
    resources = {r.resource_id: r for r in model.resources}
    need(tuple(resources[g[7]].size_bytes//80 for g in table.groups) == (1, 4, 1, 1), "wrong placement owner counts")
    cages = sum(resources[rid].size_bytes for row in table.prototypes for rid in row[1:3])
    logical = sum(r.size_bytes for r in model.resources)
    need(cages <= 11856 and logical == 8507888+cages and logical <= 8519744, "neutral logical resource ledger differs")
    need(sum(len(root.bindings) for root in model.root_signatures) == 71, "root binding declaration count differs")
    uploads = [_operands(i)[0] for i in model.initialization if i.opcode == "init.upload_resource"]
    need(uploads == [24, 60, 61, 62, 63, 64, 65], "wrong immutable upload owners")
    admission = allocation_limits(resources, uploads)
    shaders = {s.shader_id: s for s in model.shaders}
    frame_roles, draw_bindings = [], []
    current_graphics = None
    for ordinal, instruction in enumerate(model.frame):
        operands = _operands(instruction)
        if instruction.opcode == "frame.set_graphics_pipeline":
            current_graphics = operands[0]
        elif instruction.opcode == "frame.execute_indirect":
            need(not frame_roles and current_graphics is not None, "draw follows post or lacks a graphics owner")
            draw_bindings.append({"instruction": ordinal, "vertex_shader": current_graphics, "arguments": operands[0]})
        elif instruction.opcode == "frame.dispatch":
            shader = shaders[operands[-1]]
            frame_roles.append({"instruction": ordinal, "shader": shader.shader_id, "entry": shader.entry_point,
                                "groups": list(operands[:3])})
    need([r["entry"] for r in frame_roles] == ["RasterSpatialSeedCS", "RasterSpatialTapCS", "RasterSpatialTintCS", "RasterOutputCS"]
         and [r["groups"] for r in frame_roles] == [[4, 8, 1]]*3+[[12, 8, 1]]
         and len(draw_bindings) == 14, "wrong ordered graphics/post schedule")
    unique = {shader.blob for shader in model.shaders}
    decoded = sum(map(len, unique)) + sum(len(shader.blob) for shader in model.shaders)
    need(decoded <= 16*MIB, "decoded unique plus referenced shader bytes exceed 16 MiB")
    for shader in model.shaders:
        info = validate_dxil_container(shader.blob, allow_test_container=False, reject_debug_reflection=True)
        need(info["shader_model"] == shader.target and info["feature_flags"] == 0, "foreign shader stage/features")
    compilation = compile_ledger(report, model, tools)
    init_ids = {_operands(i)[-1] for i in model.initialization if i.opcode == "init.dispatch"}
    init_identity = {"instructions": [i.to_dict() for i in model.initialization],
                     "dispatch_shaders": [s.to_dict() for s in model.shaders if s.shader_id in init_ids],
                     "parameters": [p.to_dict() for p in model.parameters],
                     "resources": [r.to_dict() for r in model.resources],
                     "roots": [r.to_dict() for r in model.root_signatures]}
    ledger = {**limits, "package_sha256": sha256(raw).hexdigest(), "counts": counts,
              "decoded_shader_bytes": decoded, "logical_resource_bytes": logical, "cage_bytes": cages,
              "table_sha256": sha256(tables[0].value).hexdigest(), "table_bytes": 2128,
              "viewport": list(table.viewport), "denominator": list(table.denominator),
              "init_identity_sha256": sha256(encoded(init_identity)).hexdigest(),
              "init_dispatch_shader_ids": sorted(init_ids), "frame_opcodes": [i.opcode for i in model.frame],
              "ordered_draws": draw_bindings, "ordered_post": frame_roles,
              "root_binding_declarations": 71, **admission, "submitted_triangles_per_frame": 728,
              "covered_sample_ceiling_per_frame": 14680064,
              "post_pixels_per_frame": 3*2048, "output_pixels_per_frame": 6144,
              "compilation": compilation}
    return model, ledger


def reload_compatibility(models, ledgers):
    """Check all ordinary packages before any reader and again on reception."""
    a, left = models["a"], ledgers["a"]
    seed, _, _, output = (row["shader"] for row in left["ordered_post"])
    for variant, permitted in (("off", {seed, output}), ("b", {output})):
        other, right = models[variant], ledgers[variant]
        # The compiler fingerprint includes graph/role hashes. The profile
        # fingerprint is derived from it. Neither is a common capability.
        cap = replace(other.capability, compiler_fingerprint=a.capability.compiler_fingerprint,
                      profile_fingerprint=a.capability.profile_fingerprint)
        need(cap == a.capability and other.resources == a.resources and other.parameters == a.parameters
             and other.root_signatures == a.root_signatures and other.initialization == a.initialization
             and other.frame == a.frame, variant + " differs in capabilities, typed ownership or schedule")
        need(left["init_identity_sha256"] == right["init_identity_sha256"], variant + " INIT identity differs")
        changed = set()
        for x, y, source_x, source_y in zip(a.shaders, other.shaders, left["compilation"]["roles"],
                                           right["compilation"]["roles"], strict=True):
            need(x == replace(y, blob=x.blob), variant + " shader metadata differs")
            if x.blob != y.blob:
                changed.add(x.shader_id)
            else:
                need(source_x["hlsl_sha256"] == source_y["hlsl_sha256"], variant + " common shader source differs")
        need(changed == permitted, variant + " shader changes differ from the selected post specializations")
    need(next(s.blob for s in models["off"].shaders if s.shader_id == output)
         != next(s.blob for s in models["b"].shaders if s.shader_id == output),
         "off and B must have distinct output specializations")
    return {"changed_shader": output, "init_identity_sha256": left["init_identity_sha256"],
            "reused_resources": 29, "reused_root_signatures": 32, "reused_pipelines": 34,
            "recreated_resources": 0, "recreated_root_signatures": 0, "recreated_pipelines": 15,
            "executed_init_dispatches": 0, "skipped_init_dispatches": 31}


def frame_stats(stats, ledger, package_sha, render_count, *, hot, adapter):
    need(stats.get("package_sha256") == package_sha and stats.get("fence_retired") is True
         and stats.get("session_renders") == stats.get("frames_rendered") == render_count
         and stats.get("frames_presented") == 0 and (stats.get("width"), stats.get("height")) == reference.EXTENT
         and stats.get("post_initialization_allocation_violation") is False,
         "per-frame package, retirement, headless counts or dimensions differ")
    need(stats.get("adapter_identity_queried") is True and stats.get("adapter_is_software") is True
         and all(stats.get(key) == value and type(stats.get(key)) is type(value) for key, value in adapter.items()),
         "per-frame queried WARP adapter differs")
    need(stats.get("frame_instructions") == ledger["frame_opcodes"], "per-frame opcode order differs from its received package")
    fields = ("engine_resource_bytes", "peak_engine_resource_bytes", "engine_cumulative_resource_bytes",
              "engine_upload_bytes", "engine_descriptor_count", "engine_heap_count", "package_plan_bytes", "allocation_calls")
    need(all(type(stats.get(key)) is int and stats[key] > 0 for key in fields), "missing actual allocation statistics")
    need(stats["engine_upload_bytes"] == ledger["engine_upload_bytes"]
         and stats["engine_descriptor_count"] <= ledger["descriptor_ceiling"] <= 256
         and stats["package_plan_bytes"] <= 16*MIB
         and stats["peak_engine_resource_bytes"] + stats["engine_upload_bytes"] + 64*stats["engine_descriptor_count"] <= 16*MIB,
         "actual allocation exceeds neutral 16 MiB/256-descriptor/128-KiB-upload limits")
    if hot:
        for name, value in hot.items():
            if name in ("changed_shader", "init_identity_sha256"):
                continue
            need(stats.get("authoring_"+name) == value, "per-frame hot reload differs: " + name)
    else:
        need(stats.get("authoring_executed_init_dispatches") == stats.get("authoring_skipped_init_dispatches") == 0,
             "cold session carries foreign reload statistics")
    return {key: stats[key] for key in fields} | {"frames_rendered": render_count, "frames_presented": 0,
        "scope": "headless presented-output readback; opcode telemetry bound to package roles; cold INIT31/PSO49 are source schedule counts"}


def compiler_tools(prepared):
    import focused_native_setup as focused
    return {"nw02": prepared["nw02"], **{key: prepared["tools"]["files"][file]
            for key, file in zip(("dxc", "dxcompiler.dll", "dxil.dll"), focused.DXC_FILES, strict=True)}}


def verify_reader_inputs(directory, bound):
    import focused_native_setup as focused
    expected = {**bound["runtime_headers"], "nw_graph_cli.exe": bound["tools"]["nw02"]["sha256"],
                "nodewerk-studio-preview.exe": bound["tools"]["reader"]["sha256"]}
    need({p.name for p in directory.iterdir()} == set(expected)
         and all(sha256(regular_bytes(directory / name, 64*MIB)).hexdigest() == digest for name, digest in expected.items()),
         "reader/helper/generated header custody differs")
    need(set(bound["runtime_headers"]) == set(focused.RUNTIME_HEADERS), "unexpected runtime headers")


def verify_captures(stage, report, ledgers):
    import bunt_raster_native as native
    from nw45_point_shadow_native import require_session
    need(report["frames_submitted"] == report["frames_captured"] == 4 and len(report["sessions"]) == 3,
         "incomplete four-frame capture sequence")
    frames, stats_dir, transcripts = stage / "frames", stage / "frame-stats", stage / "transcripts"
    need({p.name for p in frames.iterdir()} == {name for name, *_ in SESSIONS}
         and {p.name for p in stats_dir.iterdir()} == {name+".json" for name in ("off", "a", "b-hot", "b-cold")}
         and {p.name for p in transcripts.iterdir()} == {name+".jsonl" for name, *_ in SESSIONS},
         "capture/stats/transcript membership differs")
    observations, raw_frames, memory = {}, {}, {}
    base = None
    for spec, session in zip(SESSIONS, report["sessions"], strict=True):
        name, first, final, labels, _ = spec
        filenames = ("before-edit.rgba32f", f"tick_{reference.TICK}.rgba32f") if name == "hot" else (f"tick_{reference.TICK}.rgba32f",)
        folder = frames / name
        require_session(folder, session, original=ledgers[first]["package_sha256"], final=ledgers[final]["package_sha256"],
                        extent=reference.EXTENT, ticks=(reference.TICK,)*len(labels), filenames=filenames,
                        adapter=report["adapter"], reload_counts=(0, 31) if name == "hot" else None)
        transcript = regular_bytes(transcripts / (name+".jsonl"), 8*MIB)
        need([json.loads(line) for line in transcript.splitlines()] == session["events"], "raw stdout differs from events")
        command = session["command"]
        need(command == [command[0], "--package", command[2], "--session", "--allow-software-adapter",
                         "--width", "96", "--height", "64", "--stats-json", command[10], "--capture-dir", command[12],
                         "--validation", "--software-adapter-only", "--memory-budget", str(MEMORY_BUDGET)],
             "nonordinary capture command or memory budget")
        need(PureWindowsPath(command[0]).name == "nodewerk-studio-preview.exe"
             and PureWindowsPath(command[2]).name == first+".nwp", "capture selected another reader/package")
        if name == "hot":
            for key, value in report["reload_compatibility"].items():
                if key not in ("changed_shader", "init_identity_sha256"):
                    need(session["reload"].get(key) == value, "reload event differs: " + key)
        for index, (label, file) in enumerate(zip(labels, filenames, strict=True)):
            arm = "off" if label == "off" else "a" if label == "a" else "b"
            raw = regular_bytes(folder / file, reference.FRAME_BYTES)
            raw_frames[label] = raw
            stats = read(stats_dir / (label+".json"))
            need(stats == report["per_frame"][label]["stats"], "retained per-frame stats were replaced")
            memory[label] = frame_stats(stats, ledgers[arm], ledgers[arm]["package_sha256"], index+1,
                hot=report["reload_compatibility"] if label == "b-hot" else None, adapter=report["adapter"])
            if label == "off":
                base = reference.prepare(raw)
                observations[label] = base.evidence
            else:
                need(base is not None, "no checked off predecessor")
                observations[label] = reference.check_frame(raw, base, arm)
            need(report["per_frame"][label]["capture_sha256"] == sha256(raw).hexdigest()
                 and report["per_frame"][label]["package_sha256"] == ledgers[arm]["package_sha256"],
                 "per-frame capture/package binding differs")
    need(raw_frames["b-hot"] == raw_frames["b-cold"] != raw_frames["a"], "hot/cold B equality or A distinction failed")
    negatives = reference.negative_controls(raw_frames["a"], base)
    return {"frames": observations, "allocations": memory, "negative_controls": negatives,
            "capture_bytes": sum(map(len, raw_frames.values())), "rendered_frames": 4, "dxgi_presented_frames": 0,
            "cold_sessions": 3, "cold_scheduled_init_dispatches": 93,
            "hot_observed_executed_init_dispatches": 0, "hot_observed_skipped_init_dispatches": 31,
            "triangles_submitted": 2912}


def capture_worker(scratch, context, cutoff):
    import bunt_raster_native as native
    import focused_native_setup as focused
    stage = scratch / "evidence"
    bound = read(stage / "reader/setup.json")
    prepared = read(scratch / "runtime.json")
    need(bound["identity"] == context and bound["tools"]["nw02"] == prepared["nw02"], "foreign shared setup")
    work = focused.guard.Deadline(cutoff, "RPT7 serial WARP")
    focused.guard.verify_tools(bound["tools"], work)
    models, ledgers = {}, {}
    for variant in reference.VARIANTS:
        models[variant], ledgers[variant] = package_ledger(stage / "packages" / (variant+".nwp"),
            stage / "packages" / (variant+"-build.json"), compiler_tools(prepared))
        need(ledgers[variant] == read(stage / "packages" / (variant+"-ledger.json")), "export predecessor ledger changed")
    need(sum(l["compilation"]["ordinary_unique_compile_calls"] for l in ledgers.values()) <= 189,
         "ordinary neutral export count exceeded")
    compatibility = reload_compatibility(models, ledgers)
    inputs = stage / "reader-inputs"
    inputs.mkdir()
    for key in ("reader", "nw02"):
        path = Path(bound["tools"][key]["path"])
        shutil.copyfile(path, inputs / path.name)
    for name in focused.RUNTIME_HEADERS:
        shutil.copyfile(scratch / "runtime/shaders/generated" / name, inputs / name)
    verify_reader_inputs(inputs, bound)
    for name in ("frames", "frame-stats", "transcripts"):
        (stage / name).mkdir()
    report = {"identity": context, "status": "stopped", "reader_sha256": bound["tools"]["reader"]["sha256"],
              "frames_submitted": 0, "frames_captured": 0, "sessions": [], "per_frame": {},
              "reload_compatibility": compatibility, "session_seconds": {}, "packages": {k: v["package_sha256"] for k,v in ledgers.items()}}
    base = None
    a_raw = b_hot = None
    try:
        for name, first, final, labels, seconds in SESSIONS:
            work.remaining("start " + name)
            folder = stage / "frames" / name
            at = 0

            def on_frame(tick, path):
                nonlocal at, base, a_raw, b_hot
                label = labels[at]
                arm = "off" if label == "off" else "a" if label == "a" else "b"
                need(tick == reference.TICK, "foreign callback tick")
                stats_raw = regular_bytes(folder / "stats.json", 4*MIB)
                # Copy before another render or load can overwrite stats.json.
                (stage / "frame-stats" / (label+".json")).write_bytes(stats_raw)
                stats = json.loads(stats_raw)
                raw = regular_bytes(path, reference.FRAME_BYTES)
                memory = frame_stats(stats, ledgers[arm], ledgers[arm]["package_sha256"], at+1,
                    hot=compatibility if label == "b-hot" else None, adapter=report["adapter"])
                if label == "off":
                    base = reference.prepare(raw)
                    check = base.evidence
                else:
                    check = reference.check_frame(raw, base, arm)
                if label == "a":
                    a_raw = raw
                elif label == "b-hot":
                    b_hot = raw
                    need(raw != a_raw, "hot B is stale A")
                elif label == "b-cold":
                    need(raw == b_hot != a_raw, "cold/hot B identity failed")
                report["per_frame"][label] = {"package_sha256": ledgers[arm]["package_sha256"],
                    "capture_sha256": sha256(raw).hexdigest(), "stats": stats, "allocation": memory, "oracle": check}
                save(stage / "capture.json", report)
                at += 1
                work.remaining("accept " + label + " before another submission")

            began = time.monotonic()
            limit = min(cutoff, began+seconds)
            options = {"reload_after_first": (stage / "packages/b.nwp", 31), "reload_expected_init_counts": (0, 31)} if name == "hot" else {}
            native.capture_session(Path(bound["tools"]["reader"]["path"]), stage / "packages" / (first+".nwp"),
                (reference.TICK,)*len(labels), folder, report, limit, validation=True, warp_only=True,
                extent=reference.EXTENT, frame_budget=4, record_stdout=True, on_frame=on_frame,
                memory_budget_bytes=MEMORY_BUDGET, **options)
            report["session_seconds"][name] = time.monotonic()-began
            need(report["session_seconds"][name] <= seconds and at == len(labels), "session budget/count differs")
            # Keep original bytes while restoring the existing session validator's
            # exact ordinary member set. Per-frame stats are separately retained.
            (folder / "stdout.jsonl").rename(stage / "transcripts" / (name+".jsonl"))
            quota(stage, retained=True)
        report["observations"] = work.call("independently receive all session evidence", verify_captures, stage, report, ledgers)
        need(report["observations"]["capture_bytes"] == 393216, "four capture byte total differs")
        focused.guard.verify_tools(bound["tools"], work)
        report["status"] = "passed"
    except BaseException as error:
        report["first_failure"] = str(error)
        raise
    finally:
        save(stage / "capture.json", report)


def windows_worker(phase, scratch, cutoff):
    import bunt_raster_native as native
    import focused_native_setup as focused
    import nw03_compiler as compiler
    context = focused.focused_context(SELECTOR)
    work = focused.guard.Deadline(cutoff, "RPT7 " + phase)
    cleanup = focused.guard.Deadline(cutoff+CLEANUP, "RPT7 " + phase + " retirement")
    native._command_deadline = cutoff
    stage = scratch / "evidence"
    if phase == "runtime":
        began = time.monotonic()
        tools = focused.prepare_reader_runtime(stage / "reader", scratch, context, work, cleanup, minimal=True)
        helper = scratch / "runtime/nw_graph_cli.exe"
        identity = {"path": str(helper), "sha256": native.digest(helper)}
        with compiler._verified_nw02_executable(helper, scratch / "runtime", expected_hash=identity["sha256"]):
            work.remaining("verify the single shared graph helper")
        save(scratch / "runtime.json", {"identity": context, "started": began, "tools": tools, "nw02": identity})
        return
    if phase == "graphics":
        focused.prepare_graphics_tools(stage / "reader", work, cleanup)
        return
    prepared = read(scratch / "runtime.json")
    need(prepared["identity"] == context, "foreign runtime predecessor")
    if phase == "reader":
        focused.build_reader(stage / "reader", scratch, context, extra_inputs=EXTRA_INPUTS,
            setup_seconds=SETUP_ENVELOPE, expires=cutoff+CLEANUP,
            prepared_runtime=(prepared["started"], prepared["tools"], prepared["nw02"]))
        return
    if phase == "capture":
        capture_worker(scratch, context, cutoff)
        return
    need(phase in reference.VARIANTS, "unknown RPT7 phase")
    tools = compiler_tools(prepared)
    focused.guard.verify_tools(tools, work)
    source = stage / "packages" / (phase+".nwgraph")
    source.write_bytes(reference.graph_bytes(phase))
    need(source.stat().st_size <= MIB, "neutral graph exceeds 1 MiB")
    # compile-package creates hidden temporary directories beside its output.
    # Interrupting another arm must never strand those in the upload inventory.
    private = scratch / ("worker-"+phase)
    package, report = (private / (phase+suffix) for suffix in (".nwp", "-build.json"))
    helper = prepared["nw02"]
    env = {**os.environ, "NW_CI_SHARED_DIGEST_HELPER": helper["path"], "NW_CI_SHARED_DIGEST_SHA256": helper["sha256"],
           "NW_CI_SHARED_DIGEST_SOURCE": context["source_sha"]}
    argv = [sys.executable, "-B", str(ROOT / "tools/nodewerkc.py"), "compile-package", str(source), str(package),
            "--report", str(report), "--dxc", tools["dxc"]["path"], "--optimization", "O2"]
    save(stage / "packages" / (phase+"-command.json"), {"arguments": argv, "timeout_seconds": 180,
          "graph_sha256": sha256(source.read_bytes()).hexdigest(), "source_sha": context["source_sha"], "tools": tools})
    focused.setup_command(work, cleanup, argv, cwd=private, env=env,
                          log=stage / "packages" / (phase+"-compiler.log"), timeout=180)
    # This is the first ordinary source export; no imported production shader
    # cache, retained Candy admission or private generator override is used.
    quota(private, retained=False)
    package, report = retain_export(private, stage / "packages", phase)
    _, ledger = package_ledger(package, report, tools)
    save(stage / "packages" / (phase+"-ledger.json"), ledger)
    focused.guard.verify_tools(tools, work)
    work.remaining("receive ordinary " + phase + " export")


def produce():
    started = time.monotonic()
    import focused_native_setup as focused
    import runner_budget
    need(sys.platform == "win32" and focused.development.selectors(os.environ["FOCUSED_TESTS_JSON"]) == [SELECTOR],
         "select exactly the ordinary Windows RPT7 focused node")
    context = focused.focused_context(SELECTOR)
    elapsed, seconds = private_seconds(os.environ.get("NW_CI_FOCUSED_STARTED_MS", ""), time.time())
    output = ROOT / "build/pr-focused/evidence/rpt7-hierarchy"
    need(output.resolve().is_relative_to(ROOT) and not output.exists(), "fresh focused evidence root required")
    output.mkdir(parents=True)
    scratch = Path(mkdtemp(prefix="rpt7-hierarchy-", dir=os.environ["RUNNER_TEMP"])).resolve()
    need(not scratch.is_relative_to(ROOT), "private work must be outside the checkout")
    stage = scratch / "evidence"
    for directory in ("reader", "packages", "owners"):
        (stage / directory).mkdir(parents=True)
    # Include setup bookkeeping in the unchanged job-relative deadline.
    remaining = 980 - (time.time()-int(os.environ["NW_CI_FOCUSED_STARTED_MS"])/1000)
    cutoff = min(started+seconds, time.monotonic()+remaining)
    owner = runner_budget.OwnedBuilds(seconds, PREPARE, PREPARE, CLEANUP, hard_end=cutoff+CLEANUP)
    owner.work_end = min(owner.work_end, cutoff)
    observations, durations, host = {}, {}, {}
    phase = "runtime"

    def command(name, slots, family, cutoff):
        private = scratch / ("worker-"+name)
        private.mkdir()
        cutoff = min(cutoff, owner.work_end)
        bounded = phase_owner(cutoff, owner.hard_end)
        cutoff = bounded.work_end
        argv = [sys.executable, "-B", str(Path(__file__).resolve()), "_windows", name, str(scratch), str(cutoff)]
        record = {"name": name, "slots": slots, "arguments": argv, "work_cutoff": cutoff,
                  "hard_cutoff": bounded.hard_end, "started": time.monotonic(), "safe_to_release": False}
        observations[name] = record
        result = None
        try:
            with (stage / "owners" / (name+".log")).open("xb", buffering=0) as log:
                def retain(chunk):
                    need(log.tell()+len(chunk) <= 8*MIB, "owner log exceeds 8 MiB: " + name)
                    need(log.write(chunk) == len(chunk), "incomplete owner log write")
                result = bounded.call("rpt7/"+name, family, argv, cwd=private,
                    env=environment(private, slots), phase="build", emit=retain)
        except runner_budget.BoundedCommandFailure as error:
            result = error.result
            record["first_failure"] = str(error)
            raise
        except BaseException as error:
            record["first_failure"] = str(error)
            raise
        finally:
            record["finished"] = time.monotonic()
            if result is not None:
                record.update(status=result.status, returncode=result.returncode, tree_empty=result.tree_empty,
                    output_retired=result.output_retired, cleanup_faults=list(result.cleanup_faults),
                    safe_to_release=result.safe_to_release,
                    primary=None if result.primary is None else asdict(result.primary))
                tail = causal_tail(name, result)
                if tail is not None:
                    record["causal_tail"] = tail
            save(stage / "owners" / (name+".json"), record)

    try:
        slots, host["runtime"] = allocation()
        began = time.monotonic()
        command("runtime", slots, owner.family(), min(began+RUNTIME, owner.work_end-NATIVE-SEAL))
        durations["runtime"] = time.monotonic()-began
        need(durations["runtime"] <= RUNTIME, "runtime phase exceeded 90 seconds")
        quota(scratch, retained=False)
        phase = "independent reader, graphics tools and neutral exports"
        slots, host["prepare"] = allocation()
        began = time.monotonic()
        cutoff = min(began+PREPARE, owner.work_end-NATIVE-SEAL)
        tasks = [("rpt7/"+name, ROLE, partial(command, name, cutoff=cutoff))
                 for name in ("reader", "graphics", *reference.VARIANTS)]
        runner_budget.run_independent_owned(tasks, owner=owner, total=slots).require_success()
        durations["prepare"] = time.monotonic()-began
        need(durations["prepare"] <= PREPARE and time.monotonic() <= cutoff,
             "preparation exceeded its window or consumed the native/seal reserve")
        quota(scratch, retained=False)
        quota(stage, retained=True)
        phase = "serial WARP"
        _, host["capture"] = allocation()
        began = time.monotonic()
        command("capture", 1, owner.family(), min(began+NATIVE, owner.work_end-SEAL))
        durations["capture"] = time.monotonic()-began
        need(durations["capture"] <= NATIVE and time.monotonic() <= owner.work_end-SEAL,
             "capture exceeded its window or consumed the seal reserve")
        phase = "retired evidence seal"
        began = time.monotonic()
        terminal = focused.guard.Deadline(min(owner.work_end, began+SEAL), "RPT7 closed evidence")
        need(set(observations) == {"runtime", "reader", "graphics", "capture", *reference.VARIANTS}
             and all(row["safe_to_release"] and row["status"] == "succeeded" for row in observations.values()),
             "not all owned process trees retired successfully")
        quota(scratch, retained=False)
        record = {"identity": context, "status": "passed", "entry_elapsed_seconds": elapsed,
                  "private_work_seconds": seconds, "cleanup_seconds": CLEANUP,
                  "work_cutoff": owner.work_end, "hard_cutoff": owner.hard_end,
                  "limits": {"runtime": RUNTIME, "prepare": PREPARE, "native": NATIVE, "seal": SEAL},
                  "phase_seconds": durations, "host_admission": host, "owners": observations,
                  "capture_sha256": sha256(regular_bytes(stage / "capture.json", 4*MIB)).hexdigest(),
                  "scope": "neutral RPT7 typed execution, rational post/output and hot reload; no native geometry parity, full Candy fidelity, physical RTX or performance claim"}
        save(stage / "receipt.json", record)
        terminal.call("copy evidence only after process retirement", copy_retired, stage, output)
        quota(output, retained=True)
        record["phase_seconds"]["seal"] = time.monotonic()-began
        record["total_work_seconds"] = time.monotonic()-started
        need(record["total_work_seconds"] <= seconds and time.monotonic() <= owner.work_end, "owner work cutoff exceeded")
        save(output / "receipt.json", record)
        focused.seal(output, ROLE, context, terminal)
        # Private scratch is released only after every owner confirmed tree/IO retirement.
        terminal.call("release retired private work", shutil.rmtree, scratch)
    except BaseException as first:
        failure = {"identity": context, "status": "stopped", "phase": phase, "reason": str(first),
                   "scratch": str(scratch), "owners": observations, "phase_seconds": durations,
                   "quarantined": not observations or not all(row["safe_to_release"] for row in observations.values())}
        try:
            if not failure["quarantined"]:
                for name, row in observations.items():
                    if "causal_tail" in row:
                        focused.command_notice(f"RPT7 retired {name} tail {row['causal_tail']}")
                copy_retired(stage, output)
        except BaseException as secondary:
            first.add_note("RPT7 failure custody: " + str(secondary))
        try:
            ordinary_directory(output)
            pending = output / ".failure.json.failed"
            need(not pending.exists() and not pending.is_symlink(), "unexpected failure staging path")
            focused.guard.save_failure(output / "failure.json", failure)
        except BaseException as secondary:
            first.add_note("RPT7 failure record: " + str(secondary))
        raise


def source_receive(stage, ledgers, models):
    """One source lowering per neutral variant, with no compiler/tool execution."""
    import nw03_compiler as compiler
    import nw05_optimizer as optimizer
    import nw06_raster as raster
    import nwp_package as nwp
    result = {}
    for variant in reference.VARIANTS:
        document = reference.neutral_document(variant)
        source = compiler.emit_semantic_graph_text(document).encode("utf-8")
        need(source == regular_bytes(stage / "packages" / (variant+".nwgraph"), MIB), "neutral source differs from authoritative factory")
        optimized = optimizer.optimize_graph(document)
        materialized = optimized.materialize_document(apply_accepted_fusions=False)
        leaf = raster.lower_program(materialized, reference.EXTENT)
        model = models[variant]
        expected_frame = [*leaf.frame_body, nwp.Instruction("frame.present", (nwp.InstructionOperand("resource_ref", leaf.output_id),))]
        need(list(leaf.resources) == model.resources and list(leaf.parameters) == model.parameters
             and list(leaf.roots) == model.root_signatures and list(leaf.initialization) == model.initialization
             and expected_frame == model.frame, "actual package records differ from the independently regenerated source")
        roles, source_bytes = [], 0
        for actual, role, reported in zip(model.shaders, leaf.shaders, ledgers[variant]["compilation"]["roles"], strict=True):
            generated = role.generated
            size = len(generated.hlsl.encode("utf-8"))
            source_bytes += size
            need(size <= 512*1024 and source_bytes <= 8*MIB, "actual source exceeds prior finite emission allowance")
            need(actual.shader_id == role.shader_id and actual.root_signature_id == role.root_signature_id
                 and (actual.entry_point, actual.target, actual.family) == (generated.entry_point, generated.target, generated.family)
                 and [actual.thread_group_x, actual.thread_group_y, actual.thread_group_z] == list(generated.thread_group)
                 and generated.hlsl_sha256 == reported["hlsl_sha256"], "compiled report role is foreign to regenerated source")
            roles.append({"id": role.shader_id, "root": role.root_signature_id, "target": generated.target,
                          "family": generated.family, "hlsl": generated.hlsl_sha256})
        digest = optimized.ir_sha256()
        fingerprint = "sha256:v1:"+sha256(nwp.canonical_json_bytes({"graph": digest, "roles": roles})).hexdigest()
        report = read(stage / "packages" / (variant+"-build.json"))
        need(model.capability.compiler_fingerprint == fingerprint and report["source_graph"]["semantic_digest"] == digest
             and report["source_graph"]["semantic_digest_test_identity"] is False
             and re.fullmatch(r"sha256:v1:[0-9a-f]{64}", report["source_graph"]["canonical_semantic_digest"]),
             "source/compiler fingerprint or ordinary native identity differs")
        result[variant] = {"graph_sha256": sha256(source).hexdigest(), "ir_sha256": digest,
                           "compiler_fingerprint": fingerprint, "source_role_bytes": source_bytes,
                           "source_roles": len(roles), "roles": roles,
                           "canonical_graph_identity_scope": "producer's verified current native graph helper; receiver checks exact graph and independent typed IR without executing that Windows helper"}
    return result


def receive_worker(evidence, focused_receipt, expected, scratch, cutoff):
    import resource
    resource.setrlimit(resource.RLIMIT_AS, (GIB, GIB))
    if hasattr(os, "sched_getaffinity"):
        os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
    import focused_native_setup as focused
    import payload
    work = focused.guard.Deadline(cutoff, "RPT7 independent Linux reception")
    quota(evidence, retained=True)
    context = focused.receive(evidence, focused_receipt, ROLE, SELECTOR, expected)
    expected_members = {"reader", "packages", "owners", "reader-inputs", "frames", "frame-stats", "transcripts",
                        "capture.json", "receipt.json", payload.FILE}
    need({p.name for p in evidence.iterdir()} == expected_members, "unexpected neutral evidence members")
    bound, _ = focused.verify_setup(evidence / "reader", context, extra_inputs=EXTRA_INPUTS, setup_seconds=SETUP_ENVELOPE)
    verify_reader_inputs(evidence / "reader-inputs", bound)
    report = read(evidence / "receipt.json")
    capture = read(evidence / "capture.json")
    need(report["identity"] == capture["identity"] == context and report["status"] == capture["status"] == "passed"
         and report["capture_sha256"] == sha256(regular_bytes(evidence / "capture.json", 4*MIB)).hexdigest()
         and capture["reader_sha256"] == bound["tools"]["reader"]["sha256"], "wrong source or terminal receipts")
    seconds = min(WORK, 980-report["entry_elapsed_seconds"])
    need(report["private_work_seconds"] == seconds and 300 <= seconds <= 480
         and report["cleanup_seconds"] == CLEANUP and report["hard_cutoff"] == report["work_cutoff"]+CLEANUP
         and report["limits"] == {"runtime": RUNTIME, "prepare": PREPARE, "native": NATIVE, "seal": SEAL}
         and 0 < report["total_work_seconds"] <= seconds, "producer changed its time envelope")
    for key, maximum in (("runtime", RUNTIME), ("prepare", PREPARE), ("capture", NATIVE), ("seal", SEAL)):
        need(type(report["phase_seconds"][key]) in (int, float) and 0 < report["phase_seconds"][key] <= maximum,
             "phase exceeded its declared bound: " + key)
    owners = {"runtime", "reader", "graphics", "capture", *reference.VARIANTS}
    need(set(report["owners"]) == owners
         and {p.name for p in (evidence / "owners").iterdir()} == {name+suffix for name in owners for suffix in (".json", ".log")},
         "incomplete owned process receipts")
    for name in owners:
        row = read(evidence / "owners" / (name+".json"))
        need(row == report["owners"][name] and row["status"] == "succeeded" and row["returncode"] == 0
             and row["tree_empty"] is row["output_retired"] is row["safe_to_release"] is True
             and not row["cleanup_faults"] and row["primary"] is None
             and row["started"] <= row["finished"] <= row["hard_cutoff"] <= report["hard_cutoff"]
             and row["work_cutoff"] <= report["work_cutoff"], "owner did not retire within its accepted window")
    for name in ("runtime", "prepare", "capture"):
        admission = report["host_admission"][name]
        need(type(admission["selected_slots"]) is int and 1 <= admission["selected_slots"] <= admission["ordinary_slots"]
             and admission["host_headroom_bytes"] == admission["bytes_per_slot"] == 2*GIB
             and admission["host"]["ram_available_bytes"] >= (admission["selected_slots"]+1)*2*GIB,
             "host admission lacks the planned worker/headroom reservation")
    package_members = {variant+suffix for variant in reference.VARIANTS for suffix in
                       (".nwgraph", ".nwp", "-build.json", "-command.json", "-compiler.log", "-ledger.json")}
    need({p.name for p in (evidence / "packages").iterdir()} == package_members, "unexpected neutral package artifacts")
    tools = {key: bound["tools"][key] for key in ("nw02", "dxc", "dxcompiler.dll", "dxil.dll")}
    models, ledgers = {}, {}
    for variant in reference.VARIANTS:
        work.remaining("receive " + variant + " package")
        models[variant], ledgers[variant] = package_ledger(evidence / "packages" / (variant+".nwp"),
            evidence / "packages" / (variant+"-build.json"), tools)
        need(ledgers[variant] == read(evidence / "packages" / (variant+"-ledger.json")), "producer ledger differs from original package")
        command = read(evidence / "packages" / (variant+"-command.json"))
        argv = command["arguments"]
        private = PureWindowsPath(report["owners"][variant]["arguments"][5]) / ("worker-"+variant)
        need(command["timeout_seconds"] == 180 and command["tools"] == tools and command["source_sha"] == context["source_sha"]
             and command["graph_sha256"] == sha256(regular_bytes(evidence / "packages" / (variant+".nwgraph"), MIB)).hexdigest()
             and len(argv) == 12 and argv[1] == "-B" and PureWindowsPath(argv[2]).name == "nodewerkc.py"
             and argv[3] == "compile-package" and PureWindowsPath(argv[4]).name == variant+".nwgraph"
             and PureWindowsPath(argv[5]) == private / (variant+".nwp")
             and argv[6] == "--report" and PureWindowsPath(argv[7]) == private / (variant+"-build.json")
             and argv[8:] == ["--dxc", tools["dxc"]["path"], "--optimization", "O2"], "nonordinary export command or graph custody")
    need(capture["packages"] == {k:v["package_sha256"] for k,v in ledgers.items()}, "captured packages differ")
    need(capture["reload_compatibility"] == reload_compatibility(models, ledgers),
         "hot reload compatibility differs")
    source = work.call("regenerate the three neutral source programs once", source_receive, evidence, ledgers, models)
    observations = work.call("recompute every independent pixel/statistics check", verify_captures, evidence, capture, ledgers)
    need(observations == capture["observations"] and observations["capture_bytes"] == 393216, "independent capture result differs")
    for name, *_rest, maximum in SESSIONS:
        need(type(capture["session_seconds"][name]) in (int, float) and 0 < capture["session_seconds"][name] <= maximum,
             "serial session exceeded its finite allowance")
    result = {"identity": context, "status": "passed", "source": source, "observations": observations,
              "ordinary_compile_calls": sum(l["compilation"]["ordinary_unique_compile_calls"] for l in ledgers.values()),
              "role_references": 189, "receiver_compile_calls": 0, "receiver_native_frames": 0,
              "receiver_address_space_limit": GIB, "receiver_cpu_slots": 1}
    need(result["ordinary_compile_calls"] <= 189, "too many ordinary neutral compilations")
    work.remaining("seal independent receiver result")
    save(scratch / "result.json", result)


def receive(evidence, receipt, expected):
    from linux_owned import Command, LinuxOwner
    need(sys.platform == "linux", "independent reception requires the Linux owner")
    scratch = Path(mkdtemp(prefix="rpt7-hierarchy-receive-")).resolve()
    need(not scratch.is_relative_to(ROOT), "receiver work must be outside the checkout")
    ordinary_directory(evidence)
    owner = LinuxOwner(120, CLEANUP)
    argv = [sys.executable, "-B", str(Path(__file__).resolve()), "_receive", str(evidence.resolve(strict=True)),
            str(receipt.resolve(strict=True)), json.dumps(expected), str(scratch), str(owner.work_end)]
    try:
        owner.run([Command("rpt7-receiver", argv, scratch, environment(scratch, 1), 120)], workers=1)
        result = read(scratch / "result.json")
    except BaseException as first:
        save(scratch / "failure.json", {"status": "stopped", "reason": str(first), "scratch": str(scratch)})
        raise
    shutil.rmtree(scratch)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="mode", required=True)
    commands.add_parser("produce")
    windows = commands.add_parser("_windows")
    windows.add_argument("phase", choices=("runtime", "reader", "graphics", "capture", *reference.VARIANTS))
    windows.add_argument("scratch", type=Path)
    windows.add_argument("cutoff", type=float)
    receiver = commands.add_parser("_receive")
    receiver.add_argument("evidence", type=Path)
    receiver.add_argument("receipt", type=Path)
    receiver.add_argument("expected", type=json.loads)
    receiver.add_argument("scratch", type=Path)
    receiver.add_argument("cutoff", type=float)
    verify = commands.add_parser("verify")
    verify.add_argument("evidence", type=Path)
    verify.add_argument("receipt", type=Path)
    for key in ("repository", "run", "attempt", "source", "base", "ref"):
        verify.add_argument("--"+key, required=True)
    verify.add_argument("--pr", type=int, required=True)
    args = parser.parse_args()
    if args.mode == "produce":
        produce()
    elif args.mode == "_windows":
        windows_worker(args.phase, args.scratch, args.cutoff)
    elif args.mode == "_receive":
        receive_worker(args.evidence, args.receipt, args.expected, args.scratch, args.cutoff)
    else:
        expected = {"repository": args.repository, "run_id": args.run, "run_attempt": args.attempt,
                    "source_sha": args.source, "head_sha": args.source, "base_sha": args.base,
                    "pr_number": args.pr, "source_ref": args.ref}
        print(json.dumps(receive(args.evidence, args.receipt, expected), sort_keys=True))


if __name__ == "__main__":
    main()
