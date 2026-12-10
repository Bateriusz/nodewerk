"""Synthetic proof inputs use production parsers, never Windows or live qualification."""
from __future__ import annotations

import copy
import hashlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import struct
import sys
import zipfile

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci")]
import audio_demo as author
import audio_demo_capture as capture
import nw12a_archive_authority as custody
import nw12a_side_verify as facts
import nw12a_verdict as verdict
import nw12a_verdict_bootstrap as bootstrap

from test_dependency_closure_and_accounting import build_synthetic_pe64
from test_nw05_export import _make_dxc


def _zip(rows):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for name, value in rows.items():
            z.writestr(name, value)
    return out.getvalue()


def _frames(output, authored):
    output.mkdir()
    frames, thumbs = [], []
    for index, tick in enumerate(facts._TICKS):
        # The first two ticks repeat full content. Tick three changes raw
        # alpha only, and tick four changes RGB outside the sampled interior.
        # Others have different interiors: none of these edges is reversible.
        phase = 0 if index < 4 else index
        border = (126, 43+phase, 201)
        stripe = (25+phase, 172, 75)
        row = bytes(border)*380 + bytes(stripe)*1540
        corner = (127, *border[1:]) if index == 3 else border
        rgb = bytes(corner) + row[3:] + row*1079
        alpha = 0.5 if index == 2 else 1.0
        packed = [struct.pack("<4f", *(v / 255 for v in color), alpha) for color in (border, stripe, corner)]
        raw_row = packed[0]*380 + packed[1]*1540
        raw_hash = hashlib.sha256(packed[2] + raw_row[16:])
        for _ in range(1079):
            raw_hash.update(raw_row)
        extrema = [v for color in packed for v in struct.unpack("<4f", color)[:3]]
        # Exact independent metric sample, with truthful synthetic values.
        points = [int(1920 * (0.05 + 0.90 * (sx + 0.5) / 128)) for sx in range(128)]
        interior = b"".join(bytes(border if x < 380 else stripe) for x in points)*72
        name = f"frame-{tick:07d}.png"
        capture.write_png(output / name, rgb, 1920, 1080)
        frame = {"tick":tick, "seconds":tick/48000, "png":name, "width":1920, "height":1080,
                 "rgba32f_sha256":raw_hash.hexdigest(), "finite_rgba32f":True,
                 "png_sha256":facts.sha((output / name).read_bytes()), "rgb8_sha256":facts.sha(rgb),
                 "rgb_min":min(extrema), "rgb_max":max(extrema),
                 "interior_distinct_colors":2, "interior_sha256":facts.sha(interior)}
        frames.append(frame)
        thumb, height = capture.thumbnail(rgb, 1920, 1080)
        thumbs.append((tick, thumb))
    capture.contact_sheet(output / "contact-sheet.png", thumbs, height)
    (output / "capture.log").write_bytes(b"synthetic parser fixture, no native observation")
    (output / "capture-report.json").write_bytes(facts.canonical(
        {"status":"passed", "binding":authored, "frames":frames}))
    return frames, {p.name:p.read_bytes() for p in output.iterdir()}


def _state(context):
    plan = {"revision":context["revision"], "tree":context["tree"], "base":context["base"],
            "id":context["plan"], "event":"pull_request", "delivery":"examples",
            "nw12a_side_proof":{"role":"nw12a_side_proof.v1", "pr":47, "required":True,
                               "delivery":"examples","head":context["head"]}}
    before = lambda seconds: f"2026-01-10T08:11:{seconds:02d}Z"
    run = {"id":25, "run_attempt":1,"event":"pull_request","path":verdict.WORKFLOW,
           "repository":{"full_name":verdict.REPO}, "head_repository":{"full_name":verdict.REPO},
           "head_sha":context["head"], "run_started_at":before(0),
           "pull_requests":[{"number":47, "head":{"sha":context["head"]},
                             "base":{"ref":"main","sha":context["base"]}}]}
    return plan, run, before


