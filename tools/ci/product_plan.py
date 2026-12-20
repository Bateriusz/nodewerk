"""Static product groups, exact source selection and final Actions verdict. No scheduler."""
from __future__ import annotations
import argparse
from fnmatch import fnmatchcase
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

import changed_scope as impact
import production_targets
import release_samples

SHA = re.compile(r"[0-9a-f]{40}")
PROFILES = ("none", "production", "film-small", "film-inspection", "film-native", "compact", "gpu", "work-graphs", "audio", "examples")
FILM_LOCAL = "film-local"
FILM_LOCAL_CALLER = ".github/workflows/rtx-artifacts.yml"
FILM_LOCAL_TARGETS = ("sample.nw45-stairwell", "sample.candytron", "sample.debris-village-study", "sample.theta")
ACTION_ID = re.compile(r"[1-9][0-9]{0,19}")
GROUPS = ("portable", "cpu", "release", "canonical", "studio", "geometry", "compact", "gpu", "work_graphs", "core", "film", "inspection", "native", "reconstruction")
JOBS = {"portable-contracts": ("portable",), "cpu-reference": ("cpu",),
        "windows-production": ("release",), "windows-authoring": ("studio","geometry","compact","reconstruction"),
        "windows-film": ("film",), "windows-native-proofs": ("core","gpu","work_graphs"),
        "native-artifacts": ("gpu",), "generated-artifacts": ("core",),
        "generated-runtime": ("core",), "gpu-runtime": ("gpu",), "generated-ready": ("core",), "gpu-ready": ("gpu",)}
DIFF_FALLBACK = "PR diff/parents unavailable; comprehensive safety fallback"
NW23_PLAN_ROLE = "nw23.native-comparison.v1"
WHOLE_FILM_JOB = "windows-whole-film-proof"
WHOLE_FILM_ROLE = "whole-film-signal.v1"
FILM_DXR_ROLE = "whole-film-rings-inline-dxr.v1"
WHOLE_FILM_GRAPH = "fixtures/whole_film/signal.nwgraph"
START004_PROJECTION_INPUTS = frozenset({
    "fixtures/whole_film/candytron-start004-raster/start004-projection.nwgraph",
    "fixtures/whole_film/candytron-start004-raster/source-authority.json",
    "fixtures/whole_film/projection-translation/neutral.nwgraph",
    "fixtures/whole_film/projection-translation/neutral-film.nwgraph",
    "fixtures/whole_film/projection-translation/neutral-clock.song.json",
})
CHANNELS15_INPUTS = frozenset({
    "fixtures/graphs/channels15/neutral-colors.nwgraph",
    "fixtures/graphs/channels15/neutral-colors-edited.nwgraph",
    "fixtures/graphs/channels15/bwsquare-producer-source.nwgraph",
    "fixtures/graphs/channels15/legacy-route-control.nwgraph",
    "fixtures/graphs/channels15/source-spec.json",
    "fixtures/graphs/channels15/neutral-static-lit.nwgraph",
    "fixtures/graphs/channels15/neutral-static-lit-edited.nwgraph",
    "fixtures/graphs/channels15/bwsquare-static-source.nwgraph",
    "fixtures/graphs/channels15/static-lit-spec.json",
    "fixtures/graphs/channels15/neutral-motion-lit.nwgraph",
    "fixtures/graphs/channels15/bwsquare-motion-source.nwgraph",
    "fixtures/graphs/channels15/motion-lit-spec.json",
    "fixtures/graphs/channels15/neutral-two-point.nwgraph",
    "fixtures/graphs/channels15/neutral-two-point-edited.nwgraph",
    "fixtures/graphs/channels15/bwsquare-two-point-source.nwgraph",
    "fixtures/graphs/channels15/two-light-spec.json",
})
NATIVE_HARNESS_JOBS = ('windows-python-harness-a', 'windows-python-harness-b')
NATIVE_RASTER_BASE = 'windows-native-raster-base'
HOSTED_VERIFICATION_POLICY = 'engine-only-v1'
NW11_SPECIALIZED_POLICY = "physical-required-v1"
NW11_PHYSICAL_REQUIRED = "NOT_RUN/PHYSICAL_REQUIRED"
NATIVE_WITNESSES = {'start004': 'windows-native-start004', 'channels15': 'windows-native-channels15'}

# This admission is local-only until the owners explicitly adopt a hosted
# activation. Never infer it from untrusted plan keys or a PR label.
NW56_MODE_ENV = "NW56_NEUTRAL_NATIVE_QUALIFICATION"
NW56_LOCAL_MODE = "local-v1"
NW56_HOSTED_MODE = "hosted-v1"
NW56_SWATCH = "neutral_rounded_rect_swatches"
NW56_RELOAD = "neutral_two_light_reload"
NW56_PROOFS = {
    NW56_SWATCH: ("windows-native-proofs", "neutral-rounded-rect-swatches.v1"),
    NW56_RELOAD: (NATIVE_RASTER_BASE, "neutral-two-light-reload.v1"),
}
NW56_SWATCH_FIXTURE = "fixtures/nw13/neutral-rounded-rect-swatches.nwgraph"
# Candidate-only input closure. Separate the source paths each role actually
# depends on from shared compiler/reader inputs, rather than relying on
# baseline class membership: a correctly classified core/film change need
# not be a comprehensive fallback.
NW56_PRIVATE_INPUTS = {
    NW56_SWATCH: (
        NW56_SWATCH_FIXTURE,
        "tools/ci/neutral_rounded_rect_swatches.py", "tools/ci/nw45_rounded_rect_native.py",
        "tests/test_ci_neutral_rounded_rect_swatches.py", "tests/test_solid_surface_shader_verify.py",
        # RoundedRectArray's source predicate, material specialization and
        # exact one-cue film wire/source lowering used by independent replay.
        "tools/film_solid_*.py", "tools/film_projected_surface.py",
        "tools/film_projected_surface_hlsl.py", "tools/film_screen_layers_hlsl.py",
        "tools/film_surfaces.py", "tools/film_surface_screen.py", "tools/film_scene_table.py",
        "tools/film_effects.py", "tools/film_media.py", "tools/film_media_wire.py",
        "tools/film_resources.py", "tools/film_heightfield.py", "tools/film_partition.py",
        "tools/film_slice_controls.py", "tools/film_wire_numeric.py", "tools/film_wire_transform.py",
        "tools/film_affine_wire.py", "tools/geometry_dag.py",
        "tools/nw13_geometry.py", "tools/nw13_render.py", "tools/nw13_scene.py",
        "tools/ci/film_role_demand.py", "tools/ci/whole_film_proof.py",
        "tools/nw20_composition.py", "tools/audio_song.py",
        "schemas/nw13-geometry-graph.v1.json", "schemas/nw13-scene.v1.json",
    ),
    NW56_RELOAD: (
        "fixtures/graphs/channels15/neutral-two-point.nwgraph",
        "fixtures/graphs/channels15/neutral-two-point-edited.nwgraph",
        "fixtures/graphs/channels15/two-light-spec.json",
        "tools/ci/neutral_two_light_reload.py", "tools/ci/channels15_native.py",
        "tests/test_ci_neutral_two_light_reload.py", "tests/test_ci_channels15_native.py",
        "tools/ci/neutral_spatial_native.py", "tools/ci/common_reader_transfer.py",
        "tools/ci/debris_retained_geometry*.py",
        # The same-host reader must first pass the stock neutral spatial
        # capture and its scalar oracle. Do not select C for the authored
        # source-filter or other non-neutral fixtures in this directory.
        "tools/ci/bunt_raster_spatial.py", "tools/ci/bunt_raster_spatial_reference.py",
        "fixtures/nw06/raster-spatial/neutral-off.nwgraph",
        "fixtures/nw06/raster-spatial/neutral-filter-a.nwgraph",
        "fixtures/nw06/raster-spatial/neutral-filter-b.nwgraph",
        "fixtures/nw06/raster-spatial/neutral-recipe.json",
        "fixtures/nw06/raster-spatial/provenance.json",
        # Source6-to-wire5 and the observed raster reader: ordinary lowering,
        # shader roles, typed geometry/INIT, runtime extent and reload state.
        "tools/nw06_retained.py", "tools/nw06_retained_*.py",
        "tools/nw06_static_retained.py", "tools/nw06_sampled_retained.py",
        "tools/nw06_raster.py", "tools/nw06_raster_*.py", "tools/nw06_export.py",
        "tools/nw06_source_tcb.py", "tools/nw06_exact_float.py",
        "tools/nw06_multipart.py", "tools/nw06_multipart_images.py", "tools/nw06_multipart_layout.py",
        "tools/nw06_timeline.py", "schemas/nw06-operator-contracts*.json",
    ),
}
NW56_SHARED_INPUTS = (
    "CMakeLists.txt", "CMakePresets.json", "cmake/**", ".gitattributes",
    ".github/workflows/ci.yml", ".github/actions/windows-build/**",
    "ci/impact-map.v1.json", "tools/ci/product_plan.py", "tools/ci/nw56_native_transfer.py",
    "tools/ci/joint_material_native.py", "tools/ci/bunt_raster_native.py", "tools/ci/rebind_package.py",
    "src/player/**", "src/package/**", "src/studio/**", "src/platform/**", "src/core/**",
    "src/graph/**", "src/common/**", "shaders/nw13/**", "shaders/*fixture*.hlsl",
    "tools/nw03_compiler.py", "tools/nodewerkc.py", "tools/nwp*.py", "tools/nw05_*.py",
    "tools/nw08_authoring_runtime_overlay.py", "tools/nw13_film.py", "tools/nw20_whole_film.py",
    "tools/film_screen_layers.py", "tools/offline_shader_pack.py", "tools/schema_validator.py",
    "tools/nw11_toolchain_identity.py", "tools/nw01/toolchain-sources.json",
    "tools/nw01/tool-version-identities.json", "benchmarks/toolchain-manifest.v1.json",
)


