"""Portable controls for the independent one-frame Release swatch verifier."""
from copy import deepcopy
from fractions import Fraction
import json
from pathlib import Path
import sys

import pytest

from test_ci_nw45_rounded_rect_native import _ideal_frame, native
from test_ci_production_distribution import codec_dxc
from test_dependency_closure_and_accounting import build_synthetic_pe64
import neutral_rounded_rect_swatches as swatches
import nw08_authoring_runtime_overlay as overlay


@pytest.fixture
def neutral_plan(monkeypatch):
    plan = {"revision": native.rs.git(native.ROOT, "rev-parse", "HEAD").decode().strip(),
            "tree": native.rs.git(native.ROOT, "rev-parse", "HEAD^{tree}").decode().strip(), "id": "1"*64,
            "delivery": "none", "hosted_render_policy": "bounded-v1",
            "verification_policy": swatches.product_plan.HOSTED_VERIFICATION_POLICY,
            "jobs": {swatches.JOB: True}, "neutral_rounded_rect_swatches": True, "nw45_rounded_rect_proof": False}
    for key, value in {"GITHUB_RUN_ID": "513", "GITHUB_RUN_ATTEMPT": "3",
                       "GITHUB_REPOSITORY": "Bateriusz/nodewerk", "PLAN": json.dumps(plan)}.items():
        monkeypatch.setenv(key, value)
    return plan


def test_neutral_swatch_source_has_no_authored_room_and_keeps_both_discriminators(neutral_plan, monkeypatch):
    original_read = Path.read_bytes
    original_git = native.rs.git

    def checked_read(path):
        assert "samples/nw45-stairwell" not in path.as_posix()
        return original_read(path)

    def checked_git(root, *args):
        assert all(native.SOURCE not in item and item != native.BEFORE_BLOB for item in args)
        return original_git(root, *args)

    monkeypatch.setattr(Path, "read_bytes", checked_read)
    monkeypatch.setattr(native.rs, "git", checked_git)
    raw, rows = swatches.source_and_intervals(neutral_plan["revision"])
    assert native.digest(raw) == "3ffeec12cbf504879d66ecafa5508f72e991951bbc49a295e972e59370b85688"
    assert len(rows) == 16 and len({tuple(p) for row in rows for p in row["pixels"]}) == 144
    assert max(Fraction(v) for row in rows for v in row["tolerance"]) < Fraction(13, 10000)
    for margin in ("quartic_margin", "zero_row_margin"):
        assert max(Fraction(row[margin]) for row in rows) > Fraction(1, 10)
    with pytest.raises(ValueError, match="current neutral swatch role"):
        swatches.context({**neutral_plan, "nw45_rounded_rect_proof": True})


