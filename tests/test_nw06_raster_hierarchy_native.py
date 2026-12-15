"""Cheap independent controls for the opt-in RPT7 native witness.

These tests make no native/compiler/export or geometry-parity claim.
"""
from copy import deepcopy
from fractions import Fraction
import json
from pathlib import Path
import struct
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci")]
import rpt7_hierarchy_reference as reference
import rpt7_hierarchy_native as native


def _image(pixel):
    return b"".join(struct.pack("<4f", *(c/255 for c in pixel(x, y)), 1.0)
                    for y in range(64) for x in range(96))


def test_neutral_variants_preserve_source_owners_and_change_only_reviewed_fields(monkeypatch):
    import nw03_compiler as compiler
    import nw06_indexed_cage as cage
    import nw06_raster as raster
    template = (ROOT / "fixtures/nw06/raster-spatial/neutral-filter-a.nwgraph").resolve()
    reads = []

    def settings_only(path):
        assert Path(path).resolve() == template
        reads.append(str(template))
        document, diagnostics = compiler.parse_graph_text(template.read_text(encoding="utf-8"),
            source_name=str(template), _defer_source_admission=True)
        assert document is not None and not diagnostics
        return document

    def forbidden(*args, **kwargs):
        raise AssertionError("fixture edit control must not admit or bake geometry")

    monkeypatch.setattr(compiler, "load_graph", settings_only)
    monkeypatch.setattr(cage, "bake", forbidden)
    monkeypatch.setattr(raster, "read", forbidden)
    documents = [reference.neutral_document(variant) for variant in ("off", "a", "b")]
    assert len(reads) == 3
    assert all(set(doc.nodes) == set(documents[0].nodes) for doc in documents)
    owners = [{key: value for key, value in doc.nodes.items() if key != "render"} for doc in documents]
    assert owners[0] == owners[1] == owners[2]
    params = [doc.nodes["render"].params for doc in documents]
    assert all(doc.settings["nw06_output_width"] == "96" and doc.settings["nw06_output_height"] == "64" for doc in documents)
    assert all(p["content_aspect"] == ["3", "2"] and p["duration_ticks"] == ["4800"] for p in params)
    filters = [json.loads(p["rgb_filter"][0]) for p in params]
    assert [row.pop("seed_gain_code") for row in filters] == [0, 255, 255]
    assert filters == [{"version": 4, "pool_extent": [32, 64], "passes": [{"kind": "quarter", "axis": "x",
        "offsets_q2": [-10, -2, 6, 14], "weight_code": 64}], "subtract_rgb8": [1, 2, 3],
        "tint_gain_code": 340, "merge": "smooth"}]*3
    layers = [json.loads(p["screen_layers"][0])["layers"] for p in params]
    assert [[r["color"]["base_q16"] for r in rows] for rows in layers] == [
        [[0, 0, 0], [65280]*3], [[4352, 8448, 16640], [32768]*3],
        [[4352, 8448, 16640], [24576, 40960, 57344]]]
    for rows in layers:
        assert [row["blend"] for row in rows] == ["add", "multiply"]
        assert all(row["rect_q16"] == [0, 0, 65536, 65536]
                   and row["color"]["keys"] == [[0, [0, 0, 0]], [65536, [0, 0, 0]]] for row in rows)
    cage3 = json.loads(documents[0].nodes["cage2"].params["recipe"][0])
    assert cage3["version"] == 3 and cage3["post_scale_q16"] == [-65536, 32768, 65536]
    assert documents[0].nodes["render"].version == "11.0.0"
    assert documents[0].nodes["camera"].version == "4.0.0"
    assert documents[0].nodes["material3_pass1_texture"].version == "4.0.0"


