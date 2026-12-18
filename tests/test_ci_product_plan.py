from pathlib import Path
import json
import os
import re
import subprocess
import sys
import pytest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools/ci'))
import product_plan as pp
import payload

def plan(files,event="pull_request",profile="none"):
    return pp.make(event,files,'a'*40,'b'*40,'c'*40,profile)
def legacy_plan(files,event="pull_request",profile="none"):
    # Model retained historical proof ownership only, never the observed current plan.
    return pp.make(event,files,'a'*40,'b'*40,'c'*40,profile,legacy_demo=True)
def states(p):
    needs={"plan":{"result":"success"}, **{k:{"result":"success" if v else "skipped",
        "outputs":{"receipt":pp.digest([p["id"],k,p["revision"],p["tree"]])}} for k,v in p["jobs"].items()}}
    for key in ("product","cube","cube1080p","cube1440p","cube2160p","nw23_input"):
        needs["windows-production"]["outputs"][key]="1"*64
    needs["windows-production"]["outputs"]["nw23_input_id"]="101"
    needs["windows-nw23-proof"]["outputs"].update(comparison="2"*64,comparison_id="102")
    needs[pp.WHOLE_FILM_JOB]["outputs"].update(signal="3"*64,signal_id="103",rings="5"*64,rings_id="105")
    if p.get("section_loft_proof"):needs[pp.WHOLE_FILM_JOB]["outputs"].update(loft="6"*64,loft_id="106")
    if p.get("section_loft_contract"):needs[pp.WHOLE_FILM_JOB]["outputs"].update(bounded_loft="8"*64,bounded_loft_id="108")
    if p.get("share_common_reader"):needs[pp.NATIVE_RASTER_BASE]["outputs"].update(common_reader="9"*64,common_reader_id="109")
    if p.get("retained_geometry_pair"):
        needs[pp.NATIVE_RASTER_BASE]["outputs"].update(retained_geometry="0"*64,retained_geometry_id="110")
    if p.get("retained_groups_pair"):
        needs[pp.NATIVE_RASTER_BASE]["outputs"].update(retained_groups="1"*64,retained_groups_id="111")
    if p.get("point_shadow_pair"):
        needs[pp.NATIVE_RASTER_BASE]["outputs"].update(point_shadow="d"*64,point_shadow_id="113")
    if p.get("retained_sampling_pair"):
        needs[pp.NATIVE_RASTER_BASE]["outputs"].update(retained_sampling="b"*64,retained_sampling_id="112",
                                                    retained_sampling_archive="c"*64)
    if p.get("nw45_rounded_rect_proof"):
        needs["windows-native-proofs"]["outputs"].update(isolated_wall="7"*64,isolated_wall_id="107")
    needs[pp.release_samples.JOB]["outputs"].update(samples="4"*64,samples_id="104")
    if "windows-production-native" in needs:
        needs["windows-production-native"]["outputs"]["product"]="1"*64
    if pp.release_samples.SHARD_JOB in needs:
        needs[pp.release_samples.SHARD_JOB]["outputs"].update(samples="c"*64,samples_id="120")
    if p.get("nw11_specialized_policy") == pp.NW11_SPECIALIZED_POLICY:
        needs["gpu-runtime"]["outputs"].update(mesh_execution=pp.NW11_PHYSICAL_REQUIRED,
                                               ray_execution=pp.NW11_PHYSICAL_REQUIRED)
    return needs

START004_INPUTS = (
    "fixtures/whole_film/candytron-start004-raster/start004-projection.nwgraph",
    "fixtures/whole_film/candytron-start004-raster/source-authority.json",
    "fixtures/whole_film/projection-translation/neutral.nwgraph",
    "fixtures/whole_film/projection-translation/neutral-film.nwgraph",
    "fixtures/whole_film/projection-translation/neutral-clock.song.json",
)

DEBRIS_SAMPLED_INPUTS = (
    "tools/ci/debris_clothing_native.py", "tools/ci/debris_sampled_init.py",
    "tests/test_nw06_retained_clothing_native.py", "tests/test_nw06_retained_sampled_native.py",
    "fixtures/nw06/retained-sampled/proposed-neutral.nwgraph",
    "fixtures/nw06/retained-sampled/proposed-source.nwgraph",
    "fixtures/nw06/retained-sampled/proposed-source-edited.nwgraph",
    "fixtures/nw06/retained-sampled/sampled-controls.json",
)

def _debris_condition(p, *, source="success", setup="success", cancelled=False, historical=True, explicit_source=None):
    ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    step = next(s for s in ci.split("\n    - ") if "id: debris_clothing_observation\n" in s)
    expression = re.search(r"(?m)^      if: >-\n((?:        .*\n)+)", step)[1].strip()
    expression = expression.removeprefix("${{").removesuffix("}}")
    # The retained observer is now reachable only for an explicitly selected
    # historical checkout which predates the new native raster owner.
    expression = expression.replace("inputs.source != ''", "explicit_source")
    expression = expression.replace('contains(toJSON(fromJSON(needs.plan.outputs.plan).jobs), \'"windows-native-raster-base":\')', "current_owner")
    expression = expression.replace("fromJSON(needs.plan.outputs.plan).verification_policy", "policy")
    expression = expression.replace("fromJSON(needs.plan.outputs.plan).groups.core", "core")
    expression = expression.replace("fromJSON(needs.plan.outputs.plan).release_samples['debris-village-study']", "debris")
    expression = expression.replace("steps.planned_native_source.outcome", "source")
    expression = expression.replace("steps.pinned_native_setup.outcome", "setup")
    expression = re.sub(r"!(?!=)", " not ", expression.replace("&&", " and ").replace("||", " or "))
    assert "timeout-minutes: 12\n" in step and "--offline-frame-wait-ms" not in step
    jobs = dict(p["jobs"])
    if historical:
        jobs.pop(pp.NATIVE_RASTER_BASE, None)
    return bool(eval(" ".join(expression.split()), {"__builtins__": {}}, dict(
        policy=p.get("verification_policy"), core=p["groups"]["core"], debris="debris-village-study" in p["release_samples"],
        explicit_source=historical if explicit_source is None else explicit_source,
        current_owner=pp.NATIVE_RASTER_BASE in jobs,
        source=source, setup=setup, cancelled=lambda: cancelled)))


@pytest.mark.parametrize("path", DEBRIS_SAMPLED_INPUTS)
def test_debris_sampled_isolated_inputs_select_existing_native_and_portable_owners(path):
    assert set(DEBRIS_SAMPLED_INPUTS) == pp.release_samples.DEBRIS_NATIVE_INPUTS
    p = legacy_plan([path])
    assert p["groups"]["core"] and p["jobs"]["windows-native-proofs"] and p["jobs"]["portable-contracts"]
    assert _debris_condition(p), path
    assert not _debris_condition(p, historical=False)
    assert not _debris_condition(p, historical=False, explicit_source=True)
    assert not _debris_condition(p, historical=True, explicit_source=False)
    assert not _debris_condition(plan([path]), historical=False, explicit_source=True)
    if path.startswith("fixtures/"):
        registry = json.loads((ROOT / "ci/production-targets.v1.json").read_bytes())
        assert path in registry["reference_sources"]
        assert all(path not in target["inputs"] for target in p["targets"])
        assert all(path not in target["inputs"] for target in p["release_samples"].values())


def test_debris_sampled_mixed_shared_changes_preserve_existing_scope():
    for path in ("src/player/package_player.cpp", "tools/nwp_retained_v4.py", "tools/nw06_sampled_retained.py",
                 "tools/ci/debris_retained_native.py", "tools/ci/debris_clothing_native.py"):
        shared = legacy_plan([path])
        mixed = legacy_plan([path, DEBRIS_SAMPLED_INPUTS[-1]])
        assert _debris_condition(shared) and _debris_condition(mixed), path
        assert all(mixed["jobs"][name] for name, needed in shared["jobs"].items() if needed)
        assert set(shared["release_samples"]) <= set(mixed["release_samples"])


def test_debris_sampled_docs_unrelated_and_failing_prerequisites_do_not_execute():
    for paths in (["docs/nw06-retained-sampled-init.md"], ["README.md"], ["samples/theta/theta.nwgraph"]):
        assert not _debris_condition(legacy_plan(paths)), paths
    p = legacy_plan([DEBRIS_SAMPLED_INPUTS[-1]])
    for outcome in ("failure", "cancelled", "skipped"):
        assert not _debris_condition(p, source=outcome)
        assert not _debris_condition(p, setup=outcome)
    assert not _debris_condition(p, cancelled=True)
    needs = states(p)
    needs["windows-native-proofs"]["result"] = "failure"
    with pytest.raises(ValueError, match="windows-native-proofs: required=True, actual=failure"):
        pp.verdict(p, needs)

def _start004_steps():
    ci = (ROOT/".github/workflows/ci.yml").read_text(encoding="utf-8")
    job = re.split(r"(?m)^  [a-z][a-z0-9-]+:\s*$", ci.split("\n  windows-native-proofs:\n", 1)[1], maxsplit=1)[0]
    steps = job.split("\n    - ")[1:]
    observe, = [step for step in steps if "id: start004_projection_observation\n" in step]
    upload, = [step for step in steps if "name: Retain start004 projection observations" in step]
    return job, steps, observe, upload

def _start004_condition(step, p, *, source="success", setup="success", cancelled=False,
                        selected="", attempted=""):
    # Evaluate the actual workflow predicate with Actions' boolean operators
    # and only the plan/status values used by this bounded caller.
    expression = re.search(r"(?m)^      if: >-\n((?:        .*\n)+)", step)[1].strip()
    expression = expression.removeprefix("${{").removesuffix("}}")
    historical = """inputs.source != '' && !contains(toJSON(fromJSON(needs.plan.outputs.plan).jobs), '"windows-native-raster-base":') && """
    assert expression.startswith(historical)
    expression = expression.removeprefix(historical)
    for field, local in (("groups.core", "core"), ("release_samples.candytron", "candytron"), ("paths", "paths")):
        expression = expression.replace("fromJSON(needs.plan.outputs.plan)." + field, local)
    for field, local in (("planned_native_source.outcome", "source"), ("pinned_native_setup.outcome", "setup"),
                         ("start004_projection_observation.outputs.selected", "selected"),
                         ("start004_projection_observation.outputs.attempted", "attempted")):
        expression = expression.replace("steps." + field, local)
    expression = expression.replace("&&", " and ").replace("||", " or ").replace("!", " not ")
    return bool(eval(" ".join(expression.split()), {"__builtins__": {}}, {
        "core": p["groups"]["core"], "candytron": "candytron" in p["release_samples"], "paths": p["paths"],
        "source": source, "setup": setup, "selected": selected, "attempted": attempted,
        "cancelled": lambda: cancelled, "always": lambda: True,
        "contains": lambda paths, value: any(path.casefold() == value.casefold() for path in paths),
    }))

def test_start004_runtime_fixtures_keep_whole_film_and_add_native_owner():
    assert pp.START004_PROJECTION_INPUTS == frozenset(START004_INPUTS)
    registered = json.loads((ROOT/"ci/production-targets.v1.json").read_bytes())["whole_film_fixture_inputs"]
    observe = _start004_steps()[2]
    referenced = re.findall(r"contains\(fromJSON\(needs.plan.outputs.plan\).paths, '([^']+)'\)", observe)
    assert set(referenced) == set(START004_INPUTS) and len(referenced) == len(START004_INPUTS)
    for path in START004_INPUTS:
        p = legacy_plan([path])
        assert path in registered
        assert p["groups"]["core"] and p["jobs"]["windows-native-proofs"]
        assert p["jobs"][pp.WHOLE_FILM_JOB] and p["jobs"]["portable-contracts"]
        assert p["jobs"]["generated-runtime"] and p["release_samples"] == {}
        assert _start004_condition(observe, p), path


def test_raster_lighting_fixtures_keep_existing_core_owner_without_shipping_enrollment():
    folder = "fixtures/nw06/raster-lighting/"
    paths = [folder + name for name in (
        "bunt-prefix.nwgraph", "neutral-directional.nwgraph", "neutral-mixed.nwgraph",
        "neutral-reversed.nwgraph", "neutral-stock-point.nwgraph", "room-clock.song.json",
        "source-room-film.nwgraph", "source-room-linked.nwgraph", "source-room-mixed.nwgraph",
        "source-room-point.nwgraph")]
    registry = json.loads((ROOT / "ci/production-targets.v1.json").read_bytes())
    assert set(paths) <= set(registry["reference_sources"])
    for path in paths:
        selected = legacy_plan([path])
        assert selected["groups"]["core"] and selected["jobs"]["windows-native-proofs"]
        assert selected["jobs"]["portable-contracts"] and selected["release_samples"] == {}
        assert selected["routing_error"] is None
        assert not any("unclassified" in reason for reason in selected["reasons"].values())
    with pytest.raises(ValueError, match="unregistered authored input"):
        legacy_plan([folder + "unreviewed.nwgraph"])

    ordered_surfaces = "fixtures/graphs/channels15/neutral-ordered-surfaces.nwgraph"
    assert ordered_surfaces in registry["reference_sources"]
    current = plan([ordered_surfaces])
    assert current["groups"]["core"]
    assert current["jobs"][pp.NATIVE_RASTER_BASE] and current["jobs"]["portable-contracts"]
    assert current["routing_error"] is None
    assert not current["targets"] and current["cube_target"] is None and not current["release_samples"]
    with pytest.raises(ValueError, match="unregistered authored input"):
        plan(["fixtures/graphs/channels15/unreviewed-ordered-surfaces.nwgraph"])

    two_points = "fixtures/nw06/indexed-cage/two-points.nwgraph"
    assert two_points in registry["reference_sources"]
    current = plan([two_points])
    assert current["groups"]["core"] and current["reasons"]["core"] == f"direct:{two_points}"
    assert current["jobs"][pp.NATIVE_RASTER_BASE] and current["jobs"]["portable-contracts"]
    assert current["routing_error"] is None
    assert not current["targets"] and current["cube_target"] is None and not current["release_samples"]
    with pytest.raises(ValueError, match="unregistered authored input"):
        plan(["fixtures/nw06/indexed-cage/unreviewed-two-points.nwgraph"])

def test_generated_raster_fixture_has_core_owner_without_shipping_enrollment():
    folder = "fixtures/nw06/raster-generated/"
    fixture = folder + "repeated-box.nwgraph"
    current = plan([fixture])
    assert current["groups"]["core"] and current["jobs"]["portable-contracts"]
    assert current["routing_error"] is None
    assert not current["targets"] and current["cube_target"] is None
    assert all(fixture not in sample["inputs"] for sample in current["release_samples"].values())
    with pytest.raises(ValueError, match="unregistered authored input"):
        plan([folder + "unreviewed.nwgraph"])


def test_raster_spatial_inputs_keep_the_bounded_core_owner_and_nonshipping_authority():
    folder = "fixtures/nw06/raster-spatial/"
    graphs = [folder + name + ".nwgraph" for name in (
        "neutral-filter-a", "neutral-filter-b", "neutral-off", "source-filter")]
    registry = json.loads((ROOT / "ci/production-targets.v1.json").read_bytes())
    assert set(graphs) <= set(registry["reference_sources"])
    for path in graphs + [folder + name for name in (
            "neutral-recipe.json", "source-recipe.json", "r2-controls.json", "provenance.json")]:
        selected = legacy_plan([path])
        assert selected["groups"]["core"] and selected["jobs"]["windows-native-proofs"]
        assert selected["jobs"]["portable-contracts"] and selected["release_samples"] == {}
        assert selected["routing_error"] is None
        assert not any("unclassified" in reason for reason in selected["reasons"].values())
    with pytest.raises(ValueError, match="unregistered authored input"):
        legacy_plan([folder + "unreviewed.nwgraph"])
    driver = (ROOT / "tools/ci/bunt_raster_native.py").read_text()
    assert '"fixtures/nw06/raster-spatial"' in driver
    assert "spatial.compile_packages(" in driver and "spatial.verify_sources(" in driver
    assert "COMMAND_SECONDS = 1500" in driver and "NATIVE_SECONDS = 360" in driver
    assert "CLEANUP_SECONDS = 20" in driver
    workflow = (ROOT / ".github/workflows/ci.yml").read_text()
    current = workflow.split("\n  windows-native-raster-base:\n", 1)[1].split("\n  windows-native-proofs:\n", 1)[0]
    historical = workflow.split("\n  windows-native-proofs:\n", 1)[1].split("\n  generated-runtime:\n", 1)[0]
    assert "python tools/ci/bunt_raster_native.py" not in current
    assert "python tools/verify_nw04.py --mode Full" in current
    assert "test_native_player_stateful_schedule_and_presentation_when_available" in current
    assert historical.count("python tools/ci/bunt_raster_native.py") == 1
    assert "inputs.source != '' && !contains(toJSON" in historical
    authoring = workflow.split("\n  windows-authoring:\n", 1)[1].split("\n  windows-release-samples:\n", 1)[0]
    pe_test = "tests/test_nw06_raster_spatial_source.py::test_real_windows_spatial_studio_export_and_native_reader"
    assert authoring.count(pe_test) == 1
    assert authoring.index("NW08A_PLAYER_TEMPLATE=$template") < authoring.index(pe_test)

def test_start004_routing_rejects_near_misses_and_unrelated_inputs():
    observe = _start004_steps()[2]
    for path in ("fixtures/whole_film/candytron-start004-raster/readme.md",
                 "fixtures/whole_film/projection-translation/readme.md",
                 START004_INPUTS[0] + ".backup", START004_INPUTS[2].replace("neutral.", "neutral-copy."),
                 "samples/theta/theta.nwgraph", "tests/test_nw06_projection_consumer.py"):
        p = legacy_plan([path])
        assert not _start004_condition(observe, p), path
    # Core-only source tests keep their existing native obligations without
    # acquiring this sample witness; Candytron content alone keeps its owner.
    assert legacy_plan(["tests/test_nw06_projection_consumer.py"])["jobs"]["windows-native-proofs"]
    candytron = legacy_plan(["samples/candytron/candytron.nwgraph"])
    assert "candytron" in candytron["release_samples"] and not candytron["groups"]["core"]
    assert not _start004_condition(observe, candytron)

def test_start004_routing_preserves_shared_mixed_and_dispatch_responsibilities():
    observe = _start004_steps()[2]
    for path in ("src/player/package_player.cpp", "tools/nw06_raster_projection.py",
                 "tools/ci/start004_projection_native.py"):
        shared = legacy_plan([path])
        mixed = legacy_plan([path, START004_INPUTS[0]])
        assert _start004_condition(observe, shared) and _start004_condition(observe, mixed)
        assert all(mixed["jobs"][name] for name, needed in shared["jobs"].items() if needed)
        assert set(shared["release_samples"]) <= set(mixed["release_samples"])
    for event in ("push", "schedule", "workflow_dispatch"):
        assert _start004_condition(observe, legacy_plan([], event=event))
    for profile in pp.PROFILES[1:]:
        explicit = legacy_plan([], event="workflow_dispatch", profile=profile)
        with_fixture = legacy_plan(list(START004_INPUTS) + sorted(pp.CHANNELS15_INPUTS),
                            event="workflow_dispatch", profile=profile)
        assert explicit["groups"] == with_fixture["groups"] and explicit["jobs"] == with_fixture["jobs"]
        assert not _start004_condition(observe, explicit)
        assert not any(job in with_fixture["jobs"] for job in pp.NATIVE_WITNESSES.values())

def test_start004_workflow_gates_order_and_preserves_normal_failure():
    job, steps, observe, upload = _start004_steps()
    index = steps.index(observe)
    for prerequisite in ("id: planned_native_source", "id: pinned_native_setup", "python tools/ci/bunt_raster_native.py"):
        assert any(prerequisite in step for step in steps[:index])
    assert any("python tools/ci/theta_raster_witness.py" in step for step in steps[index+1:])
    assert steps[index+1] == upload
    complete, = [step for step in steps if "receipt --job windows-native-proofs" in step]
    assert "if:" not in complete and "continue-on-error" not in observe + upload + complete
    assert "start004" not in job.split("    steps:\n", 1)[0]
    run = observe.split("      run: |\n", 1)[1].strip().splitlines()
    assert '"selected=true"' in run[0]
    invocation, = [i for i, line in enumerate(run) if "python tools/ci/start004_projection_native.py " in line]
    assert '"attempted=true"' in "\n".join(run[:invocation])
    assert run[-1].strip() == "exit $LASTEXITCODE"
    for argument in ('--reader-receipt "$env:RUNNER_TEMP/bunt-raster-native/receipt.json"',
                     '--revision $env:CI_REVISION', '--dxc $dxc', '--out "$env:RUNNER_TEMP/start004-projection-native"'):
        assert argument in run[invocation]
    assert "(Get-Command dxc -ErrorAction Stop).Source" in observe
    p = legacy_plan([START004_INPUTS[0]])
    assert _start004_condition(observe, p)  # Independent of a later Bunt draw failure.
    for outcome in ("failure", "cancelled", "skipped", ""):
        assert not _start004_condition(observe, p, source=outcome)
        assert not _start004_condition(observe, p, setup=outcome)
    assert not _start004_condition(observe, p, cancelled=True)

