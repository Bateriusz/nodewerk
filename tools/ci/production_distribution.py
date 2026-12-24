"""Source-bound, offline three-resolution production downloads.

This is a new shipping role. Historical FHD qualification and physical handoff
predicates are deliberately unchanged. A Windows builder produces unqualified
inputs; a separate invocation reopens the source and checks all three outputs.
Only the workflow may publish, after checking that the source is still main.
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack, nullcontext
from dataclasses import replace
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci")]
import release_samples as rs
import production_targets
import nw13_physical_film as members

ROLE = "production-three-resolution.v1"
SHARED_ROLE = "production-release-template.v1"
PREPARATION_TOOL_KEYS = frozenset((
    "CMAKE_COMMAND", "CMAKE_CXX_COMPILER", "CMAKE_LINKER",
    "CMAKE_MAKE_PROGRAM", "CMAKE_TOOLCHAIN_FILE", "NW_DXC_EXECUTABLE",
))
CANDIDATE_ROLE = "production-pr-candidate.v1"
PRODUCTION_REPOSITORY = "Bateriusz/nodewerk"
NATIVE_ROLE = "native-projected-shipping.v1"
FILM_ROLE = "whole-film-shipping.v1"
POINT_SHADOW_PROGRAMS = "point_shadow_programs"
QUAD_FRACTURE_PROGRAMS = "quad_fracture_programs"
RETAINED_SAMPLING_PROGRAMS = "retained_sampling_programs"
PROFILES = [
    {"name": "FHD", "render_profile": "1080p", "extent": [1920, 1080]},
    {"name": "QHD", "render_profile": "1440p", "extent": [2560, 1440]},
    {"name": "UHD", "render_profile": "2160p", "extent": [3840, 2160]},
]
NATIVE_ARMS = ("common", "fallback", "dxr", "dxr-b")
RECEIPT = "receipt.json"
SCOPE = ("Offline Windows build and independent source/package/PE verification only. "
         "No rendered-frame, visual-fidelity, audible-synchronization, physical RTX, "
         "display, audio-device or performance acceptance is claimed.")
HEX40 = re.compile(r"[a-f0-9]{40}")
HEX64 = re.compile(r"[a-f0-9]{64}")


def need(condition, message):
    rs.need(condition, message)


def encode(value):
    return (json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()


def same(left, right):
    return encode(left) == encode(right)


def digest(value):
    return rs.sha(encode(value))


def object_json(raw):
    return members.json_object(raw)


def git(root, *args):
    return rs.git(root, *args)


def blob(raw):
    return hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()


def artifact_key(identifier):
    stem = re.sub(r"[^a-z0-9-]+", "-", identifier.lower()).strip("-")[:50]
    need(bool(stem), "empty production artifact name")
    return stem + "-" + rs.sha(identifier.encode())[:12]


def catalog(root, revision):
    native, _, cube = production_targets.resolve([], root, revision)
    result = []
    for kind, entries in (("native", native), ("film", [cube] if cube else [])):
        for item in entries:
            target = {**item, "kind": kind, "artifact_key": artifact_key(item["id"]),
                      "shipping_role": NATIVE_ROLE if kind == "native" else FILM_ROLE,
                      "variant_roles": list(NATIVE_ARMS) if kind == "native" else ["common"]}
            target["inputs"] = {p: {"blob": oid, "role": item["input_roles"][p], "name": p}
                                for p, oid in sorted(item["inputs"].items())}
            target.pop("input_roles")
            result.append(target)
    for slug, sample in sorted(rs.catalog(root, revision).items()):
        # Fixture enrollment is intentionally integration-only. Recognize an
        # explicit future fixture classification as well as today's registry.
        if slug in rs.FIXTURES or sample.get("fixture_only") is True:
            continue
        identifier = "sample." + slug
        result.append({**sample, "id": identifier, "kind": "sample", "slug": slug,
                       "artifact_key": artifact_key(identifier), "shipping_role": FILM_ROLE,
                       "variant_roles": ["common"]})
    ids = [t["id"].casefold() for t in result]
    need(result and len(set(ids)) == len(ids), "missing or duplicate production enrollment")
    keys = [t["artifact_key"] for t in result]
    need(len(set(keys)) == len(keys), "colliding production artifact names")
    return result


def producer_archive(environ=None):
    """API-authenticated upload ID/ZIP digest forwarded by the existing verifier step."""
    from raster_subdivision_verify import artifact_identity
    env = os.environ if environ is None else environ
    identifier = env.get("PRODUCTION_INPUT_ARTIFACT_ID")
    checksum = env.get("PRODUCTION_INPUT_ARCHIVE_SHA256")
    return None if identifier is None and checksum is None else artifact_identity({"id":identifier,"sha256":checksum})


def run_identity(environ=None):
    env = os.environ if environ is None else environ
    source, repository, run, attempt = (env.get(k, "") for k in
        ("GITHUB_SHA", "GITHUB_REPOSITORY", "GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT"))
    need(HEX40.fullmatch(source) is not None, "full source SHA required")
    need(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*", repository) is not None,
         "workflow repository required")
    need(all(re.fullmatch(r"[1-9][0-9]{0,19}", value) for value in (run, attempt)),
         "workflow run and attempt required")
    ident = {"source": source, "repository": repository, "run": run, "attempt": attempt}
    if env.get("GITHUB_EVENT_NAME") == "push":
        need(env.get("GITHUB_REF") == "refs/heads/main", "production shipping requires a main push")
        return ident
    need(env.get("GITHUB_EVENT_NAME") == "workflow_dispatch", "unsupported production event")
    need(repository == PRODUCTION_REPOSITORY, "foreign production candidate repository")
    ref = env.get("GITHUB_REF", "")
    need(ref.startswith("refs/heads/") and ref != "refs/heads/main", "candidate requires a PR source branch")
    data = candidate_inputs(env)
    need(data["source"] == source, "candidate source differs from event SHA")
    return {**ident, "pr": int(data["pr"]), "source_ref": ref}


def candidate_inputs(env):
    # The API admission is performed before checkout in the workflow. Each
    # producer and verifier independently replays the actual dispatch payload.
    need(bool(env.get("GITHUB_EVENT_PATH")), "candidate dispatch payload is missing")
    with Path(env["GITHUB_EVENT_PATH"]).open("rb") as stream:
        raw = stream.read((64 << 10) + 1)
    need(len(raw) <= 64 << 10, "oversize candidate dispatch payload")
    event = object_json(raw)
    inputs = event.get("inputs")
    need(isinstance(inputs, dict) and set(inputs) == {"pr", "source", "targets", "profiles"},
         "invalid production candidate inputs")
    need(isinstance(inputs["pr"], str) and re.fullmatch(r"[1-9][0-9]{0,9}", inputs["pr"]),
         "invalid candidate PR")
    need(isinstance(inputs["source"], str) and HEX40.fullmatch(inputs["source"]),
         "invalid candidate source")
    return inputs


def select_candidate(values, allowed, label):
    need(isinstance(values, str) and len(values) <= 8192, "invalid " + label + " selection")
    requested = json.loads(values)
    need(isinstance(requested, list) and 0 < len(requested) <= len(allowed) and
         all(isinstance(item, str) and item in allowed for item in requested),
         "unknown or empty " + label + " selection")
    need(len(set(requested)) == len(requested), "duplicate " + label + " selection")
    return set(requested)



def make_plan(root=ROOT, environ=None):
    from release_sample_delivery import toolchain
    ident = run_identity(environ)
    need(git(root, "rev-parse", "HEAD").decode().strip() == ident["source"],
         "production checkout differs from event source")
    targets = catalog(root, ident["source"])
    profiles = PROFILES
    role = ROLE
    if "pr" in ident:
        data = candidate_inputs(os.environ if environ is None else environ)
        wanted = select_candidate(data["targets"], [t["id"] for t in targets], "demo")
        targets = [t for t in targets if t["id"] in wanted]
        profiles = candidate_profiles(data)
        role = CANDIDATE_ROLE
    plan = {"version": 1, "role": role, **ident,
            "tree": git(root, "rev-parse", ident["source"] + "^{tree}").decode().strip(),
            "profiles": profiles, "targets": targets,
            "toolchain": toolchain(root, ident["source"]),
            "matrix": {"include": [{"id": t["id"], "artifact_key": t["artifact_key"]} for t in targets]}}
    return {**plan, "id": digest(plan)}


def candidate_profiles(data):
    extents = select_candidate(data["profiles"], [p["name"] for p in PROFILES], "profile")
    return [p for p in PROFILES if p["name"] in extents]


def delivery_profiles(plan):
    """Use only the resolved event selector; legacy native/film helper callers remain ordinary."""
    return plan["profiles"] if plan.get("role") == CANDIDATE_ROLE else PROFILES


def require_owned_plan_scope(plan, *, film_repo=None):
    if film_repo is not None and plan.get("role") == QUALIFICATION_ROLE:
        need(all(plan[k] == v for k, v in _worker_identity(plan, film_repo).items()),
             "qualification worker differs from the event scope")
        return
    ident = run_identity()
    candidate = "pr" in ident
    need(candidate == (plan.get("role") == CANDIDATE_ROLE)
         and all(plan.get(k) == v for k, v in ident.items()),
         "owned production step differs from the event scope")
    if candidate:
        need(same(plan["profiles"], candidate_profiles(candidate_inputs(os.environ))),
             "owned production profile roster differs from the dispatch")


def validate_plan(plan, root=ROOT, environ=None):
    need(isinstance(plan, dict) and same(plan, make_plan(root, environ)),
         "production plan differs from exact source/catalog/run/attempt")
    verify_checkout_sources(root, plan["targets"])
    return plan


QUALIFICATION_ROLE = "theta-offline-three-profile.v1"


def _qualification_identity(repo):
    """The dispatch API gate authenticates H/B/S/T before checkout on both runners."""
    env = os.environ
    binding = object_json(env["NW_THETA_BINDING"].encode())
    need(set(binding) == {"head","base","source","tree","pr","run","attempt","repository","ref"}
         and env.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
         and env.get("GITHUB_ACTIONS") == "true"
         and binding["repository"] == env["GITHUB_REPOSITORY"] == "Bateriusz/nodewerk"
         and binding["ref"] == env["GITHUB_REF"] and binding["ref"].startswith("refs/heads/")
         and binding["ref"] != "refs/heads/main"
         and binding["head"] == env["GITHUB_SHA"]
         and binding["run"] == env["GITHUB_RUN_ID"]
         and binding["attempt"] == env["GITHUB_RUN_ATTEMPT"] == "1"
         and all(re.fullmatch("[1-9][0-9]{0,19}", binding[k]) for k in ("pr", "run"))
         and all(HEX40.fullmatch(binding[k]) for k in ("base","head","source","tree")),
         "foreign qualification dispatch")
    source = binding["source"]
    need(git(repo,"rev-parse","HEAD").decode().strip() == source
         and git(repo,"rev-list","--parents","-1",source).decode().split() ==
             [source, binding["base"], binding["head"]]
         and git(repo,"rev-parse","HEAD^{tree}").decode().strip() ==
             git(repo,"rev-parse",binding["head"]+"^{tree}").decode().strip() == binding["tree"],
         "qualification requires the exact current merge and head tree")
    return binding


def qualification_plan(repo):
    from release_sample_delivery import toolchain
    ident = _qualification_identity(repo)
    target = selected({"targets": catalog(repo, ident["source"])}, "sample.theta")
    plan = dict(version=1, role=QUALIFICATION_ROLE, **ident, profiles=PROFILES,
                targets=[target], toolchain=toolchain(repo, ident["source"]))
    return {**plan, "id":digest(plan)}


def _validate_distribution(plan, repo):
    if plan.get("role") != QUALIFICATION_ROLE:
        return validate_plan(plan, repo)
    need(same(plan, qualification_plan(repo)), "foreign qualification source or plan")
    verify_checkout_sources(repo, plan["targets"])
    return plan


def _worker_identity(plan, repo):
    if plan.get("role") == QUALIFICATION_ROLE:
        need(len(plan["targets"]) == 1 and _theta(plan["targets"][0]), "invalid qualification target")
        return _qualification_identity(repo)
    return run_identity()


def verify_checkout_sources(root, targets):
    for path, entry in {p: e for t in targets for p, e in t["inputs"].items()}.items():
        members.member(Path(root).resolve(), path)  # Reject linked/escaped sources before Git reads.
        # Git applies the source's declared checkout normalization. Documentation
        # may be CRLF on Windows; artifacts still contain exact canonical blobs,
        # and any content change must fail this independently computed identity.
        need(git(root, "hash-object", "--", path).decode().strip() == entry["blob"],
             "consumed checkout source differs from planned Git blob: " + path)


def selected(plan, identifier):
    matches = [t for t in plan["targets"] if t["id"] == identifier]
    need(len(matches) == 1, "unknown or duplicate production target")
    return matches[0]


def ordinary_root(root):
    root = Path(root).absolute()
    need(root.is_dir() and root.resolve() == root and not root.is_symlink(), "missing or linked production directory")
    return root


def owned_scratch_root(directory):
    # TemporaryDirectory may use an OS alias (for example a Windows 8.3 TEMP
    # path). Canonicalize only the private directory we just created, before
    # writing any members. User-supplied archive roots and members still pass
    # the unchanged strict ordinary_root/member checks without normalization.
    return ordinary_root(Path(directory).resolve(strict=True))


def write_new(root, name, raw):
    name = members.relative_name(name)
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    need(path.parent.resolve() == path.parent and not path.is_symlink(), "linked production destination")
    with path.open("xb") as stream:
        stream.write(raw)


def inventory(root, *, excluded=()):
    root = ordinary_root(root)
    files, folded = {}, set()
    # WindowsPath compares case-insensitively; PosixPath does not. Receipts and
    # checksum text must use one ordinal namespace on both independent hosts.
    for path in sorted(root.rglob("*"), key=lambda p: p.relative_to(root).as_posix()):
        name = members.relative_name(path.relative_to(root).as_posix())
        need(not path.is_symlink() and not getattr(path, "is_junction", lambda: False)(), "linked production member")
        need(name.casefold() not in folded, "case-aliased production members")
        folded.add(name.casefold())
        if path.is_dir():
            continue
        if name not in excluded:
            files[name] = members.sha(members.member(root, name))
    return files


def stage_sources(repo, target, out):
    for path, entry in target["inputs"].items():
        raw = git(repo, "cat-file", "blob", entry["blob"])
        need(blob(raw) == entry["blob"], "source Git object identity differs")
        write_new(out, "source/" + entry["name"], raw)


def verify_sources(repo, target, root):
    for path, entry in target["inputs"].items():
        raw = members.member(root, "source/" + entry["name"]).read_bytes()
        need(blob(raw) == entry["blob"] and raw == git(repo, "cat-file", "blob", entry["blob"]),
             "packaged source differs from planned Git blob: " + path)


def native_source(repo, plan, target):
    """Regenerate source authority before applying the existing native projection."""
    import nw13_artifact_measure as measurement
    import nw13_film
    definition = object_json(git(repo, "show", plan["source"] + ":" + target["manifest"]))
    derivation = None
    if target["graph_authority"] == "derived-from-tracked-json":
        name, raw, derivation = measurement._derived_graph_source(repo, definition, plan["source"])
    else:
        name = definition["graph"]
        raw = git(repo, "show", plan["source"] + ":" + name)
    if target["graph_authority"] in ("imported", "derived-from-tracked-json"):
        values = [object_json(git(repo, "show", plan["source"] + ":" + definition[k])) for k in ("geometry", "scene")]
        expected = nw13_film.import_graph(*values, definition, source_name=name).encode()
        need(raw.replace(b"\r\n", b"\n") == expected, "native graph disagrees with source authority")
    need(definition["id"] == target["id"] and definition["rendering"]["work_profile"] == "production-v1",
         "wrong native production authority")
    return definition, raw, derivation


def project_native(repo, plan, target, profile, directory):
    import nw13_production as production
    import nwp_package as nwp
    definition, raw, derivation = native_source(repo, plan, target)
    original = directory / "original.nwgraph"
    original.write_bytes(raw)
    projected = directory / "projected.nwgraph"
    budget = ({"max_surface_bytes": nwp.NATIVE_UHD_SURFACE_BYTES}
              if tuple(profile["extent"]) == nwp.NATIVE_UHD_EXTENT else {})
    production.write_native_variant(repo, {**definition, "graph": str(original)}, tuple(profile["extent"]), projected, **budget)
    document, _ = production.film_graph(repo, {**definition, "graph": str(projected)})
    audio = production.playback_song(repo, definition, graph=document)
    return projected, audio, {"role": NATIVE_ROLE, "original_graph": definition["graph"],
        "original_graph_sha256": rs.sha(raw), "graph_derivation": derivation,
        "projection": "nw13_production.write_native_variant", "extent": profile["extent"],
        "surface_budget_projection": budget,
        "projected_graph_sha256": members.sha(projected), "score_sha256": rs.sha(audio)}


def native_selection(graph):
    import nw03_compiler as compiler
    import nw13_film as film
    import film_resources
    import nw13_artifact_measure as measurement
    import nw13_evidence as evidence
    document = compiler.load_graph(graph)
    root, = compiler._reachable_shader_roots(document)
    _, _, _, scene, settings, _ = film.read_film(document, root)
    rendering = settings["rendering"]
    selected = evidence.select_lowering("dxr_inline_ray_query", {
        "d3d_feature_level": "12_0", "highest_shader_model": "6_5", "raytracing_tier": 1.1})
    return {**selected, "capability_provenance": "compile_target_only_not_observed", "budgets": {
        **selected["budgets"], "max_ray_length": rendering["max_distance"],
        "max_samples": rendering["samples"], "max_bounces": rendering["reflection_bounces"],
        "max_as_boxes": len(scene.objects),
        "max_as_bytes": film_resources.policy(rendering)["max_acceleration_bytes"],
        "max_memory_bytes": measurement.film_memory_budget(graph)}}


def pe_imports(path):
    import nw11_pe_dependencies as pe
    imported = pe.imports(path)
    need(not pe.forbidden(imported), "production executable has non-inbox dependencies")
    return sorted(imported)


def pinned_dxc_version(capability):
    import nw03_compiler as compiler
    version = capability.toolchain_dxc_version
    # The pinned 1.8.2407 Windows distribution reports 1.8.2407.7. Preserve its
    # complete measured compiler identity in fingerprints and receipts while
    # admitting only that source-pinned release and one numeric build suffix.
    pinned = compiler.load_pinned_dxc_version(ROOT)
    need(re.fullmatch(re.escape(pinned) + r"(?:\.[0-9]+)?", version) is not None and
         capability.toolchain_identity == "dxc:" + version, "package has unpinned DXC identity")
    return version


def _build_release_template(repo, work, dxc, owner=None, *, measure=True):
    """Build the one immutable Release template/helper pair used by consumers."""
    from ci import release_inputs, runner_budget
    jobs = runner_budget.hosted_build_slots() if owner else runner_budget.build_slots()
    print(f"Production CMake/Ninja slots: {jobs}", flush=True)
    build = work / "release-template"
    configure = ["cmake", "--preset", "nw07-release", "-B", str(build),
                 "-DNW_BUILD_AUDIO=OFF", "-DNW_ENFORCE_PINNED_TOOLCHAIN=ON",
                 "-DNW_DXC_EXECUTABLE=" + dxc.as_posix()]
    compile = ["cmake", "--build", str(build), "--target", "nw_procedural_image_player",
               "--parallel", str(jobs)]
    if owner:
        configure += ["-DNW_CI_SINGLE_LINK_TARGET=nw_procedural_image_player",
                      f"-DNW_CI_SINGLE_LINK_THREADS={jobs}"]
        family = owner.family()
        _owned_production_command(owner, family, "production/template-configure", configure,
                                  repo, jobs, "configure")
        _owned_production_command(owner, family, "production/template-build", compile,
                                  repo, jobs, "build")
        # Same verified Release tree; no second configuration or concurrent write.
        _owned_production_command(owner, family, "production/digest-helper",
                                  ["cmake", "--build", str(build), "--target", "nw_graph_cli",
                                   "--parallel", str(jobs)], repo, jobs, "build")
    else:
        subprocess.run(configure, cwd=repo, check=True)
        subprocess.run(compile, cwd=repo, check=True)
        subprocess.run(["cmake", "--build", str(build), "--target", "nw_graph_cli",
                        "--parallel", str(jobs)], cwd=repo, check=True)
    return build, release_inputs.configuration(build) if measure else None


def preparation_cutoff(environ=None, repo=ROOT):
    """Same-runner monotonic hard cutoff; no clock from a producer or plan."""
    import datetime
    import time
    from ci.wait_oracle import Api
    env = os.environ if environ is None else environ
    ident = run_identity(env)
    owner = "candidate-prepare" if "pr" in ident else "prepare"
    need(ident["repository"] == PRODUCTION_REPOSITORY and env.get("GITHUB_JOB") == owner and
         env.get("GITHUB_ACTIONS") == "true" and env.get("RUNNER_OS") == "Windows" and
         bool(env.get("RUNNER_NAME")), "invalid preparation budget owner")
    # Attempt jobs attest the runner/time, not the workflow definition.
    # Require the provider's direct-workflow defaults before reading the token.
    workflow_ref = f"{ident['repository']}/.github/workflows/production.yml@{env['GITHUB_REF']}"
    need(env.get("GITHUB_WORKFLOW_REF") == workflow_ref and
         env.get("GITHUB_WORKFLOW_SHA") == ident["source"], "foreign preparation workflow")
    excluded = {"GH_TOKEN", "GITHUB_TOKEN", "ACTIONS_RUNTIME_TOKEN", "ACTIONS_ID_TOKEN_REQUEST_TOKEN"}
    git_env = {key: os.environ[key] for key in os.environ if key not in excluded}
    checkout = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, env=git_env).decode().strip()
    need(checkout == ident["source"], "foreign preparation checkout")
    run,attempt = int(ident["run"]),int(ident["attempt"])
    before = time.monotonic()
    api = Api(ident["repository"], env["GH_TOKEN"], before+30, provider_clock=True)
    jobs = api.jobs(run,attempt)
    api.remaining()
    owners = [j for j in jobs if j["name"]==owner and j.get("run_attempt")==attempt]
    need(len(owners)==1, "missing or ambiguous preparation job")
    job = owners[0]
    need(job.get("head_sha")==ident["source"] and job.get("status")=="in_progress" and
         job.get("runner_name")==env["RUNNER_NAME"] and job.get("conclusion") is None,
         "unexpected preparation job identity or state")
    started = datetime.datetime.fromisoformat(job["started_at"].replace("Z","+00:00"))
    need(started.tzinfo is not None and api.server_now is not None, "invalid preparation provider time")
    start_seconds = int(started.timestamp())
    need(start_seconds <= api.server_now, "future preparation start")
    # Date+1 covers whole-second rounding. Charging all transit since before
    # the lookup is conservative. The host clock only rejects stale responses.
    hard_end = before + 1200 - (api.server_now-start_seconds) - 120
    need(time.monotonic()+20 < hard_end, "no remaining preparation retirement window")
    return hard_end


def _write_preparation_receipt(plan, mode, facts, out):
    receipt = {"version": 2, "mode": mode, "role": SHARED_ROLE, "plan": plan["id"],
               **{k: plan[k] for k in ("source", "tree", "repository", "run", "attempt")},
               "toolchain": plan["toolchain"], "build_facts": facts, "files": inventory(out)}
    write_new(out, "preparation.json", encode(receipt))
    return receipt


def _seal_preparation(plan, build, out):
    from ci import release_inputs
    # Called while the completed private Release tree is still live.
    cache=(build/"CMakeCache.txt").read_bytes()
    release_inputs.stage(build,out,shared_digest=True)
    facts=object_json(members.member(out,"release-signature.json").read_bytes())
    cmake=Path(release_inputs.cache_entries(build)["CMAKE_COMMAND"][1])
    need(cmake.is_absolute() and cmake.is_file(), "missing selected producer CMake")
    write_new(out,"cmake.sha256",members.sha(cmake).encode("ascii"))
    write_new(out,"CMakeCache.txt",cache)
    return _write_preparation_receipt(plan, "full", facts, out)


def _seal_helper_preparation(plan, build, out, repo, dxc):
    from ci import release_inputs
    helper = members.member(build, release_inputs.SHARED_DIGEST)
    need(helper.stat().st_size > 0, "missing prepared graph digest helper")
    # Activated producer tool bytes are a reference for the film linkers,
    # not Release-template/CMake facts or a claim that the helper used all tools.
    tools = {name: members.sha(path) for name, path in _active_preparation_tools(repo, dxc).items()}
    out.mkdir(exist_ok=False)
    write_new(out, release_inputs.SHARED_DIGEST, helper.read_bytes())
    return _write_preparation_receipt(plan, "helper", {"tools": tools}, out)


def _preparation_stage(request,stage,repo=ROOT):
    # No externally selected deletion target. Only our unique temporary
    # directory's selected release-template or film-helper child can be cleaned.
    work=ordinary_root(request.parent.resolve(strict=True))
    need(work.parent==Path(tempfile.gettempdir()).resolve(strict=True) and
         work.name.startswith("production-preparation-") and request.name=="request.json",
         "invalid private preparation root")
    row=object_json(members.member(work,"request.json").read_bytes())
    plan=row["plan"]
    if stage=="validate":
        validate_plan(plan,repo)
        return
    need(all(plan[k]==v for k,v in run_identity().items()), "foreign preparation stage")
    mode = preparation_mode(plan)
    build = ordinary_root(work / ("film-helper" if mode == "helper" else "release-template"))
    if stage=="seal":
        out = Path(row["provisional"])
        if mode == "helper":
            _seal_helper_preparation(plan, build, out, repo, Path(row["dxc"]))
        else:
            _seal_preparation(plan, build, out)
    elif stage=="retire":
        shutil.rmtree(build)
        request.unlink()
        work.rmdir()
    else:
        raise ValueError("invalid preparation stage")


def preparation_mode(plan):
    """Call after catalog and event replay, before matrix fan-out."""
    kinds = {row["kind"] for row in plan["targets"]}
    need(kinds and kinds <= {"film", "sample", "native"} and plan["profiles"],
         "invalid production preparation selection")
    return "helper" if plan["role"] == CANDIDATE_ROLE and "native" not in kinds else "full"


def _prepare_helper(plan, repo, work, owner):
    from ci import runner_budget
    local = work / "film-helper"
    request = local / "request.json"
    write_new(local, request.name, encode({"plan": plan}))
    _owned_production_command(owner, owner.family(), "production/film-helper",
                              [sys.executable, "-u", str(repo / "tools/ci/production_distribution.py"),
                               "film-stage", "--stage", "helper", "--request", str(request)],
                              repo, runner_budget.hosted_build_slots(), "build")


def prepare_shared(plan, out, dxc, repo=ROOT, *, owned=False):
    """No externally usable receipt until staging AND retirement have succeeded."""
    import time
    import uuid
    from ci.runner_budget import OwnedBuilds, hosted_build_slots
    need(os.name == "nt", "production preparation requires Windows")
    out = Path(out).absolute()
    dxc = Path(dxc).resolve(strict=True)
    need(not out.exists() and not out.is_symlink() and dxc.is_file(),
         "new production preparation output and pinned DXC required")
    if not owned:
        validate_plan(plan, repo)
        need(preparation_mode(plan) == "full", "helper preparation requires an owned film pipeline")
        with tempfile.TemporaryDirectory(prefix="production-preparation-") as temporary:
            build,_=_build_release_template(repo,owned_scratch_root(temporary),dxc,measure=False)
            return _seal_preparation(plan,build,out)
    need(os.environ.get("GITHUB_ACTIONS")=="true", "owned preparation requires hosted CI")
    cutoff=float(os.environ["NW_PREPARE_HARD_END"])
    need(time.monotonic() < cutoff <= time.monotonic()+1080, "expired or invalid provider preparation budget")
    owner=OwnedBuilds(1080,180,1200,20,hard_end=cutoff)
    work=owned_scratch_root(tempfile.mkdtemp(prefix="production-preparation-"))
    out.parent.mkdir(parents=True,exist_ok=True)
    # Same volume makes the final promotion atomic. stage() exclusively
    # creates this random sibling; it is never an upload path.
    provisional=ordinary_root(out.parent)/("preparation-pending-"+uuid.uuid4().hex)
    write_new(work, "request.json", encode({"plan": plan, "provisional": str(provisional), "dxc": str(dxc)}))
    def stage(name):
        _owned_production_command(owner,owner.family(),"production/preparation-"+name,
             [sys.executable,"-u",str(repo/"tools/ci/production_distribution.py"),
              "prepare-stage","--request",str(work/"request.json"),"--stage",name],
             repo,hosted_build_slots(),"build")
    try:
        stage("validate")
        if preparation_mode(plan) == "helper":
            _prepare_helper(plan, repo, work, owner)
        else:
            _build_release_template(repo,work,dxc,owner,measure=False)
        stage("seal")
        stage("retire")
        # Only bounded metadata remains; no traversal or unbounded deletion.
        receipt_path=members.member(provisional,"preparation.json")
        need(receipt_path.stat().st_size<=65536,"oversized preparation receipt")
        receipt=object_json(receipt_path.read_bytes())
        need(owner.clock()<owner.work_end,"preparation expired before promotion")
        provisional.rename(out)
        if owner.clock()>=owner.work_end:
            # Single atomic reverse rename, never an unbounded deletion.
            # Even a failed quarantine raises: no subsequent upload may run.
            out.rename(provisional)
            raise ValueError("preparation expired during promotion")
        return receipt
    except BaseException:
        print(f"Production preparation failed; quarantined scratch: {work}, {provisional}",flush=True)
        raise


def authenticate_preparation(plan, root, expected_digest, repo=ROOT):
    """Authenticate immutable preparation bytes before consumer tools or builds."""
    validate_plan(plan, repo)
    root = ordinary_root(Path(root).absolute())
    raw = members.member(root, "preparation.json").read_bytes()
    need(isinstance(expected_digest, str) and HEX64.fullmatch(expected_digest) is not None
         and rs.sha(raw) == expected_digest,
         "production preparation receipt differs from its authenticated producer")
    receipt = object_json(raw)
    expected = {"version": 2, "mode": preparation_mode(plan), "role": SHARED_ROLE, "plan": plan["id"],
                **{k: plan[k] for k in ("source", "tree", "repository", "run", "attempt")},
                "toolchain": plan["toolchain"]}
    need(set(receipt) == {*expected, "build_facts", "files"}
         and all(same(receipt[key], value) for key, value in expected.items()),
         "production preparation source/run/attempt/role differs")
    actual = inventory(root, excluded=("preparation.json",))
    need(same(receipt["files"], actual), "production preparation inventory differs")
    from ci import release_inputs
    required = {release_inputs.SHARED_DIGEST}
    if expected["mode"] == "full":
        required.update((*release_inputs.MEMBERS, "CMakeCache.txt", "release-signature.json", "cmake.sha256"))
    need(set(actual) == required, "production preparation inventory differs from mode")
    need(members.member(root, release_inputs.SHARED_DIGEST).stat().st_size > 0,
         "missing prepared graph digest helper")
    if expected["mode"] == "full":
        signature = object_json(_read_prepared_member(root, "release-signature.json",
                                                     receipt["files"]["release-signature.json"]))
        need(same(receipt["build_facts"], signature), "production preparation configuration differs")
    preparation_tool_digests(root, receipt)
    return receipt


def preparation_tool_digests(shared, receipt):
    facts = receipt["build_facts"]
    helper = receipt["mode"] == "helper"
    need(isinstance(facts, dict) and set(facts) == ({"tools"} if helper else {"tools", "effective"}),
         "invalid production preparation build facts")
    values = facts["tools"]
    keys = PREPARATION_TOOL_KEYS if helper else PREPARATION_TOOL_KEYS - {"CMAKE_COMMAND"}
    need(isinstance(values, dict) and set(values) == keys, "incomplete producer tool identities")
    if not helper:
        cmake = _read_prepared_member(shared, "cmake.sha256", receipt["files"]["cmake.sha256"]).decode("ascii")
        values = {**values, "CMAKE_COMMAND": cmake}
    need(all(isinstance(value, str) and HEX64.fullmatch(value) for value in values.values()),
         "invalid producer tool identities")
    return values


def _active_preparation_tools(repo, dxc):
    """Resolve local pinned tools, never via another runner's CMake cache."""
    toolset=Path(os.environ.get("VCToolsInstallDir",""))
    need(toolset.is_absolute() and toolset.is_dir(), "consumer MSVC toolset not active")
    def active(name):
        value=shutil.which(name)
        need(value is not None, "missing consumer tool: "+name)
        return Path(value).resolve(strict=True)
    tools={"CMAKE_COMMAND":active("cmake.exe"), "CMAKE_CXX_COMPILER":active("cl.exe"),
           "CMAKE_LINKER":active("link.exe"), "CMAKE_MAKE_PROGRAM":active("ninja.exe"),
           "CMAKE_TOOLCHAIN_FILE":(repo/"cmake/toolchains/msvc-x64.cmake").resolve(strict=True),
           "NW_DXC_EXECUTABLE":Path(dxc).resolve(strict=True)}
    for name in ("cl.exe","link.exe"):
        need(active(name)==(toolset/"bin/Hostx64/x64"/name).resolve(strict=True),
             "consumer compiler/linker outside selected toolset")
    return tools