@pytest.fixture
def parser_product(tmp_path):
    temporary = tmp_path / "synthetic"
    temporary.mkdir()
    assets, song, roles, expected = facts.expected_source(ROOT)
    artifacts = author._export_outputs(temporary / "fixture-export", score=author.SCORE, template=None,
                                      dxc=_make_dxc(temporary / "test-dxc"), test=True)
    release = {label:(assets / label).read_bytes() for label in ("README.txt","PLAY-NEON-BREACH.cmd")}
    # Use the real authoring transformations for fixture claims, not facts.expected_source.
    table = {**expected, "scene_source_sha256": {
        str(k):facts.sha(v.encode("ascii")) for k,v in author.story_sources(author.load_story()).items()}}
    release["CUE-TABLE.json"] = facts.canonical(table)
    for role, art in artifacts.items():
        manifest = dict(art.manifest)
        manifest["dependencies_source"] = "specialized-pe-imports"
        author.export._refresh_manifest_sha256(manifest)
        manifest_bytes = json.dumps(manifest, indent=2, sort_keys=True).encode()
        plain = build_synthetic_pe64([x+".dll" for x in manifest["retained"]["dependencies"]])
        release[facts._EXES[role]] = author.export.embed_package(plain, art.package_bytes, manifest_bytes)
    sums = lambda: "".join(f"{facts.sha(release[name])}  {name}\n" for name in sorted(set(release)-{"SHA256SUMS.txt"})).encode()
    release["SHA256SUMS.txt"] = sums()
    diagnostic_pe = release["neon-breach.exe"]
    # Distinct inert diagnostic PE with the same NWP and manifest byte-for-byte.
    plain, embedded, manifest = facts.open_overlay(diagnostic_pe)
    diagnostic_pe = author.export.embed_package(plain[:4]+b"\x01"+plain[5:], embedded, manifest)
    identity = capture.embedded_identity(release["neon-breach.exe"])[2]
    assert identity["nwas_sha256"] == facts.sha(song)
    diagnostic_report = {"exact_release_payload":identity,
                         "release_executable_sha256":facts.sha(release["neon-breach.exe"]),
                         "diagnostic_executable_sha256":facts.sha(diagnostic_pe),"ticks":list(facts._TICKS)}
    diagnostic = {"neon-breach-capture.exe":diagnostic_pe, "capture-build.json":facts.canonical(diagnostic_report)}
    probe = build_synthetic_pe64(["dxgi.dll"])
    context = {"run":25,"attempt":1,"revision":"a"*40,"tree":"b"*40,"base":"c"*40,
               "head":"d"*40,"plan":"e"*64,"producer":"windows-native-proofs"}
    receipt = {"context":context,"role":"nw12a_side_proof.v1","runtime_executed":False,
               "members":{"release":{k:facts.sha(v) for k,v in release.items()},
                          "diagnostic":{k:facts.sha(v) for k,v in diagnostic.items()}},
               "warp_probe":{"source_sha256":facts.sha((ROOT/"tools/ci/nw12a_warp_probe.cpp").read_bytes()),
                             "executable_sha256":facts.sha(probe)},"release_identity":identity}
    inputs = {**{f"nw12a/release/{k}":v for k,v in release.items()},
              **{f"nw12a/diagnostic/{k}":v for k,v in diagnostic.items()},
              "nw12a/producer.json":facts.canonical(receipt),"nw12a/nw12a-warp-probe.exe":probe}
    seal = {"source":context["revision"], "tree":context["tree"], "plan":context["plan"],
            "configuration":"generated", "files":{k:facts.sha(v) for k,v in inputs.items()}}
    inputs["ci-payload.json"] = facts.canonical(seal)
    generated = {"id":70,"inventory_sha256":facts.sha(facts.canonical(seal))}
    lid = "ABCD1234:00000001"
    observations = {}
    for role, (path, fields) in roles.items():
        exe = diagnostic_pe if role == "diagnostic" else release[path]
        observations[role] = {"exit":0, "manifest":"1","pe_sha256":facts.sha(exe),
                              "requested_luid":lid,"selected_luid":lid,"stdout_sha256":"a"*64,
                              "stderr_sha256":"b"*64, "image_fnv64":"c"*16, **fields}
    frames, preview = _frames(temporary / "fixture-preview", diagnostic_report)
    runtime = {"context":context,"generated":generated,"role":"nw12a_side_proof.v1","physical_execution":False,
               "release_identity":identity,"observations":observations,"preview_frames":frames,
               "preview_members":{k:facts.sha(v) for k,v in preview.items()},
               "runtime_budget_seconds":90,"runtime_elapsed_ms":20,
               "warp":{"v":1,"software":True,"method":"EnumWarpAdapter","feature_level":"12_0",
                       "executable_sha256":facts.sha(probe),"adapter_luid":lid,"stdout_sha256":"a"*64}}
    return inputs, runtime, context, generated, release, preview


