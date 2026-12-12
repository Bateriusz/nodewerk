"""Portable controls for the existing-reader caller; these never prove drawing."""
from copy import deepcopy
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import re
import struct
import sys
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci")]
import channels15_native as native
import channels15_reference as reference
import nw03_compiler as compiler
import nw06_multipart as multipart
import nw06_raster as raster
import nwp_package as nwp

SPEC = json.loads((native.FIXTURES / "source-spec.json").read_bytes())
STATIC_SPEC = json.loads((native.FIXTURES / "static-lit-spec.json").read_bytes())


def native_workflow_steps():
    workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    job = workflow.split("\n  windows-native-proofs:\n", 1)[1].split("\n  generated-runtime:\n", 1)[0]
    def step(name):
        rows = [row for row in job.split("\n    - ") if f"\n      id: {name}\n" in row]
        assert len(rows) == 1
        return rows[0]
    return job, step("channels15_native"), step("channels15_native_evidence")


def workflow_if(step, plan, *, source="success", setup="success", cancelled=False, selected="", attempted=""):
    """Evaluate this step's actual bounded Boolean condition against a real plan."""
    expression = re.split(r"\n      [a-z][a-z-]*:", step.split("      if: >-\n", 1)[1], maxsplit=1)[0]
    expression = " ".join(expression.split()).removeprefix("${{").removesuffix("}}").strip()
    historical = """inputs.source != '' && !contains(toJSON(fromJSON(needs.plan.outputs.plan).jobs), '"windows-native-raster-base":') && """
    assert expression.startswith(historical)
    expression = expression.removeprefix(historical)
    for key, value in {
        "fromJSON(needs.plan.outputs.plan).groups.core": plan["groups"]["core"],
        "fromJSON(needs.plan.outputs.plan).release_samples.theta": bool(plan["release_samples"].get("theta")),
        "fromJSON(needs.plan.outputs.plan).paths": plan["paths"],
        "steps.planned_native_source.outcome": source,
        "steps.pinned_native_setup.outcome": setup,
        "steps.channels15_native.outputs.selected": selected,
        "steps.channels15_native.outputs.attempted": attempted,
    }.items():
        expression = expression.replace(key, repr(value))
    expression = expression.replace("!cancelled()", "not cancelled()").replace("&&", " and ").replace("||", " or ")
    return bool(eval(expression, {"__builtins__": {}},
                     {"contains": lambda paths, path: path in paths, "cancelled": lambda: cancelled, "always": lambda: True}))


