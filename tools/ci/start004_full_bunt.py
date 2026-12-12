"""Receive already safely extracted Bunt evidence; never invoke Windows tools.

Offline replay of checked bytes is distinct from attempt-owned Windows
process/tool/adapter attestations. The outer verifier owns provider admission,
archive bounds, and binding the Bunt result to the same start004 attempt.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import subprocess
import tempfile

from tools.ci import start004_small_contract as small

stock = small.stock
host = stock.host
import bunt_raster_lighting as lighting
import bunt_raster_spatial as spatial
import bunt_raster_witness as witness
import native_wait_observation as wait
import nwp_package as nwp

ROOT = small.ROOT
FRAME_BYTES = 64 * 48 * 16
NONRAW = 2 * 1024 * 1024
ORIGINAL = "samples/candytron-opening/bunt.nwgraph"
SOURCE_ROOTS = ("CMakeLists.txt", "CMakePresets.json", "src/player", "src/package", "src/studio",
                "src/graph", "fixtures/nw04_package_player", "tools", "schemas", "cmake", "shaders",
                ORIGINAL, lighting.FIXTURES, spatial.FIXTURES)
DURATION_PHASES = {"complete", "eligibility", "independent-witness", "native-capture",
                   "offline-packages", "reader-build", "toolchain"}
TOOLS = {"CMake": "cmake.exe", "Ninja": "ninja.exe", "DXC": "dxc.exe",
         "LLVM clang-cl/lld-link": "clang-cl.exe"}
WEAK_DEVICE_FIELDS = {"adapter_is_software", "driver_version"}
SPATIAL_PEERS = ("neutral-off.nwgraph", "neutral-filter-a.nwgraph", "neutral-filter-b.nwgraph",
                 "source-filter.nwgraph", "neutral-recipe.json", "source-recipe.json", "r2-controls.json")
LIGHT_PEERS = ("bunt-prefix.nwgraph", "source-room-linked.nwgraph", "source-room-film.nwgraph",
               "room-clock.song.json")
SESSION_SPECS = (
    ("source-captures", "bunt-64x48.nwp", host.TICKS, "source"),
    *((f"control-{name}", f"diagnostics/{name}.nwp", (witness.TICK,), name) for name in witness.NAMES),
    *((f"lighting-{name}", f"{name}.nwp", (tick,), None) for name, tick in lighting.CASES),
    ("spatial-neutral-off", "neutral-off.nwp", (0,), None),
    ("spatial-neutral-hot", "neutral-filter-a.nwp", (0, 0), None),
    ("spatial-neutral-cold", "neutral-filter-b.nwp", (0,), None),
    ("spatial-source-off", "source-room-mixed.nwp", (40000,), None),
    ("spatial-source-filter", "source-filter.nwp", (87270, 40000, 87270), None),
)
PACKAGES = (
    "bunt-64x48.nwp", *(f"diagnostics/{name}.nwp" for name in witness.NAMES),
    *(f"{name}.nwp" for name, _ in lighting.CASES), "source-room-film.nwp",
    *(f"{name}.nwp" for name in spatial.VARIANTS),
)
STOCK_FIELDS = {
    "adapter", "adapter_meaning", "capture_bytes", "capture_policy", "command_timeout_seconds",
    "diagnostic_manifest_sha256", "diagnostics", "elapsed_seconds", "fixture", "format", "frame_budget",
    "frames_captured", "frames_submitted", "height", "lighting", "lighting_source_proof",
    "lighting_sources", "native_timeout_seconds", "packages", "phase", "phase_limits_seconds",
    "phase_seconds", "reader", "revision", "scope", "sessions", "source", "source_files_sha256",
    "source_ticks", "spatial", "spatial_source_proof", "spatial_sources", "status", "toolchain_sha256",
    "tree", "version", "width",
}
CONTROL = ("0c9d67431f9350dc2b8dc78bdc168f3b36ee0543", "6e54e41ade16272e0b305cbe9d2d118413fed5c6")
CONTROL_RECEIPT_SHA = "7a42b61920b7ceba08a2f031c71a1e524fcd3cc24d9e59a38a14d7b89a2f304c"


def need(ok, problem):
    if not ok:
        raise ValueError("start004 full Bunt: " + problem)


def equal(got, expected, what):
    # JSON's distinct booleans and numeric representations remain distinct.
    need(small.canonical(got) == small.canonical(expected), what)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def read(path, cap=NONRAW):
    need(path.is_file() and not path.is_symlink() and path.stat().st_size <= cap, "missing or oversized " + path.name)
    with path.open("rb") as stream:
        raw = stream.read(cap + 1)
    need(len(raw) <= cap, "excess bytes in " + path.name)
    return raw


def unique_json(raw):
    def pairs(fields):
        obj = dict(fields)
        need(len(obj) == len(fields), "duplicate JSON field")
        return obj
    def invalid(_):
        raise ValueError("start004 full Bunt: non-finite JSON constant")
    return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=pairs, parse_constant=invalid)


def obj(path):
    return unique_json(read(path))


def hash_string(value):
    return small.matches(small.HASH, value)


def finite(value, maximum):
    return type(value) in {int, float} and math.isfinite(value) and 0 <= value <= maximum


def safe_windows(value, leaf=None):
    need(type(value) is str and 0 < len(value) <= 1024 and "/" not in value and
         re.match(r"^[A-Za-z]:\\", value) is not None, "unsafe attested Windows path")
    path = PureWindowsPath(value)
    need(value == str(path) and all(re.fullmatch(r'[^:<>|"*?\x00-\x1f]+', part)
         and part not in {".", ".."} and not part.endswith((".", " ")) for part in path.parts[1:]),
         "ambiguous attested Windows path")
    if leaf is not None:
        need(path.name.lower() == leaf.lower(), "wrong attested Windows leaf")
    return path


def anchored(path, suffix):
    windows = safe_windows(path)
    tail = tuple(suffix.split("/"))
    need(windows.parts[-len(tail):] == tail and len(windows.parts) > len(tail), "wrong attested path role")
    return windows.parents[len(tail) - 1]


def git(*args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.check_output(["git", "-C", str(ROOT), *args], env=env, timeout=30)


def closure(root, receipt, *, historical):
    recorded = read(root / "source-files.json")
    need(digest(recorded) == receipt["source_files_sha256"], "source closure digest differs")
    rows = unique_json(recorded)
    need(type(rows) is dict and rows and all(hash_string(v) for v in rows.values()), "invalid source closure")
    if not historical:
        revision, tree = git("rev-parse", "HEAD", "HEAD^{tree}").decode("ascii").splitlines()
        need((revision, tree) == (receipt["revision"], receipt["tree"]), "source revision/tree differs from verifier checkout")
        status = git("status", "--porcelain=v1", "--untracked-files=normal", "--", *SOURCE_ROOTS)
        need(not status, "dirty Bunt source closure")
        inventory = git("ls-files", "-z", "--", *SOURCE_ROOTS).decode("utf-8").split("\0")[:-1]
        need(set(rows) == set(inventory), "stock source closure inventory differs")
        for name in inventory:
            file = ROOT / name
            need(file.is_file() and not file.is_symlink() and small.stock.host.digest(file) == rows[name],
                 "stock checked-out source bytes differ: " + name)
    return rows


def toolchain(root, receipt, sources, *, historical):
    tc = obj(root / "toolchain.json")
    boot = obj(root / "bootstrap-provenance.json")
    need(digest(read(root / "toolchain.json")) == receipt["toolchain_sha256"] and
         digest(read(root / "bootstrap-provenance.json")) == tc["bootstrap_sha256"], "toolchain/bootstrap bytes differ")
    need(set(tc) == {"bootstrap_sha256", "identity_rules_sha256", "windows_sdk_version", "dxc_banner", "files"} and
         set(boot) == {"schema_version", "generated_at_utc", "source_commit", "visual_studio", "tools"} and
         boot["schema_version"] == "1" and boot["source_commit"] == receipt["revision"],
         "invalid bootstrap identity")
    need(set(boot["tools"]) == {*TOOLS, "MSVC/Windows SDK"} and
         set(tc["files"]) == {*TOOLS.values(), "lld-link.exe", "dxcompiler.dll", "dxil.dll"},
         "wrong bootstrap/tool members")
    for name, row in tc["files"].items():
        need(set(row) == {"path", "sha256"} and hash_string(row["sha256"]), "invalid tool identity")
        safe_windows(row["path"], name)
    for label, name in TOOLS.items():
        need(safe_windows(boot["tools"][label]["executable"], name) == safe_windows(tc["files"][name]["path"], name),
             "bootstrap executable differs: " + name)
    need(safe_windows(boot["tools"]["LLVM clang-cl/lld-link"]["linker_executable"], "lld-link.exe") ==
         safe_windows(tc["files"]["lld-link.exe"]["path"], "lld-link.exe"), "different LLVM linker")
    dxc = safe_windows(tc["files"]["dxc.exe"]["path"], "dxc.exe")
    for name in ("dxcompiler.dll", "dxil.dll"):
        need(safe_windows(tc["files"][name]["path"], name).parent == dxc.parent, "foreign DXC sibling")
    rule_path = "tools/nw01/tool-version-identities.json"
    rules = obj(ROOT / rule_path)
    rule_bytes = read(ROOT / rule_path)
    if historical:
        # The fixed #209 control predates the exact-checkout LF policy.
        rule_bytes = rule_bytes.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    need(tc["identity_rules_sha256"] == sources[rule_path] == digest(rule_bytes),
         "tool identity authority differs")
    need(tc["dxc_banner"] == rules["dxc"]["1.8.2407"]["reported_banner"] +
         " (416fab6b5); dxil.dll: 1.8(101.8.2407.12)" and
         tc["windows_sdk_version"] == boot["visual_studio"]["windows_sdk_version"] and
         re.fullmatch(r"10\.0\.[0-9]{5}\.[0-9]+", tc["windows_sdk_version"]) is not None,
         "unrecognized pinned DXC/SDK")
    return tc


def sources_and_packages(root, receipt, sources):
    path = ROOT / ORIGINAL
    small_bytes = read(path)
    changes = {"nw06_output_width": 64, "nw06_output_height": 48}
    for key, before in (("nw06_output_width", 1920), ("nw06_output_height", 1080)):
        old = f"setting {key} {before}".encode()
        need(small_bytes.count(old) == 1, "source extent authority differs")
        small_bytes = small_bytes.replace(old, f"setting {key} {changes[key]}".encode(), 1)
    need(sources[ORIGINAL] == digest(read(path)) and
         read(root / "bunt-64x48.nwgraph") == read(root / "diagnostics/bunt-source.nwgraph") == small_bytes,
         "ordinary and diagnostic inputs are not the exact extent projection")
    equal(receipt["source"], {"changes": changes, "file": "bunt-64x48.nwgraph",
          "parent_sha256": sources[ORIGINAL], "sha256": digest(small_bytes)}, "source projection receipt differs")
    for key, fixture, proof, entries in (
        ("lighting_sources", lighting.FIXTURES, LIGHT_PEERS, lighting.CASES),
        ("spatial_sources", spatial.FIXTURES, (*SPATIAL_PEERS, "provenance.json"),
         tuple((name, None) for name in spatial.VARIANTS)),
    ):
        for name in {*proof, *(case + ".nwgraph" for case, _ in entries)}:
            rel = f"{fixture}/{name}"
            member = "spatial-provenance.json" if name == "provenance.json" else name
            need(digest(read(root / member)) == sources[rel] == digest(read(ROOT / rel)),
                 "fixture is not exact source member: " + name)
        expected = []
        declared = receipt[key]
        need(type(declared) is list and len(declared) == len(entries), "wrong fixture receipt inventory")
        for body, (name, tick) in zip(declared, entries, strict=True):
            raw = {"name": name, "file": name + ".nwgraph",
                   "source": f"{fixture}/{name}.nwgraph", "sha256": sources[f"{fixture}/{name}.nwgraph"]}
            if tick is not None:
                raw["tick"] = tick
            need(finite(body.get("compile_seconds"), 360), "unbounded fixture compile")
            raw["compile_seconds"] = body["compile_seconds"]
            expected.append(raw)
        equal(declared, expected, "fixture receipts differ from pinned sequence")
    manifest = root / "diagnostics/manifest.json"
    need(digest(read(manifest)) == receipt["diagnostic_manifest_sha256"], "diagnostic manifest digest mismatch")
    decl = receipt["packages"]
    need(type(decl) is list and len(decl) == len(PACKAGES), "wrong exact stock ordinary/diagnostic package inventory")
    models, hashes = {}, {}
    for body, name in zip(decl, PACKAGES, strict=True):
        wire = read(root / name)
        model = nwp.decode_package(wire, allow_dev=False)
        models[name], hashes[name] = model, digest(wire)
        equal(body, {"file": name.replace("/", "\\"), "sha256": hashes[name], "flags": model.flags,
                     "shader_records": len(model.shaders), "capability_dxc_version": "1.8.2407.7",
                     "allow_test_payloads": False, "allow_unpinned_dxc": False, "allow_dev": False},
              "package receipt differs: " + name)
        need(model.capability.toolchain_dxc_version == "1.8.2407.7", "package compiler differs")
    stock.direct_model(stock.compiler.load_graph(root / "bunt-64x48.nwgraph"), models["bunt-64x48.nwp"])
    return hashes, models


def frame_leaf(folder, tick, ordinal):
    if folder == "spatial-neutral-hot" and ordinal == 0:
        return "before-edit.rgba32f"
    return f"tick_{tick}.rgba32f"


def archived_frame_leaf(folder, tick, ordinal):
    if folder == "spatial-source-filter" and ordinal == 0:
        return "first-87270.rgba32f"
    return frame_leaf(folder, tick, ordinal)


def raw_inventory():
    return frozenset(f"{folder}/{archived_frame_leaf(folder, tick, i)}"
                     for folder, _, ticks, _ in SESSION_SPECS for i, tick in enumerate(ticks))


def sessions(root, receipt, hashes, models):
    adapter = receipt["adapter"]
    need(set(adapter) == set(host.ADAPTER_KEYS) and type(adapter["adapter_is_software"]) is bool and
         re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]{1,6}){3}", adapter["driver_version"]) is not None and
         all(type(adapter[key]) is int and -(2**31) <= adapter[key] < 2**32
             for key in set(adapter) - WEAK_DEVICE_FIELDS) and adapter["windows_build_number"] > 0,
         "missing typed Windows adapter identity")
    reader = receipt["reader"]
    equal({k: v for k, v in reader.items() if k not in {"path", "sha256", "runtime_headers"}},
          {"d3d12_debug_layer_requested": True,
           "d3d12_debug_layer_scope": "all thirty small source, diagnostic, ordinary lighting and spatial captures",
           "width": 64, "height": 48, "observer": "PackagePlayer.readbackPresentedOutput"}, "wrong stock reader")
    need(hash_string(reader["sha256"]) and set(reader["runtime_headers"]) ==
         {"compute_fixture_dxil.h", "display_fixture_dxil.h"} and
         all(hash_string(v) for v in reader["runtime_headers"].values()), "invalid stock reader custody")
    exe = safe_windows(reader["path"], "nodewerk-studio-preview.exe")
    fixture = receipt["fixture"]
    need(set(fixture) == {"path", "sha256"} and hash_string(fixture["sha256"]) and
         safe_windows(fixture["path"], "nw_package_player_fixture.exe"), "invalid stock fixture custody")

    bodies = receipt["sessions"]
    need(type(bodies) is list and len(bodies) == len(SESSION_SPECS), "wrong stock Bunt session inventory")
    paths, win_root = {}, None
    for session, (folder, package, ticks, role) in zip(bodies, SESSION_SPECS, strict=True):
        reload = folder == "spatial-neutral-hot"
        need(set(session) == {"captures", "command", "d3d12_debug_layer_requested", "events", "package_sha256",
                              "return_code", "stats_sha256"} |
             ({"offline_frame_wait_ms", "native_wait_observation_requested"} if role else set()) |
             ({"reload"} if reload else set()), "bad session fields")
        sh = hashes[package]
        need(type(session["return_code"]) is int and session["return_code"] == 0 and
             session["d3d12_debug_layer_requested"] is True and session["package_sha256"] == sh,
             "unsuccessful Bunt session: " + folder)

        argv = session["command"]
        need(type(argv) is list and len(argv) == (17 if role else 14) and
             safe_windows(argv[0]) == exe, "wrong stock Windows reader command")
        binding = anchored(argv[2], package)
        if win_root is None:
            win_root = binding
        need(binding == win_root and anchored(argv[10], f"{folder}/stats.json") == win_root and
             anchored(argv[12], folder) == win_root, "mixed Bunt command file ownership")
        suffix = ["--observe-native-failure", "--offline-frame-wait-ms", str(host.OFFLINE_FRAME_WAIT_MS)] if role else []
        equal(argv[1:], ["--package", argv[2], "--session", "--allow-software-adapter",
                         "--width", "64", "--height", "48", "--stats-json", argv[10],
                         "--capture-dir", argv[12], "--validation", *suffix], "stock command flags differ")

        ev = session["events"]
        need(type(ev) is list and len(ev) == len(ticks) + 2 + reload, "wrong stock event sequence length")
        equal(ev[0], {"event": "ready", "adapter_identity_queried": True, "package_sha256": sh, **adapter},
              "ready did not prove exact package and adapter")
        equal(ev[-1], {"event": "shutdown", "ok": True, "fence_retired": True, "session_renders": len(ticks)},
              "final stock fence was not retired")
        equal(obj(root / folder / "events.json"), ev, "archived and retained event sequence differs")
        end_package = hashes["neutral-filter-b.nwp"] if reload else sh
        if reload:
            row = session["reload"]
            counters = {"recreated_pipelines", "recreated_resources", "recreated_root_signatures", "reused_pipelines",
                        "reused_resources", "reused_root_signatures"}
            need(all(type(row.get(k)) is int and row[k] >= 0 for k in counters) and row["reused_resources"] > 0,
                 "unproven retained resources on Bunt reload")
            executed, skipped = spatial.neutral_reload_init_counts(models[package], models["neutral-filter-b.nwp"])
            equal(row, {"event": "reload", "ok": True, "requires_device_recreation": False, "exit_code": 0,
                        "package_sha256": end_package, "executed_init_dispatches": executed,
                        "skipped_init_dispatches": skipped, **{k: row[k] for k in counters}}, "wrong stock hot reload")
            equal(row, ev[2], "reload and event custody differ")

        captures = session["captures"]
        need(type(captures) is list and len(captures) == len(ticks), "missing Bunt frame")
        for i, (frame, tick) in enumerate(zip(captures, ticks, strict=True)):
            equal(ev[1 + i + (reload and i == 1)], {"event": "rendered", "ok": True, "tick": tick,
                  "capture": True, "stats": True, "exit_code": 0}, "unacknowledged or incorrect Bunt render")
            need(anchored(frame["file"], f"{folder}/{frame_leaf(folder, tick, i)}") == win_root,
                 "foreign Bunt capture trace")
            path = root / folder / archived_frame_leaf(folder, tick, i)
            need(len(read(path, FRAME_BYTES)) == FRAME_BYTES, "invalid Bunt frame length")
            measured = host.scan_capture(path, source_tick=tick if role == "source" else None)
            equal(frame, {**measured, "file": frame["file"], "tick": tick}, "actual measured Bunt frame differs")
            paths[folder, i] = path

        stats_raw = read(root / folder / "stats.json")
        stats = unique_json(stats_raw)
        need(session["stats_sha256"] == digest(stats_raw), "Bunt stats bytes differ")
        fixed = {**adapter, "package_sha256": end_package, "width": 64, "height": 48, "fence_retired": True,
                 "post_initialization_allocation_violation": False, "session_renders": len(ticks),
                 "frames_rendered": len(ticks), "adapter_identity_queried": True}
        equal({k: stats[k] for k in fixed}, fixed, "invalid Bunt session stats")
        stderr = read(root / folder / "stderr.log")
        need(b"NW_HOST_CLEANUP_FAILURE" not in stderr, "Bunt has a secondary stock cleanup failure")
        if role:
            need(session["native_wait_observation_requested"] is True and session["offline_frame_wait_ms"] ==
                 stats["offline_frame_wait_ms"] == host.OFFLINE_FRAME_WAIT_MS, "wrong Bunt wait attestation")
            commands = read(root / folder / "commands.jsonl", wait.COMMAND_BYTES)
            pending, acks, submitted = wait._command_state(commands, {role: ticks}, sh, len(stderr))
            need(pending is None and acks == list(ticks) and submitted == len(ticks) and
                 unique_json(commands.splitlines()[-1]) == {"event": "quit", "kind": "normal"},
                 "Bunt command journal incomplete")
        else:
            need("offline_frame_wait_ms" not in stats and not (root / folder / "commands.jsonl").exists(),
                 "ordinary Bunt session borrowed diagnostic wait")

    expected = raw_inventory()
    need(len(expected) == 30 and {p.relative_to(root).as_posix()
         for p in root.rglob("*.rgba32f")} == expected, "wrong exact 30 Bunt raw archive members")
    hashes = [receipt["sessions"][0]["captures"][i]["sha256"]
              for i, tick in enumerate(host.TICKS) if tick not in host.BLACK_TICKS]
    need(len(set(hashes)) == len(hashes), "Bunt authored time controls collapse")
    return paths, win_root


def spatial_pixels(root, receipt, paths):
    ref = spatial.reference
    neutral, edited, source = spatial.recipes(root)
    readbacks = {"source-off-87270": paths["lighting-source-room-mixed", 0],
                 "source-off-40000": paths["spatial-source-off", 0], "neutral-off": paths["spatial-neutral-off", 0]}
    inputs = {tick: spatial.input_codes(readbacks[f"source-off-{tick}"], spatial.SOURCE_RECT, spatial.SOURCE_LATE[tick])
              for tick in (87270, 40000)}
    base = spatial.input_codes(readbacks["neutral-off"], spatial.NEUTRAL_RECT, spatial.NEUTRAL_LATE)
    semantic = {}
    def row(name, path, value):
        semantic[name] = {"file": path.relative_to(root).as_posix(), **value}
    row("neutral-off", readbacks["neutral-off"], {"rgb8_sha256": ref.code_hash(base)})
    row("source-off-40000", readbacks["source-off-40000"], {"rgb8_sha256": ref.code_hash(inputs[40000])})
    a = paths["spatial-neutral-hot", 0]
    hot = paths["spatial-neutral-hot", 1]
    cold = paths["spatial-neutral-cold", 0]
    need(read(a, FRAME_BYTES) != read(hot, FRAME_BYTES) == read(cold, FRAME_BYTES),
         "neutral edit or hot/cold control differs")
    for name, path, recipe in (("neutral-a", a, neutral), ("neutral-b-hot", hot, edited),
                               ("neutral-b-cold", cold, edited)):
        row(name, path, spatial.check_output(path, spatial.NEUTRAL_RECT, base, recipe, spatial.NEUTRAL_LATE))

    branches = []
    for tick in (87270, 40000):
        _, trace = ref.render(inputs[tick], source)
        branch, denominator = ref.sample(trace["grade"], spatial.WIDTH, spatial.HEIGHT)
        branches.append(branch)
    changed = sum(any(abs(a-b) > denominator for a, b in zip(left, right, strict=True))
                  for left, right in zip(branches[0].pixels, branches[1].pixels, strict=True))
    need(changed > 0, "source times do not distinguish pre-late filtered branch")
    first = paths["spatial-source-filter", 0]
    need(read(first, FRAME_BYTES) == read(paths["spatial-source-filter", 2], FRAME_BYTES),
         "backward repeat differs")
    for i, tick in enumerate((87270, 40000, 87270)):
        path = paths["spatial-source-filter", i]
        report = first.with_name("tick_87270.rgba32f") if i == 0 else path
        row(f"source-filter-{i}", report, spatial.check_output(path, spatial.SOURCE_RECT, inputs[tick],
                                                             source, spatial.SOURCE_LATE[tick]))
    def named_member(path):
        return {"file": path.relative_to(root).as_posix(), "sha256": digest(read(path, FRAME_BYTES))}
    equal(receipt["spatial"], {"status": "passed", "scope": "Eight additional ordinary 64x48 captures; no original-driver precision claim",
          "semantic_frames": semantic, "first_87270": named_member(first), "hot_cold_bytes_equal": True,
          "repeated_87270_bytes_equal": True, "input_source_87270": named_member(readbacks["source-off-87270"]),
          "pre_late_branch_changed_gt_one_code_pixels": changed, "independent": spatial.verify_mutants(root, readbacks)},
          "spatial semantics or negative controls differ")


def source_roles(root, receipt, tc, win_root):
    # Replay full stock source/package/IR predicates using freshly generated HLSL
    # and attested Windows compiler outputs. No DXC process is launched here.
    seen = set()
    tool = tc["files"]["dxc.exe"]["path"]
    with tempfile.TemporaryDirectory(prefix="bunt-replay-", dir=root.parent) as temp:
        dest = Path(temp)
        for name in {*PACKAGES, *LIGHT_PEERS, *SPATIAL_PEERS,
                     *(case + ".nwgraph" for case, _ in lighting.CASES)}:
            if "/" not in name:
                (dest / name).write_bytes(read(root / name))

        def replay(args, *, cwd, log):
            role, name = cwd.name, log.name
            need(cwd.parent == dest and log.parent == cwd and (role, name) not in seen,
                 "ambiguous or duplicate stock DXC replay request")
            retained = root / role
            saved = read(retained / name).replace(b"\r\n", b"\n")
            header = unique_json(saved.split(b"\n", 1)[0])
            need(type(header) is list and header and safe_windows(header[0]) == safe_windows(tool) and
                 args[0] == tool, "DXC attestation used different executable")
            seen.add((role, name))
            if name == "compile.log":
                equal(header[1:], args[1:], "Windows DXC compile options differ")
                need(read(cwd / args[-1]) == read(retained / args[-1]).replace(b"\r\n", b"\n"),
                     "fresh generated HLSL differs from recorded Windows source")
                result = args[args.index("-Fo") + 1]
                (cwd / result).write_bytes(read(retained / result))
            else:
                need(name == "dump.txt" and args[1] == "-dumpbin" and args[2] == cwd / "actual.dxil" and
                     len(header) == 3 and header[1] == "-dumpbin" and
                     anchored(header[2], f"{role}/actual.dxil") == win_root and
                     read(cwd / "actual.dxil") == read(retained / "actual.dxil"),
                     "Windows dump does not describe the exact checked role")
                log.write_bytes(saved)

        equal(receipt["lighting_source_proof"], lighting.verify_sources(dest, tool, replay),
              "lighting source and stale-role evidence differs")
        equal(receipt["spatial_source_proof"], spatial.verify_sources(dest, tool, replay),
              "spatial source and donor evidence differs")


def _verify(root, receipt, *, historical):
    root = Path(root).resolve(strict=True)
    equal(receipt, obj(root / "receipt.json"), "receipt differs from the archived Bunt bytes")
    need(type(receipt) is dict and receipt.get("status") == "passed" and receipt.get("phase") == "complete" and
         set(receipt) == STOCK_FIELDS and small.matches(small.SHA, receipt["revision"]) and
         small.matches(small.SHA, receipt["tree"]), "Bunt must be the exact full passed and complete stock result")
    stock_fields = {"format": "nodewerk.bunt-raster-native", "version": 1, "width": 64, "height": 48,
                    "frame_budget": 30, "frames_captured": 30, "frames_submitted": 30,
                    "native_timeout_seconds": 360, "command_timeout_seconds": 1500,
                    "capture_bytes": FRAME_BYTES * 30, "source_ticks": list(host.TICKS),
                    "phase_limits_seconds": {"reader_configure": 180, "reader_build": 180,
                       "ordinary_source_compile": 360, "seven_diagnostic_compiles": 360,
                       "all_native_session_setup_capture_shutdown": 360, "failure_cleanup": 20},
                    "capture_policy": {"mode": "studio-headless-offline", "frame_wait_ms": 360000,
                       "ordinary_lighting_frame_wait_ms": 5000, "ordinary_spatial_frame_wait_ms": 5000,
                       "native_phase_ms": 360000, "command_ms": 1500000, "failure_cleanup_ms": 20000},
                    "scope": "Nine Bunt source frames, seven diagnostic frames, six ordinary lighting frames and eight ordinary spatial frames; excludes FHD release, performance and original-demo equivalence"}
    equal({k: receipt[k] for k in stock_fields}, stock_fields, "stock frame and deadline policy differs")
    need(finite(receipt["elapsed_seconds"], 1500) and set(receipt["phase_seconds"]) == DURATION_PHASES and
         all(finite(v, 1500) for v in receipt["phase_seconds"].values()) and
         receipt["phase_seconds"]["native-capture"] <= 360, "invalid stock phase elapsed times")
    sources = closure(root, receipt, historical=historical)
    tc = toolchain(root, receipt, sources, historical=historical)
    hashes, models = sources_and_packages(root, receipt, sources)
    paths, win_root = sessions(root, receipt, hashes, models)
    meaning = ("Windows D3D12 software raster semantics; no hardware/performance claim"
               if receipt["adapter"]["adapter_is_software"] else
               "Observed Windows D3D12 hardware adapter; no performance claim")
    equal(receipt["adapter_meaning"], meaning, "unsupported adapter claim")
    equal(receipt["diagnostics"], witness.verify(root / "diagnostics/manifest.json",
          {name: paths["control-" + name, 0] for name in witness.NAMES}), "Bunt diagnostic witness differs")
    equal(receipt["lighting"], lighting.verify({name: paths["lighting-" + name, 0] for name, _ in lighting.CASES}),
          "Bunt lighting witness differs")
    spatial_pixels(root, receipt, paths)
    source_roles(root, receipt, tc, win_root)
    return {"class": "historical-control-only" if historical else "stock-bunt-replayed",
            "revision": receipt["revision"], "tree": receipt["tree"], "reader_sha256": receipt["reader"]["sha256"],
            "dxc_sha256": tc["files"]["dxc.exe"]["sha256"], "adapter": receipt["adapter"],
            "receipt_sha256": digest(read(root / "receipt.json")), "frames": 30, "sessions": 19}


def verify(root, receipt):
    return _verify(root, receipt, historical=False)


def verify_historical_control(root, receipt):
    """Fixed #209 regression fixture; cannot authorize the normal verifier."""
    need((receipt.get("revision"), receipt.get("tree")) == CONTROL and
         digest(read(Path(root) / "receipt.json")) == CONTROL_RECEIPT_SHA, "unknown historical control")
    return _verify(root, receipt, historical=True)