def _service_fixture(directory, product, *, delivery="examples"):
    inputs, runtime, context, generated, release, preview = product
    plan, run, seconds = _state(context)
    plan["delivery"] = plan["nw12a_side_proof"]["delivery"] = delivery
    plan_id, revision = plan["id"], plan["revision"]
    archives = {70:_zip(inputs), 71:_zip({"runtime-proof.json":facts.canonical(runtime)})}
    routes = {71:("runtime", f"nw12a-runtime-proof-{revision}-attempt-1", 7, 20,
                   facts.sha(facts.canonical(runtime)))}
    if delivery == "examples":
        archives.update({72:_zip(release), 73:_zip(preview)})
        for k, role, number, start in ((72,"release",9,24),(73,"preview",11,28)):
            routes[k] = (role, f"{verdict.ROLE_NAMES[role]}-{revision}-{plan_id}-attempt-1",
                         number, start, facts.sha(archives[k]))
    def step(name, number, start, end):
        return {"name":name, "number":number,"status":"completed","conclusion":"success",
                "started_at":seconds(start),"completed_at":seconds(end)}
    peer_steps = [step("Require actual NW-05 and NW-09 peer runtime passes for NW12A side delivery",3,8,12),
                  step("Smoke-test exact NW12A release and chapters and capture its same-package preview",5,13,19)]
    def artifact(k,name,start):
        return {"id":k,"name":name,"workflow_run":{"id":25},"expired":False,"created_at":seconds(start),
                "digest":"sha256:"+facts.sha(archives[k]),"size_in_bytes":len(archives[k])}
    artifact_rows = {70:artifact(70, f"nw01-runtime-smoke-inputs-1-{plan_id}-{generated['inventory_sha256']}", 3)}
    for k,(role,name,number,start,marker_digest) in routes.items():
        artifact_rows[k] = artifact(k,name,start+1)
        peer_steps.extend([step(verdict.UPLOADS[role],number,start,start+2),
                           step(f"Ready nw12a-{role} {plan_id} {k} {marker_digest}",number+1,start+2,start+3)])
    own = [step("Upload current-head runtime-smoke inputs",1,2,4),
           step(f"Ready generated {plan_id} 70 {generated['inventory_sha256']}",2,4,5),
           step("Record exact-source completion",3,5,6)]
    jobs = [{"name":job,"run_id":25,"run_attempt":1,"status":"completed","conclusion":"success","id":number,
             "steps":step_rows,"completed_at":seconds(end)}
            for job,number,step_rows,end in (("windows-native-proofs",111,own,7),("generated-runtime",112,peer_steps,32))]
    env = {"PLAN":json.dumps(plan),"GITHUB_REPOSITORY":verdict.REPO,"GITHUB_EVENT_NAME":"pull_request",
           "GITHUB_RUN_ID":"25","GITHUB_RUN_ATTEMPT":"1","NW12A_GENERATED_ID":"70",
           "NW12A_GENERATED_DIGEST":generated["inventory_sha256"],"GH_TOKEN":"inert-offline-fixture"}
    paths = {"/actions/runs/25/attempts/1":run, "/actions/runs/25/artifacts?per_page=100&page=1":
             {"total_count":len(artifact_rows),"artifacts":list(artifact_rows.values())}}
    paths.update({f"/actions/artifacts/{k}":v for k,v in artifact_rows.items()})
    directory.mkdir()
    for k, raw in archives.items():
        (directory / f"{k}.zip").write_bytes(raw)
    return {"env":env,"paths":paths,"jobs":jobs}