def test_start004_evidence_requires_selection_and_attempt_without_masking_failed_job():
    _, _, _, upload = _start004_steps()
    assert "if-no-files-found: error" in upload and "always()" in upload
    assert "start004-projection-native-${{ fromJSON(needs.plan.outputs.plan).revision }}-${{ github.run_attempt }}" in upload
    assert "path: ${{ runner.temp }}/start004-projection-native/" in upload
    p = legacy_plan([START004_INPUTS[0]])
    for cancelled in (False, True):
        for selected in ("", "false", "true"):
            for attempted in ("", "false", "true"):
                assert _start004_condition(upload, p, selected=selected, attempted=attempted,
                                          cancelled=cancelled) == (selected == attempted == "true")
    pp.verdict(p, states(p))
    # Caller or required upload failure is the existing job's normal failure;
    # even a valid completion receipt cannot make that failed result pass.
    for outcome in ("failure", "cancelled", "skipped", "missing"):
        needs = states(p)
        if outcome == "missing":
            del needs["windows-native-proofs"]
        else:
            needs["windows-native-proofs"]["result"] = outcome
        with pytest.raises(ValueError, match="windows-native-proofs: required=True, actual=" + outcome):
            pp.verdict(p, needs)

def test_nw45_proof_routes_source_only_and_requires_its_artifact():
    job = "windows-native-proofs"
    source = legacy_plan([pp.NW45_ROUNDED_RECT_SOURCE])
    assert source["nw45_rounded_rect_proof"] and source["jobs"][job]
    assert not source["groups"]["core"] and not source["jobs"]["generated-runtime"]
    assert source["release_samples"].keys() == {"nw45-stairwell"}
    for path in ("tools/film_solid_postlight.py", "tools/nw03_compiler.py", "src/studio/nw_studio_preview_host.cpp",
                 "tools/ci/nw45_rounded_rect_native.py", "fixtures/nw13/nw45-isolated-wall-roi.json",
                 "src/package/nwp_format.cpp"):
        assert legacy_plan([path])["nw45_rounded_rect_proof"], path
    for path in ("docs/architecture/contract.md", "samples/nw45-stairwell/README.md",
                 "fixtures/nw14/hotel_corridor.production.json"):
        assert not legacy_plan([path])["nw45_rounded_rect_proof"], path
    assert legacy_plan([], event="schedule")["nw45_rounded_rect_proof"]
    assert not legacy_plan([], event="workflow_dispatch", profile="audio")["nw45_rounded_rect_proof"]

    peer = states(source)
    pp.verdict(source, peer)
    output = peer[job]["outputs"]
    complete = output["receipt"]
    output.update(rounded_rect=output.pop("isolated_wall"),rounded_rect_id=output.pop("isolated_wall_id"))
    with pytest.raises(ValueError, match="malformed isolated_wall payload receipt"):
        pp.verdict(source, peer)
    output.update(isolated_wall=output["rounded_rect"],isolated_wall_id="forged")
    with pytest.raises(ValueError, match="malformed isolated_wall payload receipt"):
        pp.verdict(source, peer)
    output.update(isolated_wall_id=output["rounded_rect_id"],receipt="0"*64)
    with pytest.raises(ValueError, match="stale completion receipt"):
        pp.verdict(source, peer)
    output["receipt"] = complete
    pp.verdict(source,peer)
    mixed = legacy_plan([pp.NW45_ROUNDED_RECT_SOURCE,"src/player/package_player.cpp"])
    assert mixed["jobs"][job] and mixed["jobs"]["generated-runtime"]
    assert mixed["jobs"][pp.release_samples.JOB] and mixed["nw45_rounded_rect_proof"]
    peer[job]["result"] = "failure"
    with pytest.raises(ValueError, match="windows-native-proofs: required=True, actual=failure"):
        pp.verdict(source, peer)

def test_owned_plans():
    d=plan(["docs/architecture/contract.md"]); assert d["docs_only"] and not any(d["jobs"].values())
    assert all(legacy_plan(["docs/inputs.py"])["groups"].values())
    assert not any(plan(["docs/inputs.py"])["groups"][key] for key in ("native", "inspection", "cpu"))
    f=plan(["fixtures/nw14/hotel_corridor.production.json"]);assert not f["groups"]["native"] and f["groups"]["portable"] and not f["groups"]["core"]
    assert plan(["tools/nw07_export.py"])["groups"]["film"]
    assert plan(["src/studio/preview.cpp"])["groups"]["studio"]
    for event in ("push","schedule","workflow_dispatch"):
        assert all(legacy_plan([],event)["groups"].values())
        current=plan([],event)
        assert not any(current["groups"][key] for key in ("native", "inspection", "cpu"))
        assert current["toolchain_qualification"]

def test_nw20_graph_and_data_select_one_whole_film_without_standalone_roles():
    data=json.loads((ROOT/"ci/production-targets.v1.json").read_bytes())
    registered=data["whole_film"]
    assert registered["id"]=="nw20.the_cube" and len(registered["shots"])==15
    assert not any(name.startswith("nw20.") for name in data["native"])
    assert registered["profiles"]==["1080p","1440p","2160p"]
    index={p:"a"*40 for p in (registered["graph"],registered["score"],registered["titles"],registered["outro_glyphs"],
                              *registered["shots"],*registered["evidence"])}
    def read(path):
        return json.loads((ROOT/path).read_bytes())
    for path in registered["shots"]:
        blob=read(path);index.update({blob[k]:"a"*40 for k in ("geometry","scene")})
    sys.path.insert(0,str(ROOT/"tools"))
    from audio_trajectory import chunk_plan
    for name,*_ in chunk_plan(read(registered["score"])):
        index["productions/nw20/"+name]="a"*40
    resolve=lambda r: pp.production_targets._whole_film(r,read,index,set())
    old={k:v for k,v in registered.items() if k!="profiles"}
    guide=pp.production_targets.CUBE_PROFILE_GUIDE
    old["evidence"]=[path for path in old["evidence"] if path!=guide]
    historic=resolve(old)
    assert "profiles" not in historic and guide not in historic["inputs"]
    assert resolve(registered)=={**historic,"profiles":registered["profiles"],
        "inputs":{**historic["inputs"],guide:index[guide]},"input_roles":{**historic["input_roles"],guide:"reference-evidence"}}
    for invalid in (["1080p"],registered["profiles"][::-1],["1080p","1440p","1440p"],None):
        with pytest.raises(ValueError,match="complete ordered"):resolve({**registered,"profiles":invalid})
    for path in (registered["graph"],registered["score"],registered["titles"],registered["outro_glyphs"],
                 "productions/nw20/c_pre_d.geometry.json","productions/nw20/c_pre_f.scene.json",
                 "productions/nw20/c_break.production.json","docs/nw20/playback.md"):
        p=legacy_plan([path])
        current=plan([path])
        assert not current["cube_player"] and current["cube_target"] is None,path
        assert p["cube_player"] and p["jobs"]["portable-contracts"] and p["jobs"]["windows-production"],path
        assert p["targets"]==[] and not p["groups"]["native"] and not p["release_template"],path
        assert not any(p["groups"][group] for group in ("cpu","film","inspection","work_graphs")),path
        assert p["cube_target"]["id"]=="nw20.the_cube"
        actual_oid=subprocess.check_output(["git","rev-parse","HEAD:"+path],cwd=ROOT,text=True).strip()
        assert p["cube_target"]["inputs"][path]==actual_oid
        assert not any(k.endswith(".song.json") and k!=registered["score"] for k in p["cube_target"]["inputs"])
    for path in ("productions/nw20/the_cube.assembly.json","productions/nw20/c_intro.song.json","tools/nw20/timeline.mjs"):
        reference=legacy_plan([path]);assert reference["nw20_reference"] and not reference["cube_player"],path
        assert not plan([path])["nw20_reference"]
    with pytest.raises(ValueError,match="unregistered authored input"):
        plan(["productions/nw20/unknown.song.json"])


def test_nw20_shared_dependencies_add_only_one_target_and_keep_other_coverage():
    for path in ("src/player/package_player.cpp","src/package/nwp_format.cpp",
                 "src/audio/wasapi_output.cpp","src/graph/nw_graph.cpp","tools/nw03_compiler.py",
                 "tools/nw05_export.py","tools/film_partition.py","shaders/nw13/film_heightfield.hlsl",
                 "CMakeLists.txt"):
        p=legacy_plan([path]);assert p["cube_player"] and p["cube_target"]["id"]=="nw20.the_cube",path
        current=plan([path]);assert not current["cube_player"] and current["jobs"]["portable-contracts"],path
        assert all(target["manifest"].startswith("fixtures/") for target in current["targets"])
        assert p["jobs"]["windows-production"] and p["release_template"],path
        assert any(t["id"]=="nw14.hotel_corridor.native" for t in p["targets"])
        assert all(not t["id"].startswith("nw20.") for t in p["targets"])
    p=legacy_plan(["src/cube/main.cpp"])
    assert p["targets"]==[] and p["cube_player"] and not p["nw20_reference"]
    current=plan(["src/cube/main.cpp"])
    assert not current["cube_player"] and current["jobs"][pp.WHOLE_FILM_JOB]
    assert not plan(["fixtures/nw14/hotel_corridor.production.json"])["cube_player"]
    assert not plan([],event="workflow_dispatch",profile="audio")["cube_player"]
    assert plan([],event="workflow_dispatch",profile="film-native")["cube_player"]
    assert legacy_plan([],event="schedule")["cube_player"]
    assert not plan([],event="schedule")["cube_player"]


def test_nw20_ci_builds_one_package_and_authenticates_the_same_executable():
    ci=(ROOT/".github/workflows/ci.yml").read_text(encoding="utf-8")
    windows=ci.split("\n  windows-production:\n",1)[1].split("\n  windows-authoring:\n",1)[0]
    verdict=ci.split("\n  ci-verdict:\n",1)[1]
    command="tools/nodewerkc.py export productions/nw20/the_cube.nwgraph"
    assert windows.count(command)==1  # frozen no-profiles delivery branch
    assert "--native-root" not in ci and "tools/nw20_player_assets.py" not in ci
    section=windows.split("- name: Export one editable Cube production",1)[1].split("- name: Seal native-common payload",1)[0]
    legacy,releases=section.split("- name: Export three native profiles",1)
    current=releases.split("- name: Build and verify the opt-in NW-21 whole-demo UHD diagnostic",1)[0]
    assert legacy.count("&& !fromJSON(needs.plan.outputs.plan).cube_target.profiles[0]")==4
    assert "export $selected.graph" in current and "--render-profile $renderProfile --cache-dir build/cube-profile-cache" in current
    assert current.count("--build --preset nw07-release")==1
    assert "$cubeTargets = @('nw_cube_player','nw_cube_player_1440p','nw_cube_player_2160p')" in current
    assert "--target @cubeTargets" in current and "--parallel 2" not in current
    assert windows.index("uses: ./.github/actions/windows-build") < windows.index("--target @cubeTargets")
    assert "foreach ($renderProfile in $selected.profiles)" in current and " --verify-assets" in current
    for role in ("1080p","1440p","2160p"):
        name=f"name: the-cube-{role}-"+"${{ fromJSON(needs.plan.outputs.plan).revision }}"
        assert name in current and name.replace(
            "fromJSON(needs.plan.outputs.plan)", "fromJSON(needs.plan.outputs.plan || '{}')") in verdict
        assert f"payload.py seal cube-player-{role} build/cube-delivery-{role}" in current
        assert f"payload.py verify cube-player-{role} build/delivered-profiles/{role}" in verdict
        assert f"needs.windows-production.outputs.cube{role}" in verdict
    assert "cube_delivery.py verify-set --root build/delivered-profiles" in verdict
    assert "--verify-assets" in section and "tools/ci/cube_delivery.py stage" in section
    assert "payload.py seal cube-player" in section
    assert "name: the-cube-${{ fromJSON(needs.plan.outputs.plan).revision }}" in section
    assert "name: the-cube-${{ fromJSON(needs.plan.outputs.plan || '{}').revision }}" in verdict
    assert verdict.index("product_plan.py verdict")<verdict.index("actions/download-artifact")<verdict.index("payload.py verify cube-player")<verdict.index("cube_delivery.py verify")


def test_nw21_whole_uhd_build_is_separate_and_restricted_to_its_approved_pr():
    ci=(ROOT/".github/workflows/ci.yml").read_text(encoding="utf-8")
    windows=ci.split("\n  windows-production:\n",1)[1].split("\n  windows-authoring:\n",1)[0]
    marker="\n    - name: Build and verify the opt-in NW-21 whole-demo UHD diagnostic\n"
    assert windows.count(marker)==1
    ordinary,follow=windows.split(marker,1)
    optional,history=follow.split("    # Separate temporary physical-probe delivery;",1)
    assert ordinary.rsplit("\n    - uses: actions/upload-artifact@v4\n",1)[1].endswith(
        '        name: the-cube-2160p-${{ fromJSON(needs.plan.outputs.plan).revision }}\n'
        "        path: build/cube-delivery-2160p/\n"
        "        if-no-files-found: error\n"
        "        retention-days: 7")
    assert optional.count("    - uses: actions/upload-artifact@v4\n")==1
    build,upload=optional.split("    - uses: actions/upload-artifact@v4\n",1)
    condition=("github.event_name == 'pull_request' && github.event.pull_request.number == 70"
               " && github.repository == 'Bateriusz/nodewerk'"
               " && github.event.pull_request.head.repo.full_name == github.repository"
               " && github.head_ref == 'nw21/native-cube-resolution-profiles'"
               " && github.event.pull_request.head.sha == '95498289495d2ce316c89b8a9ed59e1d73c264a3'"
               " && fromJSON(needs.plan.outputs.plan).cube_player"
               + "".join(f" && fromJSON(needs.plan.outputs.plan).cube_target.profiles[{i}] == '{profile}'"
                         for i,profile in enumerate(("1080p","1440p","2160p"))))
    for step in (build,upload):
        assert [line.strip() for line in step.splitlines() if line.strip().startswith("if:")]==[f"if: {condition}"]
    assert [line.strip() for line in build.splitlines() if "--build" in line]==[
        "cmake --build --preset nw07-release --target nw_cube_probe_2160p"]
    assert "prepare --assets build/cube-assets-2160p --output $assets --dxc $dxc" in build
    assert '-DNW_ENFORCE_PINNED_TOOLCHAIN=ON -DNW_BUILD_AUDIO=ON "-DNW21_PROBE_2160P=$assets"' in build
    assert "seal --assets $assets --exe build/nw07-release/nw_cube_probe_2160p.exe --bundle $bundle" in build
    assert build.index(" -SelfTest")<build.index(" -VerifyBundle")
    assert "--whole-uhd-" not in build and "nodewerkc.py export" not in build
    assert upload.splitlines()[1:]==[
        "      with:",
        "        name: the-cube-nw21-whole-uhd-${{ github.event.pull_request.head.sha }}",
        "        path: build/cube-whole-uhd-delivery/",
        "        if-no-files-found: error",
        "        retention-days: 7",
    ]
    assert "tools/ci/nw21_probe_delivery.py --head" in history


def test_nw23_comparison_is_one_shared_link_and_one_scoped_bundle(tmp_path):
    ci=(ROOT/".github/workflows/ci.yml").read_text(encoding="utf-8")
    main=ci.split("\n  windows-production:\n",1)[1]
    ordinary,extra=main.split("\n  windows-nw23-proof:\n",1)
    proof=extra.split("\n  windows-authoring:\n",1)[0]
    verdict=ci.split("\n  ci-verdict:\n",1)[1]
    assert "needs:" in proof and "    - windows-production\n" in proof
    assert "jobs['windows-nw23-proof']" in proof and "nw23/whole-film-inline-dxr" not in ci
    # Prep, independent optional target link, and WARP seal can each fail
    # without any path suppressing already-qualified ordinary artifacts.
    for marker in ("nw23_dxr.py prepare","--target nw_cube_dxr_compare_2160p","nw23_dxr.py seal"):
        assert marker not in ordinary and marker in proof
    assert ordinary.index("path: build/cube-delivery-2160p/") < ordinary.index("Stage verified ordinary NW-23")
    assert ordinary.index("path: build/current-production/") < ordinary.index("Stage verified ordinary NW-23")
    assert "nw23_dxr.py stage-proof" in ordinary and "payload.py seal nw23-dxr-windows-input.v1" in ordinary
    assert proof.index("require-job --job windows-production") < proof.index("artifact-ids:") < proof.index("payload.py verify") < proof.index("nw23_dxr.py prepare")
    assert "nodewerkc.py export" not in proof and "nw_cube_player_" not in proof
    assert (proof.index("nw23_dxr.py seal") < proof.index(" -SelfTest") < proof.index(" -VerifyBundle")
            < proof.index("nw23_dxr.py bundle-receipt") < proof.index("path: build/cube-nw23-dxr-delivery/"))
    assert "if: failure() && hashFiles('build/nw23-proof-failure.txt') != ''" in proof
    assert "continue-on-error" not in proof
    assert " --ordinary build/delivered-profiles" in verdict
    assert "artifact-ids: ${{ needs.windows-nw23-proof.outputs.comparison_id }}" in verdict
    early=verdict.split("    - name: Reject a failed planner before any plan-dependent checkout\n",1)[1].split(
        "    - uses: actions/checkout",1)[0]
    assert "fromJSON" not in early
    # Actions may expand later step names and environment expressions even
    # after this shell step fails. A missing planner output must never reach
    # fromJSON as an empty string; the explicit failure above remains red.
    verdict_job=verdict.split("\n  candidate-delivery-receipt:\n",1)[0]
    assert "fromJSON(needs.plan.outputs.plan)" not in verdict_job
    assert "fromJSON(needs.plan.outputs.plan || '{}')" in verdict_job
    command=early.split("      run: |\n",1)[1]
    command="\n".join(line[8:] for line in command.splitlines())
    shim=tmp_path/"gh"
    shim.write_text("#!/bin/sh\nexit 1\n",encoding="utf-8")
    shim.chmod(0o755)
    env={**os.environ,"PATH":str(tmp_path)+os.pathsep+os.environ["PATH"],"GITHUB_SERVER_URL":"https://github.com",
         "GITHUB_REPOSITORY":"Bateriusz/nodewerk","GITHUB_RUN_ID":"12","GITHUB_RUN_ATTEMPT":"1"}
    for result,output in (("failure",""),("failure",json.dumps(plan(["README.md"]))),("cancelled",""),("skipped","")):
        failed=subprocess.run(["bash","-c",command],env={**env,"PLAN_RESULT":result,"PLAN":output},
                              capture_output=True,text=True)
        assert failed.returncode==1 and f"Required planner failed ({result})" in failed.stdout
    assert subprocess.run(["bash","-c",command],env={**env,"PLAN_RESULT":"success"}).returncode==0
    assert verdict.index("product_plan.py verdict") < verdict.index("actions/download-artifact")
    assert verdict.index("cube_delivery.py verify-set") < verdict.index("nw23_dxr.py bundle-receipt")
    assert '"windows-nw23-proof", "windows-whole-film-proof"' in verdict
    assert 'mode != "v1" or os.environ["EXPLICIT_SOURCE"] != "true"' in verdict
    assert 'needs.pop(role, {}).get("result") != "skipped"' in verdict
    assert legacy_plan(["tools/nw23_ray_sources.py"])["cube_player"]
    assert legacy_plan(["tools/nw23_warp_fixture.py"])["cube_player"]
    assert not plan(["tools/nw23_ray_sources.py"])["cube_player"]
    assert not plan(["tools/nw23_warp_fixture.py"])["cube_player"]
    assert not plan(["tools/nw23_ray_sources.py"])["jobs"]["windows-nw23-proof"]

    repo="Bateriusz/nodewerk"
    head="d"*40
    policy={"number":74,"repository":{"full_name":repo},
            "pull_request":{"number":74,"base":{"ref":"main"},"head":{"sha":head,
                "ref":"nw23/whole-film-inline-dxr","repo":{"full_name":repo}}}}
    assert pp.nw23_policy("pull_request",policy)
    assert not pp.nw23_policy("workflow_dispatch",policy)
    for changed in ({"number":99},{"repository":{"full_name":"another/nodewerk"}}):
        assert not pp.nw23_policy("pull_request",{**policy,**changed})
    for key,foreign in (("repo",{"full_name":"fork/nodewerk"}),("ref","main")):
        request=policy["pull_request"]
        altered={**policy,"pull_request":{**request,"head":{**request["head"],key:foreign}}}
        assert not pp.nw23_policy("pull_request",altered)
    p=pp.make("pull_request",["tools/nw23_ray_sources.py"],"a"*40,"b"*40,"c"*40,nw23_head=head)
    actual=states(p)
    pp.verdict(p,actual)
    # Exact required job errors win over downstream receipt failure noise.
    from copy import deepcopy
    for owner in ("windows-production","windows-nw23-proof"):
        for bad in ("failure","cancelled","skipped","missing"):
            result=deepcopy(actual)
            if bad=="missing":
                del result[owner]
            else:
                result[owner]["result"]=bad
            if "windows-production" in result:
                result["windows-production"]["outputs"]={}
            with pytest.raises(ValueError,match=rf"{owner}: required=True, actual={bad}"):
                pp.verdict(p,result)
    for job,key,bad in (("windows-production","nw23_input_id",""),("windows-nw23-proof","comparison_id","other"),
                        ("windows-nw23-proof","comparison",""),("windows-nw23-proof","receipt","x"*64)):
        n=deepcopy(actual);n[job]["outputs"][key]=bad
        with pytest.raises(ValueError,match=rf"{job}: missing"):
            pp.verdict(p,n)