def nw56_local_qualification(environ=None):
    environ = os.environ if environ is None else environ
    value = environ.get(NW56_MODE_ENV, "")
    if not value:
        return False
    if value != NW56_LOCAL_MODE or environ.get("GITHUB_ACTIONS") == "true":
        raise ValueError("NW56 neutral roles are available only in explicitly selected local qualification")
    return True


def nw56_qualification(context):
    """Enable new hosted roles only on current, ordinary engine CI."""
    if os.environ.get(NW56_MODE_ENV) != NW56_HOSTED_MODE:
        return nw56_local_qualification()
    if os.environ.get("GITHUB_ACTIONS") != "true":
        raise ValueError("hosted neutral qualification requires actual Actions")
    event, expected, _, _, profile = context
    raw = runner_event()
    if (event not in {"pull_request", "workflow_dispatch", "schedule"} or
            expected != os.environ.get("GITHUB_SHA") or
            (event == "workflow_dispatch" and (raw.get("inputs") or {}).get("source"))):
        raise ValueError("hosted neutral qualification requires the current source")
    return NW56_HOSTED_MODE if profile == "none" and (event != "pull_request" or not nw23_policy(event, raw)) else False


def nw56_selection(event, paths, *, production_inputs, neutral_paths, bad_diff):
    # Do not let a role-only tools/ci edit select its peer merely because
    # the baseline classifier treats every CI file as infrastructure. Keep
    # that baseline unchanged and classify the remaining roots normally.
    path_set = {impact.normalize_path(p) for p in paths}
    owned_roles = {role: {p for p in path_set if _matches(p, patterns)}
                   for role, patterns in NW56_PRIVATE_INPUTS.items()}
    residual = sorted(path_set - set().union(*owned_roles.values()))
    broad = bool(bad_diff or event != "pull_request" or not path_set)
    if residual and not broad:
        rest = impact.classify(event, residual, impact.DEFAULT_MAP,
                               production_inputs=production_inputs, neutral_paths=neutral_paths)
        broad = rest.full_regression or rest.fail_safe
    shared = any(_matches(p, NW56_SHARED_INPUTS) for p in path_set)
    return {role: broad or shared or bool(members) for role, members in owned_roles.items()}


def native_witness_selected(plan, role):
    if role not in NATIVE_WITNESSES:
        raise ValueError('unknown native witness')
    if plan.get('verification_policy') == HOSTED_VERIFICATION_POLICY:
        return False
    if role == 'start004':
        sample, paths = 'candytron', START004_PROJECTION_INPUTS
    elif role == 'channels15':
        sample, paths = 'theta', CHANNELS15_INPUTS
    else:
        raise ValueError('unknown native witness')
    if plan['event'] == 'workflow_dispatch' and plan['delivery'] != 'none':
        # Explicit historical delivery profiles do not select raster witnesses
        # through paths. Only the ordinary comprehensive dispatch does.
        return False
    return plan['groups']['core'] is True and (bool(plan['release_samples'].get(sample)) or bool(paths.intersection(plan['paths'])))


NW45_ROUNDED_RECT_SOURCE = "samples/nw45-stairwell/end-gallery.nwgraph"
NW45_OBSERVER_INPUTS = (NW45_ROUNDED_RECT_SOURCE, "tools/ci/nw45_rounded_rect_native.py",
                        "tests/test_ci_nw45_rounded_rect_native.py", "fixtures/nw13/nw45-isolated-wall-roi.json",
                        release_samples.JOINT_NATIVE_HELPER,
                        "tools/nw11_toolchain_identity.py", ".github/workflows/ci.yml", *release_samples.SHARED)