def _intercept_service(module, facts, spec, directory):
    """Only external endpoints and the physical calibration are fixture doubles."""
    class Service:
        def __init__(self, repo, token, end):
            assert repo == "Bateriusz/nodewerk" and token == "inert-offline-fixture"
            self.end, self.token = end, token
        def jobs(self, run, attempt):
            assert (run, attempt) == (25, 1)
            return spec["jobs"]
        def get(self, path):
            return spec["paths"][path]
    class Downloads:
        def open(self, request, timeout):
            url = request.full_url
            assert url.startswith("https://api.github.com/repos/Bateriusz/nodewerk/actions/artifacts/")
            assert 0 < timeout <= 20 and request.get_header("Authorization") == "Bearer inert-offline-fixture"
            identifier, suffix = url.rsplit("/", 2)[-2:]
            assert identifier in {"70","71","72","73"} and suffix == "zip"
            return io.BytesIO((directory / (identifier + ".zip")).read_bytes())
    module.Api = Service
    module.build_opener = lambda handler: Downloads()
    # There is deliberately no calibration blob even in the test's immutable Git
    # snapshot. Real evidence cannot use this Python fixture-only test seam.
    facts._tracked_calibration = lambda snapshot: {"runtime_seconds":90}


def test_complete_explicit_verify_live_from_exact_git_snapshot_through_real_archive_and_raster_entry(
    tmp_path, parser_product
):
    import inspect
    import textwrap

    git = Path(shutil.which("git")).resolve()
    source, tree, objects = subprocess.check_output(
        [str(git),"rev-parse","HEAD","HEAD^{tree}","--git-path","objects"],cwd=ROOT,text=True,
    ).splitlines()
    objects = (ROOT / objects).resolve()
    dest, evidence = tmp_path / "tested-snapshot", tmp_path / "result"
    enrolled = tuple(p for p in bootstrap.ROOT_PATHS if p != "ci/nw12a-hosted-admission.v1.json")
    receipt = custody.snapshot_tree(git_executable=git, object_directory=objects, revision=source, tree=tree,
                                    enrolled_paths=enrolled, destination=dest, checkout_root=ROOT,
                                    evidence_root=evidence)
    custody.recheck_snapshot(dest, receipt, revision=source, tree=tree, enrolled_paths=enrolled)
    assert {p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file()} == set(enrolled)
    assert not (dest / "ci/nw12a-hosted-admission.v1.json").exists()
    fixture = tmp_path / "api-source"
    inputs, runtime, context, generated, release, preview = copy.deepcopy(parser_product)
    context.update(revision=source, tree=tree)
    producer = facts.typed_json(inputs["nw12a/producer.json"])
    producer["context"] = context
    inputs["nw12a/producer.json"] = facts.canonical(producer)
    seal = facts.typed_json(inputs["ci-payload.json"])
    seal.update(source=source, tree=tree)
    seal["files"]["nw12a/producer.json"] = facts.sha(inputs["nw12a/producer.json"])
    inputs["ci-payload.json"] = facts.canonical(seal)
    generated["inventory_sha256"] = facts.sha(inputs["ci-payload.json"])
    runtime.update(context=context, generated=generated)
    spec = _service_fixture(fixture, (inputs,runtime,context,generated,release,preview))
    # Separate real stock multipart model drives the lazy reader branch; the
    # original NW12A fixtures themselves do not select this main-reader feature.
    from test_nw06_raster_package import raster_source_model
    (fixture / "multipart.nwp").write_bytes(facts.nwp.encode_package(raster_source_model("theta/wormhole.nwgraph")))
    record = fixture / "service.json"
    record.write_text(json.dumps(spec), encoding="utf-8")
    # A distinct isolated child, with exactly sealed paths and stdlib only, calls
    # the production entry point, not a full-checkout path or pytest import.
    launcher = "import io, json, os, runpy, sys\nfrom pathlib import Path\n"
    launcher += textwrap.dedent(inspect.getsource(_intercept_service))
    launcher += '''
snapshot, evidence, fixture = map(Path, sys.argv[1:])
sys.path[:0] = [str(snapshot / "tools"), str(snapshot / "tools/ci")]
import nw12a_verdict as verdict, nw12a_side_verify as facts
spec=json.loads((fixture/"service.json").read_text())
os.environ.update(spec["env"])
_intercept_service(verdict, facts, spec, fixture)
sys.argv=[str(snapshot/"tools/ci/nw12a_verdict_entry.py"),str(snapshot),str(evidence)]
runpy.run_path(sys.argv[0], run_name="__main__")
import nwp_package
wire=(fixture/"multipart.nwp").read_bytes()
parsed=nwp_package.decode_package(wire, allow_dev=False)
assert any(p.type == "raster_parts_v2" for p in parsed.parameters)
assert nwp_package.encode_package(parsed) == wire
for name in ("nwp_raster", "nwp_raster_multipart", "nw06_multipart_layout", "nwp_package"):
    assert Path(sys.modules[name].__file__).is_relative_to(snapshot), name
assert "audio_demo" not in sys.modules and "nw05_export" not in sys.modules
'''
    result = subprocess.run([sys.executable,"-I","-B","-S","-c",launcher,str(dest),str(evidence),str(fixture)],
                            env={}, cwd=tmp_path,check=False,timeout=120,capture_output=True,text=True)
    assert result.returncode == 0, result.stderr
    assert {p.name for p in evidence.iterdir()} == {"generated.zip","runtime.zip","release.zip","preview.zip"}
    assert "independently decoded both explicit archives" in result.stdout
    a, b = runtime["preview_frames"][:2]
    assert a["tick"] != b["tick"] and a["png"] != b["png"]
    assert preview[a["png"]] == preview[b["png"]]
    assert all(a[k] == b[k] for k in ("rgba32f_sha256","rgb8_sha256","png_sha256","interior_sha256"))
    alpha, corner = runtime["preview_frames"][2:4]
    assert alpha["rgba32f_sha256"] != a["rgba32f_sha256"]
    assert alpha["rgb8_sha256"] == a["rgb8_sha256"] and preview[alpha["png"]] == preview[a["png"]]
    assert corner["rgb8_sha256"] != a["rgb8_sha256"] and corner["interior_sha256"] == a["interior_sha256"]