@pytest.mark.parametrize(("job","producer","key","directory","verifier"),(
    ("windows-nw23-proof","windows-production","nw23_input","build/nw23-proof-input",
     "payload.py verify nw23-dxr-windows-input.v1 build/nw23-proof-input --expected $env:EXPECTED"),
    ("ci-verdict","windows-nw23-proof","comparison","build/delivered-nw23-comparison",
     'nw23_dxr.py bundle-receipt --bundle build/delivered-nw23-comparison --expected "$EXPECTED" --ordinary build/delivered-profiles'),
))
def test_nw23_immutable_single_id_is_extracted_to_the_verifier_root(job,producer,key,directory,verifier):
    ci=(ROOT/".github/workflows/ci.yml").read_text(encoding="utf-8")
    content=re.split(r"(?m)^  [a-z][a-z0-9-]+:\s*$",ci.split(f"\n  {job}:\n",1)[1],maxsplit=1)[0]
    steps=content.split("\n    - ")[1:]
    artifact_id=f"${{{{ needs.{producer}.outputs.{key}_id }}}}"
    expected=f"${{{{ needs.{producer}.outputs.{key} }}}}"
    [(index,download)]=[(i,step) for i,step in enumerate(steps)
                        if f"        artifact-ids: {artifact_id}\n" in step]
    pinned="actions/download-artifact@d3f86a106a0bac45b974a628896c90dbdf5c8093"
    assert download.startswith(f"uses: {pinned}\n")
    # Default ID-mode extraction nests even one archive. Require explicit
    # direct layout without introducing a name/range selector or extra ID.
    assert download.split("      with:\n",1)[1].splitlines()==[
        f"        artifact-ids: {artifact_id}",
        f"        path: {directory}",
        "        merge-multiple: true",
    ]
    assert verifier in steps[index+1] and f"        EXPECTED: {expected}\n" in steps[index+1]
    if job=="windows-nw23-proof":
        assert "require-job --job windows-production" in steps[index-1]
        assert f"verify-input --inputs {directory}" in steps[index+1]
    else:
        scope="      if: fromJSON(needs.plan.outputs.plan || '{}').jobs['windows-nw23-proof']\n"
        assert scope in download and scope in steps[index+1]
        assert any("product_plan.py verdict" in previous for previous in steps[:index])


def test_nw20_exact_pull_request_selects_whole_graph_and_preserves_shared_engine_coverage(tmp_path):
    """Run the actual entry point on two independent Actions-style merge parents."""
    checkout=tmp_path/"repo"
    local_git={**os.environ,"GIT_AUTHOR_NAME":"CI fixture","GIT_AUTHOR_EMAIL":"ci@example.invalid",
               "GIT_COMMITTER_NAME":"CI fixture","GIT_COMMITTER_EMAIL":"ci@example.invalid"}
    subprocess.run(["git","clone","-q","--no-local","--depth","1","--no-checkout",str(ROOT),str(checkout)],
                   check=True,env=local_git)
    def git(*args):
        return subprocess.check_output(["git",*args],cwd=checkout,env=local_git,text=True).strip()
    base=git("rev-parse","HEAD")
    git("update-ref","refs/remotes/origin/main",base)
    git("-c","core.autocrlf=false","checkout","-q","--detach",base)
    for i,(path,ordinary) in enumerate((
        ("productions/nw20/the_cube.nwgraph",False),
        ("src/player/package_player.cpp",True),
    )):
        git("-c","core.autocrlf=false","checkout","-q","--detach",base)
        with (checkout/path).open("ab") as file:file.write(b"\n")
        git("add",path)
        tree=git("write-tree")
        head=git("commit-tree",tree,"-p",base,"-m","fixture changes one tracked input")
        merge=git("commit-tree",tree,"-p",base,"-p",head,"-m","fixture Actions merge")
        git("-c","core.autocrlf=false","checkout","-q","--detach",merge)
        event=tmp_path/f"event-{i}.json"
        output=tmp_path/f"output-{i}.txt"
        summary=tmp_path/f"summary-{i}.md"
        event.write_text(json.dumps({"action":"synchronize","number":74,"repository":{"full_name":"Bateriusz/nodewerk"},
                        "pull_request":{"number":74,"base":{"sha":base,"ref":"main","repo":{"full_name":"Bateriusz/nodewerk"}},
                            "head":{"sha":head,"ref":"nw23/whole-film-inline-dxr","repo":{"full_name":"Bateriusz/nodewerk"}}}}),
                        encoding="utf-8")
        env={**local_git,"GITHUB_ACTIONS":"true","GITHUB_EVENT_NAME":"pull_request",
             "GITHUB_SHA":merge,"GITHUB_EVENT_PATH":str(event),"GITHUB_OUTPUT":str(output),
             "GITHUB_STEP_SUMMARY":str(summary)}
        command=[sys.executable,"tools/ci/product_plan.py"]
        subprocess.run([*command,"plan"],cwd=checkout,env=env,check=True)
        record=json.loads(output.read_text(encoding="utf-8").split("=",1)[1])
        assert (record["revision"],record["tree"],record["base"],record["paths"])==(merge,tree,base,[path])
        assert record["routing_error"] is None and record["cube_player"]
        assert record["cube_target"]["id"]=="nw20.the_cube"
        assert record["jobs"]["windows-nw23-proof"] and record["nw23_comparison"]=={"role":pp.NW23_PLAN_ROLE,"head":head}
        source_roles=json.loads(git("show",merge+":ci/production-targets.v1.json"))["whole_film"]
        assert record["cube_target"].get("profiles")==source_roles.get("profiles")
        assert record["cube_target"]["inputs"]["productions/nw20/the_cube.nwgraph"]==git(
            "rev-parse",merge+":productions/nw20/the_cube.nwgraph")
        assert bool(record["targets"])==record["groups"]["native"]==record["release_template"]==ordinary
        assert all(not target["id"].startswith("nw20.") for target in record["targets"])
        assert "zero standalone Cube roles" in summary.read_text(encoding="utf-8")
        subprocess.run([*command,"check"],cwd=checkout,env={**env,"PLAN":json.dumps(record)},check=True)
        forged={**record,"cube_player":False,"cube_target":None}
        del forged["id"]
        forged["id"]=pp.digest(forged)
        result=subprocess.run([*command,"check"],cwd=checkout,env={**env,"PLAN":json.dumps(forged)},
                              capture_output=True,text=True)
        assert result.returncode and "plan disagrees" in result.stderr


def test_nw23_real_planner_fails_bad_merge_but_retains_proof_on_diff_only_failure(tmp_path):
    """Call plan/check/verdict against real Git objects, not a fake Git backend."""
    from copy import deepcopy

    checkout=tmp_path/"repo"
    local_git={**os.environ,"GIT_AUTHOR_NAME":"CI fixture","GIT_AUTHOR_EMAIL":"ci@example.invalid",
               "GIT_COMMITTER_NAME":"CI fixture","GIT_COMMITTER_EMAIL":"ci@example.invalid"}
    subprocess.run(["git","clone","-q","--no-local","--depth","1",str(ROOT),str(checkout)],
                   check=True,env=local_git)

    def git(*args,cwd=checkout):
        return subprocess.check_output(["git",*args],cwd=cwd,env=local_git,text=True).strip()

    origin=git("rev-parse","HEAD")
    (checkout/"base-only-marker.txt").write_text("different base tree\n",encoding="utf-8")
    git("add","base-only-marker.txt")
    base_tree=git("write-tree")
    base_object=checkout/".git"/"objects"/base_tree[:2]/base_tree[2:]
    base=git("commit-tree",base_tree,"-p",origin,"-m","fixture PR base")
    git("reset","--hard",origin)
    with (checkout/"src/cube/main.cpp").open("ab") as file:file.write(b"\n")
    git("add","src/cube/main.cpp")
    tree=git("write-tree")
    head=git("commit-tree",tree,"-p",base,"-m","fixture PR head")
    merge=git("commit-tree",tree,"-p",base,"-p",head,"-m","fixture Actions merge")
    reverse=git("commit-tree",tree,"-p",head,"-p",base,"-m","reversed parents")
    triple=git("commit-tree",tree,"-p",base,"-p",head,"-p",origin,"-m","unexpected third parent")
    git("branch","event-merge",merge)
    git("update-ref","refs/remotes/origin/main",base)
    shallow=tmp_path/"shallow"
    subprocess.run(["git","clone","-q","--no-local","--depth","1","--branch","event-merge",
                    str(checkout),str(shallow)],check=True,env=local_git)
    assert git("rev-list","--parents","-n","1",merge,cwd=shallow)==merge

    repo="Bateriusz/nodewerk"
    event=tmp_path/"event.json"
    output=tmp_path/"output.txt"
    summary=tmp_path/"summary.md"
    policy={"action":"synchronize","number":74,"repository":{"full_name":repo},
            "pull_request":{"number":74,"base":{"sha":base,"ref":"main","repo":{"full_name":"Bateriusz/nodewerk"}},
                            "head":{"sha":head,"ref":"nw23/whole-film-inline-dxr","repo":{"full_name":repo}}}}

    def invoke(verb,revision,policy=policy,*,cwd=checkout,record=None,needs=None):
        output.unlink(missing_ok=True)
        summary.unlink(missing_ok=True)
        event.write_text(json.dumps(policy),encoding="utf-8")
        env={**local_git,"GITHUB_ACTIONS":"true","GITHUB_EVENT_NAME":"pull_request",
             "GITHUB_SHA":revision,"GITHUB_EVENT_PATH":str(event),"GITHUB_OUTPUT":str(output),
             "GITHUB_STEP_SUMMARY":str(summary),"PLAN":json.dumps(record),"NEEDS":json.dumps(needs),
             "GH_TOKEN":""}
        return subprocess.run([sys.executable,"tools/ci/product_plan.py",verb],cwd=cwd,env=env,
                              capture_output=True,text=True)

    def plan_output(revision,policy=policy,*,cwd=checkout):
        result=invoke("plan",revision,policy,cwd=cwd)
        assert result.returncode==0,result.stderr
        return json.loads(output.read_text(encoding="utf-8").split("=",1)[1])

    def omitted(revision):
        return pp.make("pull_request",[],revision,tree,base,bad_diff=pp.DIFF_FALLBACK)

    refusal="NW-23 comparison requires an authenticated exact two-parent PR merge"
    for revision,cwd in ((reverse,checkout),(triple,checkout),(merge,shallow)):
        git("-c","core.autocrlf=false","checkout","-q","--detach",revision,cwd=cwd)
        result=invoke("plan",revision,cwd=cwd)
        assert result.returncode!=0 and refusal in result.stderr
        assert not output.exists() and not summary.exists()
        waived=omitted(revision)
        for verb in ("check","verdict"):
            result=invoke(verb,revision,cwd=cwd,record=waived,needs=states(waived))
            assert result.returncode!=0 and refusal in result.stderr

    # A valid equal-base fork cannot acquire owner-only comparison authority;
    # a shallow fork without authenticated ancestry is now rejected.
    fork=deepcopy(policy);fork["pull_request"]["head"]["repo"]["full_name"]="fork/nodewerk"
    rejected=invoke("plan",merge,fork,cwd=shallow)
    assert rejected.returncode and "authenticated PR" in rejected.stderr and not output.exists()
    git("-c","core.autocrlf=false","checkout","-q","--detach",merge)
    record=plan_output(merge,fork)
    assert record["routing_error"] is None and not record["cube_player"]
    assert record["cube_target"] is None and record["hosted_render_policy"]=="bounded-v1"
    assert record["nw23_comparison"] is None and not record["jobs"]["windows-nw23-proof"]
    assert invoke("verdict",merge,fork,record=record,needs=states(record)).returncode==0
    for bad_sha in ("a"*40,"not-a-sha"):
        bad_event=deepcopy(policy);bad_event["pull_request"]["head"]["sha"]=bad_sha
        result=invoke("plan",merge,bad_event)
        assert result.returncode!=0 and refusal in result.stderr and not output.exists()
    normal=plan_output(merge)
    assert normal["routing_error"] is None and normal["jobs"]["windows-nw23-proof"]

    # Drop only the *base tree* object: both commit parents remain independently
    # authentic and both HEAD's tree and the worktree remain usable.
    stored=base_object.read_bytes()
    base_object.unlink()
    assert git("rev-list","--parents","-n","1",merge)==f"{merge} {base} {head}"
    diff=subprocess.run(["git","diff","--name-only",base,merge],cwd=checkout,
                        env=local_git,capture_output=True)
    assert diff.returncode!=0
    rejected=invoke("plan",merge)
    assert rejected.returncode and not output.exists()
    base_object.write_bytes(stored)
    # Force only the diff fallback with a valid inspected base tree.
    event.write_text(json.dumps(policy),encoding="utf-8")
    env={**local_git,"GITHUB_ACTIONS":"true","GITHUB_EVENT_NAME":"pull_request",
         "GITHUB_SHA":merge,"GITHUB_EVENT_PATH":str(event)}
    code=("import sys,json; sys.path[:0]=['tools/ci','tools']; import product_plan as p;"
          "print(json.dumps(p.observed(p.facts(),conservative=True)))")
    repaired=json.loads(subprocess.check_output([sys.executable,"-c",code],cwd=checkout,env=env,text=True))
    assert repaired["routing_error"]==pp.DIFF_FALLBACK and repaired["paths"]==[]
    assert repaired["nw23_comparison"]=={"role":pp.NW23_PLAN_ROLE,"head":head}
    assert repaired["jobs"]["windows-nw23-proof"]
    assert invoke("check",merge,record=repaired).returncode==0
    broken=states(repaired);broken["windows-nw23-proof"]={"result":"skipped"}
    result=invoke("verdict",merge,record=repaired,needs=broken)
    assert result.returncode!=0 and "windows-nw23-proof: required=True, actual=skipped" in result.stderr
    waived=omitted(merge)
    for verb in ("check","verdict"):
        result=invoke(verb,merge,record=waived,needs=states(waived))
        assert result.returncode!=0 and "plan disagrees" in result.stderr

    # The canonical conservative envelope remains independently checkable
    # with a valid base, with no skipped-proof exception.
    assert invoke("check",merge,record=repaired).returncode==0
    result=invoke("verdict",merge,record=repaired,needs=states(repaired))
    assert result.returncode==0,result.stderr
    result=invoke("verdict",merge,record=waived,needs=states(waived))
    assert result.returncode!=0 and "plan disagrees" in result.stderr


def test_nw20_reference_gate_uses_existing_portable_checkout_and_runs_before_receipt():
    for path in ("tools/nw20/timeline.mjs", "docs/nw20/pilot-semantics.json",
                 "references/operator_catalog/werkkzeug4.json", "references/farbrausch/fr_public",
                 "schemas/nw13-scene.v1.json", "tools/nw13_scene.py", "tests/test_nw13_nw20_camera.py",
                 ".gitattributes", ".github/workflows/ci.yml", "unclassified-input"):
        p=legacy_plan([path])
        assert p["nw20_reference"] and p["jobs"]["portable-contracts"], path
        assert not plan([path])["nw20_reference"], path
    for unrelated in ("docs/nw20/README.md", "fixtures/nw14/hotel_corridor.production.json"):
        assert not plan([unrelated])["nw20_reference"], unrelated
    for event in ("push", "schedule", "workflow_dispatch", "pull_request"):
        assert legacy_plan([],event)["nw20_reference"]
        assert not plan([],event)["nw20_reference"]
    assert pp.make("pull_request", ["README.md"], "a"*40, "b"*40, "c"*40,
                   bad_diff=pp.DIFF_FALLBACK,legacy_demo=True)["nw20_reference"]
    assert not pp.make("pull_request", ["README.md"], "a"*40, "b"*40, "c"*40,
                       bad_diff=pp.DIFF_FALLBACK)["nw20_reference"]
    ci=(ROOT/".github/workflows/ci.yml").read_text(encoding="utf-8")
    legacy=ci.split("\n  portable-contracts:\n",1)[1].split("\n  cpu-reference:\n",1)[0]
    modern=ci.split("\n  portable-ancillary:\n",1)[1].split("\n  portable-contracts:\n",1)[0]
    for body, finished in ((legacy, "receipt --job portable-contracts"),
                           (modern, "Attest portable ancillary")):
        assert sum(line.lstrip().startswith("if:") and
                   "fromJSON(needs.plan.outputs.plan).nw20_reference" in line
                   for line in body.splitlines()) == 2
        assert (body.index("Verify pinned catalog regeneration") <
                body.index("Verify NW-20 reference evidence") <
                body.index("node --test tools/nw20/*.test.mjs") < body.index(finished))
    assert "- portable-ancillary" in legacy
    assert legacy.index("portable_transfer --mode shards") < legacy.index("receipt --job portable-contracts")


@pytest.mark.parametrize("path", [
    "shaders/nw13/nw17_film_guides.hlsl", "tools/nw13_film.py",
    "productions/nw15/latchkey.nwgraph", "productions/nw15/latchkey.song.json",
    "tools/nw08_gui.py", "tools/nw08_studio.py",
    "src/audio/wasapi_output.cpp", "tools/audio_presentation_cues.py",
    "src/platform/win32_window.cpp", "shaders/display_fixture.hlsl",
])
def test_reconstruction_changes_select_windows_link_and_template(path):
    p = plan([path])
    if path.startswith("productions/"):
        assert not p["groups"]["reconstruction"]
        p = legacy_plan([path])
    assert p["groups"]["reconstruction"]
    assert p["jobs"]["windows-authoring"] and p["jobs"]["windows-production"]
    assert not plan(["README.md"])["groups"]["reconstruction"]
@pytest.mark.parametrize("result",["skipped","failure","cancelled","neutral",""])
def test_selected_job_cannot_disappear(result):
    p=plan(["tools/nw07_export.py"]);n=states(p);pp.verdict(p,n)
    n["windows-production"]["result"]=result
    with pytest.raises(ValueError):pp.verdict(p,n)
def test_foreign_receipt_missing_or_unselected_execution():
    p=plan(["README.md"]); n=states(p);n["cpu-reference"]["result"]="success"
    with pytest.raises(ValueError):pp.verdict(p,n)
    del n["plan"]
    with pytest.raises(ValueError):pp.verdict(p,n)
    p=plan(["unknown"]);n=states(p);n["windows-production"]["outputs"]={}
    with pytest.raises(ValueError):pp.verdict(p,n)
def test_exact_work_group_manifest_and_revision(monkeypatch):
    # This fictional generic PR is not the hosted run's owner PR.
    monkeypatch.delenv("GITHUB_ACTIONS",raising=False)
    p=plan(["unknown"])
    monkeypatch.setattr(pp,"facts",lambda:("pull_request","a"*40,"c"*40,"d"*40,"none"))
    monkeypatch.setattr(pp,"git",lambda *args:{"HEAD":"a","HEAD^{tree}":"b","HEAD^1":"c","HEAD^2":"d"}[args[-1]]*40)
    # This unit tests reconstruction and verdict tampering, not Git ancestry;
    # real synthetic merge tests exercise the authentication/continuity boundary.
    monkeypatch.setattr(pp.release_samples,"authenticated_pr_base",lambda root,rev,base,head,**kw:base)
    monkeypatch.setattr(pp.release_samples,"require_local_continuity",lambda *a:None)
    monkeypatch.setattr(pp.impact,"git_changed_paths",lambda base,rev:["unknown"])
    pp.check(p);p["groups"]["gpu"]=False
    with pytest.raises(ValueError):pp.check(p)
    p=plan(["unknown"]);monkeypatch.setattr(pp,"git",lambda *args:"d"*40)
    with pytest.raises(ValueError):pp.check(p)