@pytest.fixture
def delivery(tmp_path, neutral_plan, codec_dxc, monkeypatch):
    out = tmp_path / "artifact"
    out.mkdir()
    raw, rows = swatches.source_and_intervals(neutral_plan["revision"])
    (out / swatches.GRAPH).write_bytes(raw)
    (out / swatches.INTERVALS).write_bytes((native.encode(rows)+"\n").encode())
    package = out / swatches.PACKAGE
    replay = native.prepare_package(out / swatches.GRAPH, package, "synthetic-codec-test", tmp_path/"export")

    # Retain exact stock-generated overlay even in this portable test. Windows
    # compiler flags, fixed headers and the reader PE below are fixture inputs.
    files = {swatches.READER: build_synthetic_pe64(["kernel32.dll", "d3d12.dll"])}
    exact = tmp_path / "exact-sdk"
    (exact / "src/player").mkdir(parents=True)
    for name in native.stock.OVERLAY:
        (exact / "src/player" / name).write_bytes((native.ROOT / "src/player" / name).read_bytes())
    overlay.generate(exact, exact / "generated")
    files.update({f"overlay/{name}": (exact/"generated"/name).read_bytes() for name in native.stock.OVERLAY})
    headers = {name: b"portable fixture for " + name.encode() for name in native.stock.FIXED_HEADER_SHA}
    monkeypatch.setattr(native.stock, "FIXED_HEADER_SHA", {name: native.digest(raw) for name, raw in headers.items()})
    files.update(headers)
    for name, data in files.items():
        swatches.shipping.write_new(out, "reader/" + name, data)
    outputs = {name: native.identity(out / "reader" / name) for name in files}
    tools = {name: {"bytes":1, "sha256":"1"*64} for name in swatches.TOOLS}
    tools["dxc.exe"]["sha256"] = native.stock.FIXED_DXC_EXE
    measured = {"format": native.toolchain.FORMAT, "version": native.toolchain.VERSION,
        "task": native.toolchain.contract.TASK, "implementation_base": native.toolchain.contract.IMPLEMENTATION_BASE,
        "dxc_version": "1.8.2407.7", "measured_dxc_version": "1.8.2407.7", "binary_identities": tools}
    pins = native.rs.load((native.ROOT / "benchmarks/toolchain-manifest.v1.json").read_bytes())
    measured.update((key, pins["pinned_dependencies"][key]) for key in
                    ("windows_sdk_version", "cmake_version", "ninja_version"))
    measured["msvc_version"] = pins["selected_toolchain"]["compiler_version"]
    reader = {"source_closure": native.stock.reader_sources(native.ROOT, neutral_plan["revision"]),
              "build_elapsed_ms":12, "build_profile":"release", "outputs":outputs, "toolchain": measured,
              "retained_inventory":{"reader/"+n:v for n,v in outputs.items()},
              "inbox_imports":swatches.windows_imports(out/"reader"/swatches.READER),
              "configuration":native.stock.BUILD_SETTINGS.copy()}

    package_id = native.identity(package)
    adapter = {"adapter_vendor_id":0x1414, "adapter_device_id":0x008c, "adapter_subsystem_id":0,
               "adapter_luid_low":1, "adapter_luid_high":0, "adapter_is_software":True,
               "driver_version":"1.0.0.1", "windows_build_number":26100}
    shared = dict(adapter, package_sha256=package_id["sha256"], adapter_identity_queried=True)
    events = [dict(shared, event="ready"), {"event":"rendered", "ok":True, "tick":0,
              "capture":True, "stats":True, "exit_code":0},
              {"event":"shutdown", "ok":True, "fence_retired":True, "session_renders":1}]
    (out/"events.jsonl").write_text("".join(native.encode(e)+"\n" for e in events), encoding="utf-8")
    (out/"stderr.txt").write_bytes(b"")
    (out/"stats.json").write_text(native.encode(dict(shared, fence_retired=True, session_renders=1,
                                    width=native.WIDTH,height=native.HEIGHT)), encoding="utf-8")
    (out/swatches.FRAME).write_bytes(_ideal_frame(rows))
    session = {"package":package_id, "adapter":adapter, "frame":native.capture_frame(out,0,rows),
               "process_exit":0, "log_errors":[], "elapsed_ms":42,
               "observed_files":{name:native.identity(out/name) for name in swatches.SESSION_FILES}}
    receipt = {**swatches.context(neutral_plan), "reader":reader, "observed_reader":outputs[swatches.READER],
               "replay":replay, "session":session,
               "dxc":{name:tools[name] for name in ("dxc.exe","dxcompiler.dll","dxil.dll")}}
    attestation = swatches.reader_attestation(swatches.context(neutral_plan), reader,
                                             receipt["observed_reader"], receipt["dxc"])
    (out / swatches.ATTESTATION).write_bytes(swatches.shipping.encode(attestation))
    return out, receipt, rows