SECTION_LOFT_ROLE = "whole-film-closed-sections.v1"
BOUNDED_LOFT_ROLE = "neutral-closed-sections-crop.v1"
COMMON_READER_ROLE = "neutral-common-reader"
RETAINED_GEOMETRY_ROLE = "neutral-retained-geometry.v1"
POINT_SHADOW_ROLE = "neutral-point-shadow-casters.v1"
POINT_SHADOW_INPUTS = (
    "fixtures/release-samples/point-shadow/**", "tools/ci/point_shadow_*.py",
    "tools/film_*.py", "tools/nw13_*.py", "tools/nw03_compiler.py", "tools/nw05_export.py",
    "tools/nw08_studio.py", "tools/nw17_reconstruction.py", "tools/nw20_whole_film.py", "tools/nw23_dxr.py",
    "tools/nwp*.py", "tools/nodewerkc.py", "tools/ci/production_distribution.py",
    "tools/ci/rebind_package.py", "tools/ci/common_reader_transfer.py", "tools/ci/neutral_spatial_native.py",
    "tools/ci/retained_geometry_native.py", "tools/ci/debris_retained_geometry.py", "tools/ci/bunt_raster_native.py",
    "tools/ci/solid_surface_shader_verify.py", "tools/ci/raster_shader_verify.py", "tools/ci/start004_projection_native.py",
    "tools/ci/product_plan.py", "tools/ci/payload.py", "tests/test_ci_point_shadow*.py", "tests/test_nw13_point_shadow*.py",
    "src/graph/**", "src/package/**", "src/player/**", "src/studio/**", "src/core/**", "src/common/**",
    "src/platform/**", "shaders/**", "schemas/**", "CMakeLists.txt", "CMakePresets.json", "cmake/**",
    "benchmarks/toolchain-manifest.v1.json", ".github/workflows/ci.yml", ".github/actions/windows-build/**",
)
RETAINED_GROUPS_ROLE = "neutral-retained-two-groups.v1"
RETAINED_NATIVE_INPUTS = (
    "tools/ci/neutral_spatial_native.py", "tools/ci/common_reader_transfer.py",
    "tools/ci/bunt_raster_native.py", "tools/ci/payload.py", "tools/ci/product_plan.py",
    "tools/nodewerkc.py", "tools/nw03_compiler.py", "tools/nw06_*.py",
    "tools/nwp*.py", "tools/nw05_optimizer.py", "tools/nw05_schedule.py",
    "tools/nw08_authoring_runtime_overlay.py", "schemas/nw06*",
    "src/graph/**", "src/package/**", "src/player/**", "src/core/**",
    "src/common/**", "src/studio/**", "src/platform/**", "shaders/*fixture*.hlsl",
    "CMakeLists.txt", "CMakePresets.json", "cmake/**", "benchmarks/toolchain-manifest.v1.json",
    ".github/workflows/ci.yml", ".github/actions/windows-build/**",
)
RETAINED_GROUPS_INPUTS = (
    "fixtures/graphs/channels15/neutral-two-group*.nwgraph",
    "fixtures/graphs/channels15/two-group-lit-spec.json",
    "tools/ci/channels15_group*.py", "tools/ci/start004_projection_native.py",
    "tools/ci/raster_shader_verify.py", "tools/ci/retained_geometry_native.py",
    "tools/ci/debris_retained_geometry.py", "tests/test_nw06_groups_wire.py",
    "tests/test_nw06_retained_static_group_wire.py", "tests/test_nw06_retained_groups.py",
    "tests/test_nw06_groups_delivery.py", "tests/test_ci_channels15_groups.py", *RETAINED_NATIVE_INPUTS,
)
RETAINED_GEOMETRY_INPUTS = (
    "fixtures/nw06/retained-clothing/dual-receiver-fhd.nwgraph",
    "tools/ci/*retained_geometry*.py", "tools/ci/rebind_package.py",
    "tests/test_nw06_retained*.py", *RETAINED_NATIVE_INPUTS,
)
RETAINED_SAMPLING_ROLE = "neutral-retained-sampling.v1"
RETAINED_SAMPLING_INPUTS = RETAINED_GEOMETRY_INPUTS + (
    "fixtures/nw06/retained-sampled-recipe/*.nwgraph", "fixtures/nw06/raster-spatial/**",
    "tools/ci/retained_sampling_*.py", "tools/ci/retained_sampled_recipe_controls.py",
    "tools/ci/raster_shader_verify.py", "tools/ci/start004_projection_native.py",
    "tools/ci/production_distribution.py", "tools/ci/nw211_*.py", "tools/ci/runner_budget.py",
    "tools/nw05_schedule.py", "tools/nw08_authoring_runtime_overlay.py", "tests/test_ci_retained_sampling_native.py",
    "ci/impact-map.v1.json", "ci/required-portable-nodes.txt",
)
SECTION_LOFT_INPUTS = ("fixtures/section_loft/**","tools/section_loft*.py","tests/test_nw29_section_loft*.py",
                       WHOLE_FILM_GRAPH,"fixtures/whole_film/signal.song.json","fixtures/whole_film/sopho-b-control-00.json",
                       "tools/nw03_compiler.py","tools/nw05_*.py","tools/nw08_*.py","tools/nw13_*.py",
                       "tools/geometry_dag.py","tools/film_*.py","tools/scene_table*.py","tools/nwp_package.py",
                       "tools/nodewerkc.py","tools/nw20_whole_film.py","tools/nw20_composition.py","tools/nw23_dxr.py",
                       "tools/ci/common_reader_transfer.py","tools/ci/neutral_spatial_native.py",
                       "tools/ci/bunt_raster_native.py","tools/ci/runner_budget.py","tools/ci/wait_oracle.py",
                       "tools/audio_*.py","tools/nw02_*.py","tools/nw20_film_assembly.py","tools/ci/cube_delivery.py",
                       "src/core/**","src/platform/**","shaders/display_fixture.hlsl","tools/ci/payload.py","tools/ci/product_plan.py","src/graph/**","src/studio/**",
                       "src/player/**","src/package/**","src/cube/**","src/audio/**","shaders/nw13/**",
                       "shaders/cube/**","shaders/nw20/**","CMakeLists.txt","CMakePresets.json","cmake/**",
                       "benchmarks/toolchain-manifest.v1.json",".github/workflows/ci.yml",".github/actions/windows-build/**")
WHOLE_FILM_ONLY = ("fixtures/whole_film/**","fixtures/section_loft/**","tools/section_loft*.py", "tools/whole_film*.py", "src/whole_film/**", "tests/test_nw29_*.py")
WHOLE_FILM_PLAYER_INPUTS = SECTION_LOFT_INPUTS + ("src/cube/**", "tools/nw20_whole_film.py", "tools/nw20_composition.py",
                            "tools/film_executable.py", "tools/film_pe.py", "tools/nw23_*.py",
                            "tools/ci/film_dxr_proof.py",
                            "shaders/cube/**", "shaders/nw20/**",
                            "src/package/**", "src/player/**", "src/audio/**")
EVENTS = {"pull_request","push","schedule","workflow_dispatch"}
RECONSTRUCTION_INPUTS = (
    "CMakeLists.txt", "CMakePresets.json", "cmake/**", "shaders/nw13/**", "shaders/nw17/**",
    "src/player/**", "src/package/**", "src/studio/**", "src/audio/**", "src/platform/**",
    "shaders/display_fixture.hlsl", "tools/audio_*.py", "tools/nw03_compiler.py", "tools/nw05_export.py",
    "tools/nodewerkc.py", "tools/nwp_package.py", "tools/nw08_authoring_runtime_overlay.py",
    "tools/nw08_preview.py", "tools/nw08_studio.py", "tools/nw08_gui.py", "tools/nw13_*.py", "tools/nw17_*.py", "tools/film_*.py",
    "productions/nw15/**", "tests/nw17_*", "tests/test_nw17_*.py",
)
NW20_REFERENCE_INPUTS = (
    "tools/nw20/**", "docs/nw20/*.json", "tests/test_nw13_nw20_camera.py", "productions/nw20/**",
    "tools/nw13_scene.py", "tools/schema_validator.py", "schemas/nw13-scene.v1.json",
    "references/operator_catalog/werkkzeug4.json", "references/farbrausch/fr_public",
    ".gitmodules", ".gitattributes",
)

# Cube-only tools are allowed to narrow a PR without affecting the existing
# native production lanes. Shared code retains their usual scope in addition
# to exercising the complete film. The pinned source review is independent.
NW20_CUBE_ONLY=(
    "tools/ci/nw21_probe_delivery.py", "tools/ci/nw21_shipping_identity.py", "tools/run-nw21-probes.ps1", "tests/nw21_partition_software.py", "tests/nw21_break_software.py", "tests/nw21_pre_height_software.py", "tests/nw21_probe_process_smoke.ps1",
    "src/cube/**", "tools/nw21*.py", "tests/test_nw21*.py", "tests/nw21*.cpp", "tests/nw21_post_split_software.py",
    "tests/nw21_post_primary_taps_software.py", "tests/nw21_post_ab_row_software.py", "tests/nw21_six_cue_software.py",
    "tools/nw20_composition.py", "tools/nw20_whole_film.py",
    "tools/nw23_*.py", "tools/run-nw23-dxr.ps1", "tests/test_nw23_*.py", "tests/nw23_*",
    "docs/nw20/nw23-dxr-comparison.md",
    "tools/nw20_player_assets.py", "tools/nw20_film_assembly.py",
    "shaders/nw20/**", "shaders/cube/**", "tests/test_nw20_*.py", "tests/nw20_whole_playback.cpp", "tests/nw20_whole_player.cpp",
)
NW20_CUBE_SHARED=(
    "CMakeLists.txt", "CMakePresets.json", "cmake/**", "src/graph/**", "src/package/**",
    "src/player/**", "src/platform/**", "src/core/**", "src/audio/**", "src/studio/**",
    "shaders/nw13/**", "shaders/display_fixture.hlsl", "tools/nw02_*", "tools/nw03_*",
    "tools/nw05_*", "tools/nw07_*", "tools/nw08_*", "tools/nw13_*", "tools/film_*",
    "tools/nwp_package.py", "tools/nodewerkc.py", "tools/nodewerk-studio", "tools/geometry_dag.py",
    "tools/audio_*.py", "tools/schema_validator.py", "schemas/nw13*", "benchmarks/toolchain-manifest.v1.json",
)

