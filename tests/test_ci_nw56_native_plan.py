"""Local opt-in routing and exact immutable role transport (no CI execution)."""
from copy import deepcopy
import hashlib
from pathlib import Path
import sys
from zipfile import ZipFile

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools/ci"), str(ROOT / "tools")]

import nw56_native_transfer as transfer
import product_plan as pp
from test_ci_product_plan import states

SWATCH, RELOAD = pp.NW56_SWATCH, pp.NW56_RELOAD
B_INPUT, C_INPUT = (pp.NW56_PRIVATE_INPUTS[key][0] for key in (SWATCH, RELOAD))


def make(paths, event="pull_request", profile="none", **kwargs):
    return pp.make(event, paths, "a"*40, "b"*40, "c"*40, profile, **kwargs)


def candidate(paths, event="pull_request", **kwargs):
    return make(paths, event, neutral_qualification=True, **kwargs)


def test_current_nw56_local_routes_are_independent_and_preserve_baseline_scope(tmp_path, monkeypatch):
    known_swatches = ("tools/film_solid_surface.py", "tools/film_solid_postlight.py",
                      "tools/film_wire_numeric.py", "tools/film_scene_table.py",
                      "tools/nw13_geometry.py", "tools/nw20_composition.py",
                      "tools/ci/film_role_demand.py", "schemas/nw13-scene.v1.json")
    known_reload = ("tools/nw06_retained.py", "tools/nw06_retained_contract.py",
                    "tools/nw06_retained_layout.py", "tools/nw06_retained_geometry_recipe.py",
                    "tools/nw06_retained_shaders.py", "tools/nw06_static_retained.py",
                    "tools/nw06_raster.py", "tools/nw06_raster_projection.py",
                    "tools/nw06_multipart_images.py", "tools/nw06_export.py",
                    "schemas/nw06-operator-contracts.v1.json")
    spatial_root = "fixtures/nw06/raster-spatial/"
    prerequisite_fixtures = tuple(spatial_root + member for member in (
        "neutral-off.nwgraph", "neutral-filter-a.nwgraph", "neutral-filter-b.nwgraph",
        "neutral-recipe.json", "provenance.json"))
    prerequisite_helpers = ("tools/ci/bunt_raster_spatial.py", "tools/ci/bunt_raster_spatial_reference.py")
    for path in (B_INPUT, "tools/ci/neutral_rounded_rect_swatches.py", *known_swatches):
        default, local = make([path]), candidate([path])
        assert pp.nw56_selected_roles(local) == (SWATCH,)
        assert local["jobs"]["windows-native-proofs"] and local["nw45_rounded_rect_proof"] is False
        for key in ("section_loft_contract", "share_common_reader", "retained_geometry_pair", "release_samples"):
            assert local[key] == default[key]
        assert local["id"] != default["id"] and SWATCH not in default and RELOAD not in default
    for path in (C_INPUT, "tools/ci/neutral_two_light_reload.py", *known_reload,
                 *prerequisite_fixtures, *prerequisite_helpers):
        default, local = make([path]), candidate([path])
        assert pp.nw56_selected_roles(local) == (RELOAD,)
        assert local["groups"]["core"] and local["jobs"][pp.NATIVE_RASTER_BASE]
        for key in ("section_loft_contract", "share_common_reader", "retained_geometry_pair"):
            assert local[key] == default[key]
        assert SWATCH not in default and RELOAD not in default
        assert local["id"] != default["id"]
    for path in (C_INPUT, *prerequisite_fixtures):
        narrow = candidate([path])
        assert not narrow["jobs"][pp.WHOLE_FILM_JOB] and not narrow["share_common_reader"]
    assert pp.nw56_selected_roles(candidate([B_INPUT, *prerequisite_fixtures])) == (SWATCH, RELOAD)
    assert pp.nw56_selected_roles(candidate([B_INPUT, C_INPUT])) == (SWATCH, RELOAD)
    assert pp.nw56_selected_roles(candidate(["tools/film_solid_surface.py", "tools/nw06_retained_contract.py"])) == (
        SWATCH, RELOAD)
    assert pp.nw56_selected_roles(candidate(["tools/nw06_retained.py", "README.md",
                                             "tests/test_nw07_core.py"])) == (RELOAD,)
    assert pp.nw56_selected_roles(candidate(["tools/film_solid_surface.py", "tools/nw07_export.py"])) == (SWATCH,)
    for shared in ("src/player/package_player.cpp", "tools/film_screen_layers.py", "tools/offline_shader_pack.py"):
        assert pp.nw56_selected_roles(candidate([shared])) == (SWATCH, RELOAD)
        assert not pp.nw56_selected_roles(make([shared]))
    assert pp.nw56_selected_roles(candidate(["unknown/new-engine.marker", B_INPUT])) == (SWATCH, RELOAD)
    assert pp.nw56_selected_roles(candidate([], bad_diff=pp.DIFF_FALLBACK)) == (SWATCH, RELOAD)
    assert pp.nw56_selected_roles(candidate([], "workflow_dispatch")) == (SWATCH, RELOAD)
    for unrelated in ("tests/test_nw07_core.py", "tools/nw07_export.py",
                      "tests/test_nw13_native_uhd_export.py", "samples/nw45-stairwell/end-gallery.nwgraph",
                      spatial_root + "source-filter.nwgraph", spatial_root + "source-recipe.json",
                      spatial_root + "r2-controls.json"):
        assert not pp.nw56_selected_roles(candidate([unrelated]))
    docs = candidate(["README.md"])
    assert docs["docs_only"] and not any(docs["jobs"].values())
    assert not pp.nw56_selected_roles(docs)
    for kwargs in ({"legacy_demo": True}, {"nw23_head":"d"*40}):
        with pytest.raises(ValueError, match="current ordinary engine-only"):
            candidate([C_INPUT], **kwargs)
    with pytest.raises(ValueError, match="current ordinary engine-only"):
        make([], "workflow_dispatch", "film-small", neutral_qualification=True)
    assert SWATCH not in make([], "workflow_dispatch", "film-small")
    assert RELOAD not in make([], "workflow_dispatch", legacy_demo=True)
    # A true classifier/map failure remains comprehensive even when the
    # changed path is entirely inside one known proof's source closure.
    monkeypatch.setattr(pp.impact, "DEFAULT_MAP", tmp_path/"missing-impact-map.json")
    failed_map = candidate(["tools/film_solid_surface.py"])
    assert failed_map["routing_error"] == "impact map unavailable; comprehensive safety fallback"
    assert pp.nw56_selected_roles(failed_map) == (SWATCH, RELOAD)