def consumer_preparation_tools(repo, dxc, shared, receipt):
    tools = _active_preparation_tools(repo, dxc)
    expected = preparation_tool_digests(shared, receipt)
    need(all(members.sha(tools[key]) == value for key, value in expected.items()),
         "activated consumer tools differ from authenticated preparation")
    return tools


def _admit_native_preparation(plan, shared, expected_digest, dxc, repo):
    receipt = authenticate_preparation(plan, shared, expected_digest, repo)
    need(receipt["mode"] == "full", "native install requires full preparation")
    return receipt, consumer_preparation_tools(repo, dxc, shared, receipt)


def _read_prepared_member(shared, name, expected_hash):
    raw = members.member(shared, name).read_bytes()
    need(isinstance(expected_hash, str) and HEX64.fullmatch(expected_hash) and rs.sha(raw) == expected_hash,
         "production preparation member differs from receipt: " + name)
    return raw


def _copy_prepared_helper(shared, out, expected_hash):
    from ci import release_inputs
    name = release_inputs.SHARED_DIGEST
    write_new(out, name, _read_prepared_member(shared, name, expected_hash))


def install_shared_preparation(plan, shared, work, expected_digest, dxc, repo=ROOT):
    shared = ordinary_root(Path(shared).absolute())
    admitted = _admit_native_preparation(plan, shared, expected_digest, dxc, repo)
    return _install_admitted_preparation(shared, work, *admitted)