def _matches(path,patterns):
    return any(fnmatchcase(path,pattern) for pattern in patterns)


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()

def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

def nw23_policy(event,raw):
    """Recognize the owner's NW-23 PR before authenticating its checkout."""
    pr=raw.get("pull_request") or {}
    branch=pr.get("head") or {}
    repo=(raw.get("repository") or {}).get("full_name")
    return (event=="pull_request" and repo=="Bateriusz/nodewerk" and raw.get("number")==74
            and pr.get("number")==74 and branch.get("ref")=="nw23/whole-film-inline-dxr"
            and (branch.get("repo") or {}).get("full_name")==repo
            and (pr.get("base") or {}).get("ref")=="main")


def film_local_selection(production_run, production_attempt, *, pr="0", source_ref="refs/heads/main"):
    if type(pr) is not str or type(source_ref) is not str:
        raise ValueError("invalid film-local source selection")
    if pr != "0":
        if (not ACTION_ID.fullmatch(pr) or not source_ref.startswith("refs/heads/")
                or source_ref in ("refs/heads/", "refs/heads/main")
                or production_run != "" or production_attempt != ""):
            raise ValueError("film-local PR requires its branch and no Production inputs")
        return {"pr": pr, "source_ref": source_ref, "targets": list(FILM_LOCAL_TARGETS)}
    if source_ref != "refs/heads/main" or not all(type(value) is str and ACTION_ID.fullmatch(value)
                                                  for value in (production_run, production_attempt)):
        raise ValueError("film-local main requires canonical Production run and attempt IDs")
    return {"production_run": production_run, "production_attempt": production_attempt,
            "targets": list(FILM_LOCAL_TARGETS)}