def test_local_opt_in_revalidation_never_trusts_plan_keys_or_hosted_env(monkeypatch):
    context = ("workflow_dispatch", "a"*40, None, None, "none")
    monkeypatch.setattr(pp, "facts", lambda: context)
    monkeypatch.setattr(pp, "git", lambda *args: "b"*40 if args[-1] == "HEAD^{tree}" else "a"*40)
    monkeypatch.delenv(pp.NW56_MODE_ENV, raising=False)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    original = pp.observed(context)
    pp.check(original)
    assert SWATCH not in original and pp.nw56_selected_roles(original) == ()
    monkeypatch.setenv(pp.NW56_MODE_ENV, pp.NW56_LOCAL_MODE)
    opted = pp.observed(context)
    pp.check(opted)
    assert opted["id"] != original["id"]
    forged = {**opted, RELOAD: False}
    forged["id"] = pp.digest({k: v for k, v in forged.items() if k != "id"})
    with pytest.raises(ValueError, match="independent event"):
        pp.check(forged)
    with pytest.raises(ValueError, match="independent event"):
        pp.check(original)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    with pytest.raises(ValueError, match="only in explicitly selected local"):
        pp.check(opted)
    monkeypatch.delenv(pp.NW56_MODE_ENV)
    pp.check(original)
    with pytest.raises(ValueError, match="independent event"):
        pp.check(opted)


def put_outputs(needs, role, binding):
    outputs = needs[pp.NW56_PROOFS[role][0]]["outputs"]
    outputs.update({role + "_" + key: value for key, value in binding.items()})


def upload_binding(role, i):
    row = {"artifact_id": str(i+40), "archive_sha256": "1"*64, "receipt_sha256": "2"*64}
    if role == RELOAD:
        row["spatial_sha256"] = "3"*64
    else:
        row["reader_attestation_sha256"] = "4"*64
    return row