def _install_admitted_preparation(shared,work,receipt,tools):
    from ci import release_inputs
    need(receipt["mode"] == "full", "native install requires full preparation")
    files = receipt["files"]
    cache = _read_prepared_member(shared, "CMakeCache.txt", files["CMakeCache.txt"])
    # Reuse the stock cache parser on only the authenticated byte snapshot.
    # No producer object tree or template is copied here.
    with tempfile.TemporaryDirectory(prefix="verified-cache-", dir=work) as temporary:
        cache_view = Path(temporary)
        write_new(cache_view, "CMakeCache.txt", cache)
        entries = release_inputs.cache_entries(cache_view)
    build=work/"release-template"
    build.mkdir()
    # The exporter and immutable installer require a local configuration view,
    # not a copy of the producer's path-bearing CMake cache/object tree.
    effective=receipt["build_facts"]["effective"]
    lines=[]
    for key,value in effective.items():
        kind,observed=entries[key]
        need(value==observed and not any(c in value for c in "\r\n"),"invalid release cache fact")
        lines.append(f"{key}:{kind}={value}")
    lines.extend(f"{key}:FILEPATH={path.as_posix()}" for key,path in tools.items())
    write_new(build,"CMakeCache.txt",("\n".join(lines)+"\n").encode())
    # Match the stock installer configuration predicate without independently
    # reopening its producer signature or copying unauthenticated member bytes.
    need(same(release_inputs.configuration(build), receipt["build_facts"]),
         "local release configuration differs from the verified producer")
    for name in release_inputs.MEMBERS:
        raw = _read_prepared_member(shared, name, files[name])
        need(bool(raw), "invalid release input: " + name)
        write_new(build, name, raw)
    _copy_prepared_helper(shared, build, files[release_inputs.SHARED_DIGEST])
    return build


def _native_arm(repo, plan, graph, audio, arm, arm_work, template, dxc):
    import nw13_artifact_measure as measurement
    import nw13_physical_inspection as inspection
    selection = native_selection(graph) if arm.startswith("dxr") else None
    result = measurement._export(graph, arm_work / "export", arm_work / "build",
                                 template, dxc, audio, selection=selection, revision=plan["source"])
    observed = measurement._description(result)
    inspection.retain_arm_members(arm_work / "export", observed)
    return observed


def _retain_native_arm(out, profile, arm, arm_work, observed):
    prefix = ("evidence/" if arm == "dxr-b" else "") + profile["name"] + "/" + arm
    for source, dest in ((members.PLAYER, "nodewerk-player.exe"),
                         ("common.nwp", "common.nwp"), ("link-manifest.json", "link-manifest.json")):
        write_new(out, prefix + "/" + dest, (arm_work / "export" / source).read_bytes())
    if arm.startswith("dxr"):
        for file in ("film_inline_ray.dxil", "nw13_inline_ray_payload.h"):
            write_new(out, prefix + "/" + file, (arm_work / "build/ray" / file).read_bytes())
    return {"directory": prefix, "independent_build": profile["name"] + "/" + arm,
            "content": observed, "inbox_imports": pe_imports(out / prefix / "nodewerk-player.exe")}


def _owned_production_command(owner, family, name, args, repo, slots, phase, *, env=None):
    from ci.runner_budget import child_environment
    child = child_environment(slots)
    child["PYTHONUNBUFFERED"] = "1"
    if env:
        child.update(env)
    return owner.call(name, family, args, cwd=repo, env=child, phase=phase)


def _owned_native_arm(request, repo=ROOT):
    # This internal child never publishes. Its parent owns the process tree,
    # allocates resources and promotes only the complete independently built set.
    need(os.name == "nt" and os.environ.get("GITHUB_ACTIONS") == "true",
         "owned native production requires hosted Windows")
    from ci import native_build, runner_budget
    row = object_json(request.read_bytes())
    plan = row["plan"]
    require_owned_plan_scope(plan)
    need(git(repo, "rev-parse", "HEAD").decode().strip() == plan["source"],
         "native child source/run/attempt differs")
    profile = next((p for p in delivery_profiles(plan) if p["name"] == row["profile"]), None)
    arm = row["arm"]
    arm_work = ordinary_root(request.parent)
    need(profile is not None and arm in NATIVE_ARMS and arm_work.name == arm
         and arm_work.parent.name == profile["name"], "invalid native arm scope")
    graph = members.member(arm_work.parent, "projected.nwgraph")
    audio = members.member(arm_work.parent, "score.bin").read_bytes()
    need(members.sha(graph) == row["graph_sha256"] and rs.sha(audio) == row["score_sha256"],
         "native child inputs changed")
    template = members.member(arm_work.parent.parent, "release-template/staging/procedural_image_player/nw_procedural_image_player.exe")
    dxc = Path(row["dxc"]).resolve(strict=True)
    jobs = runner_budget.build_slots()
    with native_build.controlled_exports(repo, template, dxc, "production.shared-digest-helper", build_jobs=jobs):
        observed = _native_arm(repo, plan, graph, audio, arm, arm_work, template, dxc)
    write_new(arm_work, "arm-result.json", encode({"profile": profile["name"], "arm": arm,
                                                  "source": plan["source"], "run": plan["run"],
                                                  "attempt": plan["attempt"], "content": observed}))


def build_native(repo, plan, target, out, work, dxc, *, owner=None,
                 shared=None, shared_digest=None, admitted=None):
    from ci import native_build, release_inputs, runner_budget
    jobs = runner_budget.hosted_build_slots() if owner else runner_budget.build_slots()
    definition, original, _ = native_source(repo, plan, target)
    if target["graph_authority"] == "derived-from-tracked-json":
        write_new(out, "source/" + definition["graph"], original)
    helper_hash = None
    if shared is not None:
        shared = ordinary_root(Path(shared).absolute())
        receipt, local_tools = (admitted if admitted is not None else
                                _admit_native_preparation(plan, shared, shared_digest, dxc, repo))
        helper_hash = receipt["files"][release_inputs.SHARED_DIGEST]
        build = _install_admitted_preparation(shared, work, receipt, local_tools)
        template = build / "staging/procedural_image_player/nw_procedural_image_player.exe"
        build_facts = release_inputs.configuration(build)
    else:
        build, build_facts = _build_release_template(repo, work, dxc, owner)
        template = build / "staging/procedural_image_player/nw_procedural_image_player.exe"
    profiles = {}

    def prepare(profile):
        local = work / profile["name"]
        local.mkdir()
        graph, audio, projection = project_native(repo, plan, target, profile, local)
        write_new(out, profile["name"] + "/projected.nwgraph", graph.read_bytes())
        return local, graph, audio, projection

    if not owner:
        with native_build.controlled_exports(repo, template, dxc, "production.shared-digest-helper", build_jobs=jobs):
            for profile in delivery_profiles(plan):
                local, graph, audio, projection = prepare(profile)
                arms = {}
                for arm in NATIVE_ARMS:
                    arm_work = local / arm
                    observed = _native_arm(repo, plan, graph, audio, arm, arm_work, template, dxc)
                    arms[arm] = _retain_native_arm(out, profile, arm, arm_work, observed)
                assert_independent(arms)
                profiles[profile["name"]] = {"projection": projection, "arms": arms}
        return profiles, build_facts

    from nw03_compiler import _verified_nw02_executable
    helper = build / "nw_graph_cli.exe"
    # Verify golden vectors once in the owning scope; every process copies and
    # independently admits the pinned helper via controlled_exports. Each arm
    # owns its source scratch, shader cache and CMake/Ninja/link directory.
    with _verified_nw02_executable(helper, work, expected_hash=helper_hash) as (binary, helper_hash):
        shared = {"NW_CI_SHARED_DIGEST_HELPER": str(binary),
                  "NW_CI_SHARED_DIGEST_SHA256": helper_hash,
                  "NW_CI_SHARED_DIGEST_SOURCE": plan["source"]}
        tasks, prepared = [], {}
        for profile in delivery_profiles(plan):
            local, graph, audio, projection = prepare(profile)
            prepared[profile["name"]] = (local, projection)
            write_new(local, "score.bin", audio)
            for arm in NATIVE_ARMS:
                arm_work = local / arm
                arm_work.mkdir()
                request = arm_work / "request.json"
                write_new(arm_work, request.name, encode({"plan": plan, "profile": profile["name"],
                    "arm": arm, "graph_sha256": members.sha(graph), "score_sha256": rs.sha(audio),
                    "dxc": str(dxc)}))
                label = profile["name"] + "/" + arm
                def action(slots, family, request=request, label=label):
                    _owned_production_command(owner, family, label + "/export",
                        [sys.executable, "-u", str(repo / "tools/ci/production_distribution.py"),
                         "native-arm", "--request", str(request)], repo, slots, "build", env=shared)
                    return object_json(members.member(request.parent, "arm-result.json").read_bytes())
                tasks.append((label, "production-native", action))
        # Two heavy native builds is the existing controlled export ceiling;
        # split CPU/RAM-limited allocation rather than duplicating full runners.
        rows = runner_budget.run_independent_owned(tasks, owner=owner, max_workers=2, total=jobs).require_success()
        offset = 0
        for profile in delivery_profiles(plan):
            local, projection = prepared[profile["name"]]
            arms = {}
            for arm in NATIVE_ARMS:
                row = rows[offset]
                offset += 1
                need(set(row) == {"profile", "arm", "source", "run", "attempt", "content"}
                     and row["profile"] == profile["name"] and row["arm"] == arm
                     and all(row[k] == plan[k] for k in ("source", "run", "attempt")),
                     "native child result identity differs")
                arms[arm] = _retain_native_arm(out, profile, arm, local / arm, row["content"])
            assert_independent(arms)
            profiles[profile["name"]] = {"projection": projection, "arms": arms}
    need(same(build_facts, release_inputs.configuration(build)), "shared native template configuration changed")
    return profiles, build_facts


def assert_independent(arms):
    need(isinstance(arms, dict) and set(arms) == set(NATIVE_ARMS), "missing independent native arm")
    need(len({row["independent_build"] for row in arms.values()}) == 4, "independent build roots are repeated")
    keys = ("executable_sha256", "package_sha256", "manifest_file_sha256", "dependency_identities")
    for left, right in (("common", "fallback"), ("dxr", "dxr-b")):
        need(all(same(arms[left]["content"][key], arms[right]["content"][key]) for key in keys),
             "independent native builds differ: " + left + "/" + right)


def film_source(target, root):
    if target["kind"] == "sample":
        return root / "source" / (target["slug"] + ".nwgraph")
    return root / "source" / target["graph"]


def read_film(target, root):
    import nw03_compiler as compiler
    import nw20_composition as composition
    if target["kind"] == "sample":
        from release_sample_delivery import composition as sample_composition
        film = sample_composition(root / "source", target["slug"], target)
        return compiler.load_graph(film_source(target, root)), film
    document = compiler.load_graph(film_source(target, root))
    return document, composition.read(document)


def require_tripod_replay(sampled, profile):
    need(sampled is not None, "missing Theta replay")
    rows = _validate_typed_peer(RETAINED_SAMPLING_PROGRAMS, sampled)
    tables = [r for r in rows if r["entry"] == "RetainedV12ProceduralGeometryTableCS"]
    pairs = [(r["slot"], r["local_slot"]) for r in tables]
    occurrence = [[7, "7fd7aed1d552c94b23c866ec27e264731d7b8edbebabda9a25d539a2a440cdc0"]]
    need(profile in PROFILES and sampled["extent"] == profile["extent"]
         and sampled["source"] == "sha256:v1:6df33d44f869f61ab8db1404ea3fdcb7c8a1b809957a3a83073d1dce506379d6"
         and pairs == [(641, 601), (642, 602), (643, 603), (654, 606), (655, 607)]
         and all(r["occurrences"] == occurrence for r in tables)
         and not any(r["entry"] == "RetainedV12ProceduralGeometryCS" for r in rows),
         "missing or unexpected Theta table replay")
    return pairs


def _theta(target):
    # The caller selects from a freshly validated catalog, never from a package.
    if target["id"] != "sample.theta":
        return False
    need(target.get("kind") == "sample" and target.get("slug") == "theta"
         and target.get("shipping_role") == FILM_ROLE, "invalid Theta catalog identity")
    return True


def _film_geometry(target):
    if not _theta(target):
        return nullcontext()
    from nw20_whole_film import candidate_geometry
    return candidate_geometry(target["id"])


def _require_tripod_package(path):
    import nwp_package as nwp
    shaders = nwp.decode_package(path.read_bytes(), allow_dev=False).shaders
    need([s.shader_id for s in shaders if s.entry_point == "RetainedV12ProceduralGeometryTableCS"]
         == [641, 642, 643, 654, 655]
         and not any(s.entry_point == "RetainedV12ProceduralGeometryCS" for s in shaders),
         "prepared Theta package lacks exact Tripod tables")


def _require_tripod_profiles(replays, *, plan=None):
    # Only an authenticated candidate plan may narrow the final replay.
    profiles = PROFILES if plan is None else delivery_profiles(plan)
    sampled = replays.get(RETAINED_SAMPLING_PROGRAMS, {})
    need(profiles and set(sampled) == {p["name"] for p in profiles}, "incomplete Theta profile proof")
    for profile in profiles:
        require_tripod_replay(sampled[profile["name"]], profile)


def _film_stage_identity(row, repo):
    need(os.name == "nt" and os.environ.get("GITHUB_ACTIONS") == "true",
         "owned film stage requires hosted Windows")
    plan = row["plan"]
    require_owned_plan_scope(plan, film_repo=repo)
    need(plan["id"] == digest({k: v for k, v in plan.items() if k != "id"}) and
         git(repo, "rev-parse", "HEAD").decode().strip() == plan["source"],
         "film stage source/run/attempt differs")
    return plan


def _film_inputs(plan, row, local, repo):
    target = selected(plan, row["target"])
    profile = next((p for p in delivery_profiles(plan) if p["name"] == row["profile"]), None)
    need(target["kind"] in ("sample", "film") and profile is not None and
         local.name == profile["name"], "invalid film stage scope")
    root = ordinary_root(Path(row["source_root"]))
    verify_sources(repo, target, root)
    graph = film_source(target, root)
    dxc = Path(row["dxc"]).resolve(strict=True)
    import nw05_export
    # Match the ordinary nodewerkc export defaults; never admit test DXIL.
    options = dict(settings=nw05_export.ExportSettings(requirements_digest=""),
                   dxc_executable=str(dxc), optimization="O2",
                   composition_render_profile=profile["render_profile"])
    prepared = local / "prepared"
    identity = {"plan": plan["id"], "target": target["id"], "profile": profile["name"],
                **{k: plan[k] for k in ("source", "tree", "run", "attempt")},
                "graph_sha256": members.sha(graph)}
    return target, profile, graph, options, prepared, identity