def make(event, paths, revision, tree, base, profile="none", *, bad_diff=None, nw23_head=None, legacy_demo=False,
         film_local=None, neutral_qualification=False):
    if (event not in EVENTS or not isinstance(paths,(list,tuple)) or not all(type(p) is str for p in paths)
            or not isinstance(revision,str) or not isinstance(tree,str) or not SHA.fullmatch(revision)
            or not SHA.fullmatch(tree) or profile not in (*PROFILES, FILM_LOCAL)
            or base is not None and (not isinstance(base,str) or not SHA.fullmatch(base))):
        raise ValueError("invalid checkout identity or profile")
    if profile == FILM_LOCAL:
        if (event != "workflow_dispatch" or paths or base is not None or bad_diff or nw23_head or legacy_demo
                or type(film_local) is not dict or film_local != film_local_selection(
                    film_local.get("production_run", ""), film_local.get("production_attempt", ""),
                    pr=film_local.get("pr", "0"), source_ref=film_local.get("source_ref", "refs/heads/main"))):
            raise ValueError("film-local requires an exact candidate dispatch and its fixed target manifest")
    elif film_local is not None:
        raise ValueError("Production selection is reserved for film-local")
    # Neutral authored content does not broaden or replace historical products.
    # Shared/runtime edits keep the old matrix and independently add the proof.
    neutral_paths={p for p in paths if p!=production_targets.WHOLE_FILM_FIXTURE_DOC
                   and _matches(p,WHOLE_FILM_ONLY)}
    # Explicit, complete sample sources have a distinct Windows owner. Never
    # neutralize an unknown input or a legacy runtime/score consumer.
    fixture_neutral=set(neutral_paths)
    # The standalone swatch is an explicitly known nonshipping fixture, not
    # a new unregistered runnable (and not a whole-film trigger). This exact
    # path may appear even on a draft with native qualification disabled.
    neutral_paths |= {p for p in paths if impact.normalize_path(p) == NW56_SWATCH_FIXTURE}
    release_catalog=release_samples.catalog(production_targets.ROOT)
    release_owned=release_samples.owned(release_catalog)
    removed=release_samples.removed_inputs(release_catalog,paths,production_targets.ROOT,base)
    neutral_paths |= (set(paths)&(release_owned | release_samples.SOURCE_ONLY_INPUTS))|set(removed)
    historical_paths=[p for p in paths if p not in neutral_paths]
    targets,native_inputs,cube=production_targets.resolve(historical_paths)
    target_inputs=set().union(*(set(t["inputs"]) for t in targets))
    cube_inputs=set(cube["inputs"]) if cube else set()
    cube_only_paths={p for p in historical_paths if cube and (p in cube_inputs or _matches(p,NW20_CUBE_ONLY))}
    owned=target_inputs|cube_inputs|cube_only_paths
    result = impact.classify(event, paths, impact.DEFAULT_MAP,production_inputs=owned,neutral_paths=neutral_paths)
    outside=[p for p in historical_paths if p not in owned]
    only_authored_or_docs=not outside or impact.classify(event,outside,impact.DEFAULT_MAP).docs_only
    fallback=bool(bad_diff or result.full_regression or result.fail_safe)
    ordinary_hits=set(paths)&target_inputs
    cube_narrow=(event=="pull_request" and not fallback and bool(cube_only_paths)
                 and not ordinary_hits and only_authored_or_docs)
    cube_player=cube is not None and (
        fallback or bool(cube_only_paths) or any(_matches(p,NW20_CUBE_SHARED) for p in paths)
    )
    # Adding an authored edit must never hide an independently affected program:
    # shared engine/config + one graph is at least as broad as engine/config alone.
    if cube_narrow:
        targets=[]
    elif ordinary_hits and (fallback or not only_authored_or_docs):
        targets,_=production_targets.select([])
    scopes = set(result.scopes)
    nw20_reference = legacy_demo and (bool(bad_diff or result.full_regression or result.fail_safe) or any(
        fnmatchcase(path, pattern) for path in paths for pattern in NW20_REFERENCE_INPUTS
    ))
    docs = result.docs_only and not bad_diff and not nw20_reference
    if bad_diff or not docs and not scopes and not neutral_paths: scopes = set(impact.SCOPES)
    groups = {"portable": not docs, "cpu": "nw13" in scopes,
              "canonical": bool(scopes & {"nw07","nw08a","nw10","nw11"}),
              "studio": "nw08" in scopes, "geometry": "nw08a" in scopes,
              "compact":"nw10" in scopes, "core":"nw01" in scopes,
              "gpu":"nw11" in scopes, "film":"nw13" in scopes, "inspection":"nw13" in scopes,
              "native":"nw13" in scopes, "work_graphs":"nw13" in scopes and
              (result.full_regression or bool(scopes & {"core","nw01","nw11"}) or any("work_graph" in p or "work-graph" in p for p in paths))}
    groups["reconstruction"] = not docs and (
        bool(bad_diff or result.full_regression or result.fail_safe)
        or any(fnmatchcase(path, pattern) for path in paths for pattern in RECONSTRUCTION_INPUTS)
    )
    # A content-only iteration on the native production changes neither the historical small
    # graph nor the 320x180 inspection graph. Its own export, independent builds and
    # the full portable suite remain mandatory. A shared song/scene is *not* isolated.
    if event == "pull_request" and set(paths)&native_inputs and only_authored_or_docs and (set(paths)&target_inputs)<=native_inputs and not bad_diff and not result.fail_safe and not result.full_regression:
        groups["native"]=True
        groups.update(cpu=False, film=False, inspection=False, work_graphs=False)
    # An explicitly registered target outside the old fixture layout still needs its native export.
    if ordinary_hits:groups["native"]=True
    if cube_narrow:
        groups.update(native=False,cpu=False,film=False,inspection=False,work_graphs=False)
    # These runtime fixtures keep their whole-film owner and also need the
    # existing core lifecycle and Bunt reader. Explicit dispatch profiles below
    # still select only their historical responsibilities.
    groups["core"] |= bool(set(paths) & START004_PROJECTION_INPUTS)
    if profile != "none":
        if event not in ("workflow_dispatch", "pull_request"):
            raise ValueError("delivery requires explicit dispatch")
        # Delivery shares producers, not the full historical package matrix.
        if event == "workflow_dispatch":
            groups = {k: False for k in groups}
            cube_player=cube is not None and profile in ("production","film-native")
        groups["portable"] = True
        for k in {"production":["native"], "film-small":["film","cpu"], "film-inspection":["inspection"],
                "film-native":["native"], "gpu":["gpu","canonical"], "work-graphs":["work_graphs"],
                "compact":["compact","canonical"], "audio":["core"], "examples":["core"], FILM_LOCAL:()}[profile]:
            groups[k] = True
    whole_film = (event!="workflow_dispatch" or profile=="none") and (
        bool(fixture_neutral) or fallback or any(
            _matches(p,NW20_CUBE_SHARED + WHOLE_FILM_PLAYER_INPUTS) for p in historical_paths
        )
    )
    # The legacy matrix may conservatively cover a previously reference-only
    # soundtrack. That does not make *other* films consumers of those exact
    # controls. Unknown/missing diffs still select all enrolled samples.
    sample_inputs={p for item in release_catalog.values() for p in item["inputs"]}
    other_sample_paths=[p for p in paths if p not in sample_inputs]
    isolated_sample=bool(set(paths)&sample_inputs) and (not other_sample_paths or
        impact.classify(event,other_sample_paths,impact.DEFAULT_MAP).docs_only)
    all_samples=fallback and not (event=="pull_request" and isolated_sample and not bad_diff and not result.error)
    film_samples=release_samples.select(release_catalog,paths,comprehensive=all_samples,
                                       explicit=(event=="workflow_dispatch" and profile!="none"))
    if profile == FILM_LOCAL:
        film_samples = {}
        targets = []
    if not (event=="workflow_dispatch" and profile!="none"):
        film_samples.update((slug,release_catalog[slug]) for slug in removed.values())
    # Owner policy: ordinary integration qualifies the reusable engine. The
    # Production Demos workflow independently enumerates every registered
    # shipping target after integration. Keep catalog/ancestry validation above,
    # explicit artifact delivery and the exact historic NW23 comparison route.
    # Do not let an authored-only edit select the expensive full demo build.
    engine_only = not legacy_demo and profile == "none" and nw23_head is None
    retained_sampling = engine_only and not docs and (
        fallback or any(_matches(path, RETAINED_SAMPLING_INPUTS) for path in paths))
    groups["core"] |= retained_sampling
    if neutral_qualification and (not engine_only or event not in {"pull_request", "workflow_dispatch", "schedule"}):
        raise ValueError("NW56 local qualification requires the current ordinary engine-only route")
    neutral_roles = (nw56_selection(event, paths, production_inputs=owned, neutral_paths=neutral_paths,
                                    bad_diff=bad_diff or result.error) if neutral_qualification else {})
    if engine_only:
        cube_player = False
        # Registered native productions (including old fixture/study manifests)
        # and the historic hotel inspection/CPU image oracle are delivery or
        # reproduction work, not generic engine integration. The bounded
        # film lane owns neutral UHD admission and independent pixel controls.
        targets = []
        groups.update(native=False, inspection=False, cpu=False)
        groups["reconstruction"] = groups["reconstruction"] and (
            fallback or any(not path.startswith("productions/") and
                            _matches(path, RECONSTRUCTION_INPUTS) for path in paths))
        film_samples = {slug: target for slug, target in film_samples.items()
                        if release_samples.engine_fixture(slug, target)}
    if film_samples:
        groups["portable"]=True
        docs=False
    if whole_film:
        groups["portable"] = True
        docs = False
    # The whole-film CLI/native linker does not need the NW-07 executable
    # template. If the ordinary release producers are also selected, they
    # still prepare that template exactly once in this same Windows job.
    release_template=any(groups[k] for k in ("canonical","studio","geometry","compact","film","inspection","native","reconstruction"))
    groups["release"] = release_template or cube_player
    jobs = {j:any(groups[k] for k in keys) for j,keys in JOBS.items()}
    if profile == FILM_LOCAL:
        jobs["windows-production"] = True
    nw45_rounded_rect = (legacy_demo and not (event=="workflow_dispatch" and profile!="none") and
        NW45_ROUNDED_RECT_SOURCE in release_catalog.get("nw45-stairwell", {}).get("inputs", {}) and
        (all_samples or any(_matches(path,NW45_OBSERVER_INPUTS) for path in paths)))
    jobs["windows-native-proofs"] |= nw45_rounded_rect
    if nw23_head is not None and (event!="pull_request" or not SHA.fullmatch(nw23_head)):
        raise ValueError("invalid NW-23 comparison head")
    comparison={"role":NW23_PLAN_ROLE,"head":nw23_head} if (
        nw23_head and cube_player and cube.get("profiles")==list(production_targets.CUBE_EXTENTS)
    ) else None
    jobs.update({"gpu-bundles":profile=="gpu","verify-delivered-gpu":profile=="gpu",
                 "windows-nw23-proof":comparison is not None, WHOLE_FILM_JOB:whole_film,release_samples.JOB:bool(film_samples)})
    record = {"version":1,"revision":revision,"tree":tree,"base":base,"event":event,"delivery":profile,
              "targets":targets,"groups":groups,"jobs":jobs,"paths":list(paths),"reasons":result.reasons,"docs_only":docs,
              "nw20_reference":nw20_reference,"cube_player":cube_player,
              "cube_target":cube if cube_player else None,"release_template":release_template,
              "section_loft_proof":not engine_only and whole_film and (fallback or any(_matches(p,SECTION_LOFT_INPUTS + NW20_CUBE_SHARED) for p in paths)),
              "nw45_rounded_rect_proof":nw45_rounded_rect,
              "nw23_comparison":comparison,"release_samples":film_samples,
              "routing_error":bad_diff or ("impact map unavailable; comprehensive safety fallback" if result.error else None)}
    if not legacy_demo:
        record["verification_policy"] = HOSTED_VERIFICATION_POLICY
        if jobs["gpu-runtime"]:
            # Applies equally to current integration and explicit GPU artifact
            # delivery; older source planners retain their original contract.
            record["nw11_specialized_policy"] = NW11_SPECIALIZED_POLICY
    if profile == FILM_LOCAL:
        record["film_local"] = film_local
    if engine_only:
        # Explicit, source-bound policy; historical plans keep their evidence requirements.
        record["hosted_render_policy"] = "bounded-v1"
        # Independent clean toolchain qualification is not a second ordinary
        # package/runtime test. Keep it when build inputs changed or the
        # planner cannot establish a narrow diff.
        record["toolchain_qualification"] = fallback or any(_matches(path, (
            "CMakeLists.txt", "CMakePresets.json", "cmake/**", "src/**", "include/**",
            "shaders/**", "fixtures/empty_player/**", "fixtures/clear_present/**", "fixtures/compute_shader/**",
            "tools/nw01/**", "tools/verify_nw01.py", "tools/build_attestation.py",
            "tools/evidence_checks.py", "tools/dependency_check.py", "tools/offline_shader_pack.py",
            "tools/size_ledger.py", "tools/schema_validator.py", "schemas/**",
            "benchmarks/toolchain-manifest.v1.json", "benchmarks/ledgers/**",
            ".github/actions/windows-build/**", ".github/workflows/**", "tools/ci/**", "ci/**",
            "tests/test_nw01_*", "tests/test_ci_*",
        )) for path in paths)
        record["section_loft_contract"] = whole_film and (fallback or any(
            _matches(p, SECTION_LOFT_INPUTS + NW20_CUBE_SHARED) for p in paths))
    point_shadow = engine_only and (fallback or any(_matches(p, POINT_SHADOW_INPUTS) for p in paths))
    jobs[NATIVE_RASTER_BASE] = groups["core"] or point_shadow
    if engine_only:
        record["share_common_reader"] = record["section_loft_contract"] and jobs[NATIVE_RASTER_BASE]
        record["retained_geometry_pair"] = jobs[NATIVE_RASTER_BASE] and (
            fallback or any(_matches(p, RETAINED_GEOMETRY_INPUTS) for p in paths))
        record["point_shadow_pair"] = point_shadow
        record["retained_groups_pair"] = jobs[NATIVE_RASTER_BASE] and (
            fallback or any(_matches(p, RETAINED_GROUPS_INPUTS) for p in paths))
        record["retained_sampling_pair"] = retained_sampling
    if neutral_roles:
        # Keep independent baseline decisions for loft/shared transfer and
        # retained geometry. A two-light-only change uses the ordinary observed
        # raster reader and core prerequisites on its own host, not a transfer.
        record.update(neutral_roles, nw56_neutral_qualification=(
            NW56_HOSTED_MODE if neutral_qualification == NW56_HOSTED_MODE else NW56_LOCAL_MODE))
        if neutral_roles[NW56_SWATCH]:
            jobs["windows-native-proofs"] = True
        if neutral_roles[NW56_RELOAD]:
            groups["core"] = True
            for name in ("windows-native-proofs", NATIVE_RASTER_BASE, "generated-ready", "generated-runtime"):
                jobs[name] = True
    jobs.update(dict.fromkeys(NATIVE_HARNESS_JOBS, groups["core"]))
    jobs["native-artifacts"] = groups["gpu"]
    jobs["generated-artifacts"] = groups["core"]
    # Partition only when another expensive owner can overlap. Explicit
    # delivery and historical plans retain their original same-host route.
    jobs["windows-authoring-compact"] = profile == "none" and groups["compact"] and any(groups[k] for k in ("studio", "geometry", "reconstruction"))
    jobs["windows-production-native"] = profile == "none" and groups["native"] and (groups["canonical"] or cube_player or groups["inspection"])
    jobs["windows-native-work-graphs"] = profile == "none" and groups["work_graphs"] and (groups["core"] or groups["gpu"] or nw45_rounded_rect)
    jobs[release_samples.SHARD_JOB] = profile == "none" and bool(release_samples.partition(film_samples)[1])
    record["id"]=digest(record)
    return record