def test_independent_q8_lattice_and_half_up_boundaries():
    assert [reference.WORDS[code] for code in (0, 1, 2, 3, 128, 254, 255)] == [
        0, 0x3B808081, 0x3C008081, 0x3C40C0C1, 0x3F008081, 0x3F7EFEFF, 0x3F800000]
    assert len(set(reference.WORDS)) == 256
    assert reference.binary32_word(Fraction(1, 2)+Fraction(1, 2**25)) == 0x3F000000
    assert reference.binary32_word(Fraction(1, 2)+Fraction(1, 2**25)+Fraction(1, 2**50)) == 0x3F000001
    assert [reference.q8(value) for value in (Fraction(-1), Fraction(499, 1000), Fraction(1, 2),
                                             Fraction(509, 2), Fraction(999))] == [0, 0, 1, 255, 255]
    assert reference.pixel_codes((0x3B808081, 0x3C40C0C1, 0x3F800000, 0x3F800000), "literal") == (1, 3, 255)
    with pytest.raises(ValueError, match="non-Q8"):
        reference.pixel_codes((0x3C40C0C2, 0, 0, 0x3F800000), "one ULP")
    with pytest.raises(ValueError, match="alpha"):
        reference.pixel_codes((0, 0, 0, 0x3F7FFFFF), "alpha")


def test_quarter_stores_and_fractional_clamp_use_hand_derived_values():
    row = ((0, 0, 0), (0, 0, 0), (255, 255, 255), (255, 255, 255))
    assert reference.sample_row(row, Fraction(-5, 2)) == (0, 0, 0)
    assert reference.sample_row(row, Fraction(3, 2)) == (Fraction(255, 2),)*3
    assert reference.sample_row(row, Fraction(7, 2)) == (255,)*3
    assert reference.quarter_row(row) == tuple((value,)*3 for value in (96, 128, 160, 192))
    # Two distinct stores: 128/255 rounds to1, then1+128/255 rounds to2.
    # Collapsing both into a single256/255 store would incorrectly give1.
    assert reference.quarter_row(((1, 1, 1),)*32) == ((2, 2, 2),)*32
    assert reference.tint_grid(((1, 1, 1),)*(32*64)) == ((1, 0, 0),)*(32*64)