def test_full_service_rejects_rest_inventory_vs_upload_mark_and_stream_digest(
    tmp_path, parser_product, monkeypatch
):
    directory = tmp_path / "service"
    spec = _service_fixture(directory, parser_product)
    # monkeypatch restores the production boundary even if verification raises.
    for finding in ("inventory-vs-get", "bad-rest-prefix", "bad-upload-form", "bad-upload-value", "wrong-zip-bytes"):
        changed = copy.deepcopy(spec)
        artifact = dict(changed["paths"]["/actions/artifacts/72"])
        changed["paths"]["/actions/artifacts/72"] = artifact
        if finding == "inventory-vs-get":
            artifact["digest"] = "sha256:" + "7"*64
        elif finding == "bad-rest-prefix":
            artifact["digest"] = artifact["digest"][7:]
        elif finding in ("bad-upload-form","bad-upload-value"):
            marker = next(s for s in changed["jobs"][1]["steps"] if s["name"].startswith("Ready nw12a-release "))
            prefix, digest = marker["name"].rsplit(" ",1)
            marker["name"] = prefix + " " + ("sha256:" + digest if finding == "bad-upload-form" else "7"*64)
        else:
            # Retain valid metadata/marker but use unequal stream bytes of the same length.
            old = (directory/"72.zip").read_bytes()
            (directory/"72.zip").write_bytes(bytes([old[0]^1]) + old[1:])
        with monkeypatch.context() as patch:
            patch.setattr(verdict,"Api",verdict.Api)
            patch.setattr(verdict,"build_opener",verdict.build_opener)
            patch.setattr(facts,"_tracked_calibration",facts._tracked_calibration)
            _intercept_service(verdict, facts, changed, directory)
            with pytest.raises(ValueError, match="digest|Actions metadata|archive metadata|immutable role marker"):
                verdict.verify_live(ROOT, tmp_path/finding, changed["env"])