def validate_dispatch_budgets(inputs):
    # Historical delivery does not require the direct-dispatch trial module.
    from native_build_limits import DEFAULT_JOBS, validate_dimensions

    def choice(name, default):
        value = inputs.get(name)
        if value is None or value == "":
            return default
        if value == "auto":
            return value
        if type(value) is not str or not re.fullmatch(r"[0-9]", value):
            raise ValueError(f"{name} must be auto or a single decimal choice")
        return int(value)

    for workers_key, jobs_key, workers_default in (
        ("native_production_workers", "native_build_jobs", 2),
        ("film_build_workers", "film_build_jobs", 1),
    ):
        try:
            # Missing inputs are auto together. Old programmatic numeric
            # dispatches which supplied only one dimension keep their prior
            # default; an explicit mixed auto/numeric pair is rejected.
            if not inputs.get(workers_key) and not inputs.get(jobs_key):
                continue
            workers = choice(workers_key, "auto" if inputs.get(jobs_key) == "auto" else workers_default)
            jobs = choice(jobs_key, "auto" if inputs.get(workers_key) == "auto" else DEFAULT_JOBS)
            if workers == jobs == "auto":
                continue
            if workers == "auto" or jobs == "auto":
                raise ValueError("use auto for both dimensions or an explicit numeric benchmark pair")
            validate_dimensions(workers, jobs)
        except ValueError as error:
            raise ValueError(f"{workers_key} / {jobs_key}: {error}") from None


def runner_event():
    if os.environ.get("GITHUB_ACTIONS")=="true":
        return json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
    return None


def observed_film_local(event, source, raw, env):
    inputs = raw.get("inputs") if isinstance(raw, dict) else None
    caller_repository = raw.get("repository") if isinstance(raw, dict) else None
    repository = env.get("GITHUB_REPOSITORY", "")
    source_ref = env.get("GITHUB_REF", "")
    if (event != "workflow_dispatch" or type(inputs) is not dict or inputs.get("profile") != FILM_LOCAL
            or not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository)
            or env.get("GITHUB_WORKFLOW_REF") != f"{repository}/{FILM_LOCAL_CALLER}@{source_ref}"
            or not source_ref.startswith("refs/heads/") or source != env.get("GITHUB_SHA")
            or type(caller_repository) is not dict or caller_repository.get("full_name") != repository
            or inputs.get("source") != source
            or inputs.get("qualified_run", "") != ""):
        raise ValueError("film-local is restricted to an exact RTX Artifacts branch dispatch")
    return film_local_selection(inputs.get("production_run", ""), inputs.get("production_attempt", ""),
                                pr=inputs.get("pr", "0"), source_ref=source_ref)

def facts():
    """Trusted runner trigger, not a caller-provided plan or a job output."""
    if os.environ.get("GITHUB_ACTIONS")=="true":
        event=os.environ["GITHUB_EVENT_NAME"];expected=os.environ["GITHUB_SHA"]
        raw=runner_event()
        base=head=None;profile="none"
        if event=="pull_request":
            pr=raw["pull_request"];base=pr["base"]["sha"];head=pr["head"]["sha"]
            labels=[item.get("name", "") for item in pr.get("labels", []) if isinstance(item, dict)]
            if "deliver:" + FILM_LOCAL in labels or raw.get("label", {}).get("name") == "deliver:" + FILM_LOCAL:
                raise ValueError("film-local is not a PR label or qualification profile")
            if raw.get("action")=="ready_for_review":
                # Selection is data on the explicit qualification event. Label
                # changes themselves never start the integration workflow.
                labels=[item.get("name","") if isinstance(item,dict) else item
                        for item in pr.get("labels",[])]
                deliveries=[label for label in labels if isinstance(label,str) and label.startswith("deliver:")]
                if len(deliveries)>1 or any(label.removeprefix("deliver:") not in PROFILES[1:] for label in deliveries):
                    raise ValueError("select at most one known delivery label before requesting integration")
                if deliveries:profile=deliveries[0]
            elif raw.get("action")=="labeled":
                # Retain deterministic reconstruction of historical run plans.
                profile=raw.get("label",{}).get("name","none")
        elif event=="workflow_dispatch":
            inputs=raw.get("inputs") or {}
            expected=inputs.get("source") or expected
            profile=inputs.get("profile") or "none"
            if profile == FILM_LOCAL:
                observed_film_local(event, expected, raw, os.environ)
            elif any(inputs.get(name, "") != "" for name in ("production_run", "production_attempt")):
                raise ValueError("Production selection is reserved for film-local")
            if not inputs.get("source") and profile == "none":
                # Direct CI only: reject before the plan emits any job outputs.
                # The exact source/coverage plan and explicit deliveries stay unchanged.
                validate_dispatch_budgets(inputs)
    else:
        # Reproducible local entry point: explicitly supply the original event.
        event=os.environ["EVENT"];expected=os.environ["EXPECTED_SHA"];base=os.environ.get("BASE_SHA") or None
        head=os.environ.get("PR_HEAD_SHA") or None;profile=os.environ.get("PROFILE") or "none"
        if profile in (FILM_LOCAL, "deliver:" + FILM_LOCAL):
            raise ValueError("film-local requires the original exact RTX branch dispatch")
    if event not in EVENTS or not SHA.fullmatch(expected):raise ValueError("unsupported trigger or expected source")
    if event=="pull_request":
        profile=profile.removeprefix("deliver:") if profile.startswith("deliver:") else "none"
        if profile not in PROFILES:profile="none"
    return event,expected,base,head,profile