def test_payload_bytes_extras_and_configuration(tmp_path,monkeypatch):
    p=plan(["unknown"]);f=tmp_path/"fixture.exe";f.write_bytes(b"one");a=payload.bind(tmp_path,p,"release")
    assert a!=payload.bind(tmp_path,p,"diagnostics");f.write_bytes(b"two")
    assert a!=payload.bind(tmp_path,p,"release");f.write_bytes(b"one");(tmp_path/"lib").write_bytes(b"x")
    assert a!=payload.bind(tmp_path,p,"release")
    for scope in sorted(payload.NW23_ATTEMPT_ROLES):
        monkeypatch.delenv("GITHUB_RUN_ID",raising=False)
        monkeypatch.delenv("GITHUB_RUN_ATTEMPT",raising=False)
        with pytest.raises(ValueError,match="exact run and attempt"):
            payload.bind(tmp_path,p,scope)
        monkeypatch.setenv("GITHUB_RUN_ID","100")
        monkeypatch.setenv("GITHUB_RUN_ATTEMPT","1")
        exact=payload.bind(tmp_path,p,scope)
        with pytest.raises(ValueError,match="exact run and attempt"):
            monkeypatch.setenv("GITHUB_RUN_ATTEMPT","bad")
            payload.bind(tmp_path,p,scope)
        monkeypatch.setenv("GITHUB_RUN_ATTEMPT","2")
        assert exact!=payload.bind(tmp_path,p,scope)
        monkeypatch.setenv("GITHUB_RUN_ATTEMPT","1")
        monkeypatch.setenv("GITHUB_RUN_ID","101")
        assert exact!=payload.bind(tmp_path,p,scope)
        monkeypatch.setenv("GITHUB_RUN_ID","100")
        assert exact==payload.bind(tmp_path,p,scope)
    assert "run" not in payload.bind(tmp_path,p,"release")
def test_delivery_is_offline_and_explicit():
    with pytest.raises(ValueError):plan(["unknown"],event="push",profile="gpu")
    assert all(plan(["unknown"],profile="gpu")["groups"].values())
    for profile in pp.PROFILES[1:]:
        p=plan([],"workflow_dispatch",profile)
        assert not any("physical" in name for name in p["jobs"]) and p["groups"]["portable"]
    ci=(ROOT/".github/workflows/ci.yml").read_text()
    delivery=(ROOT/".github/workflows/artifact-delivery.yml").read_text()
    for text in (ci,delivery):assert "self-hosted" not in text and "pull_request_target" not in text and "hardware-validation.yml" not in text


def test_native_cpu_crops_only_route_through_manual_delivery():
    ci=(ROOT/".github/workflows/ci.yml").read_text(encoding="utf-8")
    delivery=(ROOT/".github/workflows/artifact-delivery.yml").read_text(encoding="utf-8")
    direct=ci.split("  workflow_call:",1)[0]
    assert "native_cpu_reference" not in direct
    assert "native_cpu_reference:\n        type: boolean\n        default: false" in ci
    guard="inputs.native_cpu_reference && github.event_name == 'workflow_dispatch' && inputs.delivery == 'film-native'"
    # The current native production split has its own guarded worker; the
    # historical owner and independent verifier retain the same explicit guard.
    assert ci.count("NATIVE_CPU_REFERENCE: ${{ "+guard+" }}")==3
    assert "@('--build-only')" in ci and "mode=(--build-only)" in ci
    assert 'test "$SOURCE" = "$GITHUB_SHA"' in ci
    assert "pull_request:" not in delivery and "workflow_dispatch:" in delivery
    lane=delivery.split("\n  native-cpu-reference:\n",1)[1].split("\n  reject-reference-mismatch:",1)[0]
    assert "inputs.source == github.sha" in lane and "inputs.profile == 'film-native'" in lane
    assert "native_cpu_reference: true" in lane
    assert delivery.count("native_cpu_reference: true")==1


@pytest.fixture
def runner_plan(tmp_path):
    """Run the exact Linux plan command with the real checkout and event-file inputs."""
    def git(rev):
        return subprocess.check_output(["git", "rev-parse", rev], cwd=ROOT, text=True).strip()

    revision, tree = git("HEAD"), git("HEAD^{tree}")
    event_path = tmp_path / "event.json"
    output, summary = tmp_path / "outputs", tmp_path / "summary"

    def run(inputs, *, event="workflow_dispatch", delivery="none"):
        payload = {"inputs": {**(inputs or {}), "profile": delivery, "source": revision}} if delivery != "none" else {}
        if delivery == "none" and inputs is not None:
            payload["inputs"] = inputs
        event_path.write_text(json.dumps(payload), encoding="utf-8")
        # Artifact Delivery's controlling trigger SHA is not its independently
        # requested source. Authorization is a separate, unchanged workflow step.
        control = revision if delivery == "none" else "0" * 40
        env = {**os.environ, "GITHUB_ACTIONS": "true", "GITHUB_EVENT_NAME": event,
               "GITHUB_SHA": control, "GITHUB_EVENT_PATH": str(event_path),
               "GITHUB_OUTPUT": str(output), "GITHUB_STEP_SUMMARY": str(summary)}
        return subprocess.run([sys.executable, "tools/ci/product_plan.py", "plan"], cwd=ROOT,
                              env=env, capture_output=True, encoding="utf-8")

    return run, revision, tree, output, summary


@pytest.mark.parametrize(("native_pair", "film_pair"), [
    (None, None), (("", ""), ("", "")),
    (("1", "1"), ("2", "2")), (("1", "2"), ("2", "1")),
    (("1", "4"), ("1", "1")), (("2", "1"), ("1", "4")), (("2", "2"), ("1", "2")),
])
def test_direct_dispatch_build_budgets_leave_exact_plan_and_coverage_unchanged(runner_plan, native_pair, film_pair):
    run, revision, tree, output, summary = runner_plan
    inputs = None if native_pair is None else dict(zip(
        ("native_production_workers", "native_build_jobs", "film_build_workers", "film_build_jobs"),
        (*native_pair, *film_pair), strict=True,
    ))
    result = run(inputs)
    assert result.returncode == 0, result.stderr
    actual = json.loads(output.read_text().removeprefix("plan="))
    assert actual == pp.make("workflow_dispatch", [], revision, tree, None)
    assert actual["jobs"]["windows-production"] and actual["jobs"]["windows-film"]
    assert f"Tested `{revision}` / tree `{tree}`" in summary.read_text()


@pytest.mark.parametrize(("inputs", "lane", "error"), [
    ({"native_production_workers": "2", "native_build_jobs": "4"}, "native", "four nominal Ninja slots"),
    ({"native_build_jobs": "4"}, "native", "four nominal Ninja slots"),  # default native workers=2
    ({"film_build_workers": "2", "film_build_jobs": "4"}, "film", "four nominal Ninja slots"),
    ({"film_build_workers": "3"}, "film", "workers must be 1 or 2"),
    ({"film_build_jobs": "8"}, "film", "jobs must be 1, 2, or 4"),
    ({"native_build_jobs": "legacy"}, "native", "single decimal choice"),
    ({"native_production_workers": 2}, "native", "single decimal choice"),
])
def test_direct_dispatch_refuses_unsafe_budget_before_publishing_a_plan(runner_plan, inputs, lane, error):
    run, _, _, output, summary = runner_plan
    result = run(inputs)
    assert result.returncode != 0
    assert error in result.stderr and f"{lane}_build_jobs" in result.stderr
    assert not output.exists() and not summary.exists()


def test_windows_fanout_requires_a_successful_linux_plan():
    ci = (ROOT / ".github/workflows/ci.yml").read_text()
    _, *jobs = re.split(r"(?m)^  ([a-z][a-z0-9-]*):\n", ci.split("\njobs:\n", 1)[1])
    blocks = dict(zip(jobs[::2], jobs[1::2], strict=True))
    assert "runs-on: ubuntu-latest" in blocks["plan"]
    assert "python tools/ci/product_plan.py plan" in blocks["plan"]
    for lane in ("windows-production", "windows-authoring", "windows-film", "windows-native-proofs", "native-artifacts",
                 "generated-artifacts", "legacy-native-producer",
                 "gpu-runtime", "generated-runtime"):
        assert "    - plan\n" in blocks[lane]
        assert "needs.plan.result == 'success'" in blocks[lane]


@pytest.mark.parametrize(("event", "delivery"), [
    ("push", "none"), ("schedule", "none"), ("workflow_dispatch", "audio"), ("workflow_dispatch", "examples"),
])
def test_only_direct_benchmark_dispatch_admits_resource_selectors(runner_plan, event, delivery):
    run, revision, tree, output, _ = runner_plan
    result = run({"native_build_jobs": "4", "film_build_workers": "2", "film_build_jobs": "4"},
                 event=event, delivery=delivery)
    assert result.returncode == 0, result.stderr
    assert json.loads(output.read_text().removeprefix("plan=")) == pp.make(event, [], revision, tree, None, delivery)


def test_duplicate_portable_owner_or_missing_namespace_fails():
    from portable_tests import check_collection
    fam={"name":"a","patterns":["tests/a.py"]}
    with pytest.raises(ValueError): check_collection(["tests/a.py::x"],{"families":[fam,fam]})
    with pytest.raises(ValueError): check_collection(["tests/b.py::x"],{"families":[fam]})

def test_missing_impact_map_never_narrows_native_fallback(tmp_path,monkeypatch):
    monkeypatch.setattr(pp.impact,"DEFAULT_MAP",tmp_path/"missing")
    p=plan(["fixtures/nw14/hotel_corridor.nwgraph"])
    assert all(value for key,value in p["groups"].items() if key not in ("native","inspection","cpu"))
    assert not any(p["groups"][key] for key in ("native","inspection","cpu")) and p["routing_error"]

def test_canonical_changes_reach_all_consumers():
    p=plan(["tools/canonical_export_reproducibility.py"])
    assert all(p["groups"][g] for g in ("canonical","compact","gpu","geometry"))

def test_delivery_source_migration_floor():
    from authorize_source import authorize
    import subprocess
    sha="a"*40
    def old(argv,**kw):
        return subprocess.CompletedProcess(argv,0,sha+"\n" if "rev-parse" in argv else "", "")
    with pytest.raises(ValueError,match="predates"):
        authorize(sha,run=old)
    with pytest.raises(ValueError,match="full lowercase"):
        authorize("main",run=old)

def test_work_graphs_delivery_preflight_requires_the_exact_sources_worktree_helper(tmp_path):
    from authorize_source import authorize, MARKER, REQUIRED
    import subprocess
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=tmp_path, text=True).strip()
    git("init", "-q")
    git("config", "user.name", "Delivery fixture")
    git("config", "user.email", "fixture@example.invalid")
    for name in REQUIRED:
        path=tmp_path/name
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text("fixture")
    (tmp_path/MARKER).write_text((ROOT/MARKER).read_text())
    git("add", ".");git("commit", "-qm", "Product CI before Work Graphs isolation")
    prior=git("rev-parse", "HEAD")
    helper="tools/ci/checked_worktree.py"
    oid=git("hash-object", "-w", "tools/ci/product_plan.py")
    git("update-index", "--add", "--cacheinfo", f"120000,{oid},{helper}")
    git("commit", "-qm", "Not a regular copy of the helper")
    linked=git("rev-parse", "HEAD")
    git("update-index", "--cacheinfo", f"100644,{oid},{helper}")
    git("commit", "-qm", "Delivery-capable tracked helper")
    exact=git("rev-parse", "HEAD")
    git("update-ref", "refs/remotes/origin/main", exact)
    def run(argv, **kwargs):
        return subprocess.run(argv, cwd=tmp_path, **kwargs)
    authorize(prior,profile="compact",run=run)
    with pytest.raises(ValueError,match="predates build-only production delivery"):
        authorize(prior,profile="production",run=run)
    for unsuitable in (prior,linked):
        with pytest.raises(ValueError,match="predates"):
            authorize(unsuitable,profile="work-graphs",run=run)
    authorize(exact,profile="work-graphs",run=run)
    workflow=(ROOT/".github/workflows/ci.yml").read_text()
    assert 'authorize_source.py "$SOURCE" "$DELIVERY_PROFILE"' in workflow
    assert "DELIVERY_PROFILE: ${{ inputs.delivery }}" in workflow

def test_reviewed_node_cannot_disappear_with_surviving_family():
    from portable_tests import check_collection
    with pytest.raises(ValueError,match="missing reviewed"):
        check_collection(["tests/f.py::b"],{"families":[{"name":"f","patterns":["tests/f.py"]}]},["tests/f.py::a","tests/f.py::b"])

def test_capability_build_selects_film_consumer():
    assert plan(["src/nw11/CMakeLists.txt"])["groups"]["film"]

def test_attempt_benchmark_rejects_missing_retried_or_duplicate_jobs():
    import benchmark
    r={"id":17,"status":"completed","head_sha":"a"*40,"conclusion":"success","html_url":"run","run_attempt":2,
       "created_at":"2026-01-01T10:00:00Z","run_started_at":"2026-01-02T10:00:00Z"}
    j={"id":1,"run_id":17,"run_attempt":2,"head_sha":r["head_sha"],"name":"compile","html_url":"job","status":"completed",
       "started_at":"2026-01-02T10:00:02Z","completed_at":"2026-01-02T10:01:02Z","conclusion":"success","steps":[]}
    report=benchmark.measure(r,{"total_count":1,"jobs":[j]})
    assert (report["elapsed_seconds"],report["runner_minutes"],report["first_job_queue_seconds"])==(62,1,2)
    for n,jobs in ((2,[j]),(2,[j,j]),(1,[{**j,"run_attempt":1}]),(1,[{**j,"head_sha":"b"*40}])):
        with pytest.raises(ValueError):benchmark.measure(r,{"total_count":n,"jobs":jobs})

def test_premerge_artifact_is_qualified_by_exact_source_run_and_attempt():
    from delivery_receipt import qualify
    sha,head,base,tree=(x*40 for x in "abcd");repo="owner/nodewerk"
    run={"repository":{"full_name":repo},"head_repository":{"full_name":repo},"conclusion":"success","id":33,"run_attempt":2,
         "head_branch":"work","head_sha":head,"path":".github/workflows/ci.yml","event":"pull_request",
         "pull_requests":[{"base":{"sha":base,"ref":"main"},"head":{"sha":head}}]}
    jobs=[{"name":"ci-verdict","conclusion":"success","run_id":33,"run_attempt":2,"steps":[{"name":f"Qualified {sha} tree {tree}","conclusion":"success"}]}]
    commit={"sha":sha,"tree":{"sha":tree},"parents":[{"sha":base},{"sha":head}]}
    assert qualify(repo,run,jobs,commit,sha,"film-native")==tree
    for bad in ({**run,"head_repository":{"full_name":"foreign"}},{**run,"run_attempt":1},{**run,"conclusion":"failure"}):
        with pytest.raises(ValueError):qualify(repo,bad,jobs,commit,sha,"film-native")
    with pytest.raises(ValueError):qualify(repo,run,jobs,{**commit,"parents":[{"sha":base}]},sha,"film-native")
    with pytest.raises(ValueError,match="CleanSystem"):qualify(repo,run,jobs,commit,sha,"clean-system")
    for replacement in ({**commit,"sha":"e"*40},{**commit,"tree":{"sha":"f"*40}}):
        with pytest.raises(ValueError,match="synthetic merge"):
            qualify(repo,run,jobs,replacement,replacement["sha"],"film-native")
    physical={**run,"path":".github/workflows/hardware-validation.yml","head_sha":sha,"head_branch":"main","event":"workflow_dispatch"}
    job={**jobs[0],"name":"Physical Windows 11 x64 GPU Evidence & CleanSystem Package","steps":[{"name":name,"conclusion":"success"} for name in ("Run NW-01 Full physical-evidence validation","Upload NW-01 clean-system deployment","Enforce verified Full baseline")]}
    assert qualify(repo,physical,[job],commit,sha,"clean-system")==tree
    for event in ("push","workflow_dispatch"):
        legacy={**physical,"path":".github/workflows/ci.yml","event":event}
        assert qualify(repo,legacy,[job],commit,sha,"clean-system")==tree
        with pytest.raises(ValueError,match="CleanSystem"):
            qualify(repo,legacy,[{**job,"steps":job["steps"][:2]}],commit,sha,"clean-system")

def test_cpu_reference_rejects_semantically_wrong_or_corrupt_pixels(tmp_path,monkeypatch):
    import cpu_reference as cpu
    import hashlib
    monkeypatch.setattr(cpu.nw08_editor,"emit_graph_text",lambda g:g)
    data=cpu.doubles([0.1,0.2,0.3,1.])
    (tmp_path/"frame-7.f64le").write_bytes(data)
    row={"file":"frame-7.f64le","sha256":hashlib.sha256(data).hexdigest(),"tick":7,"size":[1,1],"graph":cpu.key("full graph",7,(1,1))[0]}
    (tmp_path/"oracle.json").write_text(json.dumps({"revision":"c"*40,"format":"graph-cpu-f64le-v1","frames":[row]}))
    assert list(cpu.load(tmp_path,"full graph",[7],[1,1],"c"*40).values())[0][1]==0.2
    with pytest.raises(ValueError,match="semantic"):cpu.load(tmp_path,"mutated graph",[7],[1,1],"c"*40)
    with pytest.raises(ValueError,match="incomplete"):cpu.load(tmp_path,"full graph",[8],[1,1],"c"*40)
    (tmp_path/"frame-7.f64le").write_bytes(data[::-1])
    with pytest.raises(ValueError,match="corrupt"):cpu.load(tmp_path,"full graph",[7],[1,1],"c"*40)

def test_reviewed_linux_skip_uses_literal_parameter_id_and_reason():
    from portable_tests import Audit
    row="tests/test_nw09_export_and_package.py::test_history_hlsl_compiles_with_real_dxc_when_available[fixture0]"
    allowed=json.loads((ROOT/"ci/portable-platform-skips.json").read_text())
    audit=Audit(allowed);audit.nodes={row:"nw09"};audit.completed={row}
    audit.skips={row:"Skipped: "+allowed[row]};audit.verify()
    audit.skips={row.replace("fixture0","future-fixture"):"Skipped: "+allowed[row]}
    with pytest.raises(ValueError,match="unexpected skip"):audit.verify()

def test_oracle_rendezvous_never_consumes_foreign_attempt_or_missing_hash():
    from wait_oracle import authenticated
    from wait_oracle import marker as producer_marker
    plan="b"*64;sha="a"*64;role="cpu-oracle"
    marker=f"Ready {role} {plan} 44 {sha}"
    j={"name":"cpu-reference","run_id":12,"run_attempt":2,"conclusion":None,"status":"in_progress","steps":[{"name":marker,"conclusion":"success"}]}
    a={"id":44,"name":f"{role}-2-{plan}-{sha}","expired":False,"digest":"sha256:"+"c"*64,"workflow_run":{"id":12}}
    def check(jobs,artifacts):return authenticated(role,jobs,artifacts,run_id=12,attempt=2,plan_id=plan)
    assert check([j],[a])=={"id":"44","name":a["name"],"digest":sha}
    assert check([{**j,"run_attempt":1}],[a]) is None
    assert check([{k:v for k,v in j.items() if k != "run_attempt"}],[a]) is None
    assert check([{**j,"run_attempt":2.0}],[a]) is None
    assert producer_marker(role,[{**j,"run_attempt":True}],run_id=12,attempt=1,plan_id=plan) is None
    assert check([{**j,"steps":[]}],[a]) is None
    assert check([j],[{**a,"id":45}]) is None
    for bad in ({**a,"expired":True},{**a,"name":"other"},{**a,"digest":"missing"},{**a,"workflow_run":{"id":13}}):
        with pytest.raises(ValueError):check([j],[bad])
    for bad in ({**j,"conclusion":"failure"},{**j,"steps":j["steps"]*2},{**j,"steps":[{"name":marker[:-5],"conclusion":"success"}]}):
        with pytest.raises(ValueError):check([bad],[a])