def test_no_delivery_uses_exact_frame_receipt_not_pixel_claim_and_refuses_resealed_faults(
    tmp_path, parser_product, monkeypatch
):
    inputs, runtime, context, generated, *_ = parser_product
    directory = tmp_path / "service-none"
    spec = _service_fixture(directory, parser_product, delivery="none")
    with monkeypatch.context() as patch:
        patch.setattr(verdict,"Api",verdict.Api)
        patch.setattr(verdict,"build_opener",verdict.build_opener)
        patch.setattr(facts,"_tracked_calibration",facts._tracked_calibration)
        patch.setattr(facts,"preview_decodes",lambda *a, **kw: pytest.fail("none cannot claim decoded pixel data"))
        _intercept_service(verdict, facts, spec, directory)
        verdict.verify_live(ROOT, tmp_path/"none-verify", spec["env"])
    assert {p.name for p in (tmp_path/"none-verify").iterdir()} == {"generated.zip","runtime.zip"}
    monkeypatch.setattr(facts,"_tracked_calibration",lambda _:{"runtime_seconds":90})
    for fault in ("uniform", "unchanged", "omit",
                  "wrong-tick", "wrong-name", "wrong-dim", "bad-minmax", "bad-seconds",
                  "bad-color-type", "bad-color-range", "bad-hash", "duplicate-name",
                  "invented-metric", "extra-frame"):
        changed = copy.deepcopy(runtime)
        a,b = changed["preview_frames"][:2]
        if fault == "uniform":
            for row in changed["preview_frames"]:
                row["interior_distinct_colors"] = 1
        elif fault == "unchanged":
            for row in changed["preview_frames"]:
                row["interior_sha256"] = a["interior_sha256"]
        elif fault == "omit":
            changed["preview_frames"].pop()
        elif fault == "wrong-tick":
            b["tick"] += 800
        elif fault == "wrong-name":
            changed["preview_members"][b["png"]] = a["png_sha256"]
            a["png"] = b["png"]
        elif fault == "wrong-dim":
            b["width"] = 1919
        elif fault == "bad-minmax":
            b["rgb_min"] = b["rgb_max"]+0.1
        elif fault == "bad-seconds":
            b["seconds"] += 0.001
        elif fault == "bad-color-type":
            b["interior_distinct_colors"] = True
        elif fault == "bad-color-range":
            b["interior_distinct_colors"] = 9217
        elif fault == "bad-hash":
            b["interior_sha256"] = "f"*63
        elif fault == "duplicate-name":
            b["png"] = a["png"]
            b["png_sha256"] = a["png_sha256"]
        elif fault == "invented-metric":
            b["new_positive_flag"] = True
        else:
            changed["preview_frames"].append(dict(b))
        with pytest.raises(ValueError, match="preview"):
            facts.verify_cases(inputs, changed, context, generated, snapshot=ROOT)


def test_full_no_delivery_allows_exact_repeated_content_but_not_sealed_role_replay(
    tmp_path, parser_product, monkeypatch
):
    inputs, runtime, context, generated, release, preview = parser_product
    first, repeat = runtime["preview_frames"][:2]
    assert first["tick"] != repeat["tick"] and first["png"] != repeat["png"]
    assert preview[first["png"]] == preview[repeat["png"]]
    assert all(first[k] == repeat[k] for k in ("rgba32f_sha256","rgb8_sha256","png_sha256","interior_sha256"))
    assert len({f["interior_sha256"] for f in runtime["preview_frames"]}) > 1
    assert runtime["observations"]["diagnostic"]["capture_ticks"] == list(facts._TICKS)

    for case, error in ((None,None), ("row-alias","preview tick"), ("child-ack-replay","same-process role"),
                        ("old-attempt","exact transferred original inputs")):
        mutated = copy.deepcopy(runtime)
        if case == "row-alias":
            mutated["preview_frames"][1] = dict(mutated["preview_frames"][0])
        elif case == "child-ack-replay":
            observations = mutated["observations"]["diagnostic"]["capture_ticks"]
            observations[1] = observations[0]
        elif case == "old-attempt":
            mutated["context"]["attempt"] = 2
        _verify_sealed_no_delivery(tmp_path, monkeypatch, case or "repeat", error,
                                  (inputs,mutated,context,generated,release,preview))