def test_generic_green_or_an_intact_peer_cannot_qualify_nw56_without_exact_outputs_and_replay():
    plan = candidate([B_INPUT, C_INPUT])
    needs = states(plan)
    for i, role in enumerate((SWATCH, RELOAD)):
        put_outputs(needs, role, upload_binding(role, i))
    pp.check_producer_jobs(plan, needs)  # prerequisite, not a result
    with pytest.raises(ValueError, match="independent role replay"):
        pp.verdict(plan, needs)
    for role, fields in ((SWATCH, ("artifact_id", "archive_sha256", "receipt_sha256", "reader_attestation_sha256")),
                         (RELOAD, ("artifact_id", "archive_sha256", "receipt_sha256", "spatial_sha256"))):
        for field in fields:
            wrong = deepcopy(needs)
            wrong[pp.NW56_PROOFS[role][0]]["outputs"].pop(role + "_" + field)
            with pytest.raises(ValueError, match=role + " immutable upload outputs"):
                pp.verdict(plan, wrong)
    wrong = deepcopy(needs)
    wrong[pp.NATIVE_RASTER_BASE]["result"] = "failure"
    wrong[pp.NATIVE_RASTER_BASE]["outputs"].clear()
    with pytest.raises(ValueError, match="actual=failure"):
        pp.verdict(plan, wrong)


def test_nw56_reload_upload_uses_only_sealed_evidence(tmp_path):
    import neutral_two_light_reload as lights

    # Exercise the actual workflow upload root with the producer's layout.
    # A ZIP rooted at nw56-lights/ was rejected twice by the hosted verifier.
    workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    block = workflow.split("    - name: Upload immutable NW56 " + RELOAD + "\n", 1)[1]
    block = block.split("\n    - name: ", 1)[0]
    upload_path, = [line.strip().removeprefix("path: ") for line in block.splitlines()
                    if line.strip().startswith("path: ")]
    assert upload_path == "${{ runner.temp }}/nw56-lights/evidence/"

    expected = lights.EVIDENCE_FILES | {lights.RECEIPT}
    root = tmp_path / "nw56-lights"
    evidence = root / "evidence"
    for name in expected:
        member = evidence / name
        member.parent.mkdir(parents=True, exist_ok=True)
        member.write_text(name, encoding="utf-8")
    scratch = root / "run"
    scratch.mkdir()
    (scratch / "failure.log").write_text("transient diagnostic", encoding="utf-8")

    def archive_from(folder, name):
        archive = tmp_path / name
        with ZipFile(archive, "w") as package:
            for member in sorted(folder.rglob("*")):
                if member.is_file():
                    package.write(member, member.relative_to(folder).as_posix())
        return archive, hashlib.sha256(archive.read_bytes()).hexdigest(), archive.stat().st_size

    archive, digest, size = archive_from(root, "old.zip")
    with pytest.raises(ValueError, match=r"missing=.*extra=.*duplicates=0"):
        transfer.unpack(archive, tmp_path / "rejected", expected, digest, size)
    assert not (tmp_path / "rejected").exists()

    folder = tmp_path / upload_path.removeprefix("${{ runner.temp }}/")
    archive, digest, size = archive_from(folder, "sealed.zip")
    received = tmp_path / "received"
    transfer.unpack(archive, received, expected, digest, size)
    assert {p.relative_to(received).as_posix() for p in received.rglob("*")
            if p.is_file()} == expected