def test_fresh_native_target_is_bound_to_its_own_tracked_inputs(tmp_path,monkeypatch):
    from production_targets import select
    import subprocess
    def git(*args):
        return subprocess.check_output(["git",*args],cwd=tmp_path,text=True).strip()
    def write(name,obj):
        p=tmp_path/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(obj))
    def commit():
        git("add","-A");git("-c","user.name=Test","-c","user.email=test@example.invalid","commit","-m","fixture")
    git("init","-q")
    for n in ("old","new"):
        pre="productions/"+n
        d={"id":n,"format":"nw13.production","rendering":{"work_profile":"production-v1"},
           "graph":pre+".nwgraph","song":pre+".song.json","scene":"shared/scene.json","geometry":"shared/geo.json"}
        write(pre+".production.json",d)
        for k in ("song","scene","geometry","graph"):write(d[k],{k:"fixture"})
    registry={"version":1,"current":"old","native":{"old":{"manifest":"productions/old.production.json","graph_authority":"imported"}},"reference_sources":["shared/scene.json"]}
    write("ci/production-targets.v1.json",registry);commit()
    with pytest.raises(ValueError,match="register new production"):select(["productions/new.nwgraph"],tmp_path)
    write("docs/new-input.md",{"owned":True})
    registry["native"]["new"]={"manifest":"productions/new.production.json","graph_authority":"imported","additional_inputs":[{"path":"docs/new-input.md","role":"reference-metadata"}]};write("ci/production-targets.v1.json",registry);commit()
    chosen,unique=select(["productions/new.nwgraph"],tmp_path)
    assert len(chosen)==1;target=chosen[0]
    assert target["id"]=="new" and target["inputs"]["productions/new.nwgraph"]==git("rev-parse","HEAD:productions/new.nwgraph")
    assert "shared/scene.json" not in unique and "productions/new.song.json" in unique
    for event in (["productions/new.nwgraph","productions/old.nwgraph"],["shared/scene.json"],["shared/geo.json"],[]):
        assert [t["id"] for t in select(event,tmp_path)[0]]==["old","new"]
    with pytest.raises(ValueError,match="unregistered authored"):select(["productions/unknown.png"],tmp_path)
    # Exercise the real Git diff with a second production untouched by the graph edit.
    base=git("rev-parse","HEAD");write("src/player/shared.cpp",{"change":True});write("productions/new.nwgraph",{"edit":True});commit()
    monkeypatch.chdir(tmp_path)
    resolve=pp.production_targets.resolve
    monkeypatch.setattr(pp.production_targets,"select",lambda paths:select(paths,tmp_path))
    monkeypatch.setattr(pp.production_targets,"resolve",lambda paths,root=tmp_path,rev="HEAD":resolve(paths,root,rev))
    rev=git("rev-parse","HEAD");paths=pp.impact.git_changed_paths(base,rev)
    mixed=pp.make("pull_request",paths,rev,git("rev-parse","HEAD^{tree}"),base,legacy_demo=True)
    assert mixed["groups"]["native"] and [t["id"] for t in mixed["targets"]]==["old","new"]
    engine=pp.make("pull_request",paths,rev,git("rev-parse","HEAD^{tree}"),base)
    assert engine["groups"]["core"] and engine["jobs"]["portable-contracts"] and not engine["targets"]
    assert not engine["groups"]["native"]
    pure=pp.make("pull_request",["productions/new.nwgraph","README.md"],rev,git("rev-parse","HEAD^{tree}"),base,legacy_demo=True)
    assert [t["id"] for t in pure["targets"]]==["new"] and not pure["groups"]["film"]
    owned=pp.make("pull_request",["docs/new-input.md"],rev,git("rev-parse","HEAD^{tree}"),base,legacy_demo=True)
    assert not owned["docs_only"] and owned["groups"]["portable"] and owned["groups"]["native"]
    assert owned["targets"][0]["input_roles"]["docs/new-input.md"]=="reference-metadata"


def test_benchmark_binds_executed_verdict_checkout_not_pull_request_head():
    import benchmark
    h,s,t=(c*40 for c in "abc")
    r={"id":41,"status":"completed","head_sha":h,"conclusion":"success","html_url":"run","run_attempt":1,"name":"Continuous Integration","path":".github/workflows/ci.yml",
       "created_at":"2026-01-01T10:00:00Z","run_started_at":"2026-01-01T10:00:00Z"}
    j={"id":1,"run_id":41,"run_attempt":1,"head_sha":h,"name":"ci-verdict","html_url":"job","status":"completed",
       "started_at":"2026-01-01T10:00:02Z","completed_at":"2026-01-01T10:01:02Z","conclusion":"success","steps":[]}
    with pytest.raises(ValueError,match="verified tested"):benchmark.measure(r,{"total_count":1,"jobs":[j]})
    j["steps"]=[{"name":f"Qualified {s} tree {t}","started_at":j["started_at"],"completed_at":j["completed_at"],"conclusion":"success"}]
    report=benchmark.measure(r,{"total_count":1,"jobs":[j]});assert (report["tested_source"],report["tested_tree"])==(s,t)

def test_partial_rerun_without_current_producer_fails_fast():
    from wait_oracle import can_wait
    j={"name":"deliver / cpu-reference","run_attempt":2,"status":"in_progress"}
    can_wait([j],2,"cpu-reference")
    for jobs in ([],[{**j,"run_attempt":1}],[{**j,"status":"completed"}],[{**j,"name":"other"}]):
        with pytest.raises(ValueError,match="Re-run all jobs"):can_wait(jobs,2,"cpu-reference")

def test_only_native_delivery_does_not_compute_small_film_controls():
    for profile in ("production","film-native"):
        p=plan([],"workflow_dispatch",profile)
        assert p["groups"]["native"] and not p["groups"]["cpu"] and not p["groups"]["film"]

def test_all_selected_native_roles_checked_at_download(tmp_path,monkeypatch):
    import native_production as production
    targets=[{"id":n,"manifest":"fixtures/"+n+".json","inputs":{}} for n in ("second","first")]
    p={"revision":"a"*40,"tree":"b"*40,"targets":targets}
    for t in targets:
        role=tmp_path/"targets"/t["id"];role.mkdir(parents=True)
        (role/"nodewerk-player.exe").write_bytes(t["id"].encode());(role/"build.json").write_text("{}")
    visited=[]
    monkeypatch.setattr(production,"verify_role",lambda r,t,p:visited.append(t["id"]))
    production.assemble(p,tmp_path);production.verify_set(p,tmp_path)
    assert visited==["second","first"]
    assert (tmp_path/"nodewerk-player.exe").read_bytes()==b"second"
    with pytest.raises(ValueError,match="role set"):production.verify_set({**p,"targets":targets[:1]},tmp_path)
    (tmp_path/"targets/first/nodewerk-player.exe").write_bytes(b"another-role")
    with pytest.raises(ValueError,match="file hash"):production.verify_set(p,tmp_path)

def test_native_verify_set_cli_accepts_relative_download_path_without_following_links(tmp_path,monkeypatch):
    import os
    import native_production as production
    # The retained explicit/historical production verifier still owns this path contract.
    target=legacy_plan([],event="push")["targets"][0]
    p={"revision":"a"*40,"tree":"b"*40,"targets":[target]}
    delivered=tmp_path/"build/delivered"
    role=delivered/"targets"/target["id"]
    role.mkdir(parents=True)
    (role/"nodewerk-player.exe").write_bytes(b"synthetic player")
    (role/"build.json").write_text("{}",encoding="utf-8")
    production.handoff.copy_member(role,"source/"+target["manifest"],(ROOT/target["manifest"]).read_bytes())
    production.assemble(p,delivered)
    # Keep the real member guard in this test; stub the independently tested
    # PE/provenance validation and Git event witness, not the path resolution.
    def verify_role(directory, selected, _plan):
        assert production.handoff.member(directory,"source/"+selected["manifest"]).is_file()
    monkeypatch.setattr(production,"verify_role",verify_role)
    monkeypatch.setattr(pp,"check",lambda observed: observed==p or pytest.fail("wrong plan"))
    monkeypatch.setenv("PLAN",json.dumps(p))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys,"argv",["native_production.py","verify-set","--root","build/delivered"])
    production.main()
    (delivered/"build.json").write_text("malformed",encoding="utf-8")
    with pytest.raises(ValueError,match="invalid default runnable role"):
        production.main()
    if os.name!="nt":  # hosted Linux always has symlinks; Windows may lack privilege
        (delivered/"build.json").write_text("{}",encoding="utf-8")
        delivered.rename(tmp_path/"real-directory")
        delivered.symlink_to(tmp_path/"real-directory",target_is_directory=True)
        with pytest.raises(ValueError,match="linked production artifact directory"):
            production.main()

def test_probe_transfer_uses_reproducibility_lane_when_gpu_and_film_selected():
    ci=(ROOT/".github/workflows/ci.yml").read_text()
    assert ci.count("cmake --build build/nw13-probe --target nw11_capability_probe")==1
    assert "groups.gpu == false && (" in ci and "wait_oracle.py capability-probe" in ci
    assert "Verify film capability probe source, configuration and binary hash" in ci

def test_forged_plan_with_resigned_digest_cannot_skip_required_jobs(monkeypatch):
    # This fictional generic PR is not the hosted run's owner PR.
    monkeypatch.delenv("GITHUB_ACTIONS",raising=False)
    import copy
    p=plan(["unknown"]);context=("pull_request","a"*40,"c"*40,"d"*40,"none")
    monkeypatch.setattr(pp,"facts",lambda:context)
    monkeypatch.setattr(pp,"git",lambda *args:{"HEAD":"a","HEAD^{tree}":"b","HEAD^1":"c","HEAD^2":"d"}[args[-1]]*40)
    # This unit tests reconstruction and verdict tampering, not Git ancestry;
    # real synthetic merge tests exercise the authentication/continuity boundary.
    monkeypatch.setattr(pp.release_samples,"authenticated_pr_base",lambda root,rev,base,head,**kw:base)
    monkeypatch.setattr(pp.release_samples,"require_local_continuity",lambda *a:None)
    monkeypatch.setattr(pp.impact,"git_changed_paths",lambda base,rev:["unknown"])
    pp.check(p)
    for field,subkey,value in (("jobs","windows-production",False),("groups","portable",False),("groups","cpu",1),
                               ("base",None,"e"*40),("event",None,"push"),("paths",None,["README.md"]),("delivery",None,"gpu")):
        forged=copy.deepcopy(p)
        if subkey:forged[field][subkey]=value
        else:forged[field]=value
        forged.pop("id");forged["id"]=pp.digest(forged)
        with pytest.raises(ValueError,match="independent"):pp.check(forged)
    fallback=pp.observed(context,conservative=True);pp.check(fallback)
    fallback["jobs"]["gpu-runtime"]=False;fallback.pop("id");fallback["id"]=pp.digest(fallback)
    with pytest.raises(ValueError,match="independent"):pp.check(fallback)

def test_event_witness_uses_immutable_github_inputs_not_mutated_job_env(tmp_path,monkeypatch):
    evt=tmp_path/"event.json";evt.write_text(json.dumps({"action":"labeled","label":{"name":"deliver:film-native"},
        "pull_request":{"base":{"sha":"c"*40},"head":{"sha":"d"*40}}}))
    monkeypatch.setenv("GITHUB_ACTIONS","true");monkeypatch.setenv("GITHUB_EVENT_NAME","pull_request")
    monkeypatch.setenv("GITHUB_EVENT_PATH",str(evt));monkeypatch.setenv("GITHUB_SHA","a"*40)
    monkeypatch.setenv("EXPECTED_SHA","e"*40);monkeypatch.setenv("PROFILE","gpu")
    assert pp.facts()==("pull_request","a"*40,"c"*40,"d"*40,"film-native")
    monkeypatch.setenv("GITHUB_EVENT_NAME","workflow_dispatch");evt.write_text(json.dumps({"inputs":{"source":"b"*40,"profile":"examples"}}))
    assert pp.facts()==("workflow_dispatch","b"*40,None,None,"examples")

def test_generated_and_gpu_runtime_wait_only_for_qualified_early_uploads(tmp_path):
    text=(ROOT/".github/workflows/ci.yml").read_text()
    # Slice top-level jobs only, not indented fields.
    import re
    def block(name):return re.split(r"(?m)^  [a-z][a-z0-9-]+:\s*$",text.split("\n  "+name+":\n",1)[1],maxsplit=1)[0]
    for host,short,roles,producer,legacy in (("generated-runtime","generated",["generated"],"generated-artifacts",True),
                                              ("gpu-runtime","gpu",["gpu","canonical"],"native-artifacts",True)):
        runtime=block(host);ready=block(short+"-ready")
        assert "    - "+short+"-ready" in runtime and "    - windows-production" not in runtime and "    - windows-native-proofs" not in runtime
        assert "runs-on: ubuntu-latest" in ready and "wait_oracle.py "+" ".join(roles) in ready and "permissions:" in ready
        assert "    - "+producer in ready and "    - legacy-native-producer" in ready
        assert "    - windows-production" not in ready and "    - windows-native-proofs" not in ready
        if short=="gpu":
            assert "groups.canonical" in ready
            assert "needs.windows-production.result" not in ready
        assert "    - windows-production" in block("ci-verdict")
        assert all(short+"-ready.outputs."+r+"_id" in runtime and short+"-ready.outputs."+r+"_digest" in runtime for r in roles)
        assert "artifact-ids:" in runtime and "Verify planned revision and tree" in runtime
        assert "    - "+short+"-ready" in block("ci-verdict") and "    - "+host in block("ci-verdict")
    assert "Ready generated " in block("generated-artifacts") and "Ready gpu " in block("native-artifacts")
    # Run the actual workflow bridge from an old checkout whose oracle has
    # no modern guard. The guard must come from the workflow's immutable Git
    # commit; it and the stock consumer share one step-level 45 minute budget.
    import textwrap
    ready=block("gpu-ready")
    step=ready.split("    - name: Authenticate early producer uploads",1)[1].split("    - name: Record",1)[0]
    assert "timeout-minutes: 45" in step and "WORKFLOW_COMMIT: ${{ github.workflow_sha }}" in step
    bridge=textwrap.dedent(step.split("      run: |\n",1)[1].split("      id:",1)[0])
    def git(*args):
        return subprocess.check_output(["git","-c","user.name=test","-c","user.email=test@example.invalid",*args],
                                       cwd=tmp_path,text=True).strip()
    git("init","-q")
    script=tmp_path/"tools/ci/wait_oracle.py";script.parent.mkdir(parents=True)
    script.write_text("import sys\nassert sys.argv[1:]==['gpu','canonical']\nprint('stock receipt')\n")
    git("add",".");git("commit","-qm","old source")
    old=git("rev-parse","HEAD")
    script.write_text("import os,sys\nassert sys.argv[1:]==['--historical-production']\n"
                      "print('workflow guard')\nraise SystemExit(int(os.environ['GUARD_EXIT']))\n")
    git("add",".");git("commit","-qm","workflow source")
    current=git("rev-parse","HEAD");git("checkout","-q",old)
    def exercise(split,guard_exit,commit):
        return subprocess.run(["bash","-e","-o","pipefail","-c",bridge],cwd=tmp_path,text=True,capture_output=True,
             env={**os.environ,"SPLIT_GPU":split,"GUARD_EXIT":str(guard_exit),"WORKFLOW_COMMIT":commit,
                  "RUNNER_TEMP":str(tmp_path)})
    assert exercise("false",0,current).stdout.splitlines()==["workflow guard","stock receipt"]
    refused=exercise("false",7,current)
    assert refused.returncode==7 and refused.stdout.splitlines()==["workflow guard"]
    assert exercise("false",0,"a"*40).returncode!=0
    assert exercise("true",7,"not-read").stdout.splitlines()==["stock receipt"]
    assert "Ready canonical " in block("windows-production")
    residual=block("windows-native-proofs")
    configure="Configure NW-07 diagnostic sibling build"
    build="Build diagnostic capture sibling"
    assert residual.index(configure)<residual.index(build)<residual.index("receipt --job windows-native-proofs")
    for role,sign in (("windows-native-proofs",""),("windows-production","!")):
        for step in (configure,build):
            fragment=block(role).split("    - name: "+step+"\n")[1].split("    - ",1)[0]
            assert "groups.canonical && "+sign+"fromJSON(needs.plan.outputs.plan).jobs['native-artifacts']" in fragment
    for step,prereqs in ((configure,("planned_native_source","pinned_native_setup")),(build,("nw07_independent_diagnostic_config",))):
        fragment=residual.split("    - name: "+step+"\n")[1].split("    - ",1)[0]
        assert "!cancelled()" in fragment and "success()" not in fragment and "continue-on-error" not in fragment
        assert all("steps."+key+".outcome == 'success'" in fragment for key in prereqs)
    gpu=plan([],event="workflow_dispatch",profile="gpu")
    assert all(gpu["jobs"][job] for job in ("windows-production","windows-native-proofs","native-artifacts","gpu-ready","gpu-runtime"))
    # Replay the actual restricted expressions on the complete GPU plan.
    # An unguarded step inherits success() and would not run after the
    # unrelated residual failure in this fixture.
    def selected_step(name,cancelled=False,setup="success",prior="success",config="success"):
        fragment=residual.split("    - name: "+name+"\n")[1].split("    - ",1)[0]
        expr=fragment.split("      if: >-\n")[1].strip()
        atoms={"!cancelled()":not cancelled,
               "steps.planned_native_source.outcome == 'success'":True,
               "steps.pinned_native_setup.outcome == 'success'":setup=="success",
               "steps.nw07_independent_diagnostic_config.outcome == 'success'":config=="success",
               "fromJSON(needs.plan.outputs.plan).groups.canonical":gpu["groups"]["canonical"],
               "fromJSON(needs.plan.outputs.plan).jobs['native-artifacts']":gpu["jobs"]["native-artifacts"]}
        return (prior=="success" or "!cancelled()" in expr) and all(atoms[x.strip()] for x in expr.split("&&"))
    assert selected_step(configure,prior="failure") and selected_step(build,prior="failure")
    assert not selected_step(configure,setup="failure") and not selected_step(build,config="failure")
    assert not selected_step(configure,cancelled=True) and not selected_step(build,cancelled=True)

    legacy = block("legacy-native-producer")
    assert legacy.count("receipt --job windows-native-proofs") == 1
    assert "|| 'windows-native-proofs'" in legacy
    assert "|| 'historical-native-checks'" in block("windows-native-proofs")
    assert block("legacy-native-producer").count("Ready generated ") == 1
    assert block("legacy-native-producer").count("Ready gpu ") == 1
    assert "    - generated-artifacts" in block("ci-verdict") and "    - legacy-native-producer" in block("ci-verdict")
    assert block("windows-production").split("runs-on:")[0].count("    - ")==1  # only plan; no all-producer barrier


def test_work_graphs_delivery_does_not_select_unused_native_payload_producers():
    p = plan([], "workflow_dispatch", "work-graphs")
    assert p["groups"]["work_graphs"]
    assert not p["groups"]["core"] and not p["groups"]["gpu"]
    assert p["jobs"]["windows-native-proofs"]
    assert not p["jobs"]["native-artifacts"] and not p["jobs"]["generated-artifacts"]


def _filtered_verdict_needs(p, needs, *, mode="v2", explicit=True):
    verdict = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8").split("\n  ci-verdict:\n", 1)[1]
    marker = '        NEEDS="$(python - <<\'PY\'\n'
    tail = verdict.split(marker, 1)[1]
    code = tail.split('        PY\n        )"', 1)[0]
    code = "\n".join(line[8:] if line.startswith("        ") else line for line in code.splitlines())
    env = {**os.environ, "NEEDS": json.dumps(needs), "PLAN": json.dumps(p), "PORTABLE_MODE": mode,
           "EXPLICIT_SOURCE": "true" if explicit else "false"}
    return subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)


def test_historical_v2_verdict_keeps_legacy_native_protocol_and_strips_new_owners():
    portable_roles = ("portable-prep", "portable-ancillary", "portable-debris", "portable-theta", "portable-stairwell")
    current = plan([], "workflow_dispatch")
    assert current["jobs"]["native-artifacts"] and current["jobs"]["generated-artifacts"]
    current_needs = states(current)
    current_needs.update({role: {"result": "success"} for role in portable_roles})
    current_needs["legacy-native-producer"] = {"result": "skipped"}
    accepted = _filtered_verdict_needs(current, current_needs, explicit=False)
    assert accepted.returncode == 0, accepted.stderr
    projected = json.loads(accepted.stdout)
    assert "native-artifacts" in projected and "generated-artifacts" in projected
    assert "legacy-native-producer" not in projected
    current_needs["legacy-native-producer"] = {"result": "success"}
    assert _filtered_verdict_needs(current, current_needs, explicit=False).returncode != 0

    for profile, selected in (("production", False), ("compact", False), ("gpu", True), ("audio", True)):
        historical = legacy_plan([], "workflow_dispatch", profile)
        assert historical["jobs"]["windows-native-proofs"] is selected
        for role in ("native-artifacts", "generated-artifacts"):
            historical["jobs"].pop(role)
        old = states(historical)
        old.update({role: {"result": "success"} for role in portable_roles})
        old.update({role: {"result": "skipped"} for role in ("native-artifacts", "generated-artifacts")})
        old["legacy-native-producer"] = dict(old["windows-native-proofs"])
        accepted = _filtered_verdict_needs(historical, old)
        assert accepted.returncode == 0, accepted.stderr
        assert set(json.loads(accepted.stdout)) == {"plan", *historical["jobs"]}
        assert _filtered_verdict_needs(historical, old, explicit=False).returncode != 0
        for bad in ("failure", "cancelled", "skipped" if selected else "success"):
            changed = {**old, "legacy-native-producer": {"result": bad}}
            assert _filtered_verdict_needs(historical, changed).returncode != 0
        if selected:
            old["legacy-native-producer"]["outputs"] = {"receipt": "foreign"}
            assert _filtered_verdict_needs(historical, old).returncode != 0