def test_full_no_delivery_rejects_resealed_interior_cardinality_and_quantized_extrema(
    tmp_path, parser_product, monkeypatch
):
    inputs, runtime, context, generated, release, preview = parser_product
    for case, error in (("same-digest-different-count","contradictory color counts"),
                        ("one-quantized-color","quantized RGB8 bound"),
                        ("two-quantized-values-per-channel","quantized RGB8 bound")):
        mutated = copy.deepcopy(runtime)
        frame = mutated["preview_frames"][1]
        if case == "same-digest-different-count":
            assert frame["interior_sha256"] == mutated["preview_frames"][0]["interior_sha256"]
            frame["interior_distinct_colors"] = 3
        elif case == "one-quantized-color":
            # 0.5 × 255 is the even-rounding tie 127.5 -> 128; despite
            # strict increase, this entire interval still maps to only 128.
            frame["rgb_min"], frame["rgb_max"] = 0.5, 0.5 + 2**-16
            assert frame["rgb_min"] < frame["rgb_max"]
            assert round(frame["rgb_min"]*255) == round(frame["rgb_max"]*255) == 128
        else:
            frame["rgb_min"], frame["rgb_max"] = 0.5, 0.5 + 2**-7
            assert round(frame["rgb_min"]*255) == 128 and round(frame["rgb_max"]*255) == 129
            frame["interior_distinct_colors"] = 9  # 2^3 = 8 maximum
        _verify_sealed_no_delivery(tmp_path, monkeypatch, case, error,
                                  (inputs,mutated,context,generated,release,preview))


def test_full_no_delivery_rejects_resealed_forward_derivative_conflicts_and_false_change(
    tmp_path, parser_product, monkeypatch
):
    inputs, runtime, context, generated, release, preview = parser_product
    for case, error in (
        ("raw-extrema", "RGBA32F extrema/RGB8"),
        ("raw-rgb8", "RGBA32F extrema/RGB8"),
        ("png-rgb8", "PNG/RGB8"),
        ("rgb8-interior", "RGB8/interior"),
        ("false-change", "RGB8/interior"),
    ):
        mutated = copy.deepcopy(runtime)
        a, b, alpha, corner = mutated["preview_frames"][:4]
        if case == "raw-extrema":
            assert a["rgba32f_sha256"] == b["rgba32f_sha256"]
            b["rgb_max"] = 0.9  # still finite, ordered, and nonuniform
        elif case == "raw-rgb8":
            assert a["rgba32f_sha256"] == b["rgba32f_sha256"]
            b["rgb8_sha256"] = "3"*64
        elif case == "png-rgb8":
            assert a["rgba32f_sha256"] != alpha["rgba32f_sha256"] and a["png_sha256"] == alpha["png_sha256"]
            alpha["rgb8_sha256"] = "3"*64
        elif case == "rgb8-interior":
            assert a["png_sha256"] != corner["png_sha256"] and a["rgba32f_sha256"] != corner["rgba32f_sha256"]
            corner["rgb8_sha256"] = a["rgb8_sha256"]
            corner["interior_sha256"] = "3"*64
        else:
            # Keep all distinct tick names/acknowledgments, then reseal the
            # single interior lie for eleven otherwise identical images.
            for frame in mutated["preview_frames"]:
                for key in ("rgba32f_sha256", "png_sha256", "rgb8_sha256", "rgb_min", "rgb_max",
                            "interior_sha256", "interior_distinct_colors"):
                    frame[key] = a[key]
                mutated["preview_members"][frame["png"]] = frame["png_sha256"]
            mutated["preview_frames"][-1]["interior_sha256"] = "3"*64
        _verify_sealed_no_delivery(tmp_path, monkeypatch, case, error,
                                  (inputs,mutated,context,generated,release,preview))


