"""Offline replay of extracted stock start004 evidence, not provider authorization.

Only the separately authenticated Windows job can attest that its pinned tools,
adapter, child process and fences actually ran. This receiver reruns every
available data comparator without launching a renderer or a compiler.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
import math
from pathlib import Path, PureWindowsPath
import tempfile

from tools.ci import start004_small_contract as small

stock = small.stock
capture = stock.capture
journal = capture.wait_observation
require = small.require
closed = small.closed
SOURCES = ("legacy-color", "direct", "disabled", "neutral", "neutral-edited",
           "linked", "legacy-color-linked", "actual-color", "actual-color-linked")
RECEIPT_FIELDS = {
    "actual_color", "adapter", "cleanup_seconds", "comparisons", "current_source_sha256",
    "dxc_sha256", "elapsed_work_seconds", "eligibility", "format", "frame_budget",
    "frames_captured", "frames_submitted", "independent_selected_x_q16", "negative_controls",
    "offline_frame_wait_ms", "package_sha256", "phase", "reader_sha256", "revision",
    "sessions", "shared_raster_status", "shared_reader_receipt_sha256", "source_authorities",
    "source_sha256", "status", "tree", "unchanged_source_roles", "windows_output_roles",
    "windows_roles", "windows_spatial_roles", "work_seconds",
}
NONRAW = 2 << 20


def same(actual, expected, problem):
    require(journal.event_bytes(actual) == journal.event_bytes(expected), problem)


def read(path, bound=NONRAW):
    return small.read_exact(path, bound)


def windows_text(actual, expected):
    return actual == expected or actual == expected.replace(b"\n", b"\r\n")


def name_path(value, expected):
    """Match stock Windows receipt text to one already-derived POSIX member."""
    require(type(value) is str and value in (expected, expected.replace("/", "\\")),
            "capture receipt member differs from known role/tick")


def raw_extents():
    inventory = {}
    for role, ticks in stock.ROLES.items():
        w, h = stock.SMALL if role.startswith("neutral") else stock.FHD
        for ordinal, tick in enumerate(ticks):
            leaf = "first-linked.rgba32f" if (role, ordinal) == ("linked", 0) else f"tick_{tick}.rgba32f"
            inventory[role, ordinal] = (f"{role}/{leaf}", w, h)
    return inventory


def _regular_members(folder):
    require(folder.is_dir() and not folder.is_symlink() and folder.resolve() == folder,
            "unconfined reconstructed source folder")
    members = {}
    for path in folder.iterdir():
        members[path.name] = read(path)
    return members


def _sources_and_packages(root, receipt):
    originals = stock.authenticated_sources()
    current = stock.current_sources(originals)
    actual = stock.parse(current[stock.STOCK], stock.ROOT / "samples/candytron" / stock.STOCK)
    legacy = stock.parse(stock.legacy_source(), stock.LEGACY_REFERENCE)
    same(receipt["source_authorities"],
         dict(historical_commit=stock.SOURCE_COMMIT, historical_tree=stock.SOURCE_TREE,
              historical_sdf_sha256=stock.sha(originals[stock.STOCK]),
              legacy_v2_sha256=stock.LEGACY_CHILD_SHA256, small_v3_sha256=stock.LIVE_REFERENCE_SHA256,
              current_v3_sha256=stock.LIVE_CHILD_SHA256), "historical authority mismatch")
    same(receipt["current_source_sha256"], {name: stock.sha(raw) for name, raw in current.items()},
         "current source hash inventory mismatch")
    selected = stock.check_source(actual, originals)
    same(stock.check_source(legacy, originals), selected, "legacy clock differs from live source")
    same(receipt["independent_selected_x_q16"], selected, "independent source aperture differs")

    white = stock.white_scene(legacy)
    stock.check_white_scene(legacy, white)
    disabled = deepcopy(white)
    del disabled.nodes["text_material"].params[stock.projection.FIELD]
    neutral, edited = stock.neutral_documents()
    documents = dict(zip(SOURCES[:5], (legacy, white, disabled, neutral, edited), strict=True))
    source = root / "source"
    require(source.is_dir() and source.resolve() == source, "unconfined staged source tree")
    link_docs = {"linked": white, "legacy-color-linked": legacy}
    expected_top = {f"{role}.nwgraph" for role in (*documents, "actual-color")} | {
        "linked", "legacy-color-linked", "actual-color-linked"}
    require({p.name for p in source.iterdir()} == expected_top, "source top-level inventory differs")
    inputs = {}
    for role, doc in documents.items():
        path = source / f"{role}.nwgraph"
        expected = stock.compiler.emit_semantic_graph_text(doc).encode()
        raw = read(path)
        require(windows_text(raw, expected), "staged direct source differs: " + role)
        inputs[role] = raw
    inputs["actual-color"] = read(source / "actual-color.nwgraph")
    require(inputs["actual-color"] == current[stock.STOCK], "staged live direct source differs")
    with tempfile.TemporaryDirectory(prefix="start004-replay-") as work:
        for role, doc in link_docs.items():
            wanted = stock.stage(Path(work) / role, originals, doc)
            files = _regular_members(source / role)
            require(files == _regular_members(wanted.parent), "staged linked sources differ: " + role)
            inputs[role] = files[stock.MASTER]
    files = _regular_members(source / "actual-color-linked")
    require(files == current, "staged live linked sources differ")
    inputs["actual-color-linked"] = files[stock.MASTER]
    same(receipt["source_sha256"], {role: stock.sha(raw) for role, raw in inputs.items()},
         "staged source receipt hashes differ")

    require({p.name for p in root.glob("*.nwp")} == {f"{role}.nwp" for role in SOURCES},
            "ordinary package inventory differs")
    package_bytes = {role: read(root / f"{role}.nwp") for role in SOURCES}
    same(receipt["package_sha256"], {role: stock.sha(raw) for role, raw in package_bytes.items()},
         "ordinary package receipt hashes differ")
    models = {role: stock.nwp.decode_package(raw, allow_dev=False) for role, raw in package_bytes.items()}
    for before, after, entry in (("legacy-color", "direct", "RasterOutputCS"),
                                  ("direct", "disabled", "RasterVS"),
                                  ("neutral", "neutral-edited", "RasterVS"),
                                  ("legacy-color-linked", "linked", "RasterOutputCS")):
        stock.only_changed_role(models[before], models[after], entry, compiled=True)
    leaves = {role: stock.direct_model(doc, models[role])
              for role, doc in (documents | {"actual-color": actual}).items()}
    shaders = {role: tuple(row.generated for row in leaf.shaders) for role, leaf in leaves.items()}
    ids = {"direct": stock.binding(leaves["direct"].roots, leaves["direct"].initialization,
                                   leaves["direct"].frame_body, shaders["direct"])}
    stems, inventories = {}, {}
    for role, doc in (link_docs | {"actual-color-linked": actual}).items():
        definition = source / role / stock.MASTER
        shaders[role], ids[role], stems[role], inventories[role] = stock.linked_model(
            stock.compiler.load_graph(definition), doc, originals, models[role], current=role == "actual-color-linked")
    require(ids["linked"] == ids["legacy-color-linked"] == ids["actual-color-linked"],
            "same material modes selected different linked slots")
    changed = [(a, b) for a, b in zip(shaders["legacy-color-linked"], shaders["linked"], strict=True) if a != b]
    require(len(changed) == 1 and changed[0][0].entry_point == "RasterOutputCS" and
            replace(changed[0][1], hlsl=changed[0][0].hlsl) == changed[0][0],
            "linked source changed more than its selected output shader")
    for role in ("direct", "actual-color"):
        stems[role] = {i: f"raster-{i}" for i in range(1, len(models[role].shaders) + 1)}
    return originals, legacy, models, shaders, ids, stems, inventories


def _bind_dxc_commands(root, dxc_executable, windows_output):
    """Bind retained command tools and full dump operands to their Windows owner."""
    from tools.ci.start004_full_bunt import safe_windows

    trusted = safe_windows(dxc_executable, "dxc.exe")
    output = safe_windows(windows_output)
    role_folders = {"direct-role-26", "direct-role-27", "linked-role-54", "linked-role-55",
                    *(f"actual-color-spatial-role-{slot}" for slot in range(28, 35)),
                    *(f"actual-color-linked-spatial-role-{slot}" for slot in range(56, 63)),
                    *(f"{role}-output-role-{slot}{suffix}"
                      for role, slot in (("legacy-color", 28), ("legacy-color-linked", 56))
                      for suffix in ("", "/tree-reference"))}
    mutations = {"negative-clock", "negative-whole-period"}
    expected = {f"{role}-compile.log": 6 for role in SOURCES}
    expected.update({f"{folder}/compile.log": 0 for folder in role_folders | mutations})
    expected.update({f"{folder}/dump.txt": 0 for folder in role_folders})
    found = {path.relative_to(root).as_posix() for path in root.rglob("*")
             if path.name in ("compile.log", "dump.txt") or path.name.endswith("-compile.log")}
    require(found == set(expected), "Windows compiler/dump command inventory differs")
    for filename, executable_index in expected.items():
        lines = read(root / filename).splitlines()
        require(bool(lines), "missing Windows compiler/dump command header")
        cmd = journal._json(lines[0])
        require(type(cmd) is list and executable_index < len(cmd), "invalid Windows compiler/dump command header")
        if executable_index:
            role = filename.removesuffix("-compile.log")
            source_tail = ("source", role, stock.MASTER) if role.endswith("linked") else (
                "source", role + ".nwgraph")
            require(len(cmd) == 11 and cmd[2] == "compile-package" and
                    cmd[5:6] == ["--dxc"] and cmd[7] == "--report" and cmd[9] == "--cache-dir" and
                    safe_windows(cmd[1]).parts[-2:] == ("tools", "nodewerkc.py") and
                    safe_windows(cmd[3]).parts[-len(source_tail):] == source_tail and
                    safe_windows(cmd[4]).name == role + ".nwp" and
                    safe_windows(cmd[8]).name == role + "-compile.json" and
                    safe_windows(cmd[10]).name == "shader-cache",
                    "ordinary package command differs from its fixed stock role")
        # Case folding is normal for Windows path identity; no traversal,
        # slash/UNC, relative, or ADS aliases pass safe_windows.
        require(safe_windows(cmd[executable_index], "dxc.exe") == trusted,
                "start004 DXC executable differs from independently verified Bunt toolchain")
        if filename.endswith("/dump.txt"):
            relative = filename.removesuffix("/dump.txt").split("/")
            expected_operand = output.joinpath(*relative, "actual.dxil")
            require(len(cmd) == 3 and cmd[1] == "-dumpbin" and
                    safe_windows(cmd[2], "actual.dxil") == expected_operand,
                    "start004 dump operand is outside its authenticated exact Windows role path")


def _shader_bytes(folder, shader, stem, *, expected=None):
    from raster_shader_verify import layout

    require(windows_text(read(folder / (stem + ".hlsl")), shader.hlsl.encode()),
            "replayed Windows shader source differs from independently lowered role")
    blob = read(folder / (stem + ".dxil"))
    layout(blob, shader.target)
    if expected is not None:
        stock.require_role_bytes(expected, blob)
    raw = read(folder / "compile.log").splitlines()
    require(bool(raw), "missing Windows shader compile attestation")
    command = journal._json(raw[0])
    require(type(command) is list and len(command) == 13 and type(command[0]) is str and
            PureWindowsPath(command[0]).name.lower() == "dxc.exe", "invalid Windows DXC command")
    same(command[1:], ["-T", shader.target, "-E", shader.entry_point, "-HV", "2021", "-O2",
                        "-Qstrip_reflect", "-Qstrip_debug", "-Fo", stem + ".dxil", stem + ".hlsl"],
         "Windows replay command does not bind source/target")
    return blob


def _verified_ir(folder, shader, blob):
    from raster_shader_verify import layout, program

    stock.require_role_bytes(blob, read(folder / "actual.dxil"))
    _, digest = layout(blob, shader.target)
    lines = read(folder / "dump.txt").replace(b"\r\n", b"\n").split(b"\n", 1)
    require(len(lines) == 2, "missing Windows DXC dump attestation")
    command = journal._json(lines[0])
    require(type(command) is list and len(command) == 3 and type(command[0]) is str and
            command[1] == "-dumpbin" and PureWindowsPath(command[0]).name.lower() == "dxc.exe" and
            type(command[2]) is str and PureWindowsPath(command[2]).parts[-2:] ==
            (folder.name, "actual.dxil"), "Windows dump command is not for the replayed role")
    return program(lines[1], "windows", digest, entry=shader.entry_point, target=shader.target,
                   group=shader.thread_group, family=shader.family)


def _windows_role(folder, shader, stem, blob):
    _shader_bytes(folder, shader, stem, expected=blob)
    ir = _verified_ir(folder, shader, blob)
    return dict(hlsl_sha256=shader.hlsl_sha256, windows_dxil_sha256=stock.sha(blob),
                checked_ir_sha256=stock.sha(ir), entry=shader.entry_point, target=shader.target)


def _output_roles(root, receipt, legacy, models, shaders):
    from film_screen_layers_hlsl import shader_source

    measured = receipt["windows_output_roles"]
    require(closed(measured, ("legacy-color", "legacy-color-linked")), "output role inventory differs")
    scene = stock.raster.read(legacy)
    layer, = scene.layers
    width, height = scene.viewport[-2:]
    compact_src = shader_source(scene.layers, width, height, raster_step_tables=True)
    tree_src = shader_source(scene.layers, width, height)
    for role, slot in (("legacy-color", 28), ("legacy-color-linked", 56)):
        shader = shaders[role][slot - 1]
        record = models[role].shaders[slot - 1]
        folder = root / f"{role}-output-role-{slot}"
        require(shader.entry_point == record.entry_point == "RasterOutputCS" and
                record.shader_id == slot and shader.target == record.target == "cs_6_0" and
                shader.thread_group == (8, 8, 1) and compact_src != tree_src and
                shader.hlsl.count(compact_src) == 1, "output role selection does not bind authored indexed layer")
        baseline = replace(shader, hlsl=shader.hlsl.replace(compact_src, tree_src, 1))
        row = measured[role]
        require(closed(row, ("shader_id", "entry_point", "target", "compact", "tree_reference")),
                "unclosed measured output role")
        same({key: row[key] for key in ("shader_id", "entry_point", "target")},
             dict(shader_id=slot, entry_point="RasterOutputCS", target="cs_6_0"), "output role identity differs")
        for field, where, source, stem, expected, aperture in (
            ("compact", folder, shader, "compact", record.blob, layer),
            ("tree_reference", folder / "tree-reference", baseline, "tree", None, None),
        ):
            blob = _shader_bytes(where, source, stem, expected=expected)
            ir = _verified_ir(where, source, blob)
            timing = row[field].get("dxc_compile_wall_ms")
            require(type(timing) in (float, int) and math.isfinite(timing) and
                    0 <= timing <= stock.WORK_SECONDS * 1000, "invalid Windows-only compiler duration")
            expected_row = dict(stock.output_ir(ir, aperture), dxc_compile_wall_ms=timing,
                                hlsl_sha256=source.hlsl_sha256, windows_dxil_sha256=stock.sha(blob),
                                checked_ir_sha256=stock.sha(ir), dxil_bytes=len(blob))
            same(row[field], expected_row, "Windows output IR metrics or identity differ")


def _role_replays(root, receipt, originals, legacy, models, shaders, ids, stems, inventories):
    _output_roles(root, receipt, legacy, models, shaders)
    controls, mutations = stock.source_role_negatives(legacy, originals, shaders["direct"][ids["direct"][0] - 1].hlsl)
    roles = []
    for role in ("direct", "linked"):
        for slot in ids[role]:
            result = _windows_role(root / f"{role}-role-{slot}", shaders[role][slot - 1], stems[role][slot],
                                   models[role].shaders[slot - 1].blob)
            roles.append(dict(role=role, shader_id=slot, **result))
    same(receipt["windows_roles"], roles, "replayed material role ledger differs")
    tracked = models["direct"].shaders[ids["direct"][0] - 1].blob
    for control, (name, shader) in zip(controls, mutations, strict=True):
        mutated = _shader_bytes(root / f"negative-{name}", shader, stems["direct"][ids["direct"][0]])
        stock.reject_role_mutation(tracked, mutated)
        control.update(windows_dxil_sha256=stock.sha(mutated), compiled_role_rejected=True)
    static_id = next(i for i, shader in enumerate(shaders["direct"], 1)
                     if shader.entry_point == "RasterVS" and "ProjectionTranslationX" not in shader.hlsl)
    static = models["direct"].shaders[static_id - 1].blob
    stock.reject_role_mutation(tracked, static)
    controls.append(dict(mutation="source-role", rejected=True, actual_sha256=stock.sha(static),
                         expected_sha256=stock.sha(tracked)))
    spatial, correspondence = [], {}
    for before, role, count, vs, static in (("legacy-color", "actual-color", 27, 26, 24),
                                            ("legacy-color-linked", "actual-color-linked", 104, 54, 52)):
        model = models[role]
        slots = stock.spatial_roles(model, inventories.get(role))

        def compare_common(candidate):
            return stock.unchanged_source_roles(shaders[before], shaders[role], models[before],
                                                candidate, slots, count)

        common = compare_common(model)
        correspondence[role] = dict(reference=before, compared_roles=len(common), new_role_slots=list(slots))
        controls.append(dict(mutation="current-unchanged-source-role", role=role,
                             **stock.reject_compiled_donor(model, vs, static, compare_common)))
        for slot in slots:
            stem = stems[role][slot]
            result = _windows_role(root / f"{role}-spatial-role-{slot}", shaders[role][slot - 1], stem,
                                   model.shaders[slot - 1].blob)
            spatial.append(dict(role=role, shader_id=slot, stem=stem, **result))
        target, donor = slots[1:3]
        left, right = model.shaders[target - 1], model.shaders[donor - 1]
        require(replace(right, shader_id=left.shader_id, blob=left.blob) == left,
                "wrong-tap donor does not preserve source role metadata")
        controls.append(dict(mutation="current-wrong-tap", role=role,
                             **stock.reject_compiled_donor(model, target, donor, lambda candidate:
                                 stock.require_role_bytes(left.blob, candidate.shaders[target - 1].blob))))
    same(receipt["unchanged_source_roles"], correspondence, "live source correspondence ledger differs")
    same(receipt["windows_spatial_roles"], spatial, "replayed Windows spatial ledger differs")
    return controls


def _wait_pairs(raw):
    """Parse every numeric observation in order; an earlier failure cannot vanish."""
    require(not raw or raw.endswith(b"\n"), "incomplete Windows fence diagnostic")
    pending, pairs = None, []
    for line in raw.splitlines():
        require(len(line) <= journal.MAX_LINE, "oversized Windows fence diagnostic")
        require(not line.startswith((b"NW_NATIVE_DEVICE_REMOVAL=", journal.TRUNCATED)),
                "device removal or truncated Windows fence diagnostic")
        if not line.startswith(b"NW_NATIVE_FENCE"):
            continue
        begin = line.startswith(journal.BEGIN.encode("ascii"))
        row = journal.parse_record(line.decode("ascii"), begin=begin)
        require(row is not None, "malformed Windows fence diagnostic")
        if begin:
            require(pending is None, "nested Windows fence wait")
            pending = row
            continue
        require(pending is not None and
                all(row[key] == pending[key] for key in ("stage", "target", "timeout_ms")),
                "Windows fence wait return differs from its start")
        pairs.append((pending, row))
        pending = None
    require(pending is None, "unreturned Windows fence wait")
    return pairs


def _check_successful_wait(begin, result):
    u64max, hresult_failure = (1 << 64) - 1, 1 << 31
    require(result["exit"] == 0 and result["timeout_ms"] == stock.FENCE_MS and
            0 <= result["reason"] < hresult_failure and
            result["pre_known"] == result["post_known"] == 1 and
            0 < result["target"] < u64max and
            result["pre"] < u64max and max(result["pre"], result["target"]) <= result["post"] < u64max,
            "Windows fence attestation failed or reports device removal")
    needs_wait = int(result["pre"] < result["target"])
    require(result["event_called"] == result["wait_called"] == needs_wait and
            0 <= result["event_hr"] < hresult_failure and (needs_wait or result["event_hr"] == 0) and
            result["wait"] == result["wait_error"] == 0,
            "Windows fence registration or return contradicts stock successful retirement")
    require(begin["qpc_known"] == begin["frequency_known"] == 1 and
            0 < begin["qpc_frequency"] == result["qpc_frequency"] and
            0 < begin["qpc"] == result["qpc_before"] <= result["qpc_after"] < (1 << 63),
            "inconsistent Windows fence QPC observations")


def _check_fence_windows(stderr, offsets):
    """Bind exactly one successful frame wait to each submit; parse shutdown separately."""
    require(bool(offsets) and not _wait_pairs(stderr[:offsets[0]]),
            "Windows fence wait appeared before the first render")
    previous, frequency = 0, None
    for ordinal, (start, stop) in enumerate(zip(offsets, (*offsets[1:], len(stderr)), strict=True)):
        pairs = _wait_pairs(stderr[start:stop])
        frame = [pair for pair in pairs if pair[0]["stage"] == "frame_wait"]
        cleanup = pairs[1:]
        require(len(frame) == 1 and pairs[0] == frame[0] and
                (ordinal == len(offsets) - 1 or not cleanup),
                "expected exactly one Windows frame fence pair per render")
        # A stock shutdown/release may wait multiple live frame slots. These
        # records must follow the final frame and cannot substitute for it.
        order = ["shutdown_wait", "release_platform_wait"]
        stages = [order.index(begin["stage"]) for begin, _ in cleanup]
        require(stages == sorted(stages), "Windows shutdown/release wait order differs")
        for begin, result in pairs:
            _check_successful_wait(begin, result)
            require(begin["qpc"] >= previous and frequency in (None, begin["qpc_frequency"]),
                    "Windows fence QPC differs across session records")
            previous, frequency = result["qpc_after"], begin["qpc_frequency"]


def _journal(root, role, ticks, package):
    folder = root / role
    commands = read(folder / "commands.jsonl", journal.COMMAND_BYTES)
    stderr = read(folder / "stderr.log", journal.STDERR_BYTES)
    pending, acks, submitted = journal._command_state(commands, {role: ticks}, package, len(stderr))
    entries = [journal._json(line) for line in commands.splitlines()]
    require(len(entries) == 2 * len(ticks) + 2 and pending is None and acks == list(ticks)
            and submitted == len(ticks), "stock command journal is not a complete session")
    same(entries[-1], {"event": "quit", "kind": "normal"}, "session did not issue exactly one normal quit")
    _check_fence_windows(stderr, tuple(row["stderr_start"] for row in entries[1:-1:2]))


def _frames(root, receipt, controls):
    inventory = raw_extents()
    require(set(p.relative_to(root).as_posix() for p in root.rglob("*.rgba32f")) ==
            {path for path, _, _ in inventory.values()}, "raw capture path inventory differs")
    sessions = receipt["sessions"]
    require(type(sessions) is list and len(sessions) == len(stock.ROLES), "stock session inventory differs")
    paths, bodies, comparisons = {}, {}, []
    for (role, ticks), session in zip(stock.ROLES.items(), sessions, strict=True):
        require(closed(session, ("captures", "elapsed_ms", "events", "package_sha256", "stats"))
                and type(session["elapsed_ms"]) is int and
                0 <= session["elapsed_ms"] <= stock.WORK_SECONDS * 1000, "missing or incomplete stock session")
        package = receipt["package_sha256"][role]
        same(session["package_sha256"], package, "session package differs from ordinary package")
        events = session["events"]
        require(type(events) is list and len(events) == len(ticks) + 2, "stock stdout session length differs")
        same(capture.adapter_identity(events[0], package), receipt["adapter"], "session adapter identity changed")
        extent = stock.SMALL if role.startswith("neutral") else stock.FHD
        stats_path = root / role / "stats.json"
        journal._json(read(stats_path))  # strict bounded scan before stock semantic validation
        stats = capture.readback_stats(stats_path, receipt["adapter"], package, len(ticks),
                                      offline_frame_wait_ms=stock.FENCE_MS, extent=extent)
        same(session["stats"], stats, "stock stats evidence differs from session ledger")
        capture.reader_contract._events(events, {k: v for k, v in stats.items() if k != "offline_frame_wait_ms"},
                                        ticks, package, extent=extent)
        _journal(root, role, ticks, package)
        rows = session["captures"]
        require(type(rows) is list and len(rows) == len(ticks), "missing stock raw capture rows")
        for ordinal, (tick, row) in enumerate(zip(ticks, rows, strict=True)):
            filename, width, height = inventory[role, ordinal]
            require(type(row) is dict, "malformed raw capture row")
            name_path(row.get("path"), filename)
            path = root / filename
            body = capture.scan_frame(path, width=width, height=height)
            require(body["nonblack_pixels"] > 0, "stock capture is black")
            if role.startswith("neutral"):
                body.update(stock.neutral_pixels(path, role == "neutral-edited"))
            same(row, dict(body, path=row["path"], ordinal=ordinal, tick=tick), "capture claims differ from raw bytes")

            def compare(reference, equal, label):
                first = stock.compare_bytes(path, paths[reference], equal=equal, label=label)
                comparisons.append(dict(role=role, ordinal=ordinal, tick=tick, predicate=label, equal=equal,
                                        first_difference=first, bytes=body["bytes"],
                                        reference_sha256=bodies[reference]["sha256"]))

            if role in ("direct", "disabled"):
                if ordinal % 2:
                    label = f"{role} occurrence {ordinal // 2}"
                    compare((role, ordinal - 1), role == "disabled", label)
                    if role == "direct":
                        still = paths[role, ordinal - 1]
                        try:
                            stock.compare_bytes(still, still, equal=False, label=label)
                        except ValueError as exc:
                            require("missing material motion" in str(exc), "frozen Tick rejected for unrelated reason")
                        else:
                            raise ValueError("frozen Tick unexpectedly admitted")
                        controls.append(dict(mutation="frozen-Tick", occurrence=ordinal // 2, rejected=True))
                if role == "disabled":
                    compare(("direct", ordinal), False, "dynamic versus disabled")
            elif role == "linked":
                compare(("direct", ordinal if ordinal < 6 else 0), True, "direct versus linked")
                if ordinal == 6:
                    compare(("linked", 0), True, "backward repeat")
            elif role == "neutral-edited":
                compare(("neutral", 0), False, "neutral endpoint edit")
            elif role == "actual-color":
                compare(("direct", 0), False, "actual color versus white (v3/v2 cross-version sanity)")
            elif role == "actual-color-linked":
                compare(("actual-color", 0), True, "actual-color direct versus current linked")
            paths[role, ordinal], bodies[role, ordinal] = path, body
            if (role, ordinal) == ("direct", 0):
                same(receipt["eligibility"], dict(body, package_sha256=package,
                    observer="PackagePlayer.readbackPresentedOutput", stats=dict(stats, session_renders=1),
                    checked_before_next_render=True), "first frame eligibility differs from raw evidence")
    same(receipt["comparisons"], comparisons, "byte-derived comparison ledger differs")
    same(receipt["negative_controls"], controls, "source/role/Tick negative ledger differs")


def verify(root: Path, receipt: dict, *, dxc_executable: str, windows_output: str):
    """Raise for any mismatched evidence; return facts for separate attempt binding.

    The caller must bind the supplied *closed* receipt to the authorized job,
    exact source and same-host Bunt proof, and supply its independently verified
    DXC executable path. Successful offline replay alone is
    never evidence that a Windows attempt or a physical validation occurred.
    """
    require(root.is_absolute() and root.is_dir() and root == root.resolve(),
            "evidence root must be a resolved extracted directory")
    require(closed(receipt, RECEIPT_FIELDS), "unknown or incomplete stock receipt")
    identity = {"format": "nodewerk.start004-projection-native.v1", "status": "passed", "phase": "complete",
                "frame_budget": stock.FRAME_LIMIT, "frames_captured": stock.FRAME_LIMIT,
                "frames_submitted": stock.FRAME_LIMIT, "work_seconds": stock.WORK_SECONDS,
                "offline_frame_wait_ms": stock.FENCE_MS, "cleanup_seconds": 30, "shared_raster_status": "passed"}
    same({k: receipt[k] for k in identity}, identity, "stock proof failed, stopped, or changed configured limits")
    require(all(small.matches(small.SHA, receipt[k]) for k in ("revision", "tree")) and
            all(small.matches(small.HASH, receipt[k]) for k in ("reader_sha256", "dxc_sha256",
                                                              "shared_reader_receipt_sha256")),
            "invalid stock source/tool identities")
    elapsed = receipt["elapsed_work_seconds"]
    require(type(elapsed) in (float, int) and math.isfinite(elapsed) and
            0 <= elapsed <= stock.WORK_SECONDS, "stock work time exceeds its budget")
    same(receipt["actual_color"], dict(direct_tick=stock.DIRECT[0], linked_tick=stock.LINKED[0],
         rgb8=[248, 248, 249], rgb8_meaning="inherited late source multiplier after the v3 filter"),
         "current product color controls differ")
    _bind_dxc_commands(root, dxc_executable, windows_output)
    controls = _role_replays(root, receipt, *_sources_and_packages(root, receipt))
    _frames(root, receipt, controls)
    return dict(frames=stock.FRAME_LIMIT, sessions=len(stock.ROLES), packages=len(SOURCES),
                material_roles=4, output_roles=2, spatial_roles=14, negatives=10,
                comparison_rows=23, evidence="offline replay; Windows execution separately attested")
