"""Build-time generator for an unlinked Windows object; never runs a player."""
from __future__ import annotations

import argparse
import ctypes
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))
import nw08_authoring_runtime_overlay as stock

PINS = {
    "package_player.h": "72b539d478b1372f91fc069554267196202f1393470bb72270c387bd881b6e65",
    "package_player.cpp": "6ff9a6810aa7b591ab246737b3e4e7bb67de3d5fd682202be56c6dceb3597e9f",
}
BEGIN, END = "// NW154_N1_BEGIN ", "// NW154_N1_END "


def require(condition, message):
    if not condition:
        raise ValueError(message)


def edge(role, phase, indent, target="0", observed="0"):
    command_list = "list" if role == "render" else "frame.command_list"
    return (" " * indent + f"d4tap::queue_edge(d4tap::Role::{role}, d4tap::Edge::{phase}, "
            f"state->queue, {command_list}, state->fence, {target}, {observed});\n")


# Insertion only. Each (left, right) names an exact two-sided cut; never
# instrument the post-split dispatch, a display copy, or an init signal.
HEADER = [
    ("header", "#pragma once\n", "\n#ifndef NW08_AUTHORING_RUNTIME",
     "#define NW154_N1_PRIVATE_HEADER 1\n"),
]
CPP = [
    ("tap", "#include <d3d12.h>\n", "#if defined(NW23_WHOLE_FILM_DXR)",
     '#ifndef NW154_N1_PRIVATE_HEADER\n#error "Mismatched N1 object header"\n#endif\n'
     '#include "stage_tap.h"\n'),
    ("remember", "", "    // NW08 overlay insertion point: per-frame pass timing begins here.\n",
     "    d4tap::LastDispatch nw154_last{};\n"),
    ("dispatch", "                list->Dispatch(op.group_x, dispatch_groups_y, op.group_z);\n",
     "#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION\n                stage_profile.End(list, dispatch_query);",
     "                nw154_last = {op.instruction_index, op.shader_id, pipeline};\n"),
    ("barrier", "                    ++stats_.uav_barrier_count;\n                    slot->uav_accessed_in_frame = true;\n",
     "                }\n                break;\n", "                    d4tap::after_uav_barrier(list, slot->resource, slot->resource_id,\n"
     "                        op.instruction_index, tick, frame_tick, nw154_last);\n"),
    ("render_before", "", "    state->queue->ExecuteCommandLists(1u, lists);\n#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION\n"
     "    if (config_.profile_gpu_stages && config_.headless)", edge("render", "before_execute", 4)),
    ("render_after", "    state->queue->ExecuteCommandLists(1u, lists);\n",
     "#if !NW05_FROZEN_EMBEDDED_SPECIALIZATION\n    if (config_.profile_gpu_stages && config_.headless)",
     edge("render", "after_execute", 4)),
    ("render_signal_failure", '        if (FAILED(state->queue->Signal(state->fence, fence_value))) {\n',
     '            return Fail(ExitCode::GpuSubmissionFailed, "gpu_execution",\n'
     '                        "queue_signal_failed",', edge("render", "signal_failed", 12, "fence_value")),
    ("render_signal", '        frame.fence_value = fence_value;\n', '        return ExitCode::Success;\n    };\n',
     edge("render", "signaled", 8, "fence_value")),
    ("render_wait_failure", "", '            return Fail(wait, "gpu_execution", "fence_wait_failed", "fence",\n'
     '                        "completed", "timeout_or_failure", "renderAtTick",\n                        "frame fence wait failed");',
     edge("render", "wait_failed", 12, "fence_value")),
    ("render_retired", '                        "frame fence wait failed");\n        }\n', '        frame.fence_value = 0u;\n',
     edge("render", "waited", 8, "fence_value", "state->fence->GetCompletedValue()")),
    ("copy_before", '                    "readback", "readback command list close failed");\n    }\n'
     '    ID3D12CommandList* lists[] = {frame.command_list};\n', '    state->queue->ExecuteCommandLists(1u, lists);\n',
     edge("output_copy", "before_execute", 4)),
    ("copy_after", '    ID3D12CommandList* lists[] = {frame.command_list};\n    state->queue->ExecuteCommandLists(1u, lists);\n',
     '    const std::uint64_t fence_value = next_fence_value_++;\n    if (FAILED(state->queue->Signal(state->fence, fence_value))) {\n'
     '        defer_release();\n        return Fail(ExitCode::GpuSubmissionFailed, "readback",\n                    "readback_signal_failed",',
     edge("output_copy", "after_execute", 4)),
    ("copy_signal_failure", '    if (FAILED(state->queue->Signal(state->fence, fence_value))) {\n',
     '        defer_release();\n        return Fail(ExitCode::GpuSubmissionFailed, "readback",\n                    "readback_signal_failed",',
     edge("output_copy", "signal_failed", 8, "fence_value")),
    ("copy_signal", '                    "readback", "readback queue signal failed");\n    }\n    frame.fence_value = fence_value;\n',
     '    const ExitCode wait = WaitForFenceValue(\n', edge("output_copy", "signaled", 4, "fence_value")),
    ("copy_wait_failure", '    if (wait != ExitCode::Success) {\n',
     '        defer_release();\n        return wait;\n    }\n    void* mapped = nullptr;\n'
     '    D3D12_RANGE range{0u, static_cast<SIZE_T>(readback_bytes)};',
     edge("output_copy", "wait_failed", 8, "fence_value")),
    ("copy_retired", '        defer_release();\n        return wait;\n    }\n',
     '    void* mapped = nullptr;\n    D3D12_RANGE range{0u, static_cast<SIZE_T>(readback_bytes)};',
     edge("output_copy", "waited", 4, "fence_value", "state->fence->GetCompletedValue()")),
]