def admit_qualification_prepared(request, *, graph, prepared, output, assets, build, options):
    """Repeat the scoped admission at link entry and before promotion."""
    local = ordinary_root(request.parent)
    need(request == local / "request.json", "wrong qualification request path")
    raw = members.member(local, "request.json").read_bytes()
    row = object_json(raw)
    plan = _film_stage_identity(row, ROOT)
    need(plan["role"] == QUALIFICATION_ROLE, "not a qualification request")
    _validate_distribution(plan, ROOT)
    target, profile, source, expected, folder, identity = _film_inputs(plan, row, local, ROOT)
    player = local / "nodewerk-player.exe"
    need(_theta(target) and graph == source and prepared == folder and output == player
         and assets == player.with_suffix(".export") and build == local.parent / "shared-film-build"
         and options == expected, "foreign qualification linker inputs")
    receipt = object_json(members.member(local, "prepared-receipt.json").read_bytes())
    need(same(receipt, {**identity, "files":inventory(folder)}), "unsealed qualification preparation")
    return rs.sha(raw), digest(receipt)


def _film_stage(request, stage, repo=ROOT):
    row = object_json(request.read_bytes())
    plan = _film_stage_identity(row, repo)
    local = ordinary_root(request.parent)
    if stage == "helper":
        import nw03_compiler as compiler
        need(local.name == "film-helper", "invalid film helper scope")
        helper = compiler._ensure_windows_nw02_digest_binary()
        need(helper is not None, "pinned NW-02 helper is unavailable")
        write_new(local, "nw_graph_cli.exe", helper.read_bytes())
        return
    import nw05_export
    target, profile, graph, options, prepared, identity = _film_inputs(plan, row, local, repo)
    if stage == "prepare":
        # The three preparations are ordered cache writers; the parallel
        # linker reads only its previously sealed asset directory.
        with _film_geometry(target):
            result = nw05_export.export_graph(graph, prepared, composition_generic_assets=True,
                                          cache_dir=local.parent / "film-shader-cache", **options)
        need(result.report.get("delivery_state") == "whole-film-package" and
             result.report.get("render_profile") == profile["render_profile"],
             "film preparer did not emit the requested shipping profile")
        if _theta(target):
            _require_tripod_package(members.member(prepared, "film.nwp"))
        receipt = {**identity, "files": inventory(prepared)}
        write_new(local, "prepared-receipt.json", encode(receipt))
    elif stage == "link":
        receipt = object_json(members.member(local, "prepared-receipt.json").read_bytes())
        need(same(receipt, {**identity, "files": inventory(prepared)}),
             "prepared film source/profile/inventory differs")
        import film_executable
        from ci import release_inputs
        player = local / "nodewerk-player.exe"
        build = local.parent / "shared-film-build"
        film_executable.link(graph, player, player.with_suffix(".export"),
                             build_directory=build, export_options=options,
                             report_path=None, _prepared_assets=prepared,
                             _qualification_request=request if plan["role"] == QUALIFICATION_ROLE else None)
        need(same(receipt, {**identity, "files": inventory(prepared)}),
             "linker modified the sealed film preparation")
        if _theta(target):
            need(members.sha(player.with_suffix(".export") / "film.nwp") == receipt["files"]["film.nwp"],
                 "linked Theta package differs from sealed preparation")
        write_new(local, "link-facts.json", encode(release_inputs.configuration(build)))
        cmake=Path(release_inputs.cache_entries(build)["CMAKE_COMMAND"][1])
        write_new(local,"link-cmake.sha256",members.sha(cmake).encode("ascii"))
    else:
        raise ValueError("unknown owned film stage")


def _retain_film_profile(out, profile, player):
    exported = player.with_suffix(".export")
    for source, name in ((player, "nodewerk-player.exe"), (exported / "film.nwp", "film.nwp"),
                         (exported / "composition.json", "composition.json")):
        write_new(out, profile["name"] + "/" + name, source.read_bytes())
    return {"role": FILM_ROLE, "extent": profile["extent"],
            "inbox_imports": pe_imports(player), "shared_build": "shared-film-build"}


def _owned_film_pipeline(repo, plan, target, out, work, dxc, owner, *, shared_preparation=None,
                         shared_helper_hash=None, expected_tools=None):
    from ci import runner_budget
    need((shared_preparation is None and shared_helper_hash is None) or
         (shared_preparation is not None and shared_helper_hash is not None and expected_tools is not None),
         "shared film helper requires authenticated file and tool identities")
    jobs = runner_budget.hosted_build_slots()
    helper_dir = work / "film-helper"
    helper_dir.mkdir()
    def command(stage, request):
        return [sys.executable, "-u", str(repo / "tools/ci/production_distribution.py"),
                "film-stage", "--stage", stage, "--request", str(request)]
    if shared_preparation is None:
        helper_request = helper_dir / "request.json"
        write_new(helper_dir, helper_request.name, encode({"plan": plan}))
        _owned_production_command(owner, owner.family(), "production/film-helper",
                                  command("helper", helper_request), repo, jobs, "build")
    else:
        _copy_prepared_helper(Path(shared_preparation), helper_dir, shared_helper_hash)
    helper = members.member(helper_dir, "nw_graph_cli.exe")
    requests = {}
    for profile in delivery_profiles(plan):
        local = work / profile["name"]
        local.mkdir()
        request = local / "request.json"
        write_new(local, request.name, encode({"plan": plan, "target": target["id"],
                    "profile": profile["name"], "source_root": str(out), "dxc": str(dxc)}))
        requests[profile["name"]] = request

    def task(stage, profile):
        label = "production/film-" + profile + "/" + stage
        def invoke(slots, family):
            _owned_production_command(owner, family, label, command(stage, requests[profile]),
                                      repo, slots, "build", env=shared)
        return label, "production-film", invoke

    names = [p["name"] for p in delivery_profiles(plan)]
    def run(*tasks):
        runner_budget.run_independent_owned(tasks, owner=owner, max_workers=2, total=jobs).require_success()
    if shared_preparation is not None:
        from nw03_compiler import _verified_nw02_executable
        verified_context = _verified_nw02_executable(helper, helper_dir, expected_hash=shared_helper_hash)
    else:
        verified_context = nullcontext((helper, members.sha(helper)))
    with verified_context as (verified, helper_hash):
        shared = {"NW_CI_SHARED_DIGEST_HELPER": str(verified),
                  "NW_CI_SHARED_DIGEST_SHA256": helper_hash,
                  "NW_CI_SHARED_DIGEST_SOURCE": plan["source"]}
        # Pipeline the sole mutable cache writer with the sole mutable link-tree
        # writer. No concurrent cache or CMake writers and no repeated packaging.
        run(task("prepare", names[0]))
        for current, following in zip(names, names[1:]):
            run(task("link", current), task("prepare", following))
        run(task("link", names[-1]))

    profiles, build_facts = {}, None
    for profile in delivery_profiles(plan):
        local = work / profile["name"]
        facts = object_json(members.member(local, "link-facts.json").read_bytes())
        if expected_tools is not None:
            observed={**facts["tools"],"CMAKE_COMMAND":members.member(local,"link-cmake.sha256").read_text(encoding="ascii")}
            need(same(observed,expected_tools),"actual film link tools differ from authenticated preparation")
        need(build_facts is None or same(facts, build_facts), "shared film build changed pinned configuration/tools")
        build_facts = facts
        profiles[profile["name"]] = _retain_film_profile(out, profile, local / "nodewerk-player.exe")
    return profiles, build_facts


def build_film(repo, plan, target, out, work, dxc, *, owner=None, profiles_to_build=None,
               shared_build=None, run_export=None, shared_preparation=None, shared_helper_hash=None, expected_tools=None):
    if owner:
        need(profiles_to_build is None and shared_build is None and run_export is None,
             "the owned shipping pipeline requires its complete profile and build scope")
        return _owned_film_pipeline(repo, plan, target, out, work, dxc, owner,
                                    shared_preparation=shared_preparation, shared_helper_hash=shared_helper_hash,
                                    expected_tools=expected_tools)
    need(not _theta(target), "Theta requires the owned three-profile builder")
    need(shared_preparation is None and shared_helper_hash is None, "shared helper requires the owned production pipeline")
    from ci import release_inputs
    run_export = subprocess.run if run_export is None else run_export
    read_film(target, out)  # Reject unclosed/missing editable sources before linking.
    build = work / "shared-film-build" if shared_build is None else shared_build
    profiles = {}
    build_facts = None
    for profile in delivery_profiles(plan) if profiles_to_build is None else profiles_to_build:
        player = work / profile["name"] / "nodewerk-player.exe"
        player.parent.mkdir()
        run_export([sys.executable, str(repo / "tools/nodewerkc.py"), "export",
                    str(film_source(target, out)), str(player), "--render-profile", profile["render_profile"],
                    "--dxc", str(dxc), "--film-build-dir", str(build)], cwd=repo, check=True)
        profiles[profile["name"]] = _retain_film_profile(out, profile, player)
        facts = release_inputs.configuration(build)
        need(build_facts is None or same(facts, build_facts), "shared film build changed pinned configuration/tools")
        build_facts = facts
    return profiles, build_facts


def guide(plan, target):
    native = target["kind"] == "native"
    launcher = "common/nodewerk-player.exe" if native else "nodewerk-player.exe"
    lines = ["# " + target["id"], "", "Run the matching executable on compatible Windows:", "",
             *(f"- {p['name']} ({p['extent'][0]} x {p['extent'][1]}): `{p['name']}/{launcher}`" for p in delivery_profiles(plan)), ""]
    if plan.get("role") == CANDIDATE_ROLE:
        lines += [f"Premerge candidate PR #{plan['pr']}; not an integration or main release verdict.", ""]
    if native:
        lines += ["Common is the default. Each resolution also has `fallback/nodewerk-player.exe` "
                  "and an optional `dxr/nodewerk-player.exe` requiring compatible ray-query hardware. "
                  "The independent DXR rebuild is retained under `evidence/`.", ""]
    lines += ["The original editable inputs are in `source/`; native projected graphs accompany their resolution. "
              "All runtime media is embedded. `SHA256.txt` lists delivered file hashes; `receipt.json` "
              "binds the source, run, attempt, tools and offline verification scope.", "",
              f"Source: `{plan['source']}`. Run: `{plan['run']}`, attempt `{plan['attempt']}`.", "", SCOPE, ""]
    return "\n".join(lines).encode()


def build(plan, identifier, out, dxc, repo=ROOT, *, owned=False,
          shared=None, shared_digest=None):
    _validate_distribution(plan, repo)
    need(os.name == "nt", "production executables require the pinned Windows builder")
    need((shared is None) == (shared_digest is None),
         "shared production preparation path and digest must be supplied together")
    need(plan["role"] == QUALIFICATION_ROLE or not (owned or plan["role"] == CANDIDATE_ROLE) or shared is not None,
         "hosted production requires its authenticated shared preparation")
    if shared is not None:
        need(owned, "shared production preparation requires the owned hosted builder")
        receipt = authenticate_preparation(plan, shared, shared_digest, repo)
        shared = Path(shared).absolute()
    target = selected(plan, identifier)
    out, dxc = Path(out).absolute(), Path(dxc).resolve(strict=True)
    need(not out.exists() and not out.is_symlink() and dxc.is_file(), "new production output and pinned DXC required")
    if shared is not None:
        local_tools=consumer_preparation_tools(repo,dxc,shared,receipt)
    out.mkdir(parents=True)
    ordinary_root(out)
    stage_sources(repo, target, out)
    builder = build_native if target["kind"] == "native" else build_film
    if owned:
        from ci.runner_budget import OwnedBuilds
        need(os.environ.get("GITHUB_ACTIONS") == "true", "owned production requires hosted CI")
        # Containment budgets, not performance targets; the 45-minute job is
        # only a backstop. Never remove possibly still-owned scratch on failure.
        owner = OwnedBuilds(2400, 180, 1200, 20)
        work = owned_scratch_root(tempfile.mkdtemp(prefix="production-distribution-"))
        try:
            options = {"owner": owner}
            if target["kind"] == "native":
                options.update(shared=shared, shared_digest=shared_digest, admitted=(receipt, local_tools))
            elif shared is not None:
                from ci import release_inputs
                options.update(shared_preparation=shared, shared_helper_hash=receipt["files"][release_inputs.SHARED_DIGEST],
                               expected_tools=preparation_tool_digests(shared, receipt))
            profiles, build_facts = builder(repo, plan, target, out, work, dxc, **options)
        except BaseException:
            print(f"Production build failed; quarantined scratch: {work}", flush=True)
            raise
        else:
            shutil.rmtree(work)
    else:
        with tempfile.TemporaryDirectory(prefix="production-distribution-") as temporary:
            profiles, build_facts = builder(repo, plan, target, out, owned_scratch_root(temporary), dxc)
    write_new(out, "README.md", guide(plan, target))
    files = inventory(out)
    checksums = "".join(value + "  " + name + "\n" for name, value in files.items()).encode()
    write_new(out, "SHA256.txt", checksums)
    receipt = {"version": 1, "role": plan["role"], "state": "unqualified-build-input", "scope": SCOPE,
        "plan": plan["id"], **{k: plan[k] for k in ("source", "tree", "repository", "run", "attempt")},
        **{k: plan[k] for k in ("pr", "source_ref") if k in plan},
        "target": target, "toolchain": plan["toolchain"], "build_facts": build_facts,
        "profiles": profiles, "files": inventory(out)}
    write_new(out, RECEIPT, encode(receipt))
    return receipt


def _reassemble_native(graph, audio, actual, temporary, *, reconstruction_mode="native"):
    """Independently lower the complete typed program around validated DXIL.

    No executable, HLSL, compiler report or command stream from the artifact is
    executed. The source compiler supplies every expected descriptor, command,
    History byte, scene, shader-source fingerprint and score. Existing DXIL is
    an opaque input to reassembly; this is not a GPU compilation/visual proof.
    """
    import nw03_compiler as compiler
    import nw05_export as exporter
    import nw13_history as history
    import nwp_package as nwp
    import nw17_reconstruction as reconstruction
    document, spec = reconstruction.prepare(compiler.load_graph(graph), reconstruction_mode)
    optimized = exporter.optimizer.optimize_graph(document)
    report = None
    version = pinned_dxc_version(actual.capability)
    used = []
    def retain_shader(shader, destination, **_):
        candidates = [s for s in actual.shaders if s.entry_point == shader.entry_point and s.target == shader.target]
        need(len(candidates) == 1, "native shader role is missing or ambiguous")
        item = candidates[0]
        need((item.family, item.thread_group_x, item.thread_group_y, item.thread_group_z) ==
             (shader.family, *shader.thread_group), "native shader descriptor disagrees with source")
        validation = compiler.validate_dxil_container(item.blob, allow_test_container=False, reject_debug_reflection=True)
        need(not validation.get("is_test_container"), "test DXIL in production package")
        used.append(item.shader_id)
        Path(destination).write_bytes(item.blob)
        return {"blob": item.blob, "validation": validation, "measured_dxc_version": version,
                "dxc_executable": "retained-validated-dxil", "hlsl_sha256": shader.hlsl_sha256,
                "is_test_container": False}
    with ExitStack() as stack:
        # Scoped to this serial verifier invocation; no producer code or
        # arbitrary plug-in is accepted as the compiler callback.
        stack.enter_context(patch.object(compiler, "resolve_dxc", return_value="retained-validated-dxil"))
        stack.enter_context(patch.object(compiler, "query_dxc_version", return_value=version))
        stack.enter_context(patch.object(compiler, "compile_generated_shader", side_effect=retain_shader))
        if history.read_feedback(document) is not None:
            expected, _ = history.build_stateful_package(document, optimized=optimized, allow_test_payloads=False,
                frames_in_flight=2, packaged_checkpoint_ticks=(), dxc_executable="retained-validated-dxil",
                optimization="O2", allow_unpinned_dxc=False, cache_dir=None)
        else:
            _, expected, report = exporter._compile_profile_package(optimized, temporary / "reopened.nwp",
                profile_id=nwp.COMMON_PROFILE_ID, requirements_digest=nwp.COMMON_REQUIREMENTS_DIGEST,
                generation_modes=exporter._generation_mode_map(optimized, exporter.ExportSettings(byte_ceiling=None)),
                dxc_executable="retained-validated-dxil", optimization="O2", cache_dir=None,
                allow_unpinned_dxc=False, allow_test_payloads=False, film_reconstruction=spec is not None)
        if spec is not None:
            need(report is not None, "optional reconstruction requires an ordinary stateless film")
            expected, _ = reconstruction.attach(expected, document, spec,
                dxc_executable="retained-validated-dxil", optimization="O2",
                allow_unpinned_dxc=False, allow_test_payloads=False)
    need(sorted(used) == sorted(s.shader_id for s in actual.shaders), "native shader inventory differs from source")
    expected = replace(expected, audio_song=audio, flags=expected.flags | nwp.AUDIO_EXTENSION_FLAG)
    need(nwp.encode_package(expected) == nwp.encode_package(actual),
         "native program/resources/History/shader-source identity differ from independent lowering")
    return report


