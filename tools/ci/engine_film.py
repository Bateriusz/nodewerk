"""Current-source neutral film engine proofs; never production acceptance.

The two-box fixture exercises the actual UHD Common assembler, PE linker and
CPU-only native decoder. Linux independently reassembles the program with
the already validated DXIL. Reconstruction uses the same minimal authored
fixture and a deterministic silent score, not a shipping film.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile

import production_distribution as shipping
import native_uhd_smoke as legacy
from ci import native_build, release_inputs, runner_budget
from ci.profiling import stage as profile_stage
import film_readback
import nw03_compiler as compiler
import nw05_export as exporter
import nw13_artifact_measure as measurement
import nw13_film as film
import nw13_history as history
import nwp_package as nwp
import nw17_reconstruction as reconstruction
import dependency_check
import audio_presentation_cues

ROOT = shipping.ROOT
ROLE = "neutral-engine-uhd.v1"
TWO_ARM_ROLE = "neutral-engine-uhd.v2"
UHD_ARMS = ("stateless", "sampled-history")
GRAPH = "engine.nwgraph"
SONG = "engine.song.json"
PLAYER = "nodewerk-player.exe"
PACKAGE = "common.nwp"
MANIFEST = "link-manifest.json"
CHECKER = "evidence/nw06_capability_check.exe"
RECEIPT = "receipt.json"
FILES = {GRAPH, SONG, PLAYER, PACKAGE, MANIFEST, CHECKER}
MODES = ("native", "dlss-quality", "dlaa")


def need(condition, reason):
    if not condition:
        raise ValueError(reason)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def fixture_bytes(width, height, *, native_uhd=False, sampled_uhd=False):
    graph = film_readback.make_tie_graph(width, height, native_uhd=native_uhd,
                                       sampled_uhd=sampled_uhd).encode("utf-8")
    song = {"format": "nw13.instrument-sequence", "version": 2,
            "tick_rate_hz": 48000, "duration_ticks": 48000,
            "instruments": [{"id": "silent", "waveform": "sine", "seed": 1,
                             "gain": 0, "pan": 0,
                             "envelope": {"attack_ticks": 1, "decay_ticks": 0, "sustain": 0, "release_ticks": 1},
                             "filter": {"type": "one_pole_lowpass", "cutoff_hz": 1000}}],
            "tracks": [{"id": "silent", "bus": "music", "notes": [
                {"tick": 0, "duration": 1, "frequency_millihz": 440000,
                 "velocity": 0, "instrument": "silent"}]}]}
    return graph, (json.dumps(song, sort_keys=True, indent=2) + "\n").encode()


def fresh_root(root):
    # CLI destinations are commonly relative to the exact checkout.
    # Convert to an absolute path without following a symlink/junction.
    root = Path(root).absolute()
    # Reject a linked ancestor before creating anything through that link.
    need(root.resolve() == root and not root.is_symlink(), "missing or linked production directory")
    root.mkdir(parents=True, exist_ok=False)
    return shipping.ordinary_root(root)


def stage(root, width, height, *, native_uhd=False, sampled_uhd=False):
    root = fresh_root(root)
    graph, song = fixture_bytes(width, height, native_uhd=native_uhd, sampled_uhd=sampled_uhd)
    shipping.write_new(root, GRAPH, graph)
    shipping.write_new(root, SONG, song)
    return root / GRAPH, root / SONG


def identity(source, *, two_arm=False):
    plan = json.loads(os.environ["PLAN"])
    need(plan["revision"] == source == os.environ.get("GITHUB_SHA") and
         plan.get("hosted_render_policy") == "bounded-v1" and plan["delivery"] == "none"
         and shipping.git(ROOT, "rev-parse", "HEAD").decode().strip() == source,
         "neutral fixture requires the selected current engine revision")
    tree = shipping.git(ROOT, "rev-parse", "HEAD^{tree}").decode().strip()
    need(tree == plan["tree"], "neutral fixture tree differs from plan")
    run, attempt = (os.environ.get(name, "") for name in ("GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT"))
    need(all(re.fullmatch(r"[1-9][0-9]{0,19}", val) for val in (run, attempt)),
         "neutral fixture requires exact run and attempt")
    return {"role": TWO_ARM_ROLE if two_arm else ROLE, "source": source, "tree": tree, "plan": plan["id"],
            "run": run, "attempt": attempt, "repository": os.environ["GITHUB_REPOSITORY"]}


def package_contract(graph, song, image, package_raw, manifest_raw, *, extent, mode="native", sampled_uhd=False):
    if sampled_uhd:
        need(mode == "native" and extent == nwp.NATIVE_UHD_EXTENT, "sampled fixture is only admitted for native UHD")
    package = nwp.decode_package(package_raw, allow_dev=False)
    manifest = shipping.object_json(manifest_raw)
    need(exporter.extract_embedded_package(image) == (package_raw, manifest_raw),
         "standalone player differs from exterior package/manifest")
    need(manifest["package_sha256"] == sha(package_raw) and
         manifest["present_geometry"] == dict(zip(("width", "height"), extent)),
         "neutral manifest package or extent differs")
    unsigned = {k: v for k, v in manifest.items() if k != "manifest_sha256"}
    need(shipping.members.hash_value(manifest["manifest_sha256"]) == sha(nwp.canonical_json_bytes(unsigned)),
         "neutral manifest semantic identity differs")
    need(manifest["retained"]["dependencies"] == exporter._pe_runtime_dependencies(image) and
         manifest["dependencies_source"] == "specialized-pe-imports",
         "neutral manifest actual PE import closure differs")
    pe = dependency_check.parse_pe64_sections_and_imports(
        image[:len(image) - len(package_raw) - len(manifest_raw) - exporter.EMBED_FOOTER_SIZE])
    need(pe["machine"] == 0x8664 and bool(pe["imports"]) and not any(
        name.lower().startswith(("sl.", "nvngx", "_nvngx"))
        for name in (*pe["imports"], *pe["delay_imports"])), "neutral PE architecture/imports differ")
    caps = package.capability
    shipping.pinned_dxc_version(caps)
    flags = 1 | nwp.AUDIO_EXTENSION_FLAG
    if sampled_uhd:
        flags |= nwp.STATEFUL_EXTENSION_FLAG
    need(package.flags == flags and package.dev_metadata is None
         and package.stateful == sampled_uhd and caps.profile_id == nwp.COMMON_PROFILE_ID
         and caps.requirements_digest == nwp.COMMON_REQUIREMENTS_DIGEST
         and not caps.optional_profile_id and not caps.runtime_dxc_dependency
         and not caps.runtime_slang_dependency, "neutral package is not standalone Common release")
    for shader in package.shaders:
        validation = compiler.validate_dxil_container(shader.blob, allow_test_container=False,
                                                     reject_debug_reflection=True)
        need(not validation.get("is_test_container"), "neutral package contains test DXIL")
    document = compiler.load_graph(graph)
    if sampled_uhd:
        feedback = history.read_feedback(document)
        need(feedback is not None and nwp._native_uhd_program(package) and
             [record.node_id for record in package.history] == [feedback.node_id],
             "neutral UHD sampled History differs from selected source/ABI")
        extension = manifest.get("stateful_extension", {})
        need(manifest.get("format") == "nw09-stateful-link-manifest" and
             shipping.same(extension.get("history"), [record.to_dict() for record in package.history]) and
             extension.get("sections") == [nwp.SECTION_HISTORY] and extension.get("checkpoints") == [] and
             extension.get("package_minor") == package.version_minor and
             extension.get("checkpoint_byte_cost") == 0 and extension.get("portable_gpu_state_replay") is False,
             "neutral UHD sampled History manifest differs from package")
    audio = exporter.read_audio_song(str(song), film_document=document)
    need(package.audio_song == audio and manifest["audio"]["song_sha256"] == sha(audio),
         "neutral embedded score differs from source")
    need(manifest["link_metadata"]["memory_budget_bytes"] == measurement.film_memory_budget(graph),
         "neutral memory ceiling differs from source")
    selected, spec = reconstruction.prepare(document, mode)
    root, = compiler._reachable_shader_roots(selected)
    input_extent = extent if spec is None else spec.input_extent
    for key, value in zip(("width", "height"), input_extent, strict=True):
        need([p.value for p in package.parameters if p.name == f"nw05.present.{key}" and p.type == "uint"]
             == [struct.pack("<I", value)], "neutral raster parameter differs")
    prefixes = (reconstruction.PREFIX, "nw17.transport_reset.")
    mode_params = [p for p in package.parameters if p.name.startswith(prefixes)]
    guides = [s for s in package.shaders if s.entry_point == reconstruction.GUIDE]
    if spec is None:
        # The sampled exporter omits the optional marker for ordinary Common;
        # the established stateless exporter emits an explicit False.
        optional = manifest.get("optional_artifact", not sampled_uhd)
        need("reconstruction" not in manifest and not manifest.get("film_lowering")
             and optional is False and not mode_params and not guides,
             "Common unexpectedly contains an optional specialization")
    else:
        first_id = max(p.parameter_id for p in package.parameters if not p.name.startswith(prefixes)) + 1
        meta = manifest["reconstruction"]
        guide = meta["guides"]
        need(manifest["optional_artifact"] is True and mode_params == list(spec.parameters(first_id))
             and {k: v for k, v in meta.items() if k != "guides"} == spec.metadata()
             and len(guides) == 1 and guide["entry_point"] == reconstruction.GUIDE
             and guide["test_payload"] is False and guide["shader_model"] == guides[0].target
             and guide["blob_sha256"] == sha(guides[0].blob)
             and guide["hlsl_sha256"] == sha(film.emit_guides(selected, root).encode())
             and guide["transport_resets"] == [], "neutral optional mode/guide ABI differs")
    return package, audio


def _uhd_package(directory, *, sampled):
    # All callers first authenticate the enclosing inventory. This same
    # package boundary must be applied to both real linked arms.
    return package_contract(directory / GRAPH, directory / SONG,
        (directory / PLAYER).read_bytes(), (directory / PACKAGE).read_bytes(),
        (directory / MANIFEST).read_bytes(), extent=nwp.NATIVE_UHD_EXTENT, sampled_uhd=sampled)


def _decoder_receipt(model, package, checker, *, bind_bytes):
    row = {"exit_code": 0, "stdout": legacy.checker_output(model), "stderr": ""}
    if bind_bytes:
        row.update(package_sha256=shipping.members.sha(package),
                   checker_sha256=shipping.members.sha(checker))
    return row


def _build_uhd_arm(directory, work, source, template, dxc, checker, *, sampled, two_arm):
    graph, song = stage(directory, *nwp.NATIVE_UHD_EXTENT, native_uhd=True, sampled_uhd=sampled)
    directory = graph.parent
    audio = exporter.read_audio_song(str(song), film_document=compiler.load_graph(graph))
    result = measurement._export(graph, work / "export", work / "build", template, dxc, audio,
                                 revision=source)
    artifact = result.artifacts[nwp.COMMON_PROFILE_ID]
    for name, value in ((PLAYER, artifact.executable_bytes), (PACKAGE, artifact.package_bytes),
                        (MANIFEST, exporter.optimizer.manifest_bytes(artifact.manifest))):
        shipping.write_new(directory, name, value)
    model, _ = _uhd_package(directory, sampled=sampled)
    if not two_arm:
        # Keep the existing single-arm decoder invocation on the exact bytes
        # retained in the artifact, rather than a CMake output path.
        shipping.write_new(directory, CHECKER, checker.read_bytes())
        checker = directory / CHECKER
    package = directory / PACKAGE
    expected = _decoder_receipt(model, package, checker, bind_bytes=two_arm)
    # This is the actual C++ CPU admission tool, not either UHD player.
    checked = subprocess.run([str(checker), str(package)],
                             cwd=ROOT, check=True, capture_output=True, text=True, timeout=30)
    need(checked.stdout == expected["stdout"] and not checked.stderr and
         expected == _decoder_receipt(model, package, checker, bind_bytes=two_arm),
         "neutral native decoder did not admit the actual UHD package")
    return {"decoder": expected, "imports": shipping.pe_imports(directory / PLAYER)}


def _uhd_files(two_arm):
    if not two_arm:
        return FILES
    return {CHECKER, *(f"{role}/{name}" for role in UHD_ARMS for name in FILES - {CHECKER})}


def uhd_build(source, out, template, dxc, *, two_arm=False):
    context = identity(source, two_arm=two_arm)
    need(os.name == "nt", "real Windows engine UHD build required")
    template, dxc = template.resolve(strict=True), dxc.resolve(strict=True)
    root = exporter._cmake_build_root_from_template(template)
    facts = release_inputs.configuration(root)
    shipping.verify_build_facts(facts, context, ROOT, native=True)
    cmake = Path(release_inputs.cache_entries(root)["CMAKE_COMMAND"][1])
    need(cmake.is_absolute() and cmake.is_file() and cmake.name.lower() == "cmake.exe",
         "neutral release template must name the actual CMake executable")
    jobs = runner_budget.build_slots()
    with profile_stage("engine-uhd.cpu-decoder-build"):
        subprocess.run([str(cmake), "--build", str(root), "--target", "nw06_capability_check",
                        "--parallel", str(jobs)], cwd=ROOT, check=True, timeout=300)
    checker = root / "nw06_capability_check.exe"
    need(checker.is_file() and not checker.is_symlink() and
         release_inputs.configuration(root) == facts, "invalid neutral native decoder or build drift")
    out = Path(out).absolute()
    if two_arm:
        out = fresh_root(out)
        shipping.write_new(out, CHECKER, checker.read_bytes())
        checker = out / CHECKER
    with tempfile.TemporaryDirectory(prefix="engine-uhd-") as raw:
        work = shipping.owned_scratch_root(raw)
        with native_build.controlled_exports(ROOT, template, dxc, "engine-uhd.shared-digest-helper", build_jobs=jobs):
            if two_arm:
                rows = {}
                for role in UHD_ARMS:
                    # Per-role build/cache roots retain distinct observed programs.
                    with profile_stage("engine-uhd." + role):
                        rows[role] = _build_uhd_arm(out / role, work / role, source, template, dxc, checker,
                                                    sampled=role == "sampled-history", two_arm=True)
                evidence = {"arms": rows}
            else:
                evidence = _build_uhd_arm(out, work, source, template, dxc, checker,
                                          sampled=False, two_arm=False)
    receipt = {**context, "build_facts": facts, **evidence, "files": shipping.inventory(out)}
    need(set(receipt["files"]) == _uhd_files(two_arm), "unexpected neutral UHD artifact")
    shipping.write_new(out, RECEIPT, shipping.encode(receipt))
    print("Neutral native UHD package/PE and CPU decoder passed; no production render executed.", flush=True)


def _verify_uhd_arm(directory, row, work, *, sampled, checker=None):
    need(isinstance(row, dict) and set(row) == {"decoder", "imports"}, "malformed neutral UHD arm")
    graph, song = directory / GRAPH, directory / SONG
    need((graph.read_bytes(), song.read_bytes()) ==
         fixture_bytes(*nwp.NATIVE_UHD_EXTENT, native_uhd=True, sampled_uhd=sampled),
         "neutral UHD source differs from independent fixture")
    model, audio = _uhd_package(directory, sampled=sampled)
    need(shipping.same(row["imports"], shipping.pe_imports(directory / PLAYER)),
         "neutral UHD dependency receipt differs")
    need(shipping.same(row["decoder"], _decoder_receipt(model, directory / PACKAGE, checker,
                                                        bind_bytes=checker is not None)),
         "neutral UHD native decoder receipt differs")
    # Independent compiler-based reconstruction compares the exact serialized
    # program, including History, resources and all INIT/FRAME commands. It
    # uses delivered DXIL only as checked bytes; nothing in the PE is executed.
    shipping._reassemble_native(graph, audio, model, work)


def uhd_verify(source, root, receipt_sha256, *, two_arm=False):
    context = identity(source, two_arm=two_arm)
    root = shipping.ordinary_root(root)
    raw = shipping.members.member(root, RECEIPT).read_bytes()
    need(sha(raw) == receipt_sha256, "neutral receipt differs from independent producer output")
    receipt = shipping.object_json(raw)
    proof = {"arms"} if two_arm else {"decoder", "imports"}
    need(set(receipt) == {*context, "build_facts", "files", *proof} and
         all(shipping.same(receipt[key], value) for key, value in context.items()), "foreign neutral UHD receipt")
    files = shipping.inventory(root, excluded=(RECEIPT,))
    need(set(files) == _uhd_files(two_arm) and shipping.same(files, receipt["files"]),
         "neutral UHD artifact inventory differs")
    shipping.verify_build_facts(receipt["build_facts"], context, ROOT, native=True)
    shipping.pe_imports(root / CHECKER)
    with tempfile.TemporaryDirectory(prefix="engine-uhd-verify-") as raw:
        work = shipping.owned_scratch_root(raw)
        if two_arm:
            rows = receipt["arms"]
            need(isinstance(rows, dict) and set(rows) == set(UHD_ARMS), "neutral UHD arm inventory differs")
            for role in UHD_ARMS:
                local = work / role
                local.mkdir()
                _verify_uhd_arm(root / role, rows[role], local, sampled=role == "sampled-history",
                                checker=root / CHECKER)
        else:
            _verify_uhd_arm(root, {key: receipt[key] for key in proof}, work, sampled=False)
    print("Independently verified neutral UHD source, package, PE and attempt.", flush=True)

def reconstruction_program(graph, audio, model, manifest, mode, work):
    """Independently lower source around validated DXIL; no additional PE link."""
    document, _ = reconstruction.prepare(compiler.load_graph(graph), mode)
    cues = audio_presentation_cues.from_film(document, audio)
    recorded = manifest["audio"]
    need(recorded["song_bytes"] == len(audio) and
         (recorded.get("presentation_cues") == cues if cues is not None
          else "presentation_cues" not in recorded), "neutral source-derived cue binding differs")
    report = shipping._reassemble_native(graph, audio, model, work, reconstruction_mode=mode)
    need(report is not None, "neutral reconstruction must use stateless source lowering")
    rows = report["fixture"]["shaders"]
    fields = ("specialization_id", "target", "hlsl_sha256", "blob_sha256")
    need(len(manifest["shaders"]) == len(rows) and
         [tuple(row[k] for k in fields) for row in manifest["shaders"]] ==
         [tuple(row[k] for k in fields) for row in rows] and
         [row["blob_bytes"] for row in manifest["shaders"]] ==
         [row["blob_size"] for row in rows], "neutral ordinary shader source/role binding differs")


def common_capture_contract(stats, package_raw, extent, exit_code=0):
    """Identify the actual device and retired command stream of the loaded NWP."""
    model = nwp.decode_package(package_raw, allow_dev=False)
    need(type(exit_code) is int and exit_code == 0 and
         stats.get("package_sha256") == sha(package_raw) and
         stats.get("width") == extent[0] and stats.get("height") == extent[1] and
         stats.get("frames_rendered") == 1 and stats.get("frames_presented") == 0 and
         stats.get("session_renders") == 1 and stats.get("fence_retired") is True and
         stats.get("adapter_identity_queried") is True and
         type(stats.get("adapter_is_software")) is bool and
         all(type(stats.get(key)) is int for key in
             ("adapter_vendor_id", "adapter_device_id", "adapter_luid_low", "adapter_luid_high")) and
         stats.get("adapter_vendor_id", 0) > 0 and
         stats.get("frame_instructions") == [ins.opcode for ins in model.frame],
         "neutral native Common adapter/schedule/readback/retirement differs")
    need(model.capability.profile_id == nwp.COMMON_PROFILE_ID and
         not model.capability.optional_profile_id and
         not any(s.entry_point == reconstruction.GUIDE for s in model.shaders),
         "neutral Common capture unexpectedly uses an optional path")
    return {key: stats[key] for key in ("adapter_vendor_id", "adapter_device_id", "adapter_luid_low",
                                        "adapter_luid_high", "adapter_is_software",
                                        "frame_instructions", "fence_retired", "package_sha256")}


def verify_reconstruction(root, preview, dxc):
    import nw17_common_witness as witness
    # Standalone output is genuinely linked for each distinct optional ABI.
    with tempfile.TemporaryDirectory(prefix="engine-reconstruction-") as raw:
        work = shipping.owned_scratch_root(raw)
        graph, song = stage(work / "source", 1920, 1080)
        package_hashes = set()
        for mode in MODES:
            directory = root / ("native" if mode == "native" else mode)
            players, packages = list(directory.glob("*.exe")), list(directory.glob("*.nwp"))
            need(len(players) == len(packages) == 1, "expected one neutral executable and package")
            image, raw, manifest = players[0].read_bytes(), packages[0].read_bytes(), (directory / MANIFEST).read_bytes()
            model, audio = package_contract(graph, song, image, raw, manifest, extent=(1920, 1080), mode=mode)
            reconstruction_program(graph, audio, model, shipping.object_json(manifest), mode, work)
            need(shipping.object_json((directory / "size-report.json").read_bytes())["export_file_binding"]
                 == exporter._export_file_binding(raw, manifest, image), "neutral export report file binding differs")
            package_hashes.add(sha(raw))
            shipping.pe_imports(players[0])
            need(not list(directory.rglob("*.dll")), "unexpected external runtime in neutral export")
        need(len(package_hashes) == len(MODES), "neutral reconstruction modes alias")
        # Independent actual Common readback with no vendor runtime. A single
        # centre pixel and background pixel suffice; no whole film is rendered.
        graph, _ = stage(work / "preview-source", *witness.EXTENT)
        nwp_file = work / "preview.nwp"
        compiler.compile_package(graph, nwp_file, dxc_executable=str(dxc), optimization="O2")
        captured, stats, code = witness._fresh_capture(preview.resolve(strict=True), nwp_file, work, 30)
        observed = common_capture_contract(stats, nwp_file.read_bytes(), witness.EXTENT, code)
        print("NW17_NEUTRAL_COMMON=" + json.dumps(observed, sort_keys=True), flush=True)
        document = compiler.load_graph(graph)
        shader, = compiler._reachable_shader_roots(document)
        oracle = film.FrameOracle(document, shader)
        width, height = witness.EXTENT
        values = []
        for x, y in ((width // 2, height // 2), (0, 0)):
            expected = oracle.render_crop(witness.TICK, (x, y, x + 1, y + 1))
            actual = struct.unpack_from("<4f", captured, (y * width + x) * 16)
            need(all(math.isfinite(v) for v in actual) and
                 max(abs(a - b) for a, b in zip(actual, expected, strict=True)) <= 1 / 16,
                 "neutral Common readback differs from independent oracle")
            values.append(actual)
        need(max(abs(a - b) for a, b in zip(*values, strict=True)) > 1 / 8,
             "neutral Common foreground and background are not discriminating")
    print("Neutral reconstruction PE/package and bounded Common readback passed.", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    children = parser.add_subparsers(dest="command", required=True)
    child = children.add_parser("uhd-build")
    child.add_argument("--source", required=True)
    child.add_argument("--out", type=Path, required=True)
    child.add_argument("--template", type=Path, required=True)
    child.add_argument("--dxc", type=Path, required=True)
    child.add_argument("--two-arm", action="store_true", help="explicit candidate proof: stateless + sampled History")
    child = children.add_parser("uhd-verify")
    child.add_argument("--source", required=True)
    child.add_argument("--root", type=Path, required=True)
    child.add_argument("--receipt-sha256", required=True)
    child.add_argument("--two-arm", action="store_true", help="require both candidate proof arms")
    child = children.add_parser("stage-reconstruction")
    child.add_argument("--out", type=Path, required=True)
    child = children.add_parser("verify-reconstruction")
    child.add_argument("--root", type=Path, required=True)
    child.add_argument("--preview", type=Path, required=True)
    child.add_argument("--dxc", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "uhd-build":
        uhd_build(args.source, args.out, args.template, args.dxc, two_arm=args.two_arm)
    elif args.command == "uhd-verify":
        uhd_verify(args.source, args.root, args.receipt_sha256, two_arm=args.two_arm)
    elif args.command == "stage-reconstruction":
        stage(args.out, 1920, 1080)
    else:
        verify_reconstruction(args.root, args.preview, args.dxc)


if __name__ == "__main__":
    main()