def test_nw11_specialized_execution_is_physical_only_on_current_sources():
    current = (plan(["src/nw11/render/nw11_scene_harness.cpp"]),
               plan([], "workflow_dispatch"), plan([], "workflow_dispatch", "gpu"),
               plan(["src/player/package_player.cpp"], profile="gpu"))
    for p in current:
        assert p["jobs"]["gpu-runtime"] and p["jobs"]["gpu-ready"]
        assert p["jobs"]["windows-native-proofs"] and p["jobs"]["windows-production"]
        assert p["nw11_specialized_policy"] == pp.NW11_SPECIALIZED_POLICY
        assert p["jobs"]["gpu-bundles"] == (p["delivery"] == "gpu")
        assert p["jobs"]["verify-delivered-gpu"] == (p["delivery"] == "gpu")
        pp.verdict(p, states(p))
        for role in ("mesh", "ray"):
            key = role + "_execution"
            for invalid in (None, "", "PASS", "UNSUPPORTED", "NOT_RUN"):
                bad = states(p)
                if invalid is None:
                    del bad["gpu-runtime"]["outputs"][key]
                else:
                    bad["gpu-runtime"]["outputs"][key] = invalid
                with pytest.raises(ValueError, match=f"{role} physical-only allocation"):
                    pp.verdict(p, bad)
        bad = states(p)
        bad["gpu-runtime"]["result"] = "failure"
        with pytest.raises(ValueError, match="gpu-runtime: required=True, actual=failure"):
            pp.verdict(p, bad)
    assert "nw11_specialized_policy" not in plan(["README.md"])
    historical = legacy_plan([], "workflow_dispatch", "gpu")
    assert historical["jobs"]["gpu-runtime"] and "nw11_specialized_policy" not in historical
    pp.verdict(historical, states(historical))

    workflow = (ROOT / ".github/workflows/ci.yml").read_text()
    runtime = workflow.split("\n  gpu-runtime:\n", 1)[1].split("\n  gpu-bundles:\n", 1)[0]
    steps = runtime.split("\n    - name: ")
    physical = next(s for s in steps if s.startswith("Record NW-11 specialized execution"))
    legacy = next(s for s in steps if s.startswith("Exercise headless advanced paths"))
    selector = "fromJSON(needs.plan.outputs.plan).nw11_specialized_policy"
    assert f"if: {selector} == '{pp.NW11_SPECIALIZED_POLICY}'" in physical
    assert f"if: {selector} != '{pp.NW11_SPECIALIZED_POLICY}'" in legacy
    for p in (*current, historical):
        matches = p.get("nw11_specialized_policy") == pp.NW11_SPECIALIZED_POLICY
        assert matches == (p is not historical)
    assert "--headless" not in physical and "--benchmark-json" not in physical
    assert 'foreach ($role in @("mesh", "ray"))' in physical
    assert "build/nw11-artifacts/independent" in physical and "-PathType Leaf" in physical
    assert pp.NW11_PHYSICAL_REQUIRED in physical
    assert "steps.nw11_allocation.outputs.mesh" in runtime
    assert "steps.nw11_allocation.outputs.ray" in runtime
    assert runtime.count("python tools/nw11_embed_production.py") == 2
    assert runtime.index("python tools/nw11_warp_smoke.py") < runtime.index("id: nw11_allocation")
    assert runtime.index("id: nw11_allocation") < runtime.index("Upload the production-package-bound executables")
    assert runtime.index("Upload the production-package-bound executables") < runtime.index("receipt --job gpu-runtime")
    assert "--allow-software --headless" in legacy
    bundles = workflow.split("\n  gpu-bundles:\n", 1)[1].split("\n  verify-delivered-gpu:\n", 1)[0]
    assert "    - gpu-runtime" in bundles
    assert "variant: nw11_optional_mesh.exe" in bundles and "variant: nw11_optional_ray.exe" in bundles
    assert "Build and compare validation bundles from both independent native builds" in bundles
    assert "python tools/nw11_verify.py bundle" in bundles


def test_gpu_readiness_entry_requires_both_original_exact_artifact_ids(tmp_path,monkeypatch):
    import io
    import wait_oracle as wait
    # Provider transport is the sole mocked boundary for receipt-state replay.
    monkeypatch.setattr(wait,"_bounded_open",lambda req,timeout,end:wait.urlopen(req,timeout=timeout))
    a="a"*64;p="b"*64;rid=131;attempt=1
    roles=[("gpu",31,"native-artifacts"),("canonical",32,"windows-production")]
    jobs=[{"id":100+i,"name":job,"run_id":rid,"run_attempt":attempt,"status":"in_progress","conclusion":None,
           "steps":[{"name":f"Ready {role} {p} {i} {a}","conclusion":"success"}]} for role,i,job in roles]
    artifacts=[{"id":i,"name":f"{wait.PREFIX[role]}-{attempt}-{p}-{a}","expired":False,"digest":"sha256:"+"d"*64,"workflow_run":{"id":rid}} for role,i,job in roles]
    reads=[]
    pages=[]
    late=[]
    clock=[10.]
    def api(req,timeout):
        reads.append(req.full_url)
        assert req.get_header("Authorization")=="Bearer fixture"
        if late and late[0] in req.full_url:
            clock[0] = 2710.
        if "/jobs?" in req.full_url:
            payload = pages.pop(0) if pages else {"total_count":2,"jobs":jobs}
        else:
            payload = next(a for a in artifacts if str(a["id"]) == req.full_url.split("/")[-1])
        return io.BytesIO(json.dumps(payload).encode())
    out=tmp_path/"outputs";monkeypatch.setattr(wait,"urlopen",api);monkeypatch.setattr(sys,"argv",["wait","gpu","canonical"])
    for k,v in {"GITHUB_OUTPUT":str(out),"GITHUB_REPOSITORY":"repo/nodewerk","GITHUB_RUN_ID":str(rid),"GITHUB_RUN_ATTEMPT":"1",
                "GH_TOKEN":"fixture","PLAN":json.dumps({"id":p,"jobs":{"native-artifacts":True,"generated-artifacts":True}})}.items():monkeypatch.setenv(k,v)
    wait.main()
    assert "gpu_id=31" in out.read_text() and "canonical_id=32" in out.read_text() and "gpu_digest="+a in out.read_text()
    assert len(reads)==3 and "/attempts/1/jobs" in reads[0] and reads[1].endswith("/artifacts/31") and reads[2].endswith("/artifacts/32")
    out.unlink();jobs[0]["conclusion"]="failure"
    with pytest.raises(ValueError,match="failed/cancelled"):wait.main()
    assert not out.exists()

    jobs[0]["conclusion"] = None
    # Whether a diagnostic sibling is still running or already failed, its
    # status cannot authorize or suppress an otherwise valid GPU admission.
    for sibling in ({"status":"in_progress","conclusion":None},{"status":"completed","conclusion":"failure"}):
        jobs.append({"id":990,"name":"windows-native-proofs","run_id":rid,"run_attempt":attempt,
                     "steps":[],**sibling})
        pages.append({"total_count":3,"jobs":jobs[:]})
        wait.main()
        assert "canonical_id=32" in out.read_text()
        out.unlink()
        jobs.pop()
    jobs[1].update(status="completed",conclusion="failure")
    with pytest.raises(ValueError,match="failed/cancelled"): wait.main()
    assert not out.exists()
    jobs[1].update(status="in_progress",conclusion=None)
    # Exercise genuine absent/queued/terminal/marker-without-archive on the
    # production polling entry, including per-request deadline exhaustion.
    for scenario,horizon in (("absent",120),("terminal",90),("no-archive",90),("queued",0)):
        with monkeypatch.context() as m:
            now=[0.0]
            m.setattr(wait.time,"monotonic",lambda:now[0])
            m.setattr(wait.time,"sleep",lambda delay:now.__setitem__(0,now[0]+delay))
            m.setattr(wait.random,"uniform",lambda *args:0)
            m.setattr(sys,"argv",["wait","generated"])
            def scripted(req,timeout):
                if "/jobs?" in req.full_url:
                    present=scenario!="absent"
                    active=scenario=="queued" and now[0]<10
                    owner={"id":123,"name":"generated-artifacts","run_id":rid,"run_attempt":1,
                           "status":"queued" if active else "completed","conclusion":None if active else "success",
                           "steps":[] if scenario=="terminal" or active else
                           [{"name":f"Ready generated {p} 81 {a}","conclusion":"success"}]}
                    return io.BytesIO(json.dumps({"total_count":int(present),"jobs":[owner] if present else []}).encode())
                if scenario=="no-archive":
                    raise wait.HTTPError(req.full_url,404,"missing",{},io.BytesIO(b""))
                return io.BytesIO(json.dumps({"id":81,"name":f"{wait.PREFIX['generated']}-1-{p}-{a}",
                    "expired":False,"digest":"sha256:"+"d"*64,"workflow_run":{"id":rid}}).encode())
            m.setattr(wait,"urlopen",scripted)
            if horizon:
                with pytest.raises(ValueError,match="readiness deadline"): wait.main()
                assert now[0]==horizon and not out.exists()
            else:
                wait.main()
                assert "generated_id=81" in out.read_text()
                out.unlink()
    for invalid_attempt in (True, 1.0, None, "1", 0, -1):
        reads.clear()
        pages.append({"total_count":2,"jobs":[{**jobs[0],"run_attempt":invalid_attempt},jobs[1]]})
        with pytest.raises(ValueError,match="malformed job run_attempt"):
            wait.main()
        assert len(reads) == 1 and "/attempts/1/jobs?" in reads[0] and not out.exists()

    for status in ("success","failure"):
        with monkeypatch.context() as m:
            m.setenv("GITHUB_SHA","c"*40);m.setenv("PLAN",json.dumps({"id":p,"jobs":{"gpu-ready":True}}))
            m.setattr(wait.time,"sleep",lambda *_:None)
            rows=[{**jobs[1],"status":"in_progress","conclusion":None,"head_sha":"c"*40},
                  {**jobs[1],"status":"completed","conclusion":status,"head_sha":"c"*40}]
            def historical(req,timeout):
                return io.BytesIO(json.dumps({"total_count":1,"jobs":[rows.pop(0)]}).encode())
            m.setattr(wait,"urlopen",historical)
            if status=="success":wait.historical_production()
            else:
                with pytest.raises(ValueError,match="unsuccessful historical"):wait.historical_production()
            assert not rows
    stale = {**jobs[0], "steps":[{"name":f"Ready gpu {p} 999 {a}","conclusion":"success"}]}
    pages.append({"total_count":2,"jobs":[stale]})
    monkeypatch.setattr(wait.time,"monotonic",lambda:clock[0])
    monkeypatch.setattr(wait.random,"uniform",lambda a,b:0.5)
    sleeps=[]
    monkeypatch.setattr(wait.time,"sleep",sleeps.append)
    reads.clear()
    wait.main()
    assert sleeps == [2.5]
    assert len(reads) == 4 and reads[0] == reads[1]
    assert reads[2].endswith("/artifacts/31") and reads[3].endswith("/artifacts/32")
    assert "gpu_id=31" in out.read_text()
    out.unlink()

    for endpoint, requests in (("/jobs?",1),("/artifacts/32",3)):
        late[:] = [endpoint]
        reads.clear()
        clock[0] = 10.
        with pytest.raises(ValueError,match="readiness deadline"):
            wait.main()
        assert len(reads) == requests and not out.exists()

    # Expiry after valid authentication must also prevent output.
    late.clear()
    clock[0] = 10.
    authenticate = wait.authenticated
    def authenticate_at_cutoff(role,*args,**kwargs):
        result = authenticate(role,*args,**kwargs)
        if role == "canonical":
            clock[0] = 2710.
        return result
    monkeypatch.setattr(wait,"authenticated",authenticate_at_cutoff)
    with pytest.raises(ValueError,match="readiness deadline"):
        wait.main()
    assert not out.exists()

def test_readiness_api_conditional_rate_and_network_retries(monkeypatch):
    import io, urllib.error
    from email.message import Message
    import wait_oracle as wait
    class Resp(io.BytesIO):
        headers={"ETag":'"subject"'}
    def err(status,headers=None,msg=b"busy"):
        h=Message()
        for k,v in (headers or {}).items():h[k]=v
        return urllib.error.HTTPError("fixture",status,"test",h,io.BytesIO(msg))
    api=wait.Api("owner/repo","fake",900);sleeps=[];requests=[]
    monkeypatch.setattr(wait.time,"monotonic",lambda:10);monkeypatch.setattr(wait.time,"time",lambda:1000)
    monkeypatch.setattr(wait.random,"uniform",lambda a,b:0.5);monkeypatch.setattr(wait.time,"sleep",sleeps.append)
    events=[Resp(b'{"ok":true}'),err(304),err(429,{"Retry-After":"17"}),err(503),
            urllib.error.URLError("temporary DNS"),err(403,{"X-RateLimit-Remaining":"0","X-RateLimit-Reset":"1050"}),Resp(b'{"ok":true}')]
    def request(req,timeout):
        requests.append(req);e=events.pop(0)
        if isinstance(e,Exception):raise e
        return e
    monkeypatch.setattr(wait,"urlopen",request)
    assert api.get("/first")=={"ok":True}==api.get("/first")
    assert requests[1].get_header("If-none-match")=='"subject"' and not sleeps
    assert api.get("/second")=={"ok":True}
    assert min(sleeps)>=2 and sleeps[0]>=17 and sleeps[-1]>=51
    # A peer providing bytes repeatedly would defeat an inactivity-only
    # timeout. The independent wall deadline actually kills and reaps it.
    with monkeypatch.context() as m:
        import time, subprocess
        m.setattr(time,"monotonic",time.perf_counter)
        children=[]
        real_popen=subprocess.Popen
        def popen(*args,**kw):
            children.append(real_popen(*args,**kw))
            return children[-1]
        m.setattr(subprocess,"Popen",popen)
        slow=[sys.executable,"-I","-c","import sys,time\nwhile True: print('x',flush=True);time.sleep(.02)"]
        with pytest.raises(urllib.error.URLError,match="timed out"):
            wait._managed_exchange(slow,b"",time.perf_counter()+0.7)
        assert len(children)==1 and children[0].poll() is not None
    # ETag is optional. A fresh 200 without one must invalidate the old body.
    events.extend([io.BytesIO(b'{"new":true}'),io.BytesIO(b'{"other":true}')])
    assert api.get("/first")=={"new":True} and api.get("/first")=={"other":True}
    assert requests[-1].get_header("If-none-match") is None
    events.append(err(304))
    with pytest.raises(urllib.error.HTTPError):api.get("/never-cached")
    events.append(err(403,msg=b"permission denied"))
    with pytest.raises(urllib.error.HTTPError):api.get("/forbidden")
    events.append(err(429,{"Retry-After":"1000"}))
    with pytest.raises(ValueError,match="deadline"):api.get("/too-late")

    prefix = "/actions/runs/12/attempts/2/jobs?per_page=100&page="
    neighbor = "/actions/runs/12/attempts/1/jobs?per_page=100&page=1"
    unrelated = ('"unrelated"',{"value":1})
    def job(ident):
        return {"id":ident,"run_id":12,"name":f"job-{ident}"}
    def page(total, ids):
        return Resp(json.dumps({"total_count":total,"jobs":[job(i) for i in ids]}).encode())
    api = wait.Api("owner/repo","fake",900)
    api.cached.update({prefix+"1":('"old-first"',{}),prefix+"2":('"old-second"',{}),
                       neighbor:unrelated,"/actions/artifacts/44":unrelated})
    events.extend([
        page(101, range(1,101)),page(100,()),        # decreased total across pages
        page(101, range(1,101)),page(101,(100,)),     # duplicated row across pages
        page(101, range(1,101)),page(101,(101,)),
    ])
    requests.clear()
    sleeps.clear()
    assert api.jobs(12,2) == [job(i) for i in range(1,102)]
    assert [item.full_url.rsplit("=",1)[1] for item in requests] == ["1","2"]*3
    assert [item.get_header("If-none-match") for item in requests] == ['"old-first"','"old-second"',None,None,None,None]
    assert sleeps == [2.5,4.5]
    assert api.cached[neighbor] == api.cached["/actions/artifacts/44"] == unrelated

    # A complete conditional response, including an empty inventory, is still an ordinary poll.
    events.extend([err(304),err(304),page(0,())])
    assert len(api.jobs(12,2)) == 101
    assert [item.get_header("If-none-match") for item in requests[-2:]] == ['"subject"','"subject"']
    assert api.jobs(12,2) == []

    requests.clear()
    sleeps.clear()
    events.extend(page(2,(1,)) for _ in range(3))
    with pytest.raises(ValueError,match="incomplete Actions job inventory"):
        api.jobs(12,2)
    assert len(requests) == 3 and all(req.full_url.endswith("page=1") for req in requests)
    assert sleeps == [2.5,4.5] and not events

    # Malformed data or a foreign run is a terminal identity failure, not a snapshot retry.
    for data in ({"total_count":True,"jobs":[]},{"total_count":-1,"jobs":[]},
                 {"total_count":1,"jobs":{}},{"total_count":1,"jobs":[job(True)]},
                 {"total_count":1,"jobs":[job(0)]},{"total_count":1,"jobs":[[12]]},
                 {"total_count":1,"jobs":[{**job(1),"run_id":13}]}):
        events.append(Resp(json.dumps(data).encode()))
        before = len(sleeps)
        with pytest.raises(ValueError,match="malformed|foreign"):
            api.jobs(12,2)
        assert len(sleeps) == before and not events
    events.append(page(2,(1,)))
    before = len(sleeps)
    with pytest.raises(ValueError,match="deadline"):
        wait.Api("owner/repo","fake",11).jobs(12,2)
    assert len(sleeps) == before and not events

    # Even a valid 304 after the absolute cutoff may not revive cached evidence.
    clock = [10.]
    monkeypatch.setattr(wait.time,"monotonic",lambda:clock[0])
    def late_304(req,timeout):
        assert req.get_header("If-none-match") == '"subject"'
        clock[0] = 11.
        raise err(304)
    late_api = wait.Api("owner/repo","fake",11)
    late_api.cached["/cached"] = ('"subject"',{"ok":True})
    monkeypatch.setattr(wait,"urlopen",late_304)
    with pytest.raises(ValueError,match="deadline"):late_api.get("/cached")

def test_parallel_production_lanes_have_unique_owners_and_required_receipts():
    import re
    workflow=(ROOT/".github/workflows/ci.yml").read_text()
    def block(name):
        return re.split(r"(?m)^  [a-z][a-z0-9-]+:\s*$",workflow.split("\n  "+name+":\n",1)[1],maxsplit=1)[0]
    primary, authoring, film = map(block, ("windows-production","windows-authoring","windows-film"))
    assert "nw08_windows_integration.py" not in primary and "nw10_proof.py" not in primary
    assert "nw13_artifact_measure.py" not in primary and "native_production.py native" in primary
    assert "nw08_windows_integration.py" in authoring and "nw10_proof.py" in authoring
    assert "nw13_artifact_measure.py" in film and "native_production.py native" not in film
    # Player is an unconditional target of the sole release-template owner.
    # The optional helper is in the same Ninja invocation, not a second build.
    command = "cmake --build --preset nw07-release --target nw_procedural_image_player @additionalTargets"
    assert workflow.count(command) == primary.count(command) == 1
    assert '$additionalTargets = @()' in primary and '$additionalTargets += "nw_graph_cli"' in primary
    assert primary.index('$additionalTargets = @()') < primary.index('$additionalTargets += "nw_graph_cli"') < primary.index(command)
    assert 'cmake --build --preset nw07-release --target nw_graph_cli' not in workflow
    assert "nw_graph_cli.exe" in primary and "tools/ci/release_inputs.py stage" in primary
    assert "Ready release-template " in primary
    assert "wait_oracle.py canonical" in authoring
    for name, lane in (("windows-authoring",authoring),("windows-film",film)):
        assert "wait_oracle.py release-template" in lane and "release_inputs.py install" in lane
        deps=("plan","cpu-reference") if name=="windows-film" else ("plan",)
        assert tuple(re.findall(r"(?m)^    - ([a-z-]+)$",lane.split("runs-on:")[0]))==deps
        assert "    - "+name in block("ci-verdict")
        assert "receipt --job "+name in lane
    full=plan(["tools/ci/product_plan.py"])
    assert full["jobs"]["windows-authoring"] and full["jobs"]["windows-film"]
    native=plan([],"workflow_dispatch","production")
    assert native["jobs"]["windows-production"] and not native["jobs"]["windows-authoring"] and not native["jobs"]["windows-film"]
    for lane in ("windows-authoring","windows-film"):
        n=states(full);n[lane]["result"]="skipped"
        with pytest.raises(ValueError):pp.verdict(full,n)