def verify_native(repo, plan, target, root, profile, row, work, *, expected_arms=NATIVE_ARMS):
    import nwp_package as nwp
    import nw13_film
    import nw03_compiler as compiler
    import nw13_artifact_measure as measurement
    from nw11_production_binding import embedded_payloads
    graph, audio, projection = project_native(repo, plan, target, profile, work)
    need(isinstance(row, dict) and set(row) == {"projection", "arms"}, "malformed native profile role")
    need(same(row["projection"], projection), "native projection/source evidence differs")
    need(members.member(root, profile["name"] + "/projected.nwgraph").read_bytes() == graph.read_bytes(),
         "projected native graph differs from independent source projection")
    arms = row["arms"]
    need(expected_arms in (NATIVE_ARMS, ("common",)), "unsupported native verification scope")
    need(isinstance(arms, dict) and set(arms) == set(expected_arms), "native verification arm inventory differs")
    for arm in expected_arms:
        value = arms[arm]
        need(isinstance(value, dict) and set(value) == {"directory", "independent_build", "content", "inbox_imports"}
             and isinstance(value["content"], dict) and isinstance(value["inbox_imports"], list),
             "malformed native arm evidence")
    if expected_arms == NATIVE_ARMS:
        assert_independent(arms)
    package_identity = None
    for arm in expected_arms:
        observed = arms[arm]
        prefix = ("evidence/" if arm == "dxr-b" else "") + profile["name"] + "/" + arm
        need(observed["directory"] == prefix and observed["independent_build"] == profile["name"] + "/" + arm,
             "native role path/build identity differs")
        directory = root / prefix
        image, package_raw, manifest_raw = (members.member(directory, name).read_bytes() for name in
            ("nodewerk-player.exe", "common.nwp", "link-manifest.json"))
        _, embedded, manifest_bytes = embedded_payloads(image)
        need((embedded, manifest_bytes) == (package_raw, manifest_raw), "native PE does not embed delivered package/manifest")
        manifest = object_json(manifest_raw)
        metadata = manifest.get("link_metadata")
        expected_memory = measurement.film_memory_budget(graph)
        need(isinstance(metadata, dict) and type(metadata.get("memory_budget_bytes")) is int
             and metadata["memory_budget_bytes"] == expected_memory,
             "native manifest memory ceiling differs from independently projected source")
        need(manifest["package_sha256"] == rs.sha(package_raw) and
             manifest["present_geometry"] == dict(zip(("width", "height"), profile["extent"])),
             "native manifest package or extent differs")
        unsigned = {k: v for k, v in manifest.items() if k != "manifest_sha256"}
        need(members.hash_value(manifest["manifest_sha256"]) == rs.sha(nwp.canonical_json_bytes(unsigned)),
             "native link manifest semantic identity differs")
        description = observed["content"]
        for key, raw in (("executable_sha256", image), ("package_sha256", package_raw),
                         ("manifest_file_sha256", manifest_raw), ("audio_song_sha256", audio)):
            need(members.hash_value(description[key]) == rs.sha(raw), "native build receipt identity differs: " + key)
        need(members.hash_value(description["manifest_sha256"]) == members.hash_value(manifest["manifest_sha256"]),
             "native semantic manifest receipt differs")
        need(same(observed["inbox_imports"], pe_imports(directory / "nodewerk-player.exe")), "native PE dependency evidence differs")
        model = nwp.decode_package(package_raw, allow_dev=False)
        need(model.audio_song == audio, "native score differs from independently compiled source")
        if package_identity is None:
            _reassemble_native(graph, audio, model, work)
            package_identity = package_raw
        need(package_raw == package_identity, "Common/Fallback/DXR command packages differ")
        lowering = manifest.get("film_lowering")
        if arm.startswith("dxr"):
            selected = native_selection(graph)
            need(isinstance(lowering, dict) and all(same(lowering.get(k), v) for k, v in selected.items()) and
                 lowering.get("revision") == plan["source"] and lowering.get("command_abi_profile") == nwp.COMMON_PROFILE_ID,
                 "DXR lowering capability/source provenance differs")
            raw = members.member(directory, "film_inline_ray.dxil").read_bytes()
            need(rs.sha(raw) == members.hash_value(lowering["inline_shader_sha256"]) and
                 image.count(raw) == 1, "DXR payload is not the exact embedded specialization")
            need(compiler.validate_dxil_container(raw, reject_debug_reflection=True,
                                                 qualified_shader_model="cs_6_5")["shader_model"] == "cs_6_5",
                 "DXR payload has wrong shader model")
            # Recreate the bounds/header from authored source while retaining
            # only the already-validated binary payload, never builder HLSL.
            def retain_inline(shader, destination, **_):
                Path(destination).write_bytes(raw)
            ray = work / (arm + "-ray")
            with patch.object(compiler, "compile_generated_shader", side_effect=retain_inline):
                expected = nw13_film.compile_inline_ray_payload(compiler.load_graph(graph), ray, "retained-validated-dxil")
            need(all(same(lowering.get(k), v) for k, v in expected.items()) and
                 members.member(directory, "nw13_inline_ray_payload.h").read_bytes() == (ray / "nw13_inline_ray_payload.h").read_bytes(),
                 "DXR source-derived bounds/header differ")
        else:
            need(not lowering, "Common/Fallback unexpectedly contains optional lowering")