def instrument(data, cuts):
    text = data.decode("utf-8")
    require(BEGIN not in text and END not in text, "unexpected observer markers")
    points = {}
    for name, left, right, added in cuts:
        anchor = left + right
        require(text.count(anchor) == 1, f"{name}: context missing or duplicated")
        pos = text.index(anchor) + len(left)
        require(pos not in points, "ambiguous insertion")
        points[pos] = f"{BEGIN}{name}\n{added}{END}{name}\n"
    cooked = text
    for pos, span in sorted(points.items(), reverse=True):
        cooked = cooked[:pos] + span + cooked[pos:]
    ordinary, count = re.subn(r"^// NW154_N1_BEGIN ([a-z_]+)\n.*?^// NW154_N1_END \1\n", "",
                              cooked, flags=re.MULTILINE | re.DOTALL)
    require(count == len(cuts) and ordinary.encode() == data, "ordinary byte reconstruction failed")
    return cooked.encode()


def derived(ordinary):
    require(set(ordinary) == set(PINS), "wrong ordinary file inventory")
    for path, digest in PINS.items():
        require(sha256(ordinary[path]).hexdigest() == digest, f"ordinary overlay drift: {path}")
    return {name: instrument(ordinary[name], HEADER if name.endswith(".h") else CPP) for name in PINS}


def generate(out, ordinary_dir=None):
    with tempfile.TemporaryDirectory() as temp:
        t = Path(temp)
        stock.generate(ROOT, t)
        ordinary = {name: (t / name).read_bytes() for name in PINS}
    if ordinary_dir is not None:
        require(not out.resolve().is_relative_to(ordinary_dir.resolve())
                and not ordinary_dir.resolve().is_relative_to(out.resolve()),
                "generated output must be disjoint from the stock input directory")
        require(all((ordinary_dir/name).read_bytes() == data for name, data in ordinary.items()),
                "stock configured TU or header does not match pinned authoring generator")
    files = derived(ordinary)
    files["stage_tap.h"] = Path(__file__).with_name("stage_tap.h").read_bytes()
    out.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        dest = out / name
        require(not dest.is_symlink(), "linked output")
        if dest.exists():
            # Never truncate or overwrite an alias (including hard links) of
            # any external file. An already identical generation is reusable.
            require(dest.is_file() and dest.read_bytes() == data, "foreign existing generated output")
        else:
            with dest.open("xb") as fresh:
                fresh.write(data)


def db_command(folder, source):
    rows = json.loads((folder/"compile_commands.json").read_text(encoding="utf-8"))
    rows = [r for r in rows if Path(r["directory"]).resolve() == folder.resolve()
            and (folder / r["file"]).resolve() == source.resolve()]
    require(len(rows) == 1, "expected exactly one matching compile database row")
    row = rows[0]
    if "arguments" in row:
        args = row["arguments"]
        require(type(args) is list and all(type(x) is str for x in args), "invalid arguments")
        return args
    # Native Windows quoting only; never execute the compile database command.
    require(sys.platform == "win32", "actual command decoding requires Windows")
    import ctypes.wintypes as wt
    decode = ctypes.windll.shell32.CommandLineToArgvW
    decode.argtypes = [wt.LPCWSTR, ctypes.POINTER(ctypes.c_int)]
    decode.restype = ctypes.POINTER(wt.LPWSTR)
    release = ctypes.windll.kernel32.LocalFree
    release.argtypes, release.restype = [ctypes.c_void_p], ctypes.c_void_p
    count = ctypes.c_int()
    ptr = decode(row["command"], ctypes.byref(count))
    require(bool(ptr), "cannot decode compile command")
    try:
        return [ptr[i] for i in range(count.value)]
    finally:
        release(ptr)