def test_neutral_common_reader_transfer_is_exact_attempt_and_required_when_selected(tmp_path,monkeypatch):
    import common_reader_transfer as reader
    import payload
    import wait_oracle as wait
    p=plan([], "workflow_dispatch")
    assert p["share_common_reader"] and p["section_loft_contract"] and not p["section_loft_proof"]
    assert not legacy_plan([], "workflow_dispatch").get("share_common_reader")
    assert not plan([], "workflow_dispatch", "film-small").get("share_common_reader")
    for key in ("common_reader","common_reader_id"):
        bad=states(p);bad[pp.NATIVE_RASTER_BASE]["outputs"].pop(key)
        with pytest.raises(ValueError,match="common_reader payload"):pp.verdict(p,bad)
    assert wait.PRODUCER[pp.COMMON_READER_ROLE]==pp.NATIVE_RASTER_BASE
    for key,value in {"GITHUB_RUN_ID":"42","GITHUB_RUN_ATTEMPT":"1","GITHUB_REPOSITORY":"fixture/nodewerk"}.items():
        monkeypatch.setenv(key,value)
    folder=tmp_path/"reader";folder.mkdir()
    exe=folder/reader.READER;exe.write_bytes(b"synthetic reader bytes")
    tools={"files":{"clang-cl.exe":{"path":"C:/clang-cl.exe","sha256":"1"*64}},
           "dxc_banner":"pinned","windows_sdk_version":"pinned","identity_rules_sha256":"2"*64}
    (folder/"toolchain.json").write_text(json.dumps(tools))
    source={name:"3"*64 for name in ("src/studio/CMakeLists.txt","src/studio/nw_studio_preview_host.cpp",
        "src/player/package_player.cpp","src/package/nwp_format.cpp")}
    (folder/"source-files.json").write_text(json.dumps(source))
    (folder/"reader-CMakeCache.txt").write_text("\n".join(f"{key}:STRING={value}" for key,value in reader.PROFILE.items())+"\n")
    (folder/"reader-CMakeCXXCompiler.cmake").write_text('set(CMAKE_CXX_COMPILER "C:/clang-cl.exe")\n')
    receipt={**reader.identity(p),"format":"nodewerk.neutral-spatial-native","role":"neutral-spatial-native.v1",
        "status":"passed","phase":"complete","frames_submitted":4,"frames_captured":4,"sessions":[{},{},{}],
        "reader":{"sha256":reader.native.digest(exe),"observer":"PackagePlayer.readbackPresentedOutput"},
        "toolchain_sha256":reader.native.digest(folder/"toolchain.json"),
        "source_files_sha256":reader.native.digest(folder/"source-files.json")}
    (folder/"receipt.json").write_text(json.dumps(receipt))
    original=reader.validate_receipt
    monkeypatch.setattr(reader,"validate_receipt",lambda a,b,c,**kwargs:original(a,b,c,verify_sources=False))
    objects={name:"4"*40 for name in source}
    monkeypatch.setattr(reader,"source_objects",lambda sources:objects)
    (folder/reader.OBJECTS).write_text(json.dumps(objects))
    (folder/payload.FILE).write_text(json.dumps(payload.bind(folder,p,pp.COMMON_READER_ROLE)))
    loft=tmp_path/"loft.json";loft.write_text(json.dumps({"reader_sha256":receipt["reader"]["sha256"]}))
    assert reader.verify(folder,p,expected_loft=loft)[0]==receipt
    monkeypatch.setattr(reader,"source_objects",lambda sources:{**objects,"foreign":"5"*40})
    with pytest.raises(ValueError,match="source Git object"):reader.verify(folder,p)
    monkeypatch.setattr(reader,"source_objects",lambda sources:objects)
    loft.write_text(json.dumps({"reader_sha256":"0"*64}))
    with pytest.raises(ValueError,match="loft did not use"):reader.verify(folder,p,expected_loft=loft)
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT","2")
    with pytest.raises(ValueError,match="receipt differs"):reader.verify(folder,p)
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT","1")
    exe.write_bytes(b"changed")
    with pytest.raises(ValueError,match="receipt differs"):reader.verify(folder,p)
    ci=(ROOT/".github/workflows/ci.yml").read_text()
    assert "wait_oracle.py neutral-common-reader" in ci
    assert "common_reader_transfer.py admit" in ci
    assert "needs.windows-native-raster-base.outputs.common_reader_id" in ci


def test_retained_geometry_routes_independently_of_loft_and_requires_its_payload():
    narrow = plan(["tests/test_nw06_retained_geometry_recipe.py"])
    assert narrow["jobs"][pp.NATIVE_RASTER_BASE]
    assert narrow["retained_geometry_pair"] and not narrow["share_common_reader"]
    assert "debris-village-study" not in narrow["release_samples"]
    assert not plan(["README.md"]).get("retained_geometry_pair")
    assert not plan(["samples/debris-village-study/retained-facades.nwgraph"]).get("retained_geometry_pair")
    assert not legacy_plan([], "workflow_dispatch").get("retained_geometry_pair")
    assert not plan([], "workflow_dispatch", "film-small").get("retained_geometry_pair")
    comprehensive = plan([], "workflow_dispatch")
    assert comprehensive["retained_geometry_pair"] and comprehensive["share_common_reader"]
    for candidate in (narrow, comprehensive):
        pp.verdict(candidate, states(candidate))
        for key in ("retained_geometry", "retained_geometry_id"):
            bad = states(candidate)
            bad[pp.NATIVE_RASTER_BASE]["outputs"].pop(key)
            with pytest.raises(ValueError, match="retained_geometry payload"):
                pp.verdict(candidate, bad)
        bad = states(candidate)
        bad[pp.NATIVE_RASTER_BASE]["result"] = "failure"
        with pytest.raises(ValueError, match="windows-native-raster-base.*failure"):
            pp.verdict(candidate, bad)
    ci = (ROOT / ".github/workflows/ci.yml").read_text()
    producer = ci.split("\n  windows-native-raster-base:\n")[1].split("\n  windows-native-proofs:\n")[0]
    assert producer.index("neutral_spatial_native.py") < producer.index("retained_geometry_native.py build")
    assert producer.index("reader_upload") < producer.index("retained_geometry_native.py build")
    assert "needs.windows-native-raster-base.outputs.retained_geometry_id" in ci
    assert "payload.py verify neutral-retained-geometry.v1" in ci
    assert "retained_geometry_native.py verify build/delivered-retained-geometry" in ci


def test_release_inputs_transfer_checks_configuration_without_copying_build_tree(tmp_path,monkeypatch):
    import release_inputs as release
    producer, consumer, archive = (tmp_path/name for name in ("producer","consumer","payload"))
    producer.mkdir();consumer.mkdir()
    signature={"effective":{"NW10_COMPACT_PACKAGE":"OFF"},"tools":{"compiler":"verified"}}
    monkeypatch.setattr(release,"configuration",lambda root:signature)
    for name in release.MEMBERS:
        f=producer/name;f.parent.mkdir(parents=True,exist_ok=True);f.write_bytes(name.encode())
    (producer/"CMakeCache.txt").write_text("producer absolute paths")
    (consumer/"CMakeCache.txt").write_text("consumer absolute paths")
    (producer/release.SHARED_DIGEST).write_bytes(b"synthetic graph helper")
    release.stage(producer,archive,shared_digest=True)
    assert (archive/release.SHARED_DIGEST).read_bytes() == b"synthetic graph helper"
    assert not (archive/"CMakeCache.txt").exists()
    monkeypatch.setattr(release,"configuration",lambda root:{"wrong":True})
    with pytest.raises(ValueError,match="configuration differs"):release.install(consumer,archive)
    assert not any((consumer/name).exists() for name in release.MEMBERS)
    monkeypatch.setattr(release,"configuration",lambda root:signature)
    release.install(consumer,archive)
    assert all((consumer/name).read_bytes()==(producer/name).read_bytes() for name in release.MEMBERS)
    assert (consumer/"CMakeCache.txt").read_text()=="consumer absolute paths"
    with pytest.raises(ValueError,match="pre-existing"):release.install(consumer,archive)
    import hashlib
    plan={"revision":"a"*40, "tree":"b"*40, "id":"c"*64}
    receipt={"configuration":"release-template", "source":plan["revision"], "tree":plan["tree"],
             "plan":plan["id"], "files":{release.SHARED_DIGEST:hashlib.sha256(
                 (archive/release.SHARED_DIGEST).read_bytes()).hexdigest()}}
    (archive/"ci-payload.json").write_text(json.dumps(receipt),encoding="utf-8")
    env=tmp_path/"github-env"
    monkeypatch.setenv("PLAN",json.dumps(plan))
    monkeypatch.setenv("GITHUB_ENV",str(env))
    release.export_shared_digest_environment(archive)
    assert "NW_CI_SHARED_DIGEST_SHA256="+receipt["files"][release.SHARED_DIGEST] in env.read_text()
    (archive/release.SHARED_DIGEST).write_bytes(b"changed")
    with pytest.raises(ValueError,match="differs from the verified release payload"):
        release.export_shared_digest_environment(archive)


def test_derived_studies_are_native_targets_with_tracked_authority():
    import subprocess
    from production_targets import select
    targets,_=select([])
    indexed={t["id"]:t for t in targets}
    for identifier in ("scale.latchkey","scale.umbra","detail.latchkey","detail.umbra"):
        t=indexed[identifier]
        d=json.loads((ROOT/t["manifest"]).read_text())
        assert t["graph_authority"]=="derived-from-tracked-json"
        assert d["graph"] not in t["inputs"] and not (ROOT/d["graph"]).exists()
        assert t["input_roles"][d["scene"]]=="import-scene"
        assert t["input_roles"][d["geometry"]]=="import-geometry"
        assert t["input_roles"][d["song"]]=="runtime-song"
        assert t["manifest"] in t["inputs"]
        # The native builder compares working-tree bytes to Git blobs.
        # Require explicit LF checkout policy even when the portable job
        # runs on Linux without core.autocrlf=true.
        sources=[t["manifest"],d["scene"],d["geometry"],d["song"]]
        attrs=subprocess.check_output(
            ["git","check-attr","--cached","eol","--",*sources],
            cwd=ROOT,text=True).splitlines()
        assert attrs==[f"{path}: eol: lf" for path in sources]
        for path in sources:
            raw=subprocess.check_output(["git","show",f"HEAD:{path}"],cwd=ROOT)
            assert (ROOT/path).read_bytes()==raw
        chosen,_=select([d["scene"]])
        assert [x["id"] for x in chosen]==[t["id"]]
    assert {"nw14.hotel_corridor.native","nw15.latchkey","nw15.umbra"}<=set(indexed)


def test_derived_target_rejects_tracked_graph_shadow(tmp_path):
    import subprocess
    from production_targets import select
    def write(name,obj):
        p=tmp_path/name;p.parent.mkdir(parents=True,exist_ok=True)
        p.write_text(json.dumps(obj),encoding="utf-8")
    def git(*args):
        return subprocess.check_output(["git",*args],cwd=tmp_path,text=True)
    git("init","-q")
    git("config","user.name","Derived target fixture")
    git("config","user.email","fixture@example.invalid")
    d={"id":"study","format":"nw13.production","rendering":{"work_profile":"production-v1"},
       "graph":"study.nwgraph","scene":"scene.json","geometry":"geometry.json","song":"score.json"}
    write("study.study.json",d)
    for k in ("scene","geometry","song"):write(d[k],{})
    write("ci/production-targets.v1.json",{"version":1,"current":"study","native":{
        "study":{"manifest":"study.study.json","graph_authority":"derived-from-tracked-json"}},
        "reference_sources":[]})
    git("add",".");git("commit","-qm","derived target")
    targets,_=select([],tmp_path)
    assert d["graph"] not in targets[0]["inputs"]
    write(d["graph"],{})
    git("add",".");git("commit","-qm","shadow derived graph")
    with pytest.raises(ValueError,match="derived graph"):
        select([],tmp_path)


def _cpu_transfer_workflow_step(job, name):
    """Execute the actual workflow implementation, not a second verifier."""
    import textwrap
    text=(ROOT/".github/workflows/ci.yml").read_text(encoding="utf-8")
    block=text.split("\n  "+job+":\n",1)[1]
    step=block.split("\n    - name: "+name+"\n",1)[1].split("\n    - ",1)[0]
    return compile(textwrap.dedent(step.split("python - <<'PY'\n",1)[1].split("        PY",1)[0]),
                   f"<{job}:{name}>","exec")


def _cpu_transfer_fixture(tmp_path,monkeypatch,trigger="pull_request"):
    import hashlib
    import io
    import struct
    import zipfile
    import cpu_reference
    source,tree="a"*40,"b"*40
    controller="c"*40 if trigger=="workflow_dispatch" else source
    head_sha="d"*40 if trigger=="pull_request" else controller
    head_repo=84 if trigger=="pull_request" else 42
    p=pp.make(trigger,[".github/workflows/ci.yml"] if trigger=="pull_request" else [],
              source,tree,"e"*40 if trigger=="pull_request" else None,
              "film-small" if trigger=="workflow_dispatch" else "none", legacy_demo=True)
    event={"repository":{"id":42}}
    if trigger=="pull_request":
        event["pull_request"]={"head":{"sha":head_sha,"repo":{"id":head_repo}}}
    else:
        event["inputs"]={"source":source,"profile":"film-small"}
    run_id=9007199254740993
    artifact_id=9007199254740995  # Deliberately above a JSON/JS safe integer.
    monkeypatch.chdir(tmp_path)
    event_path=tmp_path/"event.json"; event_path.write_text(json.dumps(event))
    fixture=Path("fixtures/nw13/hotel_corridor.production.json")
    fixture.parent.mkdir(parents=True)
    fixture.write_text(json.dumps({"rendering":{"width":1,"height":1},"fixed_ticks":[7]}))
    staging=Path("producer"); staging.mkdir()
    pixels=struct.pack("<4d",.125,.25,.5,1.0)
    monkeypatch.setattr(cpu_reference.nw08_editor,"emit_graph_text",lambda graph:graph)
    graph="fixed test graph"
    row={"file":"frame-7.f64le","sha256":hashlib.sha256(pixels).hexdigest(),
         "tick":7,"size":[1,1],"graph":cpu_reference.key(graph,7,(1,1))[0]}
    (staging/row["file"]).write_bytes(pixels)
    (staging/"oracle.json").write_text(json.dumps({"revision":source,"frames":[row],"format":"graph-cpu-f64le-v1"}))
    record=payload.bind(staging,p,"cpu-oracle")
    seal=pp.digest(record)
    (staging/"ci-payload.json").write_text(json.dumps(record))
    def archive(extra=None, replace=None):
        output=io.BytesIO()
        with zipfile.ZipFile(output,"w",compression=zipfile.ZIP_DEFLATED) as z:
            for file in sorted(staging.iterdir()):
                data=file.read_bytes() if replace is None or replace[0]!=file.name else replace[1]
                z.writestr(file.name,data)
            if extra is not None:z.writestr(extra,b"not a selected frame")
        return output.getvalue()
    raw=archive()
    sha=hashlib.sha256(raw).hexdigest()
    outputs=tmp_path/"step-output"
    env={"PLAN":json.dumps(p),"ORACLE_ID":str(artifact_id),"ORACLE_SEAL":seal,"ARCHIVE_SHA":sha,
         "GITHUB_OUTPUT":str(outputs),"GITHUB_RUN_ID":str(run_id),"GITHUB_RUN_ATTEMPT":"1",
         "GITHUB_EVENT_PATH":str(event_path),"GITHUB_EVENT_NAME":trigger,"GITHUB_SHA":controller,
         "GITHUB_REPOSITORY":"owner/project","GITHUB_REPOSITORY_ID":"42","GH_TOKEN":"fixture-read-token",
         "CPU_RESULT":"success"}
    with monkeypatch.context() as m:
        for k,v in env.items():m.setenv(k,v)
        exec(_cpu_transfer_workflow_step("cpu-reference","Record typed CPU oracle transfer"),{})
    env["CPU_TRANSFER"]=outputs.read_text().split("=",1)[1].strip()
    transfer=json.loads(env["CPU_TRANSFER"])
    assert transfer["run"]==str(run_id) and transfer["artifact"]==str(artifact_id)
    assert transfer["source"]==source and all(type(v) is str for v in transfer.values())
    metadata={"id":artifact_id,"expired":False,"name":f"cpu-oracle-1-{p['id']}-{seal}",
              "digest":"sha256:"+sha,"size_in_bytes":len(raw),
              "workflow_run":{"id":run_id,"head_repository_id":head_repo,"repository_id":42,
                              "head_sha":head_sha}}
    consumer={}
    exec(_cpu_transfer_workflow_step("windows-film","Authenticate exact same-attempt CPU oracle archive by ID"),consumer)
    def opener(meta,body):
        class Service:
            calls=[]
            def open(self,req,timeout):
                assert req.unredirected_hdrs.get("Authorization")=="Bearer fixture-read-token"
                assert not req.headers.get("Authorization")
                assert 0<timeout<=20
                self.calls.append(req.full_url)
                if req.full_url.endswith("/zip"):return io.BytesIO(body)
                return io.BytesIO(json.dumps(meta).encode())
        return Service()
    return consumer,env,transfer,metadata,raw,archive,opener,p,record,graph


@pytest.mark.parametrize("event",("pull_request","workflow_dispatch"))
def test_cpu_transfer_actual_blocks_preserve_exact_head_and_historical_source(tmp_path,monkeypatch,event):
    from urllib.request import Request
    import cpu_reference
    f,env,transfer,meta,raw,_,opener,p,record,graph=_cpu_transfer_fixture(tmp_path,monkeypatch,event)
    # None of this consumes a display name or a jobs listing. Both live
    # representations can accompany the same exact typed output.
    captured_literal="Ready cpu-oracle ${{ fromJSON(needs.plan.outputs.plan).id }} ${{ steps.uploaded_oracle.outputs.artifact-id }} ${{ steps.oracle.outputs.digest }}"
    captured_expanded=f"Ready cpu-oracle {transfer['plan']} {transfer['artifact']} {transfer['seal']}"
    for marker in (captured_literal,captured_expanded):
        assert f["verify_transfer"]({**env,"DIAGNOSTIC_MARKER":marker})[0]==transfer
    assert meta["workflow_run"]["head_sha"]!=transfer["source"]
    service=opener(meta,raw)
    assert f["fetch"](env,service)==transfer
    assert service.calls==[f"https://api.github.com/repos/owner/project/actions/artifacts/{transfer['artifact']}",
                           f"https://api.github.com/repos/owner/project/actions/artifacts/{transfer['artifact']}/zip"]
    path=Path("build/cpu-oracle")
    assert payload.bind(path,p,"cpu-oracle")==record
    assert json.loads((path/"ci-payload.json").read_bytes())==record
    assert [list(frame) for frame in cpu_reference.load(path,graph,[7],[1,1],p["revision"]).values()]==[[.125,.25,.5,1.0]]
    (path/"frame-7.f64le").write_bytes(b"changed")
    assert pp.digest(payload.bind(path,p,"cpu-oracle"))!=transfer["seal"]
    with pytest.raises(ValueError,match="CPU pixels corrupt"):
        cpu_reference.load(path,graph,[7],[1,1],p["revision"])
    with pytest.raises(ValueError,match="destination is not fresh"):f["fetch"](env,opener(meta,raw))
    redirect=f["HTTPSArchiveRedirect"]()
    req=Request(service.calls[-1]);req.add_unredirected_header("Authorization","Bearer fixture-read-token")
    redirected=redirect.redirect_request(req,None,302,"",{},"https://store.example.invalid/exact")
    assert not redirected.has_header("Authorization")
    with pytest.raises(ValueError,match="redirect"):
        redirect.redirect_request(req,None,302,"",{},"http://store.example.invalid/exact")