def observed(context, *, conservative=False):
    event,expected,base,head,profile=context
    rev=git("rev-parse","HEAD");tree=git("rev-parse","HEAD^{tree}")
    if rev!=expected:raise ValueError("checkout does not match the independently requested source")
    local = observed_film_local(event, rev, runner_event(), os.environ) if profile == FILM_LOCAL else None
    paths=[];err=None;observed_nw23=None
    if event=="pull_request":
        raw=runner_event()
        if raw is not None:
            pr=raw["pull_request"]
            if nw23_policy(event,raw):
                # The mandatory comparison may not disappear when we cannot
                # authenticate the merge (including in a shallow checkout).
                pr=raw["pull_request"]
                try:
                    parents=git("rev-list","--parents","-n","1",rev).split()
                except (OSError,subprocess.CalledProcessError):
                    parents=[]
                if (not all(isinstance(sha,str) and SHA.fullmatch(sha) for sha in (base,head))
                        or (base,head)!=(pr["base"].get("sha"),pr["head"].get("sha"))
                        or parents!=[rev,base,head]):
                    raise ValueError("NW-23 comparison requires an authenticated exact two-parent PR merge")
                observed_nw23=head
        # Ancestry and enrolled-root continuity are independent of diff
        # availability. A failure here must not turn into a successful plan.
        base=release_samples.authenticated_pr_base(production_targets.ROOT,rev,base,head,event=raw)
        release_samples.require_local_continuity(production_targets.ROOT,base,rev)
        try:
            if conservative:
                raise ValueError("conservative diff")
            paths=impact.git_changed_paths(base,rev)
        except (ValueError,RuntimeError,OSError,subprocess.CalledProcessError):
            # Only a diff failure after authentication/continuity keeps the required proof.
            err=DIFF_FALLBACK
    return make(event,paths,rev,tree,base if base and SHA.fullmatch(base) else None,profile,
                bad_diff=err,nw23_head=observed_nw23,film_local=local, neutral_qualification=nw56_qualification(context))

def check(plan):
    context=facts();expected=observed(context)
    # A production-time transient Git failure may be gone on the consumer.
    # The only admissible alternative is the canonical comprehensive envelope,
    # never a claimed fallback with fewer paths, roles, jobs or checks.
    if (context[0]=="pull_request" and isinstance(plan,dict) and plan.get("routing_error")==DIFF_FALLBACK
            and expected["routing_error"]!=DIFF_FALLBACK):
        expected=observed(context,conservative=True)
    # Compare the full JSON type & content, including paths, base, reasons, method,
    # delivery, target set, every boolean, source/tree and the derived plan ID.
    if digest(plan)!=digest(expected):raise ValueError("plan disagrees with independent event, checkout or required coverage")

def nw56_selected_roles(plan):
    selected = tuple(role for role in NW56_PROOFS if plan.get(role) is True)
    if selected and (plan.get("nw56_neutral_qualification") not in {NW56_LOCAL_MODE, NW56_HOSTED_MODE} or
                     plan.get("verification_policy") != HOSTED_VERIFICATION_POLICY or
                     plan.get("hosted_render_policy") != "bounded-v1" or plan.get("delivery") != "none" or
                     plan.get("nw45_rounded_rect_proof") is not False):
        raise ValueError("NW56 payload selected outside the authorized current qualification mode")
    return selected


def nw56_upload_outputs(role, outputs):
    # Direct owner outputs must carry the archive AND inner semantic receipt
    # digest. Each role also binds a separately supplied same-owner reader
    # attestation, never only its own self-reported reader identity.
    keys = {"artifact_id": r"[1-9][0-9]{0,19}", "archive_sha256": r"(?:sha256:)?[0-9a-f]{64}",
            "receipt_sha256": r"[0-9a-f]{64}"}
    reader_key = "spatial_sha256" if role == NW56_RELOAD else "reader_attestation_sha256"
    keys[reader_key] = r"[0-9a-f]{64}"
    values = {key: outputs.get(role + "_" + key) for key in keys}
    if any(not isinstance(value, str) or re.fullmatch(keys[key], value) is None for key, value in values.items()):
        raise ValueError(f"{NW56_PROOFS[role][0]}: missing or malformed {role} immutable upload outputs")
    values["archive_sha256"] = values["archive_sha256"].removeprefix("sha256:")
    return values


def require_job(plan,needs,name):
    required=plan["jobs"].get(name)
    if required is not True:
        raise ValueError(f"{name}: job is not required by the independently validated plan")
    state=needs.get(name,{}).get("result","missing")
    if state!="success":
        raise ValueError(f"{name}: required=True, actual={state}")
    outputs=needs[name].get("outputs",{})
    if outputs.get("receipt")!=digest([plan["id"],name,plan["revision"],plan["tree"]]):
        raise ValueError(f"{name}: missing or stale completion receipt")
    if name=="gpu-runtime" and plan.get("nw11_specialized_policy") == NW11_SPECIALIZED_POLICY:
        for role in ("mesh", "ray"):
            if outputs.get(role + "_execution") != NW11_PHYSICAL_REQUIRED:
                raise ValueError(f"{name}: missing or invalid {role} physical-only allocation")
    payloads=[]
    if name=="windows-production":
        if plan.get("delivery") == FILM_LOCAL:
            payloads.extend((("film_local_archive", "film_local_id"), ("film_local_index", None),
                             ("film_local_launcher", None)))
        if plan["groups"]["native"] and not plan["jobs"].get("windows-production-native"):
            payloads.append(("product",None))
        if plan["cube_player"]:
            profiles=plan["cube_target"].get("profiles")
            if profiles:
                payloads.extend((f"cube{profile}",None) for profile in profiles)
            else:
                payloads.append(("cube",None))
        if plan["jobs"]["windows-nw23-proof"]:
            payloads.append(("nw23_input","nw23_input_id"))
    elif name=="windows-production-native":
        payloads.append(("product",None))
    elif name=="windows-nw23-proof":
        payloads.append(("comparison","comparison_id"))
    elif name==NATIVE_RASTER_BASE:
        if plan.get("share_common_reader") is True:
            payloads.append(("common_reader","common_reader_id"))
        if plan.get("retained_geometry_pair") is True:
            payloads.append(("retained_geometry","retained_geometry_id"))
        if plan.get("point_shadow_pair") is True:
            payloads.append(("point_shadow","point_shadow_id"))
        if plan.get("retained_groups_pair") is True:
            payloads.append(("retained_groups","retained_groups_id"))
        if plan.get("retained_sampling_pair") is True:
            payloads.extend((("retained_sampling", "retained_sampling_id"), ("retained_sampling_archive", None)))
    elif name==WHOLE_FILM_JOB:
        payloads.extend((("signal","signal_id"), ("rings","rings_id")))
        if plan.get("section_loft_proof") is True:payloads.append(("loft","loft_id"))
        if plan.get("section_loft_contract") is True:payloads.append(("bounded_loft","bounded_loft_id"))
    elif name in (release_samples.JOB, release_samples.SHARD_JOB):
        payloads.append(("samples","samples_id"))
    elif name=="windows-native-proofs" and plan.get("nw45_rounded_rect_proof") is True:
        payloads.append(("isolated_wall","isolated_wall_id"))
    for binding,identifier in payloads:
        sha=outputs.get(binding)
        exact_id=outputs.get(identifier) if identifier else None
        if not isinstance(sha,str) or not re.fullmatch(r"[a-f0-9]{64}",sha) or (identifier and
                (not isinstance(exact_id,str) or not re.fullmatch(r"[1-9][0-9]{0,19}",exact_id))):
            raise ValueError(f"{name}: missing or malformed {binding} payload receipt")


    for role in nw56_selected_roles(plan):
        if NW56_PROOFS[role][0] == name:
            nw56_upload_outputs(role, outputs)