def normalize(args, folder, source_dir, target):
    """Only substitute the known source, overlay include and private build outputs."""
    canonical, seen = [], set()
    for arg in args:
        require(not arg.startswith("@"), "uninspected compiler response file")
        tag = None
        if arg[:2] in ("-I", "/I") and (folder / arg[2:]).resolve() == source_dir.resolve():
            tag = "overlay-include"
        elif arg.endswith("package_player.cpp") and (folder / arg).resolve() == (source_dir/"package_player.cpp").resolve():
            tag = "overlay-source"
        elif arg[:3] in ("-Fo", "/Fo", "-Fd", "/Fd"):
            relative = Path(arg[3:].replace("\\", "/"))
            target_dir = folder / "CMakeFiles" / (target+".dir")
            dest = (folder / relative).resolve()
            require(dest.is_relative_to(target_dir.resolve()),
                    "foreign compiler output")
            tag = "obj" if arg[2] == "o" else "pdb"
            require(dest.name == ("package_player.cpp.obj" if tag == "obj" else "vc140.pdb")
                    or (tag == "pdb" and (dest == target_dir.resolve() or dest.name == target + ".pdb")), "unexpected output type")
        if tag:
            require(tag not in seen, "repeated compiler path role")
            seen.add(tag)
        canonical.append(("role", tag) if tag else ("argument", arg))
    require({"overlay-source","overlay-include","obj"} <= seen, "missing expected compile role")
    return canonical


def verify_stock_build(stock_build, runtime):
    # Compare against a stock Studio configure from this checkout, not a
    # foreign Ninja project with a lookalike row in its compilation database.
    expected = {"CMAKE_GENERATOR": "Ninja", "CMAKE_BUILD_TYPE": "MinSizeRel",
                "NW_BUILD_PROFILE": "release", "NW_USE_INBOX_UCRT": "ON",
                "NW_ENFORCE_PINNED_TOOLCHAIN": "ON", "NW_ENABLE_DLSS": "OFF",
                "NW_ACTIVE_TOOLCHAIN_ID": "msvc-ltcg"}
    paths = {"CMAKE_HOME_DIRECTORY": ROOT/"src/studio", "CMAKE_CACHEFILE_DIR": stock_build,
             "CMAKE_TOOLCHAIN_FILE": ROOT/"cmake/toolchains/msvc-x64.cmake",
             "NW_STUDIO_ROOT": ROOT, "NW_STUDIO_RUNTIME_BUILD_DIR": runtime}
    found = {}
    for line in (stock_build/"CMakeCache.txt").read_text(encoding="utf-8").splitlines():
        match = re.fullmatch(r"(\w+):\w+=(.*)", line)
        if match and (match[1] in expected or match[1] in paths):
            require(match[1] not in found, "duplicate stock configure binding")
            found[match[1]] = match[2]
    require(all(found.get(k) == v for k,v in expected.items()), "stock configure options differ")
    require(all(k in found and Path(found[k]).is_absolute()
                and Path(found[k]).resolve() == v.resolve() for k,v in paths.items()),
            "stock configure input location differs")


def verify_commands(stock_build, private_build, runtime):
    # Fresh Ninja configure on the same host and checkout. Shared input paths
    # and option order are literal, not silently mapped between toolchains.
    import os
    require(not any(os.environ.get(k) for k in ("CL", "_CL_")), "implicit compiler switches")
    verify_stock_build(stock_build, runtime)
    ordinary = stock_build / "generated/nw08-authoring-runtime"
    private = private_build / "generated/nw154-object"
    a = db_command(stock_build, ordinary / "package_player.cpp")
    b = db_command(private_build, private / "package_player.cpp")
    require(normalize(a, stock_build, ordinary, "nw08_player_bootstrap")
            == normalize(b, private_build, private, "nw154_native_object"), "stock/observer compiler inputs differ")
    pins = {"compute_fixture_dxil.h":"dd2020d6b7422d91f55f1d48e77b50c2ec65631b0efee3f7457634b8d663dc13",
            "display_fixture_dxil.h":"6ed54148a54c84145313c3c8fe56e903c356066d7679473d932f40bcbf6abb08"}
    for n, digest in pins.items():
        require(sha256((runtime/"shaders/generated"/n).read_bytes()).hexdigest() == digest,
                "generated stock shader header drift")
    return ordinary, private


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("stock-build","private-build","runtime"):
        parser.add_argument("--"+name, type=Path, required=True)
    opt = parser.parse_args()
    require(opt.stock_build.resolve() != opt.private_build.resolve(), "use an isolated configure directory")
    ordinary, private = verify_commands(opt.stock_build, opt.private_build, opt.runtime)
    generate(private, ordinary)


if __name__ == "__main__":
    main()