def reference_frame(recipe, *, probe=False, matrix=None):
    """Synthetic comparator input from scalar source arithmetic, never a capture."""
    pixels = []
    for y in range(64):
        for x in range(64):
            if probe:
                row = SPEC["bitmap"]["native_level0_controls"][x // 16 + 4 * (y // 16)]
                color = reference.level0(recipe, (row["x"], row["y"]), matrix or SPEC["bitmap"]["q16_inverse"])
            else:
                color = reference.hard_pixel(recipe, x, y)
            pixels.append(struct.pack("<4f", *((channel >> 7) / 255 for channel in color)))
    return b"".join(pixels)


def edited_recipe():
    recipe = deepcopy(SPEC["neutral"]["recipe"])
    recipe["branches"][0]["rectangles"][0]["rgba8"] = SPEC["neutral"]["edited_first_rgba8"]
    return recipe


def structural_program(document, *, static=False, extent=(64, 64)):
    """Metadata/reconstruction fixture with synthetic containers, not DXC bytes."""
    from test_nw03_package_contract import make_dxil_container
    owner = native.retained if static else raster
    program = owner.lower_program(document, extent)
    rows = []
    for role in program.shaders:
        generated = role.generated
        blob = make_dxil_container(shader_type={"cs_6_0": 5, "vs_6_0": 1, "ps_6_0": 0}[generated.target])
        # Distinguish source-selected unit roles without pretending to execute
        # their bitcode. The production caller admits only real pinned DXIL.
        blob = blob[:4] + hashlib.sha256(generated.hlsl.encode()).digest()[:16] + blob[20:]
        rows.append(dict(shader_id=role.shader_id, entry_point=generated.entry_point, target=generated.target,
                         family=generated.family, hlsl_sha256=generated.hlsl_sha256, blob=blob,
                         measured_dxc_version=compiler.PINNED_DXC_VERSION + ".7"))
    digest = "sha256:v1:" + hashlib.sha256(compiler.emit_semantic_graph_text(document).encode()).hexdigest()
    model = owner.build_package(document, rows, extent, semantic_digest=digest, allow_test_payloads=False)
    raw = nwp.encode_package(model)
    report = dict(format="nw06-build-report", version=1,
                  source_graph=dict(semantic_digest=digest, canonical_semantic_digest=digest,
                                    semantic_digest_test_identity=False),
                  fixture={"shaders": [{key: value for key, value in row.items() if key != "blob"} |
                                       {"blob_sha256": native.sha(row["blob"])} for row in rows]},
                  package=dict(release=True, sha256=native.sha(raw)))
    return model, program, report


def test_frozen_neutral_and_probe_comparators_accept_independent_controls():
    before = reference_frame(SPEC["neutral"]["recipe"])
    edited = reference_frame(edited_recipe())
    assert native.check_neutral(before, SPEC)["base_rgba8"] == [16, 32, 48, 255]
    assert native.check_neutral(edited, SPEC, edited=True)["interior_rgba8"][0] == [96, 224, 32, 255]
    assert native.check_reload(before, edited, edited)["bytes_compared"] == 65536
    observed = native.check_probe(reference_frame(SPEC["bitmap"]["recipe"], probe=True), SPEC)
    assert len(observed) == 16 and observed[1]["rgba8"] == [73, 73, 73, 255]
    assert observed[14]["rgba8"] == [126, 126, 126, 255]


@pytest.mark.parametrize("control", ["all-white", "swap-rb", "stale-init"])
def test_valid_color_alternatives_fail_the_expected_predicate(control):
    recipe = deepcopy(SPEC["neutral"]["recipe"])
    if control == "all-white":
        for row in recipe["branches"][0]["rectangles"]:
            row["rgba8"] = [255] * 4
    elif control == "swap-rb":
        branch = recipe["branches"][0]
        for rgba in [branch["base_rgba8"], *(r["rgba8"] for r in branch["rectangles"])]:
            rgba[0], rgba[2] = rgba[2], rgba[0]
    multipart.image_recipe(recipe, "2.0.0")  # Each control is valid authored data.
    with pytest.raises(ValueError, match="color region 0 differs"):
        native.check_neutral(reference_frame(recipe), SPEC, edited=control == "stale-init")


@pytest.mark.parametrize("control", ["white-inner", "identity-affine"])
def test_valid_bwsquare_alternatives_fail_black_and_edge_controls(control):
    recipe = deepcopy(SPEC["bitmap"]["recipe"])
    matrix = None
    if control == "white-inner":
        for row in recipe["branches"][0]["rectangles"]:
            row["rgba8"] = [255] * 4
    else:
        recipe["transforms"] = [[0, 1, 1, .5, .5, 0]]
        matrix = (65536, 0, 0, 65536, 0, 0)
    multipart.image_recipe(recipe, "2.0.0")
    with pytest.raises(ValueError, match="level-0 texel 31,512 differs"):
        native.check_probe(reference_frame(recipe, probe=True, matrix=matrix), SPEC)


@pytest.mark.parametrize("value,lane", [(float("nan"), 0), (float("inf"), 1), (-.01, 2), (1.01, 0), (0., 3)])
def test_comparator_scans_every_channel_including_outside_control_regions(value, lane):
    raw = bytearray(reference_frame(SPEC["neutral"]["recipe"]))
    struct.pack_into("<f", raw, lane * 4, value)
    with pytest.raises(ValueError, match="nonfinite, out-of-range or nonopaque"):
        native.check_neutral(bytes(raw), SPEC)


def test_reload_requires_full_frame_bytes_beyond_matching_control_regions():
    before = reference_frame(SPEC["neutral"]["recipe"])
    edited = reference_frame(edited_recipe())
    altered = bytearray(edited)
    struct.pack_into("<I", altered, 0, struct.unpack_from("<I", altered)[0] + 1)
    native.check_neutral(bytes(altered), SPEC, edited=True)
    with pytest.raises(ValueError, match="in-place edited reload differs"):
        native.check_reload(before, bytes(altered), edited)
    with pytest.raises(ValueError, match="original presented image"):
        native.check_reload(before, before, before)
    with pytest.raises(ValueError, match="incomplete"):
        native.check_probe(edited[:-4], SPEC)


def test_ordinary_reconstruction_and_edit_bind_source_roles_and_exact_program():
    original_doc = compiler.load_graph(native.FIXTURES / "neutral-colors.nwgraph")
    edited_doc = compiler.load_graph(native.FIXTURES / "neutral-colors-edited.nwgraph")
    original, first, report = structural_program(original_doc)
    edited, second, _ = structural_program(edited_doc)
    assert native.check_source_package(original_doc, original, report) == first
    count = native.check_edit(original, edited, first, second)
    assert count == sum(op.opcode == "init.dispatch" for op in edited.initialization)
    with pytest.raises(ValueError, match="compiled role does not match"):
        native.check_source_package(edited_doc, original, report)
    stale = replace(edited, shaders=original.shaders)
    with pytest.raises(ValueError, match="actual work shader"):
        native.check_edit(original, stale, first, second)
    wrong = deepcopy(report); wrong["source_graph"]["semantic_digest_test_identity"] = True
    with pytest.raises(ValueError, match="native canonical identity"):
        native.check_source_package(original_doc, original, wrong)
    wrong = deepcopy(report); wrong["fixture"]["shaders"][0]["blob_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="report differs from package"):
        native.check_source_package(original_doc, original, wrong)


def test_final_probe_preserves_all_source_producers_and_image3_level_zero_binding():
    document = compiler.load_graph(native.FIXTURES / "bwsquare-producer-source.nwgraph")
    original, program, _ = structural_program(document)
    source = native.probe_source(SPEC)
    blob = original.shaders[-1].blob
    changed = blob[:4] + bytes(reversed(blob[4:20])) + blob[20:]
    result, delta = native.replace_output(original, program, changed, source)
    decoded = nwp.decode_package(nwp.encode_package(result), allow_dev=True)
    assert decoded.shaders[:-1] == original.shaders[:-1]
    assert replace(decoded.shaders[-1], blob=blob) == original.shaders[-1]
    for field in ("resources", "parameters", "root_signatures", "initialization", "frame"):
        assert getattr(decoded, field) == getattr(original, field)
    assert delta["diagnostic_only"] is True and delta["ordinary_package_sha256"] == native.sha(nwp.encode_package(original))
    assert delta["probe_hlsl_sha256"] == native.sha(source.encode())
    assert "Buffer<uint> Mask0:register(t1)" in source and "Mask0[texel.x+1024u*texel.y]" in source
    assert source.count("uint2(") == 16 and "Points[pixel.x/16u+4u*(pixel.y/16u)]" in source
    assert "Color.Load" not in source and "Glow" not in source and "lerp" not in source
    root = original.root_signatures[-1]
    assert next(b for b in root.bindings if b.name == "mask0").slot == 1
    assert any(op.opcode == "frame.set_descriptor_table" and tuple(a.value for a in op.operands) ==
               (2, "cbv_srv_uav", 38) for op in original.frame)
    assert next(r for r in original.resources if r.resource_id == 38).size_bytes == 5592404
    with pytest.raises(ValueError, match="did not replace"):
        native.replace_output(original, program, blob, source)


def test_probe_retains_exact_utf8_bytes_and_hash_under_windows_newline_translation(tmp_path, monkeypatch):
    document = compiler.load_graph(native.FIXTURES / "bwsquare-producer-source.nwgraph")
    original, program, _ = structural_program(document)
    source_bytes = native.probe_source(SPEC).encode("utf-8")
    blob = original.shaders[-1].blob
    changed = blob[:4] + bytes(reversed(blob[4:20])) + blob[20:]
    write_text = Path.write_text
    def windows_write_text(path, data, **options):
        options.setdefault("newline", "\r\n")
        return write_text(path, data, **options)
    # Emulate the execution platform even on a portable test host. A default
    # text write would alter the retained source while its receipt hashes LF.
    monkeypatch.setattr(Path, "write_text", windows_write_text)
    text_control = tmp_path / "newline-control.hlsl"
    text_control.write_text(source_bytes.decode("utf-8"), encoding="utf-8")
    assert text_control.read_bytes() == source_bytes.replace(b"\n", b"\r\n")
    assert native.sha(text_control.read_bytes()) != native.sha(source_bytes)
    def command(argv, *, cwd, log, timeout):
        assert argv[1:] == ["-T", "cs_6_0", "-E", "RasterOutputCS", "-HV", "2021", "-O2",
                           "-Qstrip_reflect", "-Qstrip_debug", "-Fo", "bwsquare-level0-probe.dxil",
                           "bwsquare-level0-probe.hlsl"]
        assert (cwd / argv[-1]).read_bytes() == source_bytes
        assert 0 < timeout <= 10
        (cwd / argv[-2]).write_bytes(changed)  # Structural protocol input, not a DXC invocation.
    monkeypatch.setattr(native.host, "command", command)
    path, delta = native.build_probe(original, program, SPEC, tmp_path, "unused-dxc",
                                     native.time.monotonic() + 10)
    saved = (tmp_path / "bwsquare-level0-probe.hlsl").read_bytes()
    assert saved == source_bytes and b"\r\n" not in saved
    assert delta["probe_hlsl_sha256"] == native.sha(saved)
    assert delta["probe_package_sha256"] == native.sha(path.read_bytes())


@pytest.mark.parametrize("failure", ["deadline", "compiler-with-cleanup-overrun"])
def test_shared_deadline_includes_preparation_and_preserves_original_failure(tmp_path, monkeypatch, failure):
    clock = [10.]
    monkeypatch.setattr(native.time, "monotonic", lambda: clock[0])
    previous = native.host._command_deadline
    def run(args, receipt, deadline):
        assert deadline == native.host._command_deadline == 350
        assert native.remaining(deadline) == 340
        receipt["phase"] = "ordinary compile and source reconstruction"
        clock[0] = 349
        assert native.remaining(deadline, 100) == 1
        clock[0] = 350 if failure == "deadline" else 371
        if failure == "deadline":
            native.remaining(deadline)
        raise ValueError("first compiler failure")
    monkeypatch.setattr(native, "run", run)
    folder = tmp_path / failure
    assert native.main(["--reader-receipt", str(tmp_path / "reader.json"), "--revision", "a" * 40,
                        "--dxc", str(tmp_path / "dxc.exe"), "--out", str(folder)]) == 1
    receipt = json.loads((folder / "receipt.json").read_bytes())
    reason = "shared work deadline exhausted" if failure == "deadline" else "first compiler failure"
    assert reason in receipt["reason"] and reason in receipt["first_failure"]["reason"]
    assert receipt["first_failure"]["phase"] == "ordinary compile and source reconstruction"
    assert receipt["frames_submitted"] == receipt["frames_captured"] == 0
    assert native.host._command_deadline == previous and receipt["status"] == "stopped"


@pytest.mark.parametrize("outcome", ["pass", "first-predicate", "cold-mismatch"])
def test_caller_runs_only_the_required_three_sessions_and_stops_before_next_capture(tmp_path, monkeypatch, outcome):
    before = reference_frame(SPEC["neutral"]["recipe"])
    edited = reference_frame(edited_recipe())
    probe_frame = reference_frame(SPEC["bitmap"]["recipe"], probe=True)
    receipt = {"sessions": [], "frames_submitted": 0, "frames_captured": 0}
    original, changed, probe = (tmp_path / name for name in ("original.nwp", "edited.nwp", "probe.nwp"))
    deadline = native.time.monotonic() + 10
    calls = []
    def capture(reader, package, ticks, folder, observed, shared_deadline, **options):
        assert observed is receipt and shared_deadline == deadline
        assert options["extent"] == (64, 64) and options["frame_budget"] == 13
        assert options["validation"] is True and options["observe_native_failure"] is True
        calls.append((package, ticks, options["reload_after_first"]))
        receipt["sessions"].append({"unit_protocol_only": True})
        folder.mkdir()
        for index, tick in enumerate(ticks):
            assert tick == 0
            data = (before if index == 0 else edited) if package == original else edited if package == changed else probe_frame
            if outcome == "first-predicate" and package == original and index == 0:
                data = edited
            if outcome == "cold-mismatch" and package == changed:
                altered = bytearray(data)
                struct.pack_into("<I", altered, 0, struct.unpack_from("<I", altered)[0] + 1)
                data = bytes(altered)
            path = folder / ("before-edit.rgba32f" if package == original and index == 0 else "tick_0.rgba32f")
            path.write_bytes(data)
            receipt["frames_submitted"] += 1
            receipt["frames_captured"] += 1
            options["on_frame"](tick, path)
    monkeypatch.setattr(native.host, "capture_session", capture)
    def run():
        native.observe(tmp_path / "reader.exe", original, changed, probe, 35, tmp_path, receipt, deadline, SPEC)
    if outcome == "pass":
        run()
        assert calls == [(original, (0, 0), (changed, 35)), (changed, (0,), None), (probe, (0,), None)]
        assert receipt["frames_captured"] == receipt["frames_submitted"] == 4
        assert len(receipt["semantic_controls"]) == 4 and receipt["edited_comparison"]["bytes_compared"] == 65536
    else:
        reason = "original color region" if outcome == "first-predicate" else "in-place edited reload differs"
        with pytest.raises(ValueError, match=reason):
            run()
        assert len(calls) == (1 if outcome == "first-predicate" else 2)
        assert receipt["frames_captured"] == receipt["frames_submitted"] == (1 if outcome == "first-predicate" else 3)
        assert (tmp_path / "source/before-edit.rgba32f").is_file() and not (tmp_path / "level0").exists()


def test_native_preflight_checks_real_plan_shape_and_exact_source_before_reader(tmp_path, monkeypatch):
    from test_ci_product_plan import legacy_plan as plan
    selected = plan(["tools/nw06_multipart.py"])
    assert isinstance(selected["release_samples"]["theta"], dict)
    monkeypatch.setattr(native.sys, "platform", "win32")
    monkeypatch.setattr(native.host, "git", lambda _, *args: "a" * 40 if args == ("rev-parse", "HEAD") else
                        "b" * 40 if args == ("rev-parse", "HEAD^{tree}") else "")
    def qualified(*args):
        raise ValueError("exact-source reader eligibility reached")
    monkeypatch.setattr(native, "eligible_reader", qualified)
    args = SimpleNamespace(revision="a" * 40, reader_receipt=tmp_path / "reader.json", dxc=tmp_path / "dxc.exe")
    receipt = {"run_id": "123", "run_attempt": "1"}
    for path in ("tools/nw06_multipart.py", *sorted(native.PROOF_INPUTS)):
        monkeypatch.setenv("PLAN", json.dumps(plan([path])))
        with pytest.raises(ValueError, match="exact-source reader eligibility reached"):
            native.run(args, receipt, native.time.monotonic() + 10)
    for changed in ({**selected, "tree": "c" * 40}, {**selected, "revision": "c" * 40},
                    {**selected, "release_samples": {}},
                    {**selected, "groups": {**selected["groups"], "core": False}},
                    {**selected, "jobs": {**selected["jobs"], "windows-native-proofs": False}}):
        monkeypatch.setenv("PLAN", json.dumps(changed))
        with pytest.raises(ValueError, match="checked plan does not select"):
            native.run(args, receipt, native.time.monotonic() + 10)
    monkeypatch.setenv("PLAN", json.dumps(selected))
    with pytest.raises(ValueError, match="run/attempt identity"):
        native.run(args, {"run_id": "123", "run_attempt": None}, native.time.monotonic() + 10)


def test_workflow_and_caller_select_exact_fixture_shared_and_mixed_plans():
    from test_ci_product_plan import legacy_plan as plan, pp
    _, observe, _ = native_workflow_steps()
    fixtures = {"fixtures/graphs/channels15/" + name for name in (
        "neutral-colors.nwgraph", "neutral-colors-edited.nwgraph", "bwsquare-producer-source.nwgraph",
        "legacy-route-control.nwgraph", "source-spec.json", "neutral-static-lit.nwgraph",
        "neutral-static-lit-edited.nwgraph", "bwsquare-static-source.nwgraph", "static-lit-spec.json",
        "neutral-motion-lit.nwgraph", "bwsquare-motion-source.nwgraph", "motion-lit-spec.json",
        "neutral-two-point.nwgraph", "neutral-two-point-edited.nwgraph", "bwsquare-two-point-source.nwgraph", "two-light-spec.json")}
    assert native.PROOF_INPUTS == fixtures
    cases = [([path], True, False, True, True) for path in sorted(fixtures)] + [
        (["tools/nw06_multipart.py"], True, True, True, True),
        (["tools/ci/channels15_native.py"], True, True, True, True),
        (["tools/nw06_multipart.py", *sorted(fixtures)], True, True, True, True),
        (["fixtures/graphs/valid_cache.nwgraph"], True, False, True, False),
        (["docs/nw06-colored-channels15.md"], False, False, False, False),
        (["samples/theta/README.md"], False, True, False, False),
    ]
    for paths, core, theta, job, expected in cases:
        actual = plan(paths)
        assert (actual["groups"]["core"], bool(actual["release_samples"].get("theta")),
                actual["jobs"]["windows-native-proofs"]) == (core, theta, job), paths
        if theta:
            assert isinstance(actual["release_samples"]["theta"], dict)
        assert actual["jobs"]["windows-native-channels15"] is expected, paths
        assert native.selected(actual) is expected and workflow_if(observe, actual) is expected, paths
    for profile in pp.PROFILES:
        if profile == "none":
            continue
        actual = plan([], event="workflow_dispatch", profile=profile)
        assert not actual["paths"] and not actual["release_samples"], profile
        assert not native.selected(actual) and not workflow_if(observe, actual), profile
    catalog = pp.release_samples.catalog(ROOT)
    assert not fixtures.intersection(pp.release_samples.owned(catalog))


def test_workflow_requires_source_setup_and_retains_only_selected_attempted_evidence():
    from test_ci_product_plan import legacy_plan as plan
    actual = plan(["fixtures/graphs/channels15/source-spec.json"])
    job, observe, upload = native_workflow_steps()
    assert workflow_if(observe, actual)
    for state in ("failure", "skipped", "cancelled"):
        assert not workflow_if(observe, actual, source=state)
        assert not workflow_if(observe, actual, setup=state)
    assert not workflow_if(observe, actual, cancelled=True)
    assert "!cancelled()" in observe and "success()" not in observe
    assert job.index("id: planned_native_source") < job.index("id: pinned_native_setup") < job.index("python tools/ci/bunt_raster_native.py")
    assert job.index("python tools/ci/bunt_raster_native.py") < job.index("id: channels15_native\n") < job.index("id: channels15_native_evidence")
    assert job.index("id: channels15_native_evidence") < job.index("Observe the retained Debris")
    assert '"selected=true" >> $env:GITHUB_OUTPUT' in observe and '"attempted=true" >> $env:GITHUB_OUTPUT' in observe
    assert observe.index('"attempted=true"') < observe.index("$dxc =") < observe.index("python tools/ci/channels15_native.py")
    assert 'bunt-raster-native/receipt.json' in observe and "timeout-minutes: 7" in observe and "exit $LASTEXITCODE" in observe
    for selected, attempted in (("", ""), ("true", ""), ("", "true"), ("false", "true")):
        assert not workflow_if(upload, actual, selected=selected, attempted=attempted)
    # An attempted failure or cancellation keeps its partial evidence; no file
    # existence guard can skip the upload and missing evidence is an error.
    assert workflow_if(upload, actual, selected="true", attempted="true", cancelled=True)
    assert "always()" in upload and "hashFiles" not in upload and "if-no-files-found: error" in upload
    assert "github.run_attempt" in upload and "fromJSON(needs.plan.outputs.plan).revision" in upload
    assert "continue-on-error" not in observe + upload
    complete = job.split("    - name: Record exact-source completion", 1)[1]
    assert "if:" not in complete and "product_plan.py receipt --job windows-native-proofs" in complete


def test_caller_or_missing_evidence_failure_keeps_existing_native_verdict_failed():
    from test_ci_product_plan import legacy_plan as plan, pp, states
    actual = plan(["fixtures/graphs/channels15/neutral-colors.nwgraph"])
    assert native.selected(actual) and actual["jobs"]["windows-native-proofs"]
    peer = states(actual)
    pp.verdict(actual, peer)
    # Caller failure and an attempted upload with missing files both fail this
    # same owner. Neither skipped nor cancelled execution can qualify it.
    for outcome in ("failure", "skipped", "cancelled"):
        peer["windows-native-channels15"]["result"] = outcome
        with pytest.raises(ValueError, match=f"windows-native-channels15: required=True, actual={outcome}"):
            pp.verdict(actual, peer)


def static_control_frame(*, edited=False, source=False):
    """Populate only frozen predicates; this artificial frame is not a render."""
    width, height = native.STATIC_SOURCE_EXTENT if source else native.STATIC_NEUTRAL_EXTENT
    raw = bytearray(struct.pack('<4f', 0., 0., 0., 1.) * (width * height))
    def pixel(x, y, rgba):
        struct.pack_into('<4f', raw, 16 * (x + width * y), *(c / 255 for c in rgba))
    if source:
        for row in STATIC_SPEC['source_pixels']:
            pixel(*row['pixel'], row['rgba8'])
    else:
        for index, row in enumerate(STATIC_SPEC['neutral_rois']):
            rgba = STATIC_SPEC['neutral_edited_first_rgba8'] if edited and index == 0 else row['rgba8']
            x0, y0, x1, y1 = row['bounds']
            for y in range(y0, y1):
                for x in range(x0, x1):
                    pixel(x, y, rgba)
        pixel(*STATIC_SPEC['neutral_base']['pixel'], STATIC_SPEC['neutral_base']['rgba8'])
        for row in STATIC_SPEC['anisotropic_panel']:
            pixel(*row['pixel'], row['rgba8'])
    return bytes(raw)


def test_static_frozen_inputs_and_neutral_source_comparators():
    for path, digest in STATIC_SPEC['provenance']['fixtures'].items():
        raw = (ROOT / path).read_bytes()
        assert native.sha(raw) == digest and b'\r' not in raw
    assert STATIC_SPEC['provenance']['design_issue'] == 186
    assert native.FRAME_BUDGET == 13 and native.CAPTURE_BYTES == 3506176
    assert native.COMMAND_SECONDS == 360 and native.CLEANUP_SECONDS == 20
    assert native.check_static_neutral(static_control_frame(), STATIC_SPEC)['interior_rgba8'][0] == [66, 130, 194, 255]
    assert native.check_static_neutral(static_control_frame(edited=True), STATIC_SPEC, edited=True)['interior_rgba8'][0] == [98, 194, 34, 255]
    assert len(native.check_static_source(static_control_frame(source=True), STATIC_SPEC)) == 18
    assert native.check_reload(static_control_frame(), static_control_frame(edited=True), static_control_frame(edited=True),
                               frame_bytes=96 * 96 * 16)['bytes_compared'] == 147456


@pytest.mark.parametrize('control', ['zero', 'flat', 'missing-mul2', 'old-mip', 'nonfinite', 'nonunorm', 'alpha', 'source-error', 'source-color'])
def test_static_frozen_controls_reject_wrong_semantics_without_changing_tolerances(control):
    source = control.startswith('source-')
    raw = bytearray(static_control_frame(source=source))
    width = 256 if source else 96
    x, y = (220, 133) if source else (24, 56)
    rgba = (0, 0, 0, 255)
    reason = 'color region'
    if control == 'flat':
        rgba = (128, 128, 128, 255)
    elif control == 'missing-mul2':
        rgba = (33, 65, 97, 255)
    elif control == 'old-mip':
        x, y = STATIC_SPEC['anisotropic_panel'][0]['pixel']
        rgba = (120, 85, 123, 255)
        reason = 'anisotropic control'
    elif control == 'source-error':
        rgba = (168, 168, 168, 255)  # Three codes from the frozen165, allowance2.
        reason = 'source control'
    elif control == 'source-color':
        rgba = (165, 164, 165, 255)
        reason = 'not grayscale'
    struct.pack_into('<4f', raw, 16 * (x + width * y), *(c / 255 for c in rgba))
    if control in ('nonfinite', 'nonunorm', 'alpha'):
        # Outside every selected ROI: the complete output must still be valid.
        offset, value = (0, float('nan')) if control == 'nonfinite' else (0, .5) if control == 'nonunorm' else (12, 0.)
        struct.pack_into('<f', raw, offset, value)
        reason = 'UNORM8' if control == 'nonunorm' else 'nonopaque'
    check = native.check_static_source if source else native.check_static_neutral
    with pytest.raises(ValueError, match=reason):
        check(bytes(raw), STATIC_SPEC)


def test_static_ordinary_reconstruction_color_edit_and_foreign_source_rejection():
    before_doc = compiler.load_graph(native.FIXTURES / 'neutral-static-lit.nwgraph')
    edited_doc = compiler.load_graph(native.FIXTURES / 'neutral-static-lit-edited.nwgraph')
    original, first, report = structural_program(before_doc, static=True, extent=(96, 96))
    edited, second, _ = structural_program(edited_doc, static=True, extent=(96, 96))
    assert native.check_source_package(before_doc, original, report, static=True, extent=(96, 96)) == first
    assert native.check_edit(original, edited, first, second, entry='RetainedImageWorkCS') == 27
    with pytest.raises(ValueError, match='compiled role does not match'):
        native.check_source_package(edited_doc, original, report, static=True, extent=(96, 96))
    with pytest.raises(ValueError, match='actual work shader'):
        native.check_edit(original, replace(edited, shaders=original.shaders), first, second, entry='RetainedImageWorkCS')
    source = compiler.load_graph(native.FIXTURES / 'bwsquare-static-source.nwgraph')
    model, program, report = structural_program(source, static=True, extent=(256, 192))
    assert native.check_source_package(source, model, report, static=True, extent=(256, 192)) == program


@pytest.mark.parametrize('failure', ['none', 'first-static', 'cold-static', 'source-static'])
def test_eight_frames_six_sessions_share_deadline_and_stop_at_first_static_failure(tmp_path, monkeypatch, failure):
    a_before = reference_frame(SPEC['neutral']['recipe'])
    a_edit = reference_frame(edited_recipe())
    a_probe = reference_frame(SPEC['bitmap']['recipe'], probe=True)
    b_before = static_control_frame()
    b_edit = static_control_frame(edited=True)
    b_source = static_control_frame(source=True)
    receipt = {'sessions': [], 'frames_submitted': 0, 'frames_captured': 0}
    paths = {name: tmp_path / (name + '.nwp') for name in ('a', 'ae', 'ap', 'b', 'be', 'bs')}
    samples = {paths['a']: (a_before, a_edit), paths['ae']: (a_edit,), paths['ap']: (a_probe,),
               paths['b']: (b_before, b_edit), paths['be']: (b_edit,), paths['bs']: (b_source,)}
    deadline = native.time.monotonic() + 30
    calls = []
    def capture(reader, package, ticks, folder, observed, shared_deadline, **options):
        assert observed is receipt and shared_deadline == deadline and options['frame_budget'] == 13
        assert options['validation'] and options['observe_native_failure']
        extent = (64, 64) if package in (paths['a'], paths['ae'], paths['ap']) else (256, 192) if package == paths['bs'] else (96, 96)
        assert options['extent'] == extent
        calls.append((package, ticks, options['reload_after_first']))
        receipt['sessions'].append({'unit_protocol_only': True})
        folder.mkdir()
        for index, data in enumerate(samples[package]):
            if failure == 'first-static' and package == paths['b'] and index == 0:
                data = b_edit
            if failure == 'cold-static' and package == paths['be']:
                data = bytearray(data)
                struct.pack_into('<f', data, 0, 1 / 255)  # Valid code outside ROI, whole-frame mismatch.
            if failure == 'source-static' and package == paths['bs']:
                data = b'\0' * len(data)
            path = folder / ('before-edit.rgba32f' if len(ticks) == 2 and index == 0 else 'tick_0.rgba32f')
            path.write_bytes(data)
            receipt['frames_submitted'] += 1
            receipt['frames_captured'] += 1
            options['on_frame'](0, path)
    monkeypatch.setattr(native.host, 'capture_session', capture)
    native.observe(tmp_path / 'reader.exe', paths['a'], paths['ae'], paths['ap'], 35, tmp_path, receipt, deadline, SPEC)
    def observe_b():
        native.observe_static(tmp_path / 'reader.exe', paths['b'], paths['be'], paths['bs'], 27,
                              tmp_path, receipt, deadline, STATIC_SPEC)
    if failure == 'none':
        observe_b()
        assert receipt['frames_submitted'] == receipt['frames_captured'] == 8
        assert len(calls) == len(receipt['sessions']) == 6
        assert [row[0] for row in calls] == [paths[name] for name in ('a', 'ae', 'ap', 'b', 'be', 'bs')]
        assert calls[3][2] == (paths['be'], 27)
        assert len(receipt['semantic_controls']) == 8
        assert sum(path.stat().st_size for path in tmp_path.glob('*/*.rgba32f')) == 1490944
    else:
        reason = {'first-static': 'static original color region', 'cold-static': 'reload differs', 'source-static': 'nonopaque'}[failure]
        with pytest.raises(ValueError, match=reason):
            observe_b()
        expected_frames = {'first-static': 5, 'cold-static': 7, 'source-static': 8}[failure]
        expected_sessions = {'first-static': 4, 'cold-static': 5, 'source-static': 6}[failure]
        assert receipt['frames_captured'] == receipt['frames_submitted'] == expected_frames
        assert len(calls) == expected_sessions
        assert (tmp_path / 'static-source/before-edit.rgba32f').is_file()
        if failure != 'source-static':
            assert not (tmp_path / 'static-bwsquare').exists()
