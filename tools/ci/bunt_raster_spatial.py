"""Eight ordinary RGB-filter captures in the existing bounded Bunt owner."""
from copy import deepcopy
from dataclasses import replace
import hashlib
import json
import math
from pathlib import Path
import shutil
import struct
import sys
import time

import bunt_raster_spatial_reference as reference

FIXTURES = "fixtures/nw06/raster-spatial"
VARIANTS = ("neutral-off", "neutral-filter-a", "neutral-filter-b", "source-filter")
WIDTH, HEIGHT = 64, 48
NEUTRAL_RECT = (8, 0, 48, 48)
SOURCE_RECT = (0, 0, 64, 48)
NEUTRAL_LATE = (173, 211, 239)
SOURCE_LATE = {40000: (165, 165, 165), 87270: (248, 248, 249)}


def need(condition, reason):
    if not condition:
        raise ValueError("raster spatial: " + reason)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def read_capture(path, rect):
    raw = Path(path).read_bytes()
    need(len(raw) == WIDTH * HEIGHT * 16, "incomplete RGBA32F frame")
    rgba = tuple(struct.iter_unpack("<4f", raw))
    need(all(all(math.isfinite(value) and 0 <= value <= 1 for value in pixel) and pixel[3] == 1
             for pixel in rgba), "nonfinite, out-of-range or nonopaque output")
    x0, y0, width, height = rect
    need(all(pixel[:3] == (0., 0., 0.) for index, pixel in enumerate(rgba)
             if not (x0 <= index % WIDTH < x0 + width and y0 <= index // WIDTH < y0 + height)),
         "letterbox bars differ from exact opaque black")
    content = reference.Image(width, height, tuple(rgba[y*WIDTH+x][:3]
                              for y in range(y0, y0+height) for x in range(x0, x0+width)))
    need(any(any(rgb) for rgb in content.pixels), "ordinary content is black")
    return content


def input_codes(path, rect, late):
    return reference.recover(read_capture(path, rect), late)


def check_output(path, rect, base, recipe, late):
    codes, _ = reference.render(base, recipe)
    actual = read_capture(path, rect)
    result = reference.compare(actual, reference.values(codes, late), late)
    need(result["pixels_outside_value_tolerance"] == 0, "RGB differs from exact independent reference")
    need(result["lattice"]["failed_pixels"] == 0, "output omitted a nearest-half-up RGB8 combine store")
    return {**result, "expected_rgb8_sha256": reference.code_hash(codes), "capture_sha256": sha(Path(path).read_bytes())}


def neutral_recipes(folder):
    neutral = json.loads((folder / "neutral-recipe.json").read_bytes())
    edited = deepcopy(neutral)
    need(neutral["output_gain_code"] == 192, "neutral recipe changed")
    edited["output_gain_code"] = 128
    return neutral, edited


def recipes(folder):
    neutral, edited = neutral_recipes(folder)
    source = json.loads((folder / "source-recipe.json").read_bytes())
    return neutral, edited, source


def neutral_reload_init_counts(original, edited):
    """The frozen gain edit retains the ordinary v1 INIT dependency bank."""
    def dependencies(model):
        return (model.resources, model.parameters, model.root_signatures, model.initialization, model.frame,
                model.capability.profile_id, model.capability.requirements_digest)
    need(dependencies(original) == dependencies(edited), "neutral reload changed INIT/resource/schedule dependencies")
    dispatches = [row for row in edited.initialization if row.opcode == "init.dispatch"]
    need(len(dispatches) == 8, "neutral reload requires the frozen eight-dispatch INIT bank")
    before = {shader.shader_id: shader for shader in original.shaders}
    after = {shader.shader_id: shader for shader in edited.shaders}
    roots = {root.root_signature_id: root for root in edited.root_signatures}
    for row in dispatches:
        shader_id = row.operands[3].value
        shader = before.get(shader_id)
        need(shader is not None and shader == after.get(shader_id), "neutral reload changed an INIT shader")
        root = roots.get(shader.root_signature_id)
        need(root is not None and root.family == "compute.nw06.raster_init" and
             root.convention == "compute.nw06.raster_init.v1", "neutral reload requires unchanged v1 INIT roots")
    return (0, 8)


def compile_packages(repo, folder, closure, dxc, run, receipt, *, neutral_only=False):
    provenance_path = repo / FIXTURES / "provenance.json"
    provenance = json.loads(provenance_path.read_bytes())
    variants = VARIANTS[:3] if neutral_only else VARIANTS
    selected = ({name + ".nwgraph" for name in variants} | {"neutral-recipe.json"}
                if neutral_only else set(provenance["files"]))
    need(selected <= set(provenance["files"]), "missing frozen spatial source")
    for name, row in provenance["files"].items():
        if name not in selected:
            continue
        original = repo / FIXTURES / name
        need(sha(original.read_bytes()) == row["sha256"] == closure[FIXTURES + "/" + name],
             "frozen source/numerical member changed: " + name)
        shutil.copyfile(original, folder / name)
    shutil.copyfile(repo / FIXTURES / "provenance.json", folder / "spatial-provenance.json")
    paths = {}
    receipt["spatial_sources"] = []
    for name in variants:
        source, package = folder / (name + ".nwgraph"), folder / (name + ".nwp")
        started = time.monotonic()
        run([sys.executable, repo / "tools/nodewerkc.py", "compile-package", source, package,
             "--dxc", dxc, "--report", folder / (name + "-compile.json")],
            cwd=repo, log=folder / (name + "-compile.log"))
        receipt["spatial_sources"].append({"name": name, "source": FIXTURES + "/" + source.name,
            "file": source.name, "sha256": sha(source.read_bytes()),
            "compile_seconds": round(time.monotonic() - started, 6)})
        paths[name] = package
    return paths


def observe_neutral(reader, packages, folder, receipt, deadline, capture, result, readbacks, *, frame_budget=30):
    """Four independent scalar-checked frames in three neutral sessions."""
    import nwp_package as nwp

    neutral_recipe, edited_recipe = neutral_recipes(folder)
    bases = {}
    initial_frames, initial_sessions = receipt["frames_captured"], len(receipt["sessions"])

    def frame_result(name, path, value):
        result["semantic_frames"][name] = {"file": Path(path).relative_to(folder).as_posix(), **value}

    def neutral_off(tick, path):
        need(tick == 0, "neutral off tick changed")
        bases["neutral"] = input_codes(path, NEUTRAL_RECT, NEUTRAL_LATE)
        frame_result("neutral-off", path, {"rgb8_sha256": reference.code_hash(bases["neutral"])})

    location = folder / "spatial-neutral-off"
    capture(reader, packages["neutral-off"], (0,), location, receipt, deadline,
            validation=True, frame_budget=frame_budget, on_frame=neutral_off)
    readbacks["neutral-off"] = location / "tick_0.rgba32f"

    counter = 0
    def hot_frame(tick, path):
        nonlocal counter
        need(tick == 0 and counter in (0, 1), "unexpected neutral hot sequence")
        key, recipe = ("neutral-a", neutral_recipe) if counter == 0 else ("neutral-b-hot", edited_recipe)
        frame_result(key, path, check_output(path, NEUTRAL_RECT, bases["neutral"], recipe, NEUTRAL_LATE))
        readbacks[key] = path
        if counter == 1:
            need(Path(readbacks["neutral-a"]).read_bytes() != Path(path).read_bytes(), "gain edit did not change output")
        counter += 1

    original_model = nwp.decode_package(packages["neutral-filter-a"].read_bytes())
    edited_model = nwp.decode_package(packages["neutral-filter-b"].read_bytes())
    expected_init_counts = neutral_reload_init_counts(original_model, edited_model)
    init_dispatches = sum(row.opcode == "init.dispatch" for row in edited_model.initialization)
    capture(reader, packages["neutral-filter-a"], (0, 0), folder / "spatial-neutral-hot", receipt, deadline,
            validation=True, frame_budget=frame_budget, reload_after_first=(packages["neutral-filter-b"], init_dispatches),
            reload_expected_init_counts=expected_init_counts,
            on_frame=hot_frame)

    def cold_frame(tick, path):
        need(tick == 0, "neutral cold tick changed")
        frame_result("neutral-b-cold", path,
                     check_output(path, NEUTRAL_RECT, bases["neutral"], edited_recipe, NEUTRAL_LATE))
        need(Path(path).read_bytes() == Path(readbacks["neutral-b-hot"]).read_bytes(), "hot/cold edited output differs")
        readbacks["neutral-b-cold"] = path

    capture(reader, packages["neutral-filter-b"], (0,), folder / "spatial-neutral-cold", receipt, deadline,
            validation=True, frame_budget=frame_budget, on_frame=cold_frame)

    need(counter == 2 and receipt["frames_captured"] - initial_frames == 4 and
         len(receipt["sessions"]) - initial_sessions == 3, "neutral capture/session count differs")
    result["hot_cold_bytes_equal"] = True
    return readbacks


def reject_stale_neutral_output(folder, readbacks):
    """A real A capture must not pass the independent B oracle."""
    _, edited = neutral_recipes(folder)
    base = input_codes(readbacks["neutral-off"], NEUTRAL_RECT, NEUTRAL_LATE)
    try:
        check_output(readbacks["neutral-a"], NEUTRAL_RECT, base, edited, NEUTRAL_LATE)
    except ValueError as exc:
        need("RGB differs from exact independent reference" in str(exc),
             "stale A negative failed for an unrelated reason")
    else:
        raise ValueError("raster spatial: stale A accepted as edited B")
    return {"stale_a_rejected_as_b": True}


def observe(reader, packages, source_off_package, source_off_87270, folder, receipt, deadline, capture):
    """Validate each output before submitting another frame; reuse the old helper."""
    _, _, source_recipe = recipes(folder)
    result = receipt["spatial"] = {"scope": "Eight additional ordinary 64x48 captures; no original-driver precision claim",
                                   "semantic_frames": {}, "status": "capturing"}
    readbacks = {"source-off-87270": source_off_87270}
    bases = {87270: input_codes(source_off_87270, SOURCE_RECT, SOURCE_LATE[87270])}
    initial_frames, initial_sessions = receipt["frames_captured"], len(receipt["sessions"])

    def frame_result(name, path, value):
        result["semantic_frames"][name] = {"file": Path(path).relative_to(folder).as_posix(), **value}

    observe_neutral(reader, packages, folder, receipt, deadline, capture, result, readbacks)

    # Acquire the second input first so the subsequent sequence can be checked
    # synchronously, including its middle frame, before another render command.
    def source_off(tick, path):
        need(tick == 40000, "source off tick changed")
        bases[tick] = input_codes(path, SOURCE_RECT, SOURCE_LATE[tick])
        readbacks["source-off-40000"] = path
        frame_result("source-off-40000", path, {"rgb8_sha256": reference.code_hash(bases[tick])})

    capture(reader, source_off_package, (40000,), folder / "spatial-source-off", receipt, deadline,
            validation=True, frame_budget=30, on_frame=source_off)
    branches = []
    for tick in (87270, 40000):
        _, trace = reference.render(bases[tick], source_recipe)
        branch, denominator = reference.sample(trace["grade"], WIDTH, HEIGHT)
        branches.append(branch)
    changed = sum(any(abs(a-b) > denominator for a, b in zip(left, right, strict=True))
                  for left, right in zip(branches[0].pixels, branches[1].pixels, strict=True))
    need(changed > 0, "source times do not distinguish the pre-late filtered branch beyond one code")
    result["pre_late_branch_changed_gt_one_code_pixels"] = changed

    sequence_index = 0
    snapshot = folder / "spatial-source-filter" / "first-87270.rgba32f"
    def source_frame(tick, path):
        nonlocal sequence_index
        need(sequence_index < 3 and tick == (87270, 40000, 87270)[sequence_index], "source tick sequence changed")
        frame_result("source-filter-" + str(sequence_index), path,
                     check_output(path, SOURCE_RECT, bases[tick], source_recipe, SOURCE_LATE[tick]))
        if sequence_index == 0:
            shutil.copyfile(path, snapshot)
            result["first_87270"] = {"file": snapshot.relative_to(folder).as_posix(),
                                      "sha256": sha(snapshot.read_bytes())}
        elif sequence_index == 2:
            need(snapshot.read_bytes() == Path(path).read_bytes(), "repeated 87270 output differs after the intervening frame")
        readbacks["source-filter-" + str(sequence_index)] = snapshot if sequence_index == 0 else path
        sequence_index += 1

    capture(reader, packages["source-filter"], (87270, 40000, 87270), folder / "spatial-source-filter",
            receipt, deadline, validation=True, frame_budget=30, on_frame=source_frame)
    need(receipt["frames_captured"] - initial_frames == 8 and len(receipt["sessions"]) - initial_sessions == 5,
         "additional capture/session count differs")
    result.update(status="captured", hot_cold_bytes_equal=True, repeated_87270_bytes_equal=True,
                  input_source_87270={"file": Path(source_off_87270).relative_to(folder).as_posix(),
                                      "sha256": sha(Path(source_off_87270).read_bytes())})
    return readbacks


def verify_mutants(folder, readbacks):
    neutral_recipe, _, source_recipe = recipes(folder)
    rows = {}
    for name, recipe, rect, late in (("neutral-off", neutral_recipe, NEUTRAL_RECT, NEUTRAL_LATE),
            ("source-off-87270", source_recipe, SOURCE_RECT, SOURCE_LATE[87270]),
            ("source-off-40000", source_recipe, SOURCE_RECT, SOURCE_LATE[40000])):
        rows[name] = reference.mutants(input_codes(readbacks[name], rect, late), recipe, late)
    for mutant in reference.MUTANTS:
        need(any(row[mutant]["pixels_outside_value_tolerance"] or row[mutant]["lattice"]["failed_pixels"]
                 for row in rows.values()), "actual input union did not reject mutant: " + mutant)
    return {"value_tolerance": reference.VALUE_TOLERANCE, "lattice_tolerance": reference.LATTICE_TOLERANCE,
            "actual_input_mutants": rows, "all_twelve_mutants_rejected": True}


def verify_sources(folder, dxc, run):
    """Replay every new source role and reject valid same-stage wrong donors."""
    import nw03_compiler as compiler
    import nw06_raster as raster
    import nwp_package as nwp
    import start004_projection_native as proof

    models, leaves, documents, checked = {}, {}, {}, []
    for name in VARIANTS:
        document = compiler.load_graph(folder / (name + ".nwgraph"))
        model = nwp.decode_package((folder / (name + ".nwp")).read_bytes())
        leaf = proof.direct_model(document, model)
        documents[name], models[name], leaves[name] = document, model, leaf
        if name == "neutral-off":
            continue
        for role, record in zip(leaf.shaders, model.shaders, strict=True):
            if role.generated.family == "compute.nw06.raster_spatial" or role.generated.entry_point == "RasterOutputCS":
                row = proof.windows_role(role.generated, record.blob, "raster-" + str(role.shader_id),
                         folder / f"replay-spatial-{name}-{role.shader_id}", dxc, run=run)
                checked.append({"source": name, "slot": role.shader_id, **row})
    a, b = models["neutral-filter-a"], models["neutral-filter-b"]
    before, after = leaves["neutral-filter-a"], leaves["neutral-filter-b"]
    neutral, edited, source = recipes(folder)
    need([json.loads(documents[name].nodes["render"].params["rgb_filter"][0]) for name in VARIANTS[1:]] ==
         [neutral, edited, source], "source-selected recipe differs from the frozen independent input")
    selected = max(i for i, role in enumerate(before.shaders) if role.generated.entry_point == "RasterSpatialTapCS")
    need([i for i, (left, right) in enumerate(zip(before.shaders, after.shaders, strict=True))
          if left.generated.hlsl != right.generated.hlsl] == [selected], "gain edit changed an unrelated source role")
    need([i for i, (left, right) in enumerate(zip(a.shaders, b.shaders, strict=True)) if left.blob != right.blob] == [selected],
         "gain edit changed an unrelated compiled role")
    need((a.resources, a.root_signatures, a.initialization, a.frame) ==
         (b.resources, b.root_signatures, b.initialization, b.frame), "gain edit changed resource/schedule ownership")

    donors = []
    first_tap = next(i for i, role in enumerate(before.shaders) if role.generated.entry_point == "RasterSpatialTapCS")
    role = before.shaders[first_tap].generated
    changed = deepcopy(documents["neutral-filter-a"])
    modified = deepcopy(neutral); modified["passes"][0]["offsets_q2"][0][0] += 1
    changed.nodes["render"].params["rgb_filter"] = [json.dumps(modified)]
    donors.append(("offset", first_tap, raster.lower_program(changed).shaders[first_tap].generated))
    ordinary = "first*4080u+(t2+t3)*91u+2040u"
    need(role.hlsl.count(ordinary) == 1, "first-pair donor mutation anchor changed")
    donors.append(("omit-pair-store", first_tap, replace(role, hlsl=role.hlsl.replace(ordinary, "(t0+t1+t2+t3)*91u+2040u"))))
    donors.append(("grade", selected, after.shaders[selected].generated))
    output_index = len(before.shaders) - 1
    role = before.shaders[output_index].generated
    late = "color=nwSLApply(color,pixel-uint2(8u,0u),min(Tick,4800u));"
    need(role.hlsl.count(late) == 1 and role.hlsl.count("uint3 base=SpatialCodes(color),codes;") == 1,
         "late-order donor mutation anchor changed")
    early = role.hlsl.replace(late, "").replace("uint3 base=SpatialCodes(color),codes;",
                                              late + "\n        uint3 base=SpatialCodes(color),codes;")
    donors.append(("late-before-combine", output_index, replace(role, hlsl=early)))
    rejected = []
    for name, index, generated in donors:
        blob = proof.compile_windows_source(generated, name, folder / ("spatial-donor-" + name), dxc, run=run)
        records = list(a.shaders); records[index] = replace(records[index], blob=blob)
        stale = nwp.decode_package(nwp.encode_package(replace(a, shaders=records)))
        proof.direct_model(documents["neutral-filter-a"], stale)
        try:
            proof.require_role_bytes(a.shaders[index].blob, stale.shaders[index].blob)
        except ValueError as exc:
            need("source-selected material role bytes differ" in str(exc), "donor failed for an unrelated reason")
        else:
            raise ValueError("raster spatial: valid stale role was accepted: " + name)
        rejected.append({"mutation": name, "slot": records[index].shader_id, "hlsl_sha256": generated.hlsl_sha256,
                         "dxil_sha256": sha(blob), "structural_package_admitted": True, "source_role_rejected": True})
    return {"ordinary_packages": len(VARIANTS), "windows_roles": checked, "valid_donors": rejected,
            "edited_role": a.shaders[selected].shader_id, "unchanged_geometry_lighting_and_schedule": True}