def test_neutral_verdict_replays_raw_panes_and_fails_closed(delivery, neutral_plan, monkeypatch, capsys):
    out, receipt, rows = delivery

    def seal(value):
        raw = swatches.shipping.encode({**value, "files":swatches.inventory(out)})
        (out/swatches.RECEIPT).write_bytes(raw)
        return native.digest(raw)

    reader_attestation = out / swatches.ATTESTATION
    trusted_raw = reader_attestation.read_bytes()
    trusted_reader = native.digest(trusted_raw)

    def verify(value, expected_reader=trusted_reader):
        return swatches.verify(out, neutral_plan, seal(value), expected_reader)

    signed = seal(receipt)
    monkeypatch.setattr(sys, "argv", ["neutral_rounded_rect_swatches.py", "verify", "--directory", str(out),
                                      "--expected-receipt", signed, "--expected-reader-attestation", trusted_reader])
    # Planner/wiring owns canonical plan replay; exercise the real CLI and
    # internal role, owner, source, attempt, content and semantic predicates.
    monkeypatch.setattr(swatches.product_plan, "check", lambda plan: plan == neutral_plan)
    swatches.main()
    assert json.loads(capsys.readouterr().out)["tested_roi_pixels"] == 144
    assert native.digest((out/swatches.RECEIPT).read_bytes()) == signed
    with pytest.raises(ValueError, match="producer output"):
        swatches.verify(out, neutral_plan, "0"*64, trusted_reader)
    with pytest.raises(ValueError, match="prior successful Release preparation"):
        verify(receipt, signed)
    # Even an independently supplied digest for a real previous receipt is
    # not acceptable when its role, checkout or attempt belongs elsewhere.
    for field, foreign in (("role", swatches.ROLE), ("source", "0"*40), ("tree", "0"*40),
                           ("plan", "0"*64), ("run", "512"), ("attempt", "2"),
                           ("job", "windows-native-raster-base"),
                           ("repository", "Other/nodewerk")):
        old = swatches.shipping.encode({**json.loads(trusted_raw), field: foreign})
        reader_attestation.write_bytes(old)
        with pytest.raises(ValueError, match="foreign role/source/attempt"):
            verify(receipt, native.digest(old))
    reader_attestation.write_bytes(trusted_raw)
    for field, foreign in (("role","nw45-isolated-wall-common.v1"),("attempt","2"),("run","512"),
                           ("source","0"*40),("tree","0"*40),("plan","0"*64)):
        with pytest.raises(ValueError, match="exact role/source/attempt inventory"):
            verify({**receipt, field:foreign})
    wrong = deepcopy(receipt)
    wrong["reader"]["configuration"]["CMAKE_BUILD_TYPE"] = "Debug"
    with pytest.raises(ValueError, match="selected stock Release"):
        verify(wrong)
    wrong = deepcopy(receipt)
    wrong["observed_reader"] = {**wrong["observed_reader"], "sha256":"0"*64}
    with pytest.raises(ValueError, match="exact stock Release reader"):
        verify(wrong)
    # Change to another valid PE and recompute every candidate-side claim,
    # including observed_reader and the release record. Keep the plausible
    # native events, pixel readback, and process-exit receipt. They cannot
    # authorize a different executable than the earlier attestation.
    reader_path = out/"reader"/swatches.READER
    original_reader = reader_path.read_bytes()
    reader_path.write_bytes(build_synthetic_pe64(["kernel32.dll", "d3d12.dll", "user32.dll"]))
    wrong = deepcopy(receipt)
    alternate = native.identity(reader_path)
    wrong["reader"]["outputs"][swatches.READER] = alternate
    wrong["reader"]["retained_inventory"]["reader/"+swatches.READER] = alternate
    wrong["reader"]["inbox_imports"] = swatches.windows_imports(reader_path)
    wrong["observed_reader"] = alternate
    with pytest.raises(ValueError, match="separately attested stock Release reader"):
        verify(wrong)
    forged = swatches.reader_attestation(swatches.context(neutral_plan), wrong["reader"], alternate, wrong["dxc"])
    reader_attestation.write_bytes(swatches.shipping.encode(forged))
    with pytest.raises(ValueError, match="prior successful Release preparation"):
        verify(wrong)
    reader_path.write_bytes(original_reader)
    reader_attestation.write_bytes(trusted_raw)
    (out/"unrelated-peer.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="unexpected swatch member|unbounded swatch member"):
        verify(receipt)
    (out/"unrelated-peer.json").unlink()

    graph = (out/swatches.GRAPH).read_bytes()
    doc, root, _, _ = native.parsed(graph)
    (_, _, _, scene, _, _), _, _ = native.film.admit_film(doc, root, portable_scene=True)
    rgba = out/swatches.FRAME
    original = rgba.read_bytes()
    for control in ("quartic", "zero-row"):
        bad = bytearray(original)
        for row in rows:
            course = scene.film_solid_surfaces[row["material"]].postlight.course
            value = (native.quartic_weight(course.phase, True) if control == "quartic"
                     else native.analytic_weight(course, zero_rows=True))
            rgb = [float((Fraction(lo) + (Fraction(hi)-Fraction(lo))*value)/2)
                   for lo,hi in zip(course.low,course.high,strict=True)]
            for x,y in row["pixels"]:
                native.FLOAT4.pack_into(bad,16*(y*native.WIDTH+x),*rgb,1)
        rgba.write_bytes(bad)
        wrong = deepcopy(receipt)
        wrong["session"]["frame"]["raw_sha256"] = native.digest(bad)
        wrong["session"]["observed_files"][swatches.FRAME] = native.identity(rgba)
        with pytest.raises(ValueError, match="RGB outside its rational interval"):
            verify(wrong)
    rgba.unlink()
    with pytest.raises(ValueError, match="payload inventory"):
        verify(receipt)


def test_neutral_reader_preparation_earns_digest_before_capture(delivery, neutral_plan, tmp_path, monkeypatch):
    """Portable controlled workflow: stock-produced files stand in for the actual Windows build."""
    fixture, receipt, _ = delivery
    owner_output = tmp_path / "github-output"
    owner_output.write_bytes(b"")
    dxc = tmp_path / "dxc.exe"
    dxc.write_bytes(b"synthetic executable path")
    monkeypatch.setenv("GITHUB_OUTPUT", str(owner_output))
    monkeypatch.setattr(swatches, "require_windows_owner", lambda: None)
    monkeypatch.setattr(swatches.product_plan, "check", lambda plan: plan == neutral_plan)
    monkeypatch.setattr(swatches, "dxc_identities", lambda selected: receipt["dxc"])
    builds = []
    captures = []

    def build_reader(*_):
        builds.append("Release")
        return fixture / "reader" / swatches.READER, deepcopy(receipt["reader"])

    def retain_reader(folder, scratch, record):
        for name in swatches.STOCK_OUTPUTS:
            path = "reader/" + name
            swatches.shipping.write_new(folder, path, swatches.read(fixture, path))

    def prepare_package(graph, package, tool, scratch):
        package.write_bytes(swatches.read(fixture, swatches.PACKAGE))
        return receipt["replay"]

    def capture(reader, package, folder, tick, rows, expected_adapter, deadline, arm):
        assert builds == ["Release"]
        assert native.identity(reader) == receipt["observed_reader"]
        captures.append(native.identity(reader))
        for name in swatches.SESSION_FILES:
            (folder/name).write_bytes(swatches.read(fixture, name))
        arm.update(receipt["session"])

    monkeypatch.setattr(native, "build_reader", build_reader)
    monkeypatch.setattr(native, "retain_isolated_reader", retain_reader)
    monkeypatch.setattr(native, "prepare_package", prepare_package)
    monkeypatch.setattr(native, "capture_session", capture)

    prepared = tmp_path / "prepared"
    monkeypatch.setattr(sys, "argv", ["swatches", "prepare-reader", "--directory", str(prepared),
                                    "--scratch", str(tmp_path / "prep-work"), "--dxc", str(dxc)])
    swatches.main()
    digest = native.digest((prepared / swatches.ATTESTATION).read_bytes())
    assert owner_output.read_text().splitlines() == ["digest=" + digest]
    assert not captures and builds == ["Release"]

    observed = tmp_path / "observed"
    monkeypatch.setattr(sys, "argv", ["swatches", "build", "--directory", str(observed),
                                    "--scratch", str(tmp_path / "capture-work"), "--dxc", str(dxc),
                                    "--reader-directory", str(prepared),
                                    "--expected-reader-attestation", digest])
    swatches.main()
    evidence_digest = native.digest((observed / swatches.RECEIPT).read_bytes())
    assert builds == ["Release"] and captures == [receipt["observed_reader"]]
    assert owner_output.read_text().splitlines() == ["digest=" + digest, "digest=" + evidence_digest]
    assert swatches.verify(observed, neutral_plan, evidence_digest, digest)["frames"] == 1

    changed = prepared / "reader" / swatches.READER
    changed.write_bytes(build_synthetic_pe64(["kernel32.dll", "d3d12.dll", "user32.dll"]))
    with pytest.raises(ValueError, match="bound outputs"):
        swatches.build(tmp_path / "tampered", tmp_path / "tampered-work", dxc, neutral_plan, prepared, digest)
    assert captures == [receipt["observed_reader"]]