def _verify_sealed_no_delivery(tmp_path, monkeypatch, name, error, product):
    directory = tmp_path / f"service-{name}"
    evidence = tmp_path / f"verification-{name}"
    spec = _service_fixture(directory, product, delivery="none")
    assert {p.name for p in directory.iterdir()} == {"70.zip","71.zip"}
    with monkeypatch.context() as patch:
        patch.setattr(verdict,"Api",verdict.Api)
        patch.setattr(verdict,"build_opener",verdict.build_opener)
        patch.setattr(facts,"_tracked_calibration",facts._tracked_calibration)
        patch.setattr(facts,"preview_decodes",lambda *a, **kw: pytest.fail("none cannot decode preview pixels"))
        _intercept_service(verdict, facts, spec, directory)
        if error is None:
            verdict.verify_live(ROOT, evidence, spec["env"])
        else:
            with pytest.raises(ValueError, match=error):
                verdict.verify_live(ROOT, evidence, spec["env"])
    assert {p.name for p in evidence.iterdir()} == {"generated.zip","runtime.zip"}


def test_independent_full_authored_commitments_reject_same_shape_resealed_side_claims(parser_product):
    inputs, runtime, context, generated, release, _ = parser_product
    for fault in ("finale_sha256","score_kind","nwas_sha256","scene_source_sha256",
                  "typed_frame_ticks","extra","wrong_cue"):
        changed = facts.typed_json(release["CUE-TABLE.json"])
        if fault in {"nwas_sha256","finale_sha256"}:
            changed[fault] = "9"*64
        elif fault == "score_kind":
            changed[fault] = "authorized_arrangement"
        elif fault == "scene_source_sha256":
            changed[fault]["2"] = "9"*64
        elif fault == "typed_frame_ticks":
            changed["frame_ticks"] = 800.0
        elif fault == "extra":
            changed["not_a_contract_field"] = True
        else:
            changed["cues"][0]["sample"] += 800
        resealed = dict(release)
        resealed["CUE-TABLE.json"] = facts.canonical(changed)
        resealed["SHA256SUMS.txt"] = "".join(f"{facts.sha(resealed[name])}  {name}\n"
                                             for name in sorted(set(resealed)-{"SHA256SUMS.txt"})).encode()
        new = {**inputs, **{f"nw12a/release/{k}":v for k,v in resealed.items()}}
        receipt = facts.typed_json(new["nw12a/producer.json"])
        receipt["members"]["release"] = {k:facts.sha(v) for k,v in resealed.items()}
        new["nw12a/producer.json"] = facts.canonical(receipt)
        with pytest.raises(ValueError, match="complete authored cue"):
            facts.verify_cases(new,runtime,context,generated,snapshot=ROOT)

    # The same-shape score may remain syntactically valid even after all PE,
    # package, and manifest checksums are rebuilt; the enrolled NWAS still wins.
    from dataclasses import replace
    _, exact_nwas, _, _ = facts.expected_source(ROOT)
    pe, product, manifest = facts.open_overlay(release["neon-breach.exe"])
    story = author.load_story()
    score = json.loads(author.SCORE.read_bytes())
    score["notes"][0][3] -= 1
    changed_nwas = author.audio_song.compile_song(
        {"version":1,"duration_ticks":story["duration_ticks"],
         "events":author._events(score, story, include_effects=True)})
    assert changed_nwas != exact_nwas and len(changed_nwas) == len(exact_nwas)
    altered = facts.nwp.encode_package(replace(facts.nwp.decode_package(product), audio_song=changed_nwas))
    changed_pe = author.export.embed_package(pe, altered, manifest)
    with pytest.raises(ValueError, match="frozen graph, history or track"):
        facts._pe_package(changed_pe, "neon-breach", exact_nwas)