def test_interval_bounds_cover_all_lost_main_numerators():
    assert reference.interval(0, 0, 0, "a") == (9, 9)
    assert reference.interval(17, 0, 0, "a") == (17, 17)
    assert reference.interval(128, 3060, 2, "b") == (224, 224)
    # Exhaust the small integral sample domain independently of the endpoint
    # shortcut; this also checks both clipped extreme bins and half-up ties.
    bins = {code: [] for code in range(256)}
    for numerator in range(3061):
        bins[min(255, (numerator+6)//12)].append(numerator)
    assert all(values == list(range(max(0, 12*code-6), min(3060, 12*code+5)+1))
               for code, values in bins.items())
    for code in (0, 1, 17, 127, 254, 255):
        for branch in (0, 1, 1530, 3059, 3060):
            for channel, addition in enumerate((17, 33, 65)):
                for variant, multipliers in (("a", (128, 128, 128)), ("b", (96, 160, 224))):
                    outputs = []
                    for sample in bins[code]:
                        numerator = sample*(3060-branch)+branch*3060
                        denominator = 255*144
                        merged = min(255, (2*numerator+denominator)//(2*denominator))
                        added = min(255, merged+addition)
                        outputs.append((2*added*multipliers[channel]+255)//510)
                    assert reference.interval(code, branch, channel, variant) == (min(outputs), max(outputs))


def test_fixed_rows_reject_stale_order_and_missing_store():
    # Literal A edge, not an image manufactured by the interval implementation.
    actual_a = _image(lambda x, y: (9, 17, 33))
    reasons = reference.negative_controls(actual_a, None)
    assert "fixed-row b" in reasons["stale_a_as_b"]
    assert "fixed-row a" in reasons["multiply_then_add"]
    assert "non-Q8" in reasons["omitted_multiply_store"]
    codes = reference.decode_codes(actual_a)
    reference.check_edges(codes, "a")
    with pytest.raises(ValueError, match="fixed-row b"):
        reference.check_edges(codes, "b")


def test_fixture_validity_rejects_empty_edges_and_inactive_filter():
    with pytest.raises(ValueError, match="nontrivial"):
        reference.prepare(_image(lambda x, y: (0, 0, 0)))
    with pytest.raises(ValueError, match="fixed-row off"):
        reference.prepare(_image(lambda x, y: (1, 0, 0)))
    # Four distinct off colors, a nonconstant seed, but subtract3 removes the
    # complete blue-only quarter branch. This must not qualify a filter proof.
    inactive = _image(lambda x, y: (0, 0, 0) if y < 4 or y >= 60 else (0, 0, 1+x%3))
    with pytest.raises(ValueError, match="inactive after tint"):
        reference.prepare(inactive)
    active = _image(lambda x, y: (0, 0, 0) if y < 4 or y >= 60 else ((x%5)*48, (x%5)*32, (x%5)*16))
    baseline = reference.prepare(active)
    assert baseline.seed[4*32+2] == (96, 64, 32)  # off pixel x=7
    assert baseline.evidence["nonblack_off_pixels"] >= 16
    assert baseline.evidence["discriminating_channels"] > 0
    assert baseline.evidence["denominator"] == 12


def test_owned_budget_and_evidence_limits_fail_before_work(tmp_path):
    from dataclasses import replace
    import bounded_build
    import development
    import nwp_package as nwp

    epoch = "1760000000000"
    assert native.private_seconds(epoch, 1760000600) == (600, 380)
    assert native.private_seconds(epoch, 1760000680) == (680, 300)
    with pytest.raises(ValueError, match="less than 300"):
        native.private_seconds(epoch, 1760000680.001)
    with pytest.raises(ValueError, match="authenticated"):
        native.private_seconds("", 1760000000)
    (tmp_path / "small.json").write_bytes(b"{}\n")
    assert native.quota(tmp_path, retained=True) == {"regular_files": 1, "regular_bytes": 3}
    with (tmp_path / "oversized.log").open("wb") as stream:
        stream.truncate(8*1024**2+1)
    with pytest.raises(ValueError, match="log exceeds"):
        native.quota(tmp_path, retained=True)
    with pytest.raises(ValueError, match="seven-section"):
        native.package_preflight(bytes(96))

    # Decoded record shape only. Keep the whole count fixed for order and operand faults.
    body = [nwp.Instruction("frame.dispatch")] * 112
    output = nwp.InstructionOperand("resource_ref", 2)
    present = nwp.Instruction("frame.present", (output,))
    assert native.standalone_frame_count([*body, present]) == native.COUNTS["frame"] == 113
    for bad in (body, body[:-1] + [present], body + [present, present],
                body[:-1] + [present, present], [present, *body], [*body, body[0]],
                body + [replace(present, operands=(replace(output, value=20),))],
                body + [replace(present, operands=(replace(output, type="u32"),))],
                body + [replace(present, operands=())],
                body + [replace(present, operands=(output, output))]):
        with pytest.raises(ValueError, match="terminal presentation"):
            native.standalone_frame_count(bad)

    # A cancelled CLI can strand its temporary raster directory next to its target.
    private = tmp_path / "worker-a"
    residue = private / ".nw03-raster-interrupted"
    residue.mkdir(parents=True)
    (residue / "partial.dxil").write_bytes(b"partial")
    stage = tmp_path / "stage"
    packages = stage / "packages"
    packages.mkdir(parents=True)
    (private / "a.nwp").write_bytes(b"package")
    (private / "a-build.json").write_bytes(b"")
    with pytest.raises(ValueError, match="finalized export"):
        native.retain_export(private, packages, "a")
    assert not list(packages.iterdir())
    (private / "a-build.json").write_bytes(b"{}")
    package, report = native.retain_export(private, packages, "a")
    assert package.read_bytes() == b"package" and report.read_bytes() == b"{}"
    output = tmp_path / "focused"
    evidence = output / "evidence"
    evidence.mkdir(parents=True)
    native.copy_retired(stage, evidence)
    development.validate_focused_evidence(output)
    assert sorted(p.name for p in (evidence / "packages").iterdir()) == ["a-build.json", "a.nwp"]
    assert (residue / "partial.dxil").read_bytes() == b"partial"
    (evidence / "packages" / residue.name).mkdir()
    with pytest.raises(ValueError, match="hidden focused evidence directory"):
        development.validate_focused_evidence(output)

    raw = b"omitted" + b"x"*2048 + b"\r\ncausal exception\xff"
    fault = bounded_build.Fault("rpt7/a", "exit", "command exited 1", 1.)
    failed = bounded_build.Result("failed", 1, fault, (), True, True, raw)
    assert native.causal_tail("a", failed) == repr(raw[-2048:])
    assert native.causal_tail("off", replace(failed, status="cancelled")) is None
    assert native.causal_tail("a", replace(failed, tree_empty=False)) is None


def test_per_frame_stats_bind_current_package_and_schedule():
    adapter = {"adapter_is_software": True, "adapter_vendor_id": 0x1414, "driver_version": "test-control"}
    ledger = {"descriptor_ceiling": 59, "engine_upload_bytes": 131072,
              "frame_opcodes": ["frame.execute_indirect", "frame.dispatch", "frame.present"]}
    hot = {"changed_shader": 63, "init_identity_sha256": "0"*64, "reused_resources": 29,
           "reused_root_signatures": 32, "reused_pipelines": 34, "recreated_resources": 0,
           "recreated_root_signatures": 0, "recreated_pipelines": 15,
           "executed_init_dispatches": 0, "skipped_init_dispatches": 31}
    stats = {**adapter, "adapter_identity_queried": True, "package_sha256": "b"*64,
             "fence_retired": True, "session_renders": 2, "frames_rendered": 2, "frames_presented": 0,
             "width": 96, "height": 64, "post_initialization_allocation_violation": False,
             "frame_instructions": list(ledger["frame_opcodes"]), "engine_resource_bytes": 9*native.MIB,
             "peak_engine_resource_bytes": 9*native.MIB, "engine_cumulative_resource_bytes": 9*native.MIB,
             "engine_upload_bytes": 131072, "engine_descriptor_count": 52, "engine_heap_count": 1,
             "package_plan_bytes": 9*native.MIB, "allocation_calls": 31,
             **{"authoring_"+key: value for key, value in hot.items() if key not in ("changed_shader", "init_identity_sha256")}}
    assert native.frame_stats(stats, ledger, "b"*64, 2, hot=hot, adapter=adapter)["frames_presented"] == 0
    for field, value, reason in (("package_sha256", "a"*64, "package"),
                                  ("frame_instructions", ["frame.present"], "opcode"),
                                  ("engine_upload_bytes", 65536, "allocation"),
                                  ("engine_descriptor_count", 60, "allocation"),
                                  ("authoring_executed_init_dispatches", 1, "reload"),
                                  ("authoring_skipped_init_dispatches", 30, "reload")):
        changed = deepcopy(stats)
        changed[field] = value
        with pytest.raises(ValueError, match=reason):
            native.frame_stats(changed, ledger, "b"*64, 2, hot=hot, adapter=adapter)


def test_common_packages_stop_off_only_changes_before_reader(tmp_path, monkeypatch):
    from dataclasses import replace
    import bunt_raster_native as reader
    import focused_native_setup as focused
    import nwp_package as nwp
    import time

    # Small decoded records only. No package generation, DXC or device.
    entries = ("InitCS", "MeshVS", "RasterSpatialSeedCS", "RasterSpatialTapCS",
               "RasterSpatialTintCS", "RasterOutputCS")
    models, ledgers = {}, {}
    for variant in ("off", "a", "b"):
        shaders = [nwp.ShaderRecord(i, entry, "vs_6_0" if i == 1 else "cs_6_0",
                    bytes((i,)), i, "common") for i, entry in enumerate(entries)]
        if variant == "off":
            shaders[2] = replace(shaders[2], blob=b"off-seed")
        shaders[5] = replace(shaders[5], blob=variant.encode())
        models[variant] = nwp.NwpPackage(shaders=shaders)
        ledgers[variant] = {"init_identity_sha256": "0"*64,
            "ordered_post": [{"shader": i} for i in range(2, 6)],
            "compilation": {"ordinary_unique_compile_calls": 6,
                            "roles": [{"hlsl_sha256": s.blob.hex()} for s in shaders]}}
    assert native.reload_compatibility(models, ledgers)["changed_shader"] == 5
    with pytest.raises(ValueError, match="shader metadata"):
        b = deepcopy(models["b"])
        b.shaders[5] = replace(b.shaders[5], flags=1)
        native.reload_compatibility({**models, "b": b}, ledgers)

    def read(path):
        if path.name == "setup.json":
            return {"identity": {}, "tools": {"nw02": {}}}
        if path.name == "runtime.json":
            return {"nw02": {}}
        return ledgers[path.name.split("-")[0]]

    monkeypatch.setattr(native, "read", read)
    monkeypatch.setattr(focused.guard, "verify_tools", lambda *_: None)
    monkeypatch.setattr(native, "compiler_tools", lambda *_: {})
    monkeypatch.setattr(native, "package_ledger", lambda path, *_: (models[path.stem], ledgers[path.stem]))
    monkeypatch.setattr(reader, "capture_session", lambda *_a, **_kw: pytest.fail("reader launched"))
    for i in (0, 1):
        previous = models["off"].shaders[i]
        models["off"].shaders[i] = replace(previous, blob=b"foreign")
        with pytest.raises(ValueError, match="off shader changes"):
            native.capture_worker(tmp_path, {}, time.monotonic()+1)
        models["off"].shaders[i] = previous
    assert not (tmp_path / "evidence/reader-inputs").exists()


def test_memory_admission_and_ordinary_session_budget(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import bunt_raster_native as reader
    import time

    resource = SimpleNamespace(kind="buffer", size_bytes=65536)
    resources = dict.fromkeys(range(29), resource)
    assert native.allocation_limits(resources, [0]) == {
        "descriptor_ceiling": 59, "engine_upload_bytes": 131072, "upload_payload_bytes": 65536,
        "memory_budget_bytes": 16777216}
    with pytest.raises(ValueError, match="descriptor ceiling"):
        native.allocation_limits(dict.fromkeys(range(128), resource), [0])
    with pytest.raises(ValueError, match="one-slot"):
        native.allocation_limits(resources, [0, 1])
    resource.kind = "texture2d"
    with pytest.raises(ValueError, match="nonbuffer"):
        native.allocation_limits(resources, [0])

    def stop_at_launch(argv, **kwargs):
        assert argv[-4:] == ["--validation", "--software-adapter-only", "--memory-budget", "16777216"]
        raise RuntimeError("controlled stop before any actual process")

    monkeypatch.setattr(reader.subprocess, "Popen", stop_at_launch)
    with pytest.raises(RuntimeError, match="controlled stop"):
        reader.capture_session(Path(__file__), Path(__file__), (2400,), tmp_path / "session",
            {"sessions": []}, time.monotonic()+2, warp_only=True, validation=True,
            memory_budget_bytes=native.MEMORY_BUDGET)


def test_refuse_junction_before_evidence_descent_or_copy(tmp_path, monkeypatch):
    from types import SimpleNamespace
    stage, output = tmp_path / "stage", tmp_path / "output"
    stage.mkdir()
    output.mkdir()
    member = stage / "folder"
    member.mkdir()
    lstat, iterdir = Path.lstat, Path.iterdir

    def flagged(path, *args, **kwargs):
        if path == linked:
            return SimpleNamespace(st_mode=native.stat.S_IFDIR, st_file_attributes=0x400)
        return lstat(path, *args, **kwargs)

    def visit(path):
        assert path != linked
        return iterdir(path)

    monkeypatch.setattr(Path, "lstat", flagged)
    monkeypatch.setattr(Path, "iterdir", visit)
    monkeypatch.setattr(native.shutil, "copytree", lambda *_a, **_kw: pytest.fail("copy attempted"))
    for linked in (stage, member, output):
        with pytest.raises(ValueError, match="linked evidence"):
            native.copy_retired(stage, output)


def test_phase_owner_keeps_original_fractional_cutoff():
    cutoff = 238.937872606
    assert (cutoff + 20) - 20 > cutoff
    owner = native.phase_owner(cutoff, 500, clock=lambda: 205.0)
    assert owner.work_end == cutoff and owner.hard_end == cutoff + 20
    clipped = native.phase_owner(cutoff, 235, clock=lambda: 205.0)
    assert clipped.work_end == 215 and clipped.hard_end == 235