def test_cpu_transfer_rejects_stale_failed_and_ambiguous_producers_before_io(tmp_path,monkeypatch):
    f,env,transfer,meta,raw,_,opener,*_=_cpu_transfer_fixture(tmp_path,monkeypatch)
    service=opener(meta,raw)
    for result in ("failure","cancelled","skipped",""):
        with pytest.raises(ValueError,match="successful CPU producer"):
            f["fetch"]({**env,"CPU_RESULT":result},service)
    for key,value in (("role","gpu"),("version","2"),("plan","1"*64),("source","2"*40),
                      ("tree","2"*40),("run","2"),("attempt","2"),("artifact","05"),
                      ("artifact",1),("seal","X"*64),("archive_sha256","lost")):
        with pytest.raises(ValueError):f["fetch"]({**env,"CPU_TRANSFER":json.dumps({**transfer,key:value})},service)
    with pytest.raises(ValueError,match="failed-only retry"):
        f["fetch"]({**env,"GITHUB_RUN_ATTEMPT":"2"},service)
    with pytest.raises(ValueError,match="ambiguous"):
        f["fetch"]({**env,"CPU_TRANSFER":env["CPU_TRANSFER"][:-1]+',"attempt":"2"}'},service)
    with pytest.raises((ValueError,TypeError)):
        f["fetch"]({**env,"CPU_TRANSFER":""},service)
    assert not service.calls and not Path("build").exists()


def test_cpu_transfer_rejects_invalid_service_identity_and_corrupt_or_unconfined_zip(tmp_path,monkeypatch):
    import hashlib
    f,env,transfer,meta,raw,archive,opener,*_=_cpu_transfer_fixture(tmp_path,monkeypatch)
    for field,value in (("id",1),("expired",True),("name","unrelated"),("digest","sha256:"+"b"*64)):
        service=opener({**meta,field:value},raw)
        with pytest.raises(ValueError,match="service identity"):f["fetch"](env,service)
        assert len(service.calls)==1
    for field,value in (("id",1),("repository_id",3),("head_repository_id",42),("head_sha",transfer["source"])):
        service=opener({**meta,"workflow_run":{**meta["workflow_run"],field:value}},raw)
        with pytest.raises(ValueError,match="service identity"):f["fetch"](env,service)
        assert len(service.calls)==1
    for bad,match in ((raw[:-1],"truncated"),(raw+b"a","excess"),(bytes([raw[0]^1])+raw[1:],"ZIP digest")):
        with pytest.raises(ValueError,match=match):f["fetch"](env,opener(meta,bad))
    for bad in (archive(extra="../outside.json"),archive(extra="frame-8.f64le"),
                archive(replace=("frame-7.f64le",b"not one RGBA sample"))):
        sha=hashlib.sha256(bad).hexdigest()
        changed={**env,"CPU_TRANSFER":json.dumps({**transfer,"archive_sha256":sha})}
        service=opener({**meta,"digest":"sha256:"+sha,"size_in_bytes":len(bad)},bad)
        with pytest.raises(ValueError,match="unexpected CPU oracle archive members"):
            f["fetch"](changed,service)
    assert not Path("build/cpu-oracle").exists() and not Path("outside.json").exists()


def test_cpu_transfer_adds_only_the_existing_film_dependency_and_keeps_verdict():
    text=(ROOT/".github/workflows/ci.yml").read_text(encoding="utf-8")
    def block(job):
        return re.split(r"(?m)^  [a-z][a-z0-9-]+:\s*$",text.split("\n  "+job+":\n",1)[1],maxsplit=1)[0]
    assert block("windows-film").split("if:",1)[0]=="    needs:\n    - plan\n    - cpu-reference\n    "
    assert "needs.cpu-reference.result == 'success'" in block("windows-film")
    film=block("windows-film")
    assert film.index("Authenticate exact same-attempt CPU oracle archive by ID")<film.index("./.github/actions/windows-build")
    transport=film.split("Authenticate exact same-attempt CPU oracle archive by ID",1)[1].split("\n    - name:",1)[0]
    assert "timeout-minutes: 10" in transport  # Actions kills even a blocked read, redirect, or cleanup.
    assert "payload.py verify cpu-oracle" in film and "NW_CI_CPU_REFERENCE: build/cpu-oracle" in film
    assert "wait_oracle.py\n" not in film and "wait_oracle.py local-capability-probe" in film
    assert "if: always()" in block("ci-verdict") and "    - cpu-reference\n" in block("ci-verdict")
    for p in (plan([".github/workflows/ci.yml"]),plan([],event="schedule"),
              plan([],event="workflow_dispatch",profile="film-small"),
              plan(["docs/architecture/contract.md"]),
              plan(["fixtures/nw14/hotel_corridor.production.json"]),
              plan([],event="workflow_dispatch",profile="film-inspection"),
              plan(["src/player/package_player.cpp","fixtures/nw14/hotel_corridor.production.json"])):
        if p.get("hosted_render_policy") == "bounded-v1":
            assert not p["jobs"]["cpu-reference"]
        else:
            assert p["jobs"]["cpu-reference"]==p["jobs"]["windows-film"]
        if p["jobs"]["cpu-reference"]:
            needs=states(p)
            needs["cpu-reference"]["result"]="failure"
            needs["windows-film"]["result"]="skipped"
            with pytest.raises(ValueError,match="cpu-reference: required=True, actual=failure"):
                pp.verdict(p,needs)


def _cpu_transfer_clock():
    class Clock:
        elapsed=0
        delays=[]
        def monotonic(self):
            return self.elapsed
        def time(self):
            return 1760000000+self.elapsed
        def sleep(self,delay):
            self.delays.append(delay)
            self.elapsed+=delay
    return Clock()


def _cpu_scripted_service(metadata,archive):
    import io
    from urllib.error import HTTPError
    class Service:
        def __init__(self):
            self.calls=[]
        def open(self,req,timeout):
            assert 0<timeout<=20
            assert req.unredirected_hdrs.get("Authorization")=="Bearer fixture-read-token"
            assert "Authorization" not in req.headers
            url=req.full_url
            self.calls.append(url)
            item=(archive if url.endswith("/zip") else metadata).pop(0)
            if isinstance(item,tuple):
                code,headers=item
                raise HTTPError(url,code,"fixture HTTP error",headers,io.BytesIO(b""))
            if isinstance(item,bytes):return io.BytesIO(item)
            return item
    return Service()


def test_cpu_transfer_retries_only_the_same_typed_artifact_after_transient_delivery(tmp_path,monkeypatch):
    import io
    from http.client import RemoteDisconnected
    f,env,transfer,meta,raw,*_=_cpu_transfer_fixture(tmp_path,monkeypatch)
    clock=_cpu_transfer_clock()
    f["time"]=clock
    class DisconnectAfterPartial(io.BytesIO):
        def read1(self,count):
            if self.tell():raise RemoteDisconnected("fixture transport interrupted")
            return super().read1(min(count,11))
    service=_cpu_scripted_service([(404,{}),(503,{"Retry-After":"4"}),json.dumps(meta).encode()],
                                  [(429,{"Retry-After":"3"}),DisconnectAfterPartial(raw),raw])
    assert f["fetch"](env,service,budget=30)==transfer
    url=f"https://api.github.com/repos/owner/project/actions/artifacts/{transfer['artifact']}"
    assert service.calls==[url]*3+[url+"/zip"]*3
    assert clock.delays==[1,4,3,2]
    assert (Path("build/cpu-oracle")/"frame-7.f64le").stat().st_size==32


def test_cpu_transfer_never_retries_access_integrity_or_expired_identity(tmp_path,monkeypatch):
    f,env,transfer,meta,raw,*_=_cpu_transfer_fixture(tmp_path,monkeypatch)
    clock=_cpu_transfer_clock()
    f["time"]=clock
    visible_peer=Path("build/ci-release-template/peer")
    visible_peer.parent.mkdir(parents=True)
    visible_peer.write_bytes(b"independent exact peer")
    trusted=json.dumps(meta).encode()
    for failure in ((401,{}),(403,{}),(410,{})):
        service=_cpu_scripted_service([failure,trusted],[raw])
        with pytest.raises(ValueError,match=f"HTTP {failure[0]}"):
            f["fetch"](env,service)
        assert len(service.calls)==1
    for metadata,archive,match,total in (
        ([trusted],[(404,{}),raw],"HTTP 404",2),  # Storage miss is not registry publication lag.
        ([json.dumps({**meta,"id":2}).encode(),trusted],[raw],"service identity",1),
        ([trusted],[bytes([raw[0]^1])+raw[1:],raw],"ZIP digest",2),
        ([b"x"*(f["MAX_METADATA_BYTES"]+1),trusted],[raw],"metadata exceeds",1),
        ([trusted],[raw[:-1],raw],"truncated",2),
    ):
        service=_cpu_scripted_service(metadata,archive)
        with pytest.raises(ValueError,match=match):
            f["fetch"](env,service)
        assert len(service.calls)==total
    service=_cpu_scripted_service([(404,{})]*f["MAX_DELIVERY_TRIES"],[])
    with pytest.raises(ValueError,match="retries exhausted"):f["fetch"](env,service)
    assert len(service.calls)==f["MAX_DELIVERY_TRIES"]
    assert clock.delays==[1,2,4,8,16,32]
    assert visible_peer.read_bytes()==b"independent exact peer"
    assert not Path("build/cpu-oracle").exists()


def test_cpu_transfer_slow_metadata_and_cleanup_cannot_emit_a_successful_receipt(tmp_path,monkeypatch):
    import io
    import tempfile
    import time
    from types import SimpleNamespace
    f,env,transfer,meta,raw,*_=_cpu_transfer_fixture(tmp_path,monkeypatch)
    trusted=json.dumps(meta).encode()
    class SlowRead(io.BytesIO):
        def read1(self,count):
            time.sleep(.04)
            return super().read1(count)
    service=_cpu_scripted_service([SlowRead(trusted)],[raw])
    with pytest.raises(ValueError,match="transfer deadline"):
        f["fetch"](env,service,budget=.02)
    assert len(service.calls)==1 and not Path("build").exists()

    clock=_cpu_transfer_clock()
    f["time"]=clock
    class LateZipEOF(io.BytesIO):
        def read1(self,count):
            result=super().read1(count)
            if not result:clock.elapsed+=601
            return result
    service=_cpu_scripted_service([trusted],[LateZipEOF(raw)])
    with pytest.raises(ValueError,match="transfer deadline"):
        f["fetch"](env,service)
    assert len(service.calls)==2
    assert not Path("build/cpu-oracle").exists() and list(Path("build").iterdir())==[]

    class LateCleanup:
        def __init__(self,*args,**kwargs):
            self.temp=tempfile.TemporaryDirectory(*args,**kwargs)
        def __enter__(self):
            return self.temp.__enter__()
        def __exit__(self,*args):
            result=self.temp.__exit__(*args)
            clock.elapsed+=601
            return result
    f["tempfile"]=SimpleNamespace(TemporaryDirectory=LateCleanup)
    service=_cpu_scripted_service([trusted],[raw])
    with pytest.raises(ValueError,match="transfer deadline"):f["fetch"](env,service)
    assert len(service.calls)==2
    assert not Path("build/cpu-oracle").exists() and list(Path("build").iterdir())==[]

    # Honor an explicit transient rate limit, but do not sleep beyond the
    # single overall budget or make any other immutable-ID request.
    service=_cpu_scripted_service([(403,{"Retry-After":"601"}),trusted],[raw])
    with pytest.raises(ValueError,match="retry exceeds the transfer deadline"):
        f["fetch"](env,service)
    assert len(service.calls)==1 and clock.delays==[]


@pytest.mark.parametrize("event", ["pull_request", "workflow_dispatch", "push", "schedule"])
def test_nw55_parallel_plan_preserves_exact_witness_routing_and_required_evidence(event):
    p = plan(["tools/nw06_multipart.py", START004_INPUTS[0]], event=event)
    assert p["jobs"][pp.NATIVE_RASTER_BASE] == p["groups"]["core"]
    for role, name in pp.NATIVE_WITNESSES.items():
        assert name not in p["jobs"]
        assert not pp.native_witness_selected(p, role)
    if p["groups"]["core"]:
        bad = states(p)
        bad[pp.NATIVE_RASTER_BASE]["result"] = "skipped"
        with pytest.raises(ValueError, match=pp.NATIVE_RASTER_BASE):
            pp.verdict(p, bad)
    pp.verdict(p, states(p))


def test_experimental_qualification_and_benchmark_are_outside_unified_integration():
    ci = (ROOT / ".github/workflows/ci.yml").read_text()
    diagnostic = (ROOT / ".github/workflows/diagnostic-artifacts.yml").read_text()
    qualification = (ROOT / ".github/workflows/qualification-artifacts.yml").read_text()
    for name in pp.NATIVE_WITNESSES.values():
        assert "\n  " + name + ":\n" not in ci
        assert "\n    - " + name + "\n" not in ci
    assert "nw55-native-measurement" not in diagnostic
    assert "windows-benchmark" not in diagnostic
    assert "start004-full-qualification" not in qualification
    assert "start004-small-preview" not in qualification
    assert "ci-windows-benchmark.yml" not in ci
    for workflow in ("ci-windows-benchmark.yml", "start004-full-qualification.yml", "start004-small-preview.yml"):
        assert not (ROOT / ".github/workflows" / workflow).exists()
    assert "--native-phase-progress" not in ci

def test_unified_release_shards_preserve_affinity_and_all_selected_targets():
    rs = pp.release_samples
    targets = {slug: {"id": slug} for slug in ("theta", rs.BUNT_FIXTURE, rs.JOINT_FIXTURE, "ordinary")}
    a, b = rs.partition(targets)
    assert a and b and not (set(a) & set(b)) and a | b == targets
    assert ("theta" in a) == (rs.BUNT_FIXTURE in a)
    assert rs.partition(dict(reversed(list(targets.items())))) == (a, b)
    assert not rs.partition({"theta": {}, rs.BUNT_FIXTURE: {}})[1]

def test_unified_release_rollup_rejects_bad_identity_or_missing_peer(tmp_path, monkeypatch):
    import release_sample_rollup as rollup
    rs = pp.release_samples
    monkeypatch.setenv("GITHUB_RUN_ID","42")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT","1")
    targets = {"alpha": {}, "beta": {}}
    p = {"revision":"a"*40,"tree":"b"*40,"id":"c"*64,"jobs":{rs.JOB:True,rs.SHARD_JOB:True},"release_samples":targets}
    needs = {}
    for key, job in (("a", rs.JOB), ("b", rs.SHARD_JOB)):
        root = tmp_path / key
        root.mkdir()
        for name in rollup.expected_names(rs.selected_shard(p,key)):
            (root/name).write_bytes(name.encode())
        record=payload.bind(root,p,rs.SHARD_ROLES[key])
        (root/payload.FILE).write_text(json.dumps(record),encoding="utf-8")
        needs[job]={"result":"success","outputs":{"receipt":pp.digest([p["id"],job,p["revision"],p["tree"]]),
                      "samples":pp.digest(record),"samples_id":"1" if key=="a" else "2"}}
    rollup.merge(p,needs,tmp_path/"a",tmp_path/"b",tmp_path/"good")
    assert set(payload.inventory(tmp_path/"good")) == {"alpha-fhd.zip","beta-fhd.zip"}
    needs[rs.SHARD_JOB]["outputs"]["samples_id"]="1"
    with pytest.raises(ValueError,match="aliased"):
        rollup.merge(p,needs,tmp_path/"a",tmp_path/"b",tmp_path/"bad")
    needs[rs.SHARD_JOB]["outputs"]["samples_id"]="2"
    next((tmp_path/"b").glob("*.zip")).write_bytes(b"corrupt")
    with pytest.raises(ValueError,match="identity or content"):
        rollup.merge(p,needs,tmp_path/"a",tmp_path/"b",tmp_path/"bad")
    assert not (tmp_path/"bad").exists()

def test_current_hosted_plan_retires_demo_scene_gates():
    for event in ("pull_request", "schedule", "workflow_dispatch", "push"):
        for paths in (["src/player/package_player.cpp"], [pp.NW45_ROUNDED_RECT_SOURCE],
                      list(START004_INPUTS), list(DEBRIS_SAMPLED_INPUTS), []):
            p = plan(paths, event=event)
            assert p["verification_policy"] == pp.HOSTED_VERIFICATION_POLICY
            assert p["hosted_render_policy"] == "bounded-v1"
            assert not p["section_loft_proof"]
            assert not p["nw45_rounded_rect_proof"]
            assert "windows-native-start004-short" not in p["jobs"]
            assert not any(job in p["jobs"] for job in pp.NATIVE_WITNESSES.values())
            assert "start004_qualification_run" not in p
            if p["groups"]["core"]:
                assert p["jobs"][pp.NATIVE_RASTER_BASE]
            pp.verdict(p, states(p))


def test_current_release_rollup_requires_ordinary_demo_archives_only():
    import release_sample_rollup as rollup
    rs = pp.release_samples
    targets = {"theta": {}, rs.BUNT_FIXTURE: {}, rs.JOINT_FIXTURE: {}}
    ordinary = {slug + "-fhd.zip" for slug in targets}
    assert rollup.expected_names(targets, demo_native=False) == ordinary | {rs.JOINT_FIXTURE + "-native.zip"}
    assert rollup.expected_names(targets, demo_native=True) > ordinary


def test_ordinary_integration_never_builds_shipping_demos_even_on_fallback():
    rs = pp.release_samples
    for event in ("pull_request", "schedule", "push", "workflow_dispatch"):
        for paths in (["src/player/package_player.cpp"], [], ["tools/ci/product_plan.py"],
                      ["samples/theta/theta.nwgraph"], ["productions/nw20/the_cube.nwgraph"],
                      ["productions/nw15/latchkey.nwgraph"], [pp.NW45_ROUNDED_RECT_SOURCE]):
            current = plan(paths, event=event)
            assert not current["cube_player"] and current["cube_target"] is None
            assert not current["nw20_reference"] and not current["nw23_comparison"]
            assert not current["targets"]
            assert not any(current["groups"][key] for key in ("native", "inspection", "cpu"))
            assert not current["jobs"]["windows-production-native"]
            assert all(rs.engine_fixture(slug, target) for slug, target in current["release_samples"].items())
            assert "windows-native-start004-short" not in current["jobs"] and not any(
                job in current["jobs"] for job in pp.NATIVE_WITNESSES.values())
            pp.verdict(current, states(current))
    fallback = pp.make("pull_request", ["README.md"], "a"*40, "b"*40, "c"*40,
                       bad_diff=pp.DIFF_FALLBACK)
    assert fallback["groups"]["core"] and not fallback["groups"]["native"]
    assert fallback["jobs"]["windows-native-raster-base"] and fallback["jobs"][pp.WHOLE_FILM_JOB]
    assert not fallback["cube_player"] and all(rs.engine_fixture(s,t) for s,t in fallback["release_samples"].items())
    assert not fallback["targets"] and fallback["toolchain_qualification"]
    assert not plan(["tools/nw08_gui.py"])["toolchain_qualification"]
    assert plan(["CMakeLists.txt"])["toolchain_qualification"]
    assert plan([], "workflow_dispatch", "production")["cube_player"]
    assert legacy_plan([], "schedule")["cube_player"]
    assert "hosted_render_policy" not in legacy_plan([], "schedule")
    assert "hosted_render_policy" not in plan([], "workflow_dispatch", "film-small")
    assert fallback["section_loft_contract"] and not fallback["section_loft_proof"]


def test_split_windows_share_exact_command_bodies_without_changing_role_ownership():
    ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    anchors = re.findall(r"(?m)^      run: &(ci_[a-z0-9_]+) \|[-+]?\s*$", ci)
    aliases = re.findall(r"(?m)^      run: \*(ci_[a-z0-9_]+)\s*$", ci)
    assert len(anchors) == len(set(anchors)) >= 20
    assert set(anchors) == set(aliases)
    for name in aliases:
        assert ci.index("&" + name) < ci.index("*" + name)
    for primary, split, prefix in (
        ("windows-authoring", "windows-authoring-compact", "compact"),
        ("windows-native-proofs", "windows-native-work-graphs", "work_graphs"),
        ("windows-native-raster-base", "windows-native-proofs", "neutral_raster"),
        ("windows-release-samples", "windows-release-samples-extra", "release_samples"),
    ):
        def block(role):
            return re.split(r"(?m)^  [a-z][a-z0-9-]+:\s*$",
                            ci.split("\n  " + role + ":\n", 1)[1], maxsplit=1)[0]
        assert "&ci_" + prefix + "_" in block(primary)
        assert "*ci_" + prefix + "_" in block(split)
        assert "receipt --job " + split in block(split)
        assert "continue-on-error: true" not in block(split)