def _verified_retained_fingerprints(parameters, initialization, roots):
    """Bind each independently lowered geometry record to its actual INIT."""
    import nw06_retained_layout as abi
    import nw06_retained_prototype as prototype
    import nw06_retained_surface_layout as surface
    import nwp_retained
    import nwp_retained_geometry_recipe as geometry
    import nwp_retained_v7

    typed = [p for p in parameters if p.type in (*geometry.wire.TYPES, prototype.TYPE)]
    recipes = {p.parameter_id: p for p in typed}
    need(len(recipes) == len(typed), "duplicate retained geometry parameter")
    expected = {}
    owners = {}
    compositions = {}
    versions = {abi.V6_TABLE_TYPE: 6, abi.V7_TABLE_TYPE: 7, abi.V8_TABLE_TYPE: 8, abi.V9_TABLE_TYPE: 9, abi.V10_TABLE_TYPE: 10, abi.V11_TABLE_TYPE: 11}
    for p in parameters:
        if p.type not in versions:
            continue
        owner, rows = nwp_retained.decode(p.value)
        need(nwp_retained.table_version(p.value) == versions[p.type],
             "grouped draw type/version differs")
        need(owner == p.parameter_id and owner not in owners, "foreign or duplicate grouped draw owner")
        owners[owner] = p.type
        if p.type in (abi.V8_TABLE_TYPE, abi.V9_TABLE_TYPE, abi.V10_TABLE_TYPE, abi.V11_TABLE_TYPE):
            import nwp_retained_v8
            shape = nwp_retained_v8.read_header(p.value, versions[p.type])
            compositions[owner] = shape
            for ordinal, directory in enumerate(shape.geometries):
                if directory[2] == 3:
                    continue  # RSH1 has its explicit composition recipe fingerprint.
                selected = tuple(row for row in rows if row.role == abi.AMBIENT_ROLE and row.reserved[0] == ordinal)
                need(selected and all((row.first_index, row.index_count, row.material, row.reserved[1]) ==
                     (directory[5], directory[6], directory[7], directory[8]) and
                     (row.vertex, row.index) == (selected[0].vertex, selected[0].index) for row in selected),
                     "retained composition live geometry range differs from its owner directory")
                expected[owner, 3, ordinal] = (shape.families[0], selected[0])
            continue
        if p.type == abi.V6_TABLE_TYPE:
            for ordinal, row in enumerate(rows[-8:-6]):
                need(row.role == abi.AMBIENT_ROLE and row.reserved[0] == ordinal,
                     "RDL6 ambient geometry role differs")
                expected[owner, 3, ordinal] = (abi.V6_INIT, row)
            need(all((owner, 3, ordinal) in expected for ordinal in (0, 1)), "missing RDL6 geometry rows")
            continue
        header = nwp_retained_v7.read_header(p.value)
        triangle_counts = header[20:24]
        ambient = 6*header[7].bit_count()*header[24].bit_count()
        for ordinal in range(4):
            key = (owner, 3 if ordinal < 2 else 4, ordinal)
            if ordinal < 2:
                selected = rows[ambient+ordinal:ambient+ordinal+1]
                role = abi.AMBIENT_ROLE
            else:
                role = surface.OPAQUE_ROLE if ordinal == 2 else surface.ADDITIVE_ROLE
                selected = tuple(row for row in rows if row.role == role and row.reserved[0] == ordinal)
            need(selected and all(row.role == role and row.reserved[0] == ordinal and
                 row.first_index == 3*sum(triangle_counts[:ordinal]) and row.index_count == 3*triangle_counts[ordinal] and
                 (row.vertex, row.index) == (selected[0].vertex, selected[0].index) for row in selected),
                 "RDL7 retained group or prototype range differs")
            expected[key] = (abi.V7_INIT, selected[0])

    if not recipes:
        need(not expected, "missing static group or prototype recipes")
        return [], []

    roots_by_id = {root.root_signature_id: root for root in roots}
    pipeline_ops = [op for op in initialization if op.opcode == "init.create_pipeline"]
    pipelines = {op.operands[0].value: op.operands[1].value for op in pipeline_ops}
    created_roots = [op.operands[0].value for op in initialization if op.opcode == "init.create_root_signature"]
    need(len(roots_by_id) == len(roots) and len(created_roots) == len(set(created_roots)) and
         len(pipelines) == len(pipeline_ops), "duplicate retained root or pipeline identity")
    groups, prototypes = [], []
    group_versions = {}
    found = set()
    views = []
    current_root = current_recipe = None

    for op in initialization:
        if op.opcode == "init.set_root_signature":
            current_root = op.operands[0].value
            current_recipe = None
            views = []
        elif op.opcode == "init.set_descriptor_table":
            index, _, rid = (a.value for a in op.operands)
            views.append((index, rid))
            if rid in recipes:
                need(current_root in roots_by_id and current_recipe is None,
                     "recipe root or binding is not unique")
                current_recipe = rid
        elif op.opcode == "init.dispatch" and current_recipe is not None:
            need(current_recipe not in found, "recipe has more than one dispatch")
            p = recipes[current_recipe]
            root = roots_by_id[current_root]
            shader_id = op.operands[3].value
            is_prototype = p.type == prototype.TYPE
            if is_prototype:
                packet = nwp_retained_v7.read_prototype(p).packet
                role, ordinal, owner = 4, packet.ordinal, packet.owner
            else:
                need(len(p.value) >= geometry.wire.HEADER.size, "truncated geometry recipe header")
                role, ordinal, owner = struct.unpack_from("<3I", p.value, 8)
                need(p.type != geometry.wire.DEFORMED_TYPE or owners.get(owner) in (abi.V6_TABLE_TYPE, abi.V8_TABLE_TYPE, abi.V9_TABLE_TYPE, abi.V10_TABLE_TYPE, abi.V11_TABLE_TYPE),
                     "deformed geometry requires an RDL6, RDL8, RDL9 or RDL10 owner")
            if is_prototype or role == 3 or owner in owners or root.family in (abi.V6_INIT, abi.V7_INIT, abi.V8_INIT, abi.V9_INIT, abi.V10_INIT):
                if is_prototype:
                    count = packet.triangles
                    label = "retained_prototype"
                    dispatch = [1, 1, 1]
                else:
                    composition = compositions.get(owner)
                    context = (geometry.CompositionOwner(owner, composition.header[5]) if composition is not None else None)
                    group = geometry.decode(p, static_group=True, composition_owner=context)
                    if composition is None:
                        need(group_versions.setdefault(owner, p.type) == p.type, "mixed static recipe versions")
                    else:
                        directory = composition.geometries[ordinal]
                        need((group.resource, 2 if group.deformed else 1, len(group.tables["Primitive"]),
                             len(group.tables["Placement"])) == (directory[1], directory[2], directory[9], directory[10]),
                             "retained composition geometry packet type/resource/count differs")
                    count = len(group.tables["TriangleFace"])
                    label = "geometry_recipe"
                    dispatch = [(3*count+63)//64, 1, 1]
                key = (owner, role, ordinal)
                need(key in expected, "static group or prototype owner, role or ordinal differs")
                family, row = expected.pop(key)
                need(root.family == family and pipelines.get(shader_id) == current_root and
                     row.index_count == 3*count and
                     views == [(0,row.vertex), (1,row.index), (2,owner), (3,current_recipe)] and
                     [a.value for a in op.operands[:3]] == dispatch and
                     [(b.name,b.usage,b.slot,b.space,b.root_parameter) for b in root.bindings] == [
                         ("vertices","uav",0,0,0), ("indices","uav",1,0,1),
                         ("draw_table","srv",8 if family in (abi.V8_INIT, abi.V9_INIT, abi.V10_INIT) else 1,0,2),
                         (label,"srv",0,0,3)], "static group or prototype range, root or pipeline differs")
            row = {
                "owner_table_id": owner, "ordinal": ordinal, "resource_id": p.parameter_id,
                "recipe_sha256": rs.sha(p.value), "shader_id": shader_id,
                "root_id": root.root_signature_id, "root_sha256": rs.sha(root.blob),
                "root_bindings": [[b.name, b.usage, b.slot, b.space, b.root_parameter] for b in root.bindings],
            }
            if is_prototype:
                prototypes.append(row)
            else:
                groups.append({**row, "role": role})
            found.add(current_recipe)
            # A dispatch does not clear the root's effective recipe bindings.
            # Keep them until a new root selection to reject a bare duplicate.
    need(not expected and found == recipes.keys(),
         "recipe dispatch inventory differs from independently lowered source")
    return (sorted(groups, key=lambda e: (e["owner_table_id"], e["role"], e["ordinal"], e["resource_id"])),
            sorted(prototypes, key=lambda e: (e["owner_table_id"], e["ordinal"], e["resource_id"])))


def _verified_retained_fingerprint(parameters, initialization, roots):
    entries, _ = _verified_retained_fingerprints(parameters, initialization, roots)
    return entries


def _verified_composition_fingerprints(parameters):
    """Independently validate source-derived composition table identities."""
    import nw06_retained_layout as abi
    import nwp_retained_v8
    entries, owners = [], set()
    for p in parameters:
        if p.type not in (abi.V8_TABLE_TYPE, abi.V9_TABLE_TYPE, abi.V10_TABLE_TYPE, abi.V11_TABLE_TYPE):
            continue
        shape = nwp_retained_v8.read_header(p.value,{abi.V8_TABLE_TYPE:8,abi.V9_TABLE_TYPE:9,abi.V10_TABLE_TYPE:10,abi.V11_TABLE_TYPE:11}[p.type])
        owner = shape.header[3]
        need(owner == p.parameter_id and owner not in owners and
             (p.name, p.phase, p.component_count*4, p.timeline_start_frame, p.timeline_end_frame,
              p.timeline_step, p.timeline_interpolation) ==
             (f"nw.buffer.init.{owner}", "initialization", len(p.value), 0, 0, 0, "none"),
             "retained composition parameter owner or shape differs")
        owners.add(owner)
        entry={"owner_table_id":owner,"table_sha256":rs.sha(p.value)}
        if shape.version>=10:
            recipes=[]
            expected={(5 if row[2]==3 else 3,i) for i,row in enumerate(shape.geometries) if row[2]==3}
            expected|={(6,i) for i,row in enumerate(shape.images) if row[6]==2}
            seen=set()
            for recipe in parameters:
                if recipe.type not in (nwp_retained_v8.shell.TYPE,nwp_retained_v8.dots.TYPE):continue
                decoded=nwp_retained_v8.read_recipe(recipe)
                if decoded.owner!=owner:continue
                key=(decoded.role,decoded.ordinal)
                need(key in expected and key not in seen,'RDL10 source recipe fingerprint owner set differs')
                seen.add(key)
                recipes.append(dict(resource_id=recipe.parameter_id,type=recipe.type,owner_table_id=decoded.owner,
                                    ordinal=decoded.ordinal,recipe_sha256=rs.sha(recipe.value)))
            need(seen==expected,'RDL10 source recipe fingerprint is incomplete')
            entry['recipes']=sorted(recipes,key=lambda row:row['resource_id'])
        if shape.version == 11:
            from nw06_retained_composition_layout import frame_computes
            spatial = nwp_retained_v8.spatial
            candidates = [parameter for parameter in parameters
                          if parameter.type == spatial.TYPE and parameter.parameter_id == shape.header[30]]
            need(len(candidates) == 1, 'RDLB exact spatial post fingerprint parameter')
            parameter = candidates[0]
            bank = spatial.decode(parameter.value)
            need((bank.resource,bank.owner,bank.storage,bank.active) ==
                 (shape.header[30],owner,shape.aperture.storage,shape.aperture.viewport[2:]),
                 'RDLB spatial post fingerprint association')
            entry['spatial_post'] = dict(resource_id=bank.resource,owner_table_id=owner,
                bank_sha256=rs.sha(parameter.value),storage=list(bank.storage),active=list(bank.active),
                control=dict(vars(bank.control)),frame_budget=bank.frame_budget(),stages=[list(bank.stage_fields(i)) for i in range(len(bank.stages))],
                ordered_roles=[[spec.id,spec.root,spec.entry,list(spec.resources)] for spec in
                               frame_computes(10,shape.aperture.present,bank)])
        entries.append(entry)
    return sorted(entries, key=lambda row: row["owner_table_id"])



def _verified_procedural_compositions(parameters):
    import nwp_retained_v12
    import nw06_retained_layout as abi

    by_id={p.parameter_id:p for p in parameters}
    entries=[]
    for p in parameters:
        if p.type!=abi.V12_TABLE_TYPE:
            continue
        shape=nwp_retained_v12.read_header(p.value)
        need(p.parameter_id==shape.header[3] and p.name==f"nw.buffer.init.{p.parameter_id}"
             and p.phase=="initialization" and 4*p.component_count==len(p.value),
             "RDL12 table source fingerprint association differs")
        entries.append(dict(owner_table_id=p.parameter_id,table_sha256=rs.sha(p.value),
                            recipes=nwp_retained_v12.fingerprint_recipes(shape,by_id)))
    return sorted(entries,key=lambda r:r["owner_table_id"])

def _validate_typed_peer(role, proof):
    import math
    from raster_subdivision_verify import HEX64
    hex64 = lambda value: type(value) is str and HEX64.fullmatch(value) is not None
    uint = lambda value: type(value) is int and value >= 0
    seconds = lambda value: type(value) in (int,float) and math.isfinite(value) and value >= 0
    point, sampled = role == POINT_SHADOW_PROGRAMS, role == RETAINED_SAMPLING_PROGRAMS
    fields = {"extent","source","records","metrics","seconds"} if sampled else {
        "format","version","extent","source_digest","programs","metrics"}
    if point:
        fields |= {"primary_compiles","primary_comparisons"}
    need(type(proof) is dict and set(proof) == fields
         and type(proof["extent"]) is list and len(proof["extent"]) == 2
         and all(uint(value) and value > 0 for value in proof["extent"])
         and type(proof["source" if sampled else "source_digest"]) is str
         and re.fullmatch(r"sha256:v1:[0-9a-f]{64}",proof["source" if sampled else "source_digest"]),
         "invalid typed peer replay schema or source")
    if not sampled:
        name = "point-shadow" if point else "quad-fracture"
        need(proof["format"] == f"nodewerk.{name}-program-replay" and type(proof["version"]) is int
             and proof["version"] == 1, "invalid typed peer replay version")
    rows = proof["records" if sampled else "programs"]
    hashes = {"hlsl_sha256","windows_dxil_sha256","linux_dxil_sha256","canonical_ir_sha256"}
    keys = {"slot","entry"} | hashes
    keys |= ({"local_slot","root","family","target","group","table","occurrences","expected_program"} if sampled else
             {"binding","expected_program"} if point else {"binding"})
    need(type(rows) is list and bool(rows), "missing typed peer slots")
    for row in rows:
        need(type(row) is dict and set(row) == keys and uint(row["slot"]) and row["slot"] > 0
             and all(hex64(row[key]) for key in hashes) and type(row["entry"]) is str and row["entry"]
             and ("expected_program" not in row or uint(row["expected_program"])), "invalid typed peer slot")
        if sampled:
            need(all(uint(row[key]) and row[key] > 0 for key in ("local_slot","root","table"))
                 and all(type(row[key]) is str and row[key] for key in ("family","target"))
                 and type(row["group"]) is list and len(row["group"]) == 3 and all(uint(x) for x in row["group"])
                 and type(row["occurrences"]) is list and row["occurrences"]
                 and all(type(pair) is list and len(pair) == 2 and uint(pair[0]) and hex64(pair[1])
                         for pair in row["occurrences"]), "invalid typed retained slot binding")
        elif point and row["entry"] == "FilmCompose":
            need(row["binding"] is None, "invalid typed compositor binding")
        else:
            binding = row["binding"]
            tag = "policy_digest" if point else "recipe_sha256"
            binding_keys = {"cue","begin","end","local_start","scene_resource","child_digest","root",tag}
            need(type(binding) is dict and binding_keys <= binding.keys() <= binding_keys | ({"features"} if point else set())
                 and all(uint(binding[key]) for key in ("cue","begin","end","local_start","scene_resource"))
                 and binding["begin"] < binding["end"] and binding["scene_resource"] == 16+binding["cue"]
                 and type(binding["root"]) is str and binding["root"]
                 and hex64(binding["child_digest"])
                 and (hex64(binding[tag]) or (point and binding[tag] is None and "features" in binding)),
                 "invalid typed cue replay binding")
            if "features" in binding:
                features = binding["features"]
                need(type(features) is list and bool(features) and all(type(feature) is list and len(feature) == 3
                     and type(feature[0]) is str and feature[0] and uint(feature[1]) and feature[1] > 0
                     and hex64(feature[2]) for feature in features)
                     and len({(feature[0],feature[1]) for feature in features}) == len(features),
                     "invalid typed authored feature receipt")
    need(len({row["slot"] for row in rows}) == len(rows), "duplicate typed peer slot")
    metrics = proof["metrics"]
    counts = {"distinct_compiles","matched_slots","peak_single_tool_rss_kib"}
    permits = counts | {"wall_seconds_since_first_replay"}
    need(type(metrics) is dict and set(metrics) in
         (permits, permits | {"reused_slots","reused_compile_keys"})
         and all(uint(metrics[key]) for key in metrics if key != "wall_seconds_since_first_replay")
         and (metrics["wall_seconds_since_first_replay"] is None or seconds(metrics["wall_seconds_since_first_replay"]))
         and metrics["matched_slots"] == len(rows) and metrics["distinct_compiles"] <= len(rows),
         "invalid typed peer replay metrics")
    if point:
        need(uint(proof["primary_compiles"]) and uint(proof["primary_comparisons"])
             and proof["primary_compiles"] <= proof["primary_comparisons"] ==
                 sum(row["entry"] == "CSMain" for row in rows), "invalid typed primary replay counts")
    if sampled:
        need(seconds(proof["seconds"]), "invalid typed retained replay duration")
    return rows


def _source_typed_peer_slots(document, film, model, lowered, extent):
    """Derive demand purely from authenticated source and validated package structure."""
    from point_shadow_shader_verify import source_demands as point_demands
    from quad_fracture_shader_verify import source_demands as fracture_demands
    from retained_sampling_shader_verify import demands as sampled_demands
    frame,shaders = lowered[3],lowered[5]
    point, compositor = point_demands(film,frame,shaders)
    return {
        POINT_SHADOW_PROGRAMS:({(row.slot,row.entry) for row in point} | {(compositor,"FilmCompose")}) if point else set(),
        QUAD_FRACTURE_PROGRAMS:{(row.slot,row.entry) for row in fracture_demands(film,frame,shaders)},
        RETAINED_SAMPLING_PROGRAMS:{(row.shader_id,code.entry_point)
            for _,_,_,code,row in sampled_demands(document,film,model,lowered,extent)}}


def _match_typed_peer_slots(roles, model, extent, *, demanded, source_digest, source_shaders):
    from raster_subdivision_verify import ROLE as STENCIL
    from raster_mesh_topology_verify import ROLE as TOPOLOGY
    typed = {STENCIL, TOPOLOGY}
    if not (roles.keys() & typed):
        return
    peers = {role:_validate_typed_peer(role,proof) for role,proof in roles.items() if role not in typed}
    need(set(peers) == {role for role,slots in demanded.items() if slots},
         "typed peer proof roles differ from independent source demand")
    for role,rows in peers.items():
        proof = roles[role]
        need(proof["extent"] == list(extent) and
             {(row["slot"],row["entry"]) for row in rows} == demanded[role] and
             proof.get("source_digest",proof.get("source")) == source_digest,
             "typed peer source, extent or slot roster differs")
        need(all(0 < row["slot"] <= len(model.shaders) and
             model.shaders[row["slot"]-1].entry_point == row["entry"] and
             rs.sha(model.shaders[row["slot"]-1].blob) == row["windows_dxil_sha256"] and
             source_shaders[row["slot"]-1].hlsl_sha256 == row["hlsl_sha256"]
             for row in rows), "typed peer proof differs from sealed actual slots")


def program_replay_roles(proof):
    """Normalize legacy receipts and the closed, versioned multi-role extension."""
    from raster_subdivision_verify import FORMAT as STENCIL_FORMAT, ROLE as STENCIL, validate_receipt
    from raster_mesh_topology_verify import FORMAT as TOPOLOGY_FORMAT, ROLE as TOPOLOGY, validate_receipt as validate_topology
    legacy = {POINT_SHADOW_PROGRAMS, QUAD_FRACTURE_PROGRAMS, RETAINED_SAMPLING_PROGRAMS}
    if proof is None:
        return {}
    need(type(proof) is dict and bool(proof), "empty or invalid program replay proof")
    if proof.get("format") == "nodewerk.linked-program-replays":
        need(set(proof) == {"format","version","roles"} and type(proof["version"]) is int
             and type(proof["roles"]) is dict, "unknown typed replay envelope")
        by_role = proof["roles"]
        version = proof["version"]
        need((version == 1 and STENCIL in by_role and by_role.keys() <= legacy | {STENCIL}) or
             (version == 2 and TOPOLOGY in by_role and by_role.keys() <= legacy | {STENCIL,TOPOLOGY}),
             "unknown typed replay envelope")
        if STENCIL in by_role:
            validate_receipt(by_role[STENCIL],mode="linked")
        if TOPOLOGY in by_role:
            validate_topology(by_role[TOPOLOGY],mode="linked")
        for role in by_role.keys() - {STENCIL,TOPOLOGY}:
            _validate_typed_peer(role,by_role[role])
        return by_role
    need(not proof.keys() & {STENCIL,TOPOLOGY} and proof.get("format") not in {STENCIL_FORMAT,TOPOLOGY_FORMAT},
         "unversioned raster replay result")
    if proof.get("format") == "nodewerk.point-shadow-program-replay":
        return {POINT_SHADOW_PROGRAMS: proof}
    if proof.keys() <= legacy and all(type(value) is dict and value for value in proof.values()):
        return proof
    if set(proof) == {"extent","source","records","metrics","seconds"}:
        return {RETAINED_SAMPLING_PROGRAMS: proof}
    raise ValueError("unrecognized historical program replay proof")


def verify_linked_programs(document, film, model, lowered, extent, *, archive, sampled_remaining, expires=None,
                           stencil_binding=None):
    from film_role_demand import SharedCommonReplay
    from point_shadow_shader_verify import verify_programs as verify_point_shadows
    from quad_fracture_shader_verify import verify_programs as verify_quad_fracture
    from retained_sampling_shader_verify import verify_programs as verify_retained_sampling
    from solid_surface_shader_verify import SolidSurfaceReplay

    point_options = {} if expires is None else {"expires": expires}
    # One lazily provisioned pinned Common replay per extent. A combined
    # source can activate both feature receipts without validating its same
    # scheduled native slot twice. Other profiles and retained families keep
    # their existing independent owners.
    with SolidSurfaceReplay(archive=archive, **point_options) as replay:
        shared = SharedCommonReplay(replay)
        point = verify_point_shadows(film, lowered[3], lowered[5], model, extent, archive=archive,
                                    shared=shared, **point_options)
        fracture = verify_quad_fracture(film, lowered[3], lowered[5], model, extent, archive=archive,
                                        expires=expires,shared=shared)
        from raster_subdivision_verify import ROLE as STENCIL, verify_programs as verify_stencils
        from raster_mesh_topology_verify import ROLE as TOPOLOGY, verify_programs as verify_topology
        import nw20_whole_film as whole
        typed_inputs = dict(resources=lowered[0], parameters=lowered[1], roots=whole.program_roots(lowered[4]),
            initialization=lowered[2], shaders=dict(enumerate(lowered[5],1)), extent=extent, mode="linked",
            binding=stencil_binding, tooling=replay, expires=expires)
        stencil = verify_stencils(model, **typed_inputs)
        topology = verify_topology(model, **typed_inputs)
    if expires is not None:
        sampled_remaining = min(sampled_remaining, expires - time.monotonic())
        need(sampled_remaining > 0, "film replay exceeded its verification deadline")
    sampled = verify_retained_sampling(document, film, model, lowered, extent, archive=archive,
                                       remaining=sampled_remaining)
    if stencil is not None or topology is not None:
        programs = {role:value for role,value in (
            (STENCIL,stencil), (TOPOLOGY,topology), (POINT_SHADOW_PROGRAMS,point),
            (QUAD_FRACTURE_PROGRAMS,fracture), (RETAINED_SAMPLING_PROGRAMS,sampled)) if value is not None}
        return {"format": "nodewerk.linked-program-replays", "version": 2 if topology is not None else 1, "roles": programs}
    if fracture is not None:
        return {QUAD_FRACTURE_PROGRAMS: fracture,
                **({POINT_SHADOW_PROGRAMS: point} if point is not None else {}),
                **({RETAINED_SAMPLING_PROGRAMS: sampled} if sampled is not None else {})}
    if point is not None and sampled is not None:
        return {POINT_SHADOW_PROGRAMS: point, RETAINED_SAMPLING_PROGRAMS: sampled}
    return point if point is not None else sampled


def _reopen_film_structure(target, root, profile, row):
    """Recheck the sealed package structure; this alone is not delivery verification."""
    import nw20_whole_film as whole
    import nwp_package as nwp
    from film_pe import embedded_package
    from cube_delivery import _render_facts
    document, film = read_film(target, root)
    directory = root / profile["name"]
    image = members.member(directory, "nodewerk-player.exe").read_bytes()
    raw = members.member(directory, "film.nwp").read_bytes()
    report = object_json(members.member(directory, "composition.json").read_bytes())
    need(embedded_package(image) == raw, "whole-film PE does not embed the delivered package")
    model = nwp.decode_package(raw, allow_dev=False)
    extent = tuple(profile["extent"])
    atlas = whole.overlay_atlas(film, extent)
    resources, params, init, frame, signature, shaders, maximum = whole.lower_program(document, film, atlas, extent)
    need((list(model.resources), list(model.parameters), list(model.initialization), list(model.frame),
          list(model.root_signatures), model.audio_song) ==
         (resources, params, init, frame, whole.program_roots(signature), film.score),
         "whole-film source/score/resources/commands differ from independent lowering")
    # Preserve the existing exact Cube UHD specialization when its source
    # matches the qualified fingerprint. It changes HLSL, not authored input.
    version = pinned_dxc_version(model.capability)
    import nw03_compiler as compiler
    fingerprint = {"graph": document.semantic_identity().digest, "dxil": version, "optimization": "O2",
                   "scenes": [c.sources for c in film.clips],
                   "shaders": [(s.hlsl_sha256, s.entry_point, s.target) for s in shaders],
                   "overlay_sha256": rs.sha(atlas), "score_sha256": rs.sha(film.score)}
    recipe_entries, prototype_entries = _verified_retained_fingerprints(params, init, whole.program_roots(signature))
    if recipe_entries:
        fingerprint["retained_geometry_recipes_v1"] = recipe_entries
    if prototype_entries:
        fingerprint["retained_prototypes_v1"] = prototype_entries
    composition_entries = _verified_composition_fingerprints(params)
    if composition_entries:
        fingerprint["retained_composition_tables_v1"] = composition_entries
    procedural_entries = _verified_procedural_compositions(params)
    if procedural_entries:
        fingerprint["retained_procedural_compositions_v1"] = procedural_entries
    import nwp_raster_grouped as stencil_wire
    stencils = stencil_wire.stencil_fingerprints(params, whole.program_roots(signature), init)
    if stencils:
        fingerprint[stencil_wire.STENCIL_FINGERPRINT] = stencils
    import nwp_raster_mesh_topology as topology_wire
    topology = topology_wire.fingerprints(params, whole.program_roots(signature), init)
    if topology:
        fingerprint[topology_wire.FINGERPRINT] = topology
    if whole.uses_reference_lowering(document) and profile["render_profile"] == "2160p":
        import nw21_whole_uhd_promotion as promotion
        shaders, promoted = promotion.specialize(shaders, fingerprint, frame, resources, params)
        if promoted:
            fingerprint["shaders"] = [(s.hlsl_sha256, s.entry_point, s.target) for s in shaders]
            if version == promotion.REFERENCE_DXC:
                promotion.verify_compiled(model)
                need(rs.sha(raw) == promotion.PROMOTED_NWP, "qualified Cube UHD package differs")
    need(model.capability.compiler_fingerprint == "sha256:v1:" + rs.sha(nwp.canonical_json_bytes(fingerprint)),
         "whole-film shader-source fingerprint differs from independently lowered source")
    need(len(model.shaders) == len(shaders), "whole-film shader inventory differs")
    roots = whole.shader_root_ids(init)
    for index, (actual, expected) in enumerate(zip(model.shaders, shaders, strict=True), 1):
        need(actual == nwp.ShaderRecord(index, expected.entry_point, expected.target, actual.blob, roots[index],
                                       expected.family, *expected.thread_group), "whole-film shader descriptor differs")
    expected = {"format": "nwgraph.film-composition-export", "version": 1, "ok": True, "success": True,
        "delivery_state": "whole-film-executable", "native_assets_verified": True,
        "source": film_source(target, root).name, "semantic_digest": film.digest,
        "package_file": "film.nwp", "package_bytes": len(raw), "package_sha256": rs.sha(raw),
        "render_profile": profile["render_profile"], **_render_facts(model, extent),
        "clip_count": len(film.clips), "title_count": len(film.titles), "score_sha256": rs.sha(film.score),
        "score_end": film.score_end, "presentation_end": film.end, "silent_frames": film.end-film.score_end,
        "title_sha256": rs.sha(atlas), "native_packages": 1, "standalone_cue_builds": 0,
        "coda_title": film.credit, "shared_prepared_bytes": maximum,
        "executable_bytes": len(image), "executable_sha256": rs.sha(image),
        "clips": [dict(label=c.label, begin=c.start, end=c.end, local_begin=c.local_start, source_sha256=c.sources)
                  for c in film.clips]}
    need(all(k in report and same(v, report[k]) for k, v in expected.items()),
         "whole-film compiler report disagrees with independent source/package/PE")
    need(same(row, {"role": FILM_ROLE, "extent": profile["extent"], "shared_build": "shared-film-build",
                    "inbox_imports": pe_imports(directory / "nodewerk-player.exe")}), "whole-film delivery role differs")
    lowered = resources, params, init, frame, signature, shaders, maximum
    return document, film, model, extent, lowered, stencils, topology, raw, image, directory


def verify_film(target, root, profile, row, *, archive=None, sampled_remaining=900, expires=None,
                replay_authority=None, sealed_receipt=None):
    document,film,model,extent,lowered,stencils,topology,raw,image,directory = _reopen_film_structure(target,root,profile,row)
    frame,shaders = lowered[3],lowered[5]
    # Descriptors and a source fingerprint do not authenticate actual.blob.
    identity = None
    if stencils or topology:
        needed = {"repository","source","tree","run","attempt","target","profile","receipt_sha256","artifact"}
        need(type(replay_authority) is dict and replay_authority.keys() >= needed and
             replay_authority["target"] == target["id"] and replay_authority["profile"] == profile["name"] and
             re.fullmatch(r"[a-f0-9]{64}", replay_authority["receipt_sha256"]) is not None and
             members.sha(sealed_receipt if sealed_receipt is not None else members.member(root, RECEIPT)) == replay_authority["receipt_sha256"],
             "missing exact sealed raster artifact authority")
        from raster_subdivision_verify import artifact_identity
        artifact_identity(replay_authority["artifact"])
        identity = {**replay_authority, "graph_sha256": rs.sha(film_source(target,root).read_bytes()),
                    "package_sha256":rs.sha(raw), "pe_sha256":rs.sha(image),
                    "manifest_sha256":members.sha(members.member(directory, "composition.json"))}
        if expires is None:
            expires = time.monotonic() + sampled_remaining
    proof = verify_linked_programs(document, film, model, lowered, extent, archive=archive,
                                   sampled_remaining=sampled_remaining, expires=expires, stencil_binding=identity)
    from raster_subdivision_verify import ROLE as STENCIL, validate_receipt
    from raster_mesh_topology_verify import ROLE as TOPOLOGY, validate_receipt as validate_topology
    roles = program_replay_roles(proof)
    for role, expected, validator in ((STENCIL,stencils,validate_receipt), (TOPOLOGY,topology,validate_topology)):
        observed = roles.get(role)
        need(bool(expected) == (observed is not None), "missing or unexpected sealed " + role + " proof")
        if observed is not None:
            validator(observed, mode="linked", extent=extent, binding=identity)
    if stencils or topology:
        _match_typed_peer_slots(roles,model,extent,source_digest=film.digest,source_shaders=shaders,
                                demanded=_source_typed_peer_slots(document,film,model,lowered,extent))
    return proof


def verify_build_facts(facts, plan, repo, *, native=False):
    from ci import release_inputs
    need(isinstance(facts, dict) and set(facts) == {"effective", "tools"}
         and isinstance(facts["effective"], dict) and isinstance(facts["tools"], dict),
         "missing build configuration/tools")
    # Native templates are the same immutable ordinary release inputs used by
    # the verified digest helper. Their independent generated-player links
    # enable NW_GENERATED_PLAYER_AUDIO for the actual embedded score.
    audio = "OFF" if native else "ON"
    need(facts["effective"].get("NW_CI_FAST_BUILD", "OFF") == "OFF",
         "nonshipping fast template is not production evidence")
    need(all(facts["effective"].get(k) == v for k, v in {**release_inputs.EXPECTED, "NW_BUILD_AUDIO": audio}.items()),
         "build is not the pinned release configuration")
    keys = {"CMAKE_TOOLCHAIN_FILE", "CMAKE_CXX_COMPILER", "CMAKE_LINKER", "NW_DXC_EXECUTABLE", "CMAKE_MAKE_PROGRAM"}
    need(set(facts["tools"]) == keys and all(isinstance(v, str) and HEX64.fullmatch(v) for v in facts["tools"].values()),
         "missing/malformed actual tool binary identities")
    # Bind the CMake toolchain definition to the same committed source rather
    # than accepting an arbitrary file hashed by the builder.
    need(facts["tools"]["CMAKE_TOOLCHAIN_FILE"] ==
         rs.sha(git(repo, "show", plan["source"] + ":cmake/toolchains/msvc-x64.cmake")),
         "build toolchain file is not from the planned source")


def expected_files(plan, target, repo):
    names = {"README.md", "SHA256.txt", *("source/" + e["name"] for e in target["inputs"].values())}
    if target["kind"] == "native":
        if target["graph_authority"] == "derived-from-tracked-json":
            definition, _, _ = native_source(repo, plan, target)
            names.add("source/" + definition["graph"])
        for profile in delivery_profiles(plan):
            names.add(profile["name"] + "/projected.nwgraph")
            for arm in NATIVE_ARMS:
                prefix = ("evidence/" if arm == "dxr-b" else "") + profile["name"] + "/" + arm + "/"
                names.update(prefix + name for name in ("nodewerk-player.exe", "common.nwp", "link-manifest.json"))
                if arm.startswith("dxr"):
                    names.update(prefix + name for name in ("film_inline_ray.dxil", "nw13_inline_ray_payload.h"))
    else:
        names.update(profile["name"] + "/" + name for profile in delivery_profiles(plan)
                     for name in ("nodewerk-player.exe", "film.nwp", "composition.json"))
    return names


def _profile_authority(plan,target,profile,receipt_sha):
    auth = {key:plan[key] for key in ("repository","source","tree","run","attempt")}
    auth.update(plan=plan["id"], target=target["id"],profile=profile["name"],receipt_sha256=receipt_sha)
    if plan.get("role") == CANDIDATE_ROLE:
        auth.update(pr=plan["pr"], source_ref=plan["source_ref"])
    bound = producer_archive()
    if bound is not None:
        auth["artifact"] = bound
    return auth


def _profile_replay(repo, plan, target, root, profile, row, work, *, remaining=900, expires=None):
    if target["kind"] == "native":
        verify_native(repo, plan, target, root, profile, row, work)
        return None
    auth = _profile_authority(plan,target,profile,members.sha(root / RECEIPT))
    with _film_geometry(target):
        proof = verify_film(target, root, profile, row, sampled_remaining=remaining, expires=expires, replay_authority=auth)
    if _theta(target):
        require_tripod_replay(program_replay_roles(proof).get(RETAINED_SAMPLING_PROGRAMS), profile)
    return proof


def _verify_profile_worker(request, repo=ROOT, *, prepare=False):
    """A fresh Linux process owns one resolution's independent replay.

    Native reassembly patches compiler functions, and the DXC verifier uses
    pre-exec resource limits. Neither may run concurrently in Python threads.
    """
    need(sys.platform == "linux" and os.environ.get("GITHUB_ACTIONS") == "true",
         "parallel production verification requires hosted Linux")
    local = ordinary_root(request.parent)
    request_raw = members.member(local,request.name).read_bytes()
    row = object_json(request_raw)
    plan = row["plan"]
    require_owned_plan_scope(plan, film_repo=repo)
    need(row["artifact"] == producer_archive(), "verification child original archive authority differs")
    need(plan["id"] == digest({k: v for k, v in plan.items() if k != "id"})
         and git(repo, "rev-parse", "HEAD").decode().strip() == plan["source"]
         and git(repo, "rev-parse", "HEAD^{tree}").decode().strip() == plan["tree"],
         "verification child source/tree/attempt differs")
    root = ordinary_root(Path(row["root"]))
    receipt_path = members.member(root, RECEIPT)
    need(members.sha(receipt_path) == row["receipt"], "verification child receipt differs")
    receipt = object_json(receipt_path.read_bytes())
    target = selected(plan, row["target"])
    profile = next((p for p in delivery_profiles(plan) if p["name"] == row["profile"]), None)
    need(profile is not None and local.name == profile["name"]
         and same(receipt["target"], target) and receipt["plan"] == plan["id"]
         and all(receipt[k] == plan[k] for k in ("source", "tree", "repository", "run", "attempt")),
         "verification child profile/plan identity differs")
    from nw03_compiler import _verified_nw02_executable
    from solid_surface_shader_verify import shared_replay_archive
    from retained_sampling_shader_verify import account_sampled_replay, SAMPLED_ALLOWANCE
    helper = members.member(local, "nw_graph_cli")
    deadline = row["verify_work_end"]
    need(type(deadline) in (float, int) and math.isfinite(deadline) and
         time.monotonic() < deadline and os.getpgrp() == os.getpid(),
         "expired or unowned Linux verification child")
    if prepare:
        need(target["kind"] != "native", "native target has no film source demand")
        with _film_geometry(target):
            demand_options = {"candidate": True} if plan.get("role") == CANDIDATE_ROLE else {}
            prepared = _profile_stencil_demand(target,root,profile,_profile_authority(plan,target,profile,row["receipt"]),
                helper_scope=lambda:_verified_nw02_executable(helper,local,expected_hash=row["helper_sha256"]),
                **demand_options)
        need(time.monotonic() < deadline and members.sha(receipt_path) == row["receipt"],
             "expired or changed source demand evidence")
        seal_profile_stencil_demand(local,request_raw,prepared)
        return
    work = local / "proof"
    work.mkdir()
    accounts = [local.parent / p["name"] / "sampled-clock.json" for p in delivery_profiles(plan)]
    with _verified_nw02_executable(helper, local, expected_hash=row["helper_sha256"]), \
            shared_replay_archive(local.parent / "replay-dxc" / "official.tar.gz", owned_group=True), \
            account_sampled_replay(local / "sampled-clock.json", accounts):
        proof = _profile_replay(repo, plan, target, root, profile,
                                receipt["profiles"][profile["name"]], work,
                                remaining=min(SAMPLED_ALLOWANCE, max(0, deadline - time.monotonic())), expires=deadline)
    need(members.sha(receipt_path) == row["receipt"], "verification child changed receipt")
    write_new(local, "result.json", encode({"profile": profile["name"], "plan": plan["id"],
             "source": plan["source"], "run": plan["run"], "attempt": plan["attempt"],
             "receipt": row["receipt"], "proof": proof}))


def _parallel_profile_replays(repo, plan, target, root, scratch, receipt_sha):
    from ci import runner_budget
    from ci.linux_owned import Command, LinuxOwner
    from retained_sampling_shader_verify import check_sampled_usage, sampled_usage
    import nw03_compiler as compiler
    need(sys.platform == "linux" and os.environ.get("GITHUB_ACTIONS") == "true",
         "parallel production verification requires hosted Linux")
    # 900 aggregate sampled-replay seconds are retained, with a separate
    # allowance for the helper and other source/package checks. The job
    # timeout remains a backstop, not the command's containment mechanism.
    owner = LinuxOwner(1050, 20)
    slots = runner_budget.build_slots()
    ram = runner_budget.linux_available_memory()
    workers = runner_budget.production_verifier_workers(slots, ram, len(delivery_profiles(plan)))
    print(f"Production Linux verification: CPU={slots} available_RAM={ram} workers={workers}",
          flush=True)
    helper_root = scratch / "digest-helper"
    helper_root.mkdir()
    helper = helper_root / "nw_graph_cli"
    cxx = compiler._nw02_digest_compiler()
    need(cxx is not None, "independent Linux NW-02 compiler unavailable")
    owner.run([Command("production/verify-helper",
                       [cxx, "-std=c++20", "-O2", *map(str, compiler._nw02_digest_sources()),
                        "-o", str(helper)], helper_root,
                       runner_budget.child_environment(slots), 120)], workers=1)
    helper_hash = members.sha(members.member(helper_root, helper.name))
    (scratch / "replay-dxc").mkdir()
    tasks, preflight, demands = [], [], {}
    accounts = [scratch / p["name"] / "sampled-clock.json" for p in delivery_profiles(plan)]
    # At most 'workers' children run concurrently. Use the same conservative
    # per-child integer quota for every queued slot, never oversubscribe on
    # an odd total even if the shorter profile finishes first.
    allocated = max(1, slots // workers)
    for profile in delivery_profiles(plan):
        local = scratch / profile["name"]
        local.mkdir()
        private_helper = local / "nw_graph_cli"
        shutil.copyfile(helper, private_helper)
        private_helper.chmod(0o500)
        temp = local / "tmp"
        temp.mkdir()
        request = local / "request.json"
        request_raw = encode({"plan": plan, "target": target["id"],
            "profile": profile["name"], "root": str(root), "receipt": receipt_sha,
            "helper_sha256": helper_hash, "verify_work_end": owner.work_end, "artifact": producer_archive()})
        write_new(local,request.name,request_raw)
        env = runner_budget.child_environment(allocated)
        env.update(TMPDIR=str(temp), TMP=str(temp), TEMP=str(temp),
                   PYTHONDONTWRITEBYTECODE="1", PYTHONUNBUFFERED="1")
        bound = producer_archive()
        if bound is not None:
            env.update(PRODUCTION_INPUT_ARTIFACT_ID=bound["id"], PRODUCTION_INPUT_ARCHIVE_SHA256=bound["sha256"])

        if target["kind"] != "native":
            authority = _profile_authority(plan,target,profile,receipt_sha)
            def capture_demand(local=local, profile=profile, authority=authority, request_raw=request_raw):
                demands[profile["name"]] = receive_profile_stencil_demand(local,request_raw,authority,profile)
            preflight.append(Command("production/demand-" + profile["name"],
                [sys.executable,"-u",str(repo/"tools/ci/production_distribution.py"),
                 "prepare-profile-demand","--request",str(request)],repo,env,1050,capture_demand,owner.work_end))

        def finish(local=local, profile=profile):
            with members.member(local,"result.json").open("rb") as stream:
                raw = stream.read((4 << 20)+1)
            need(len(raw) <= 4 << 20,"oversize owned production verifier result")
            result = object_json(raw)
            identity = {"profile": profile["name"], "plan": plan["id"],
                        "source": plan["source"], "run": plan["run"], "attempt": plan["attempt"],
                        "receipt": receipt_sha}
            need(set(result) == {*identity, "proof"} and
                 all(result[k] == v for k, v in identity.items()),
                 "verification child result identity differs")
            proof = result["proof"]
            roles = program_replay_roles(proof)
            if target["kind"] != "native":
                prepared = demands[profile["name"]]
                if _theta(target):
                    need(prepared["demand"] is not None, "missing independent Theta demand")
                    require_tripod_replay(roles.get(RETAINED_SAMPLING_PROGRAMS), profile)
                if plan.get("role") == CANDIDATE_ROLE:
                    need(prepared["demand"] is not None
                         and all(prepared["demand"]["binding"].get(k) == v for k,v in prepared["authority"].items()),
                         "candidate source demand binding differs from the retired request")
                    join_profile_stencil_proof(prepared,proof,candidate=True)
                elif _theta(target):
                    join_profile_stencil_proof(prepared, proof, theta=True)
                else:
                    join_profile_stencil_proof(prepared,proof)
            sampled = roles.get(RETAINED_SAMPLING_PROGRAMS)
            clock = local / "sampled-clock.json"
            if sampled is None:
                need(not clock.exists(), "unexpected sampled replay clock")
            else:
                spent, active = sampled_usage([clock])
                need(clock.is_file() and not active and spent == sampled["seconds"],
                     "sampled replay result differs from the execution clock")
            return proof

        tasks.append(Command("production/verify-" + profile["name"],
            [sys.executable, "-u", str(repo / "tools/ci/production_distribution.py"),
             "verify-profile", "--request", str(request)], repo, env, 1050, finish))
    if preflight:
        owner.run(preflight,workers=workers)
        need(set(demands) == {profile["name"] for profile in delivery_profiles(plan)}, "incomplete owned source demand")
    proofs = owner.run(tasks, workers=workers, check=lambda: check_sampled_usage(accounts))
    need(members.sha(helper) == helper_hash, "independent verifier helper changed")
    return proofs


def _collect_profile_replay(program_replays, profile, replay, remaining):
    for role, proof in program_replay_roles(replay).items():
        program_replays.setdefault(role, {})[profile["name"]] = proof
        if role == RETAINED_SAMPLING_PROGRAMS:
            seconds = proof["seconds"]
            need(type(seconds) in (float, int) and 0 <= seconds <= remaining,
                 "three-profile verification budget exceeded")
            remaining -= seconds
    return remaining


DEMAND_RECORD = "stencil-demand.json"
DEMAND_MAX_BYTES = 2 << 20


def _profile_stencil_demand(target, root, profile, authority, *, helper_scope=None, candidate=False):
    """Independently lower source only in an owned command, never a finish callback."""
    from contextlib import nullcontext
    import nw20_whole_film as whole
    import nwp_package as nwp
    import nwp_raster_grouped as wire
    import nwp_raster_mesh_topology as topology
    from raster_subdivision_verify import artifact_identity

    directory = root / profile["name"]
    raw = members.member(directory,"film.nwp").read_bytes()
    model = nwp.decode_package(raw, allow_dev=False)
    expected = wire.stencil_fingerprints(model.parameters,model.root_signatures,model.initialization)
    expected_topology = topology.fingerprints(model.parameters,model.root_signatures,model.initialization)
    result = {"authority":authority,"extent":profile["extent"],"demand":None}
    # This proves only absence in the independently inspected package. The
    # actual verifier must still compare the package to authenticated source.
    if not expected and not expected_topology and not candidate and not whole._theta_candidate.get():
        return result

    artifact_identity(authority.get("artifact"))
    binding = {**authority, "graph_sha256":members.sha(film_source(target,root)),
               "package_sha256":rs.sha(raw), "pe_sha256":members.sha(members.member(directory,"nodewerk-player.exe")),
               "manifest_sha256":members.sha(members.member(directory,"composition.json"))}
    with helper_scope() if helper_scope is not None else nullcontext():
        document,film = read_film(target,root)
        extent = tuple(profile["extent"])
        lowered = whole.lower_program(document,film,whole.overlay_atlas(film,extent),extent)
        resources,params,init,frame,signature,sources,_ = lowered
        source_roots = whole.program_roots(signature)
        need((list(model.resources),list(model.parameters),list(model.initialization),list(model.frame),
              list(model.root_signatures),model.audio_song) == (resources,params,init,frame,source_roots,film.score)
             and wire.stencil_fingerprints(params,source_roots,init) == expected
             and topology.fingerprints(params,source_roots,init) == expected_topology
             and len(sources) == len(model.shaders), "sealed verifier join source/program differs")
        peers = _source_typed_peer_slots(document,film,model,lowered,extent)
    shaders = {row.shader_id:row for row in model.shaders}
    def hashes(slot):
        return {"hlsl_sha256":sources[slot-1].hlsl_sha256,"windows_dxil_sha256":rs.sha(shaders[slot].blob)}
    result["demand"] = dict(binding=binding,source_digest=film.digest,
        stencils=[{**entry,**hashes(entry["shader"])} for entry in expected],
        peers={role:[dict(slot=slot,entry=entry,**hashes(slot)) for slot,entry in sorted(slots)]
               for role,slots in peers.items() if slots})
    if expected_topology:
        result["demand"]["topology"] = [{**entry,**hashes(entry["shader"])} for entry in expected_topology]
    return result


def seal_profile_stencil_demand(scratch, request_raw, prepared):
    envelope = {"request_sha256":rs.sha(request_raw),"prepared":prepared}
    raw = encode(envelope)
    need(len(raw) <= DEMAND_MAX_BYTES, "oversize sealed source demand")
    write_new(scratch,DEMAND_RECORD,raw)


def receive_profile_stencil_demand(scratch, request_raw, authority, profile):
    """Bounded immutable receipt read for a retired demand command."""
    with members.member(scratch,DEMAND_RECORD).open("rb") as stream:
        raw = stream.read(DEMAND_MAX_BYTES+1)
    need(len(raw) <= DEMAND_MAX_BYTES,"oversize sealed source demand")
    envelope = object_json(raw)
    need(set(envelope) == {"request_sha256","prepared"} and envelope["request_sha256"] == rs.sha(request_raw),
         "foreign sealed source demand request")
    prepared = envelope["prepared"]
    need(set(prepared) == {"authority","extent","demand"} and same(prepared["authority"],authority)
         and prepared["extent"] == profile["extent"], "foreign sealed source demand authority")
    return prepared


def join_profile_stencil_proof(prepared, proof, *, candidate=False, theta=False):
    """Check exact receipt parts using only the retired independent demand result."""
    from raster_subdivision_verify import ROLE as STENCIL, validate_receipt
    from raster_mesh_topology_verify import ROLE as TOPOLOGY, validate_receipt as validate_topology
    demand = prepared["demand"]
    roles = program_replay_roles(proof)
    if candidate:
        need(demand is not None, "missing candidate source demand")
    elif theta:
        need(demand is not None, "missing independent Theta demand")
    elif demand is not None:
        need(demand["stencils"] or demand.get("topology"),
             "missing or unexpected sealed stencil proof at verifier join")

    def projected(row, template):
        return {key:row.get(key) for key in template}

    for role,key,label,validator in ((STENCIL,"stencils","stencil",validate_receipt),
                                     (TOPOLOGY,"topology","mesh topology",validate_topology)):
        rows = (demand or {}).get(key, [])
        observed = roles.get(role)
        need(bool(rows) == (observed is not None), f"missing or unexpected sealed {label} proof at verifier join")
        if observed is not None:
            validator(observed,mode="linked",extent=prepared["extent"],binding=demand["binding"])
            need(len(observed["records"]) == len(rows) and all(projected(row,expected) == expected
                 for row,expected in zip(observed["records"],rows,strict=True)),
                 f"sealed {label} owner/slot coverage or actual byte digest differs at verifier join")
    if demand is None:
        return
    need(set(roles)-{STENCIL,TOPOLOGY} == set(demand["peers"]), "typed peer proof roles differ from independent source demand")
    for role,expected in demand["peers"].items():
        peer = roles[role]
        rows = _validate_typed_peer(role,peer) if candidate else peer.get("programs", peer.get("records"))
        sorted_rows = sorted(rows,key=lambda row:(row["slot"],row["entry"]))
        need(peer["extent"] == prepared["extent"] and peer.get("source_digest",peer.get("source")) == demand["source_digest"]
             and len(sorted_rows) == len(expected) and all(projected(row,entry) == entry
             for row,entry in zip(sorted_rows,expected,strict=True)),
             "typed peer source, extent or sealed actual slot roster differs at verifier join")


def verify_profile_stencil_join(target, root, profile, proof, binding):
    """Direct offline join; hosted controllers use the owned preparation command."""
    join_profile_stencil_proof(_profile_stencil_demand(target,root,profile,binding),proof)


def verify_delivery_inventory(plan, target, root, repo):
    """Check the original producer envelope against the authenticated event plan."""
    root = ordinary_root(root)
    receipt = object_json(members.member(root, RECEIPT).read_bytes())
    expected = {"version": 1, "role": plan["role"], "state": "unqualified-build-input", "scope": SCOPE,
        "plan": plan["id"], **{k: plan[k] for k in ("source", "tree", "repository", "run", "attempt")},
        **{k: plan[k] for k in ("pr", "source_ref") if k in plan},
        "target": target, "toolchain": plan["toolchain"]}
    need(set(receipt) == {*expected, "build_facts", "profiles", "files"} and
         all(same(receipt[k], value) for k, value in expected.items()), "production receipt source/run/attempt/role differs")
    actual = inventory(root, excluded=(RECEIPT,))
    need(set(actual) == expected_files(plan, target, repo) and same(receipt["files"], actual),
         "missing, additional or changed production file")
    checksums = "".join(value + "  " + name + "\n" for name, value in actual.items() if name != "SHA256.txt").encode()
    need(members.member(root, "SHA256.txt").read_bytes() == checksums, "production checksum inventory differs")
    need(members.member(root, "README.md").read_bytes() == guide(plan, target), "production launch instructions/scope differ")
    verify_sources(repo, target, root)
    if target["kind"] == "native" and target["graph_authority"] == "derived-from-tracked-json":
        definition, regenerated, _ = native_source(repo, plan, target)
        need(members.member(root, "source/" + definition["graph"]).read_bytes() == regenerated,
             "packaged derived graph differs from independent source regeneration")
    verify_build_facts(receipt["build_facts"], plan, repo, native=target["kind"] == "native")
    need(set(receipt["profiles"]) == {p["name"] for p in delivery_profiles(plan)}, "missing or unknown production resolution")
    return receipt


def verify(plan, identifier, root, repo=ROOT, *, parallel=False):
    _validate_distribution(plan, repo)
    if plan["role"] == CANDIDATE_ROLE:
        need(parallel and producer_archive() is not None,
             "candidate requires independent owned verification of the original upload")
    target = selected(plan, identifier)
    root = ordinary_root(root)
    if _theta(target):
        need(parallel and producer_archive() is not None, "Theta requires independent owned archive verification")
    receipt = verify_delivery_inventory(plan, target, root, repo)
    program_replays = {}
    remaining = 900
    receipt_sha = members.sha(root / RECEIPT)

    if parallel:
        scratch = owned_scratch_root(tempfile.mkdtemp(prefix="production-reopen-"))
        try:
            proofs = _parallel_profile_replays(repo, plan, target, root, scratch, receipt_sha)
            need(len(proofs) == len(delivery_profiles(plan)), "incomplete parallel verification")
            for profile, proof in zip(delivery_profiles(plan), proofs, strict=True):
                remaining = _collect_profile_replay(program_replays,profile,proof,remaining)
        except BaseException:
            print(f"Production verification failed; quarantined scratch: {scratch}", flush=True)
            raise
        else:
            shutil.rmtree(scratch)
    else:
        with tempfile.TemporaryDirectory(prefix="production-reopen-") as temporary:
            scratch = owned_scratch_root(temporary)
            for profile in delivery_profiles(plan):
                work = scratch / profile["name"]
                work.mkdir()
                proof = _profile_replay(repo, plan, target, root, profile,
                                        receipt["profiles"][profile["name"]], work, remaining=remaining)
                remaining = _collect_profile_replay(program_replays,profile,proof,remaining)
    need(members.sha(root / RECEIPT) == receipt_sha
         and same(inventory(root, excluded=(RECEIPT,)), receipt["files"]),
         "production inputs changed during verification")
    # No mutable verification flag is injected into the download: publication
    # authorization comes from this separate successful job and freshness gate.
    result = {"role": plan["role"], "plan": plan["id"], "target": identifier, "source": plan["source"],
            "run": plan["run"], "attempt": plan["attempt"], "receipt_sha256": members.sha(root / RECEIPT),
            "profiles": [p["name"] for p in delivery_profiles(plan)], "status": "offline-verified"}
    if RETAINED_SAMPLING_PROGRAMS in program_replays:
        need(set(program_replays[RETAINED_SAMPLING_PROGRAMS]) == {p["name"] for p in delivery_profiles(plan)},
             "incomplete sampled film profile inventory")
    if QUAD_FRACTURE_PROGRAMS in program_replays:
        need(set(program_replays[QUAD_FRACTURE_PROGRAMS]) == {p["name"] for p in delivery_profiles(plan)},
             "incomplete quad fracture profile inventory")
    from raster_subdivision_verify import ROLE as STENCIL
    from raster_mesh_topology_verify import ROLE as TOPOLOGY
    for role in (STENCIL,TOPOLOGY):
        if role in program_replays:
            need(set(program_replays[role]) == {p["name"] for p in delivery_profiles(plan)},
                 "incomplete " + role + " profile inventory")
    if _theta(target):
        _require_tripod_profiles(program_replays, plan=plan)
    result.update(program_replays)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("prepare-budget")
    stage=sub.add_parser("prepare-stage")
    stage.add_argument("--request",required=True,type=Path)
    stage.add_argument("--stage",required=True,choices=("validate","seal","retire"))
    planning = sub.add_parser("plan")
    planning.add_argument("--output", type=Path)
    preparation = sub.add_parser("prepare")
    preparation.add_argument("--plan", required=True, type=Path)
    preparation.add_argument("--out", required=True, type=Path)
    preparation.add_argument("--dxc", required=True, type=Path)
    preparation.add_argument("--owned", action="store_true")
    preparation_check = sub.add_parser("verify-preparation")
    preparation_check.add_argument("--plan", required=True, type=Path)
    preparation_check.add_argument("--root", required=True, type=Path)
    preparation_check.add_argument("--expected-digest", required=True)
    check = sub.add_parser("validate-plan")
    check.add_argument("--plan", required=True, type=Path)
    check.add_argument("--target", required=True)
    check.add_argument("--artifact-key")
    native_arm = sub.add_parser("native-arm")
    native_arm.add_argument("--request", required=True, type=Path)
    for mode in ("verify-profile","prepare-profile-demand"):
        sub.add_parser(mode).add_argument("--request",required=True,type=Path)
    film_stage = sub.add_parser("film-stage")
    film_stage.add_argument("--request", required=True, type=Path)
    film_stage.add_argument("--stage", required=True, choices=("helper", "prepare", "link"))
    for command in ("build", "verify"):
        child = sub.add_parser(command)
        child.add_argument("--plan", required=True, type=Path)
        child.add_argument("--target", required=True)
        child.add_argument("--out" if command == "build" else "--root", required=True, type=Path)
        if command == "build":
            child.add_argument("--dxc", required=True, type=Path)
            child.add_argument("--owned", action="store_true")
            child.add_argument("--shared-preparation", type=Path)
            child.add_argument("--shared-digest")
        else:
            child.add_argument("--parallel", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command == "validate-plan":
            plan = validate_plan(object_json(args.plan.read_bytes()))
            item = selected(plan, args.target)
            if args.artifact_key is not None:
                need(item["artifact_key"] == args.artifact_key, "caller target artifact identity differs")
            return
        if args.command=="prepare-budget":
            cutoff=preparation_cutoff()
            with open(os.environ["GITHUB_OUTPUT"],"a",encoding="utf-8") as output:
                print(f"hard_end={cutoff!r}",file=output)
            return
        if args.command=="prepare-stage":
            _preparation_stage(args.request,args.stage)
            return
        if args.command in ("verify-profile","prepare-profile-demand"):
            _verify_profile_worker(args.request,prepare=args.command == "prepare-profile-demand")
            return
        if args.command == "film-stage":
            _film_stage(args.request, args.stage)
            return
        if args.command == "native-arm":
            _owned_native_arm(args.request)
            return
        if args.command == "plan":
            result = make_plan()
            if args.output:
                args.output.parent.mkdir(parents=True, exist_ok=True)
                args.output.write_bytes(encode(result))
        else:
            plan = object_json(args.plan.read_bytes())
            if args.command == "prepare":
                result = prepare_shared(plan, args.out, args.dxc, owned=args.owned)
            elif args.command == "verify-preparation":
                result = authenticate_preparation(plan, args.root, args.expected_digest)
            elif args.command == "build":
                result = build(plan, args.target, args.out, args.dxc, owned=args.owned,
                               shared=args.shared_preparation, shared_digest=args.shared_digest)
            else:
                result = verify(plan, args.target, args.root, parallel=args.parallel)
        print(json.dumps(result, sort_keys=True, allow_nan=False))
    except (ValueError, KeyError, TypeError, OSError, subprocess.CalledProcessError) as error:
        parser.exit(1, "production distribution rejected: " + str(error) + "\n")


if __name__ == "__main__":
    main()