def report_failed_operations(needs):
    # This optional explanation never downgrades the causal result and never
    # asks for an artifact. Links are synthesized from trusted runner context.
    if os.environ.get("GITHUB_ACTIONS")!="true" or not os.environ.get("GH_TOKEN"):
        return
    failed={name for name,value in needs.items() if isinstance(value,dict) and
            value.get("result") in {"failure","cancelled"}}
    if not failed:
        return
    import time
    from wait_oracle import Api
    try:
        repo=os.environ["GITHUB_REPOSITORY"]
        run=int(os.environ["GITHUB_RUN_ID"])
        attempt=int(os.environ["GITHUB_RUN_ATTEMPT"])
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+",repo) or min(run,attempt)<1:
            return
        jobs=Api(repo,os.environ["GH_TOKEN"],time.monotonic()+10).jobs(run,attempt)
        for job in jobs:
            name=job.get("name","").split(" / ")[-1]
            jid=job.get("id")
            if (name not in failed or job.get("run_id")!=run or job.get("run_attempt")!=attempt
                    or type(jid) is not int or jid<1):
                continue
            url=f"https://github.com/{repo}/actions/runs/{run}/job/{jid}"
            bad=next((step for step in job.get("steps",[]) if step.get("conclusion")=="failure"),None)
            if bad is None:
                print(f"{name}: exact job {url}",file=sys.stderr)
            else:
                number=bad.get("number")
                stage=bad.get("name","")
                # Do not log arbitrary step contents or a name outside the
                # normal workflow label alphabet.
                safe=stage if re.fullmatch(r"[ A-Za-z0-9.,_:/+'()-]{1,140}",stage) else "see exact job/step"
                anchor=f"#step:{number}:1" if type(number) is int and number>0 else ""
                print(f"{name}: original operation: {safe}; {url}{anchor}",file=sys.stderr)
    except Exception:
        print("Original Actions step metadata unavailable; required job status remains authoritative.",file=sys.stderr)


def check_producer_jobs(plan, needs):
    plan_result=needs.get("plan",{}).get("result","missing")
    if plan_result!="success":
        raise ValueError(f"plan: required=True, actual={plan_result}")
    states=[]
    for name, required in plan["jobs"].items():
        state=needs.get(name,{}).get("result","missing")
        if state!=("success" if required else "skipped"):
            states.append(f"{name}: required={required}, actual={state}")
    unknown=sorted(set(needs)-{"plan",*plan["jobs"]})
    if unknown:
        states.append("unexpected jobs: "+", ".join(unknown))
    if states:
        # Report failed owners first, not downstream artifact absence or
        # receipt errors on otherwise successful independent producers.
        raise ValueError("; ".join(states))
    for name, required in plan["jobs"].items():
        if required and name not in ("gpu-bundles","verify-delivered-gpu"):
            require_job(plan,needs,name)


def verdict(plan, needs, *, nw56_evidence=None):
    check_producer_jobs(plan, needs)
    selected = nw56_selected_roles(plan)
    if not selected:
        if nw56_evidence is not None:
            raise ValueError("unexpected NW56 role evidence for an unselected plan")
        return
    if nw56_evidence is None:
        if plan.get("nw56_neutral_qualification") == NW56_HOSTED_MODE:
            from nw56_native_transfer import verify_hosted_roles
            verify_hosted_roles(plan, needs)
            return
        raise ValueError("NW56 qualification needs independent role replay, not only successful producer jobs")
    # Lazy import: ordinary production never loads the candidate transfer.
    from nw56_native_transfer import verify_roles
    verify_roles(plan, needs, nw56_evidence)


def main():
    p=argparse.ArgumentParser(); p.add_argument("command",choices=["plan","check","receipt","verdict","require-job","nw56-producers"])
    p.add_argument("--job")
    p.add_argument("--nw56-evidence",type=Path,help="local exact-attempt job metadata and role archives")
    args=p.parse_args()
    if args.nw56_evidence is not None and (args.command != "verdict" or not nw56_local_qualification()):
        p.error("--nw56-evidence requires the explicit local verdict")
    if args.command=="plan":
        from pr_focused import nw02_release_observation as shadow
        shadow_token=shadow.take_token()
        plan=observed(facts())
        shadow.plan_gate(plan, shadow_token)
        rev,tree=plan["revision"],plan["tree"]
        with open(os.environ["GITHUB_OUTPUT"],"a") as f:
            print("plan="+json.dumps(plan,separators=(",",":"),ensure_ascii=True),file=f)
        with open(os.environ["GITHUB_STEP_SUMMARY"],"a",encoding="utf-8") as f:
            print(f"Tested `{rev}` / tree `{tree}`; delivery `{plan['delivery']}`",file=f)
            for name,value in plan["groups"].items(): print(f"- {name}: {value}",file=f)
            for slug,target in sorted(plan["release_samples"].items()):
                print(f'- Editable FHD film: `{slug}`; {len(target["inputs"])} exact inputs; '
                      f'score `{target["score_sha256"]}` / {target["end"]} frames. Hosted offline checks only.',file=f)
            if plan["jobs"][WHOLE_FILM_JOB]:
                print(f'- Whole-film proof: native exports of `{WHOLE_FILM_GRAPH}` ({WHOLE_FILM_ROLE}) and Rings ({FILM_DXR_ROLE}); hosted software only',file=f)
            if plan.get("nw11_specialized_policy") == NW11_SPECIALIZED_POLICY:
                print('- NW-11 Mesh/Ray: offline build/binding on hosted CI; specialized execution assigned to physical RTX.',file=f)
            if plan["nw45_rounded_rect_proof"]:
                print('- NW-45 Common observation: sixteen rounded-rectangle swatches and both isolated north-wall ray views at 160×90.',file=f)
            if plan["cube_player"]:
                print(f'- Cube: one whole-film target `{plan["cube_target"]["id"]}`; zero standalone Cube roles',file=f)
                if 'profiles' in plan['cube_target']:
                    print('- Native render profiles: '+', '.join(plan['cube_target']['profiles']),file=f)
        return
    plan=json.loads(os.environ["PLAN"]); check(plan)
    if args.command=="receipt":
        if not plan["jobs"].get(args.job): raise ValueError("unexpected receipt")
        with open(os.environ["GITHUB_OUTPUT"],"a") as f: print("receipt="+digest([plan["id"],args.job,plan["revision"],plan["tree"]]),file=f)
    if args.command=="require-job": require_job(plan,json.loads(os.environ["NEEDS"]),args.job)
    if args.command in {"verdict", "nw56-producers"}:
        needs=json.loads(os.environ["NEEDS"])
        try:
            if args.command == "nw56-producers":
                if not nw56_local_qualification() or not nw56_selected_roles(plan):
                    raise ValueError("no locally selected NW56 role producers")
                check_producer_jobs(plan, needs)
                print("NW56 producer outputs present; not a semantic verdict.", flush=True)
            else:
                evidence = None
                if args.nw56_evidence is not None:
                    from release_samples import load
                    evidence = load(args.nw56_evidence.read_bytes())
                verdict(plan, needs, nw56_evidence=evidence)
        except ValueError:
            report_failed_operations(needs)
            raise
if __name__=="__main__": main()