def test_nw56_transport_binds_current_owner_and_digests_then_invokes_both_verifiers(tmp_path, monkeypatch):
    import neutral_rounded_rect_swatches as swatches
    import neutral_two_light_reload as lights

    env = {"GITHUB_RUN_ID":"320", "GITHUB_RUN_ATTEMPT":"2", "GITHUB_REPOSITORY":"Bateriusz/nodewerk"}
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    identity = transfer.run_identity()
    plan = candidate([B_INPUT,C_INPUT])
    needs = states(plan)
    evidence = {"jobs": [], "artifacts": {}}
    expected = {SWATCH:set(swatches.LIMITS), RELOAD:lights.EVIDENCE_FILES | {lights.RECEIPT}}
    bindings = {}
    actual_checks = []

    for i, role in enumerate(expected):
        archive = tmp_path / (role + ".zip")
        with ZipFile(archive, "w") as package:
            for name in sorted(expected[role]):
                package.writestr(name, name)
        binding = upload_binding(role, i)
        binding["archive_sha256"] = hashlib.sha256(archive.read_bytes()).hexdigest()
        bindings[role] = binding
        put_outputs(needs, role, binding)
        evidence["artifacts"][role] = {"archive":str(archive), "metadata":{
            "id":int(binding["artifact_id"]), "name":transfer.artifact_name(role, plan, identity[1],
                        binding["receipt_sha256"]), "digest":"sha256:"+binding["archive_sha256"],
            "workflow_run":{"id":int(identity[0])}, "expired":False, "size_in_bytes":archive.stat().st_size}}
        steps = [("Upload immutable NW56 "+role, 5), (transfer.attestation_step(role, plan, identity, binding), 6)]
        prerequisite = ("Verify neutral spatial filtering and native hot reload (four 64x48 frames)"
                        if role == RELOAD else "Prepare NW56 stock Release swatch reader")
        steps.insert(0, (prerequisite, 3))
        evidence["jobs"].append({"name":pp.NW56_PROOFS[role][0], "run_id":int(identity[0]),
            "run_attempt":int(identity[1]), "status":"completed", "conclusion":"success",
            "steps":[{"name":n,"number":i,"status":"completed","conclusion":"success"} for n,i in steps]})

    # Transport tests use explicitly controlled archive contents. The existing
    # role suites independently exercise the real package/pixel/reader checks.
    def verified(role, folder, found_plan, *inner):
        assert found_plan == plan
        assert {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()} == expected[role]
        assert inner[0] == bindings[role]["receipt_sha256"]
        prior = "spatial_sha256" if role == RELOAD else "reader_attestation_sha256"
        assert inner[1] == bindings[role][prior]
        actual_checks.append(role)

    monkeypatch.setattr(swatches, "verify", lambda *args: verified(SWATCH,*args))
    monkeypatch.setattr(lights, "verify", lambda *args: verified(RELOAD,*args))
    pp.verdict(plan, needs, nw56_evidence=evidence)
    assert actual_checks == [SWATCH, RELOAD]
    wrong = deepcopy(evidence)
    wrong["jobs"][1]["run_attempt"] = 1
    with pytest.raises(ValueError, match="exact current attempt"):
        pp.verdict(plan, needs, nw56_evidence=wrong)
    wrong = deepcopy(evidence)
    wrong["jobs"][1]["steps"][1]["conclusion"] = "skipped"
    with pytest.raises(ValueError, match="successful exact upload"):
        pp.verdict(plan, needs, nw56_evidence=wrong)
    wrong_reader = deepcopy(needs)
    wrong_reader[pp.NW56_PROOFS[SWATCH][0]]["outputs"][SWATCH+"_reader_attestation_sha256"] = "8"*64
    with pytest.raises(ValueError, match="successful exact upload"):
        pp.verdict(plan, wrong_reader, nw56_evidence=evidence)
    wrong = deepcopy(evidence)
    wrong["jobs"][0]["steps"][0]["conclusion"] = "skipped"
    with pytest.raises(ValueError, match="successful exact upload"):
        pp.verdict(plan, needs, nw56_evidence=wrong)
    wrong = deepcopy(evidence)
    wrong["jobs"][1]["steps"][0]["conclusion"] = "skipped"
    with pytest.raises(ValueError, match="successful exact upload"):
        pp.verdict(plan, needs, nw56_evidence=wrong)
    wrong = deepcopy(evidence)
    wrong["artifacts"][RELOAD]["metadata"]["digest"] = "sha256:" + "f"*64
    with pytest.raises(ValueError, match="service digest"):
        pp.verdict(plan, needs, nw56_evidence=wrong)
    wrong = deepcopy(evidence)
    wrong["artifacts"][RELOAD]["metadata"]["name"] = wrong["artifacts"][SWATCH]["metadata"]["name"]
    with pytest.raises(ValueError, match="wrong attempt name"):
        pp.verdict(plan, needs, nw56_evidence=wrong)
    wrong = deepcopy(evidence)
    wrong["artifacts"].pop(RELOAD)
    with pytest.raises(ValueError, match="selected role archives"):
        pp.verdict(plan, needs, nw56_evidence=wrong)

    def rejected(*_):
        raise ValueError("actual reload semantic rejection")

    monkeypatch.setattr(lights, "verify", rejected)
    with pytest.raises(ValueError, match="actual reload semantic rejection"):
        pp.verdict(plan, needs, nw56_evidence=evidence)
    good_archive = Path(evidence["artifacts"][RELOAD]["archive"])
    changed = bytearray(good_archive.read_bytes())
    changed[0] ^= 1
    good_archive.write_bytes(changed)
    with pytest.raises(ValueError, match="archive bytes differ"):
        pp.verdict(plan, needs, nw56_evidence=evidence)
