"""Ordinary native UHD exports and CPU-only decoder proof for integration CI.

This role has two Common cases, not a production catalog or a shipping event.
The independent Linux verifier reopens authored source, NWP and embedded PE.
Neither invocation executes a delivered player or claims a rendered frame.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

import production_distribution as shipping

ROOT = shipping.ROOT
ROLE = "native-uhd-offline-qualification.v1"
CASES = ("nw14.hotel_corridor.native", "nw15.latchkey")
PROFILE = shipping.PROFILES[2]
RECEIPT = "receipt.json"
CHECKER = "evidence/nw06_capability_check.exe"
SCOPE = ("Two ordinary Common UHD exports, real Windows linking and CPU-only native "
         "package/capability validation. Independent source/package/PE reassembly; "
         "no player execution, rendered frames, GPU allocation, physical RTX, audio "
         "output, visual fidelity or production publication acceptance.")


def request(source, repo=ROOT, environ=None):
    env = os.environ if environ is None else environ
    need = shipping.need
    need(isinstance(source, str) and shipping.HEX40.fullmatch(source) is not None,
         "full qualification source SHA required")
    need(env.get("GITHUB_SHA") == source and
         shipping.git(repo, "rev-parse", "HEAD").decode().strip() == source,
         "qualification checkout/event/source differ")
    repository, run, attempt, event, ref = (env.get(key, "") for key in (
        "GITHUB_REPOSITORY", "GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT", "GITHUB_EVENT_NAME", "GITHUB_REF"))
    need(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*", repository) is not None,
         "qualification repository required")
    need(all(re.fullmatch(r"[1-9][0-9]{0,19}", value) for value in (run, attempt)),
         "qualification run and attempt required")
    need(event in {"pull_request", "workflow_dispatch", "schedule"}, "unsupported qualification event")
    if event == "pull_request":
        need(re.fullmatch(r"refs/pull/[1-9][0-9]*/merge", ref) is not None, "qualification requires the tested PR merge")
    else:
        need(ref.startswith("refs/heads/") and len(ref) > len("refs/heads/"), "qualification branch required")
    catalog = shipping.catalog(repo, source)
    targets = [shipping.selected({"targets": catalog}, identifier) for identifier in CASES]
    need(all(target["kind"] == "native" for target in targets), "qualification source role changed")
    from release_sample_delivery import toolchain
    value = {"version": 1, "role": ROLE, "source": source,
        "tree": shipping.git(repo, "rev-parse", source + "^{tree}").decode().strip(),
        "repository": repository, "run": run, "attempt": attempt, "event": event, "ref": ref,
        "toolchain": toolchain(repo, source), "profile": PROFILE, "targets": targets}
    shipping.verify_checkout_sources(repo, targets)
    return value


def guide(value):
    return ("# Native UHD offline integration proof\n\n" + SCOPE + "\n\n"
            "The two target directories retain original editable source, an explicitly projected "
            "3840 x 2160 graph, and its Common Windows executable, NWP and link manifest. "
            "The CPU-only checker is retained under evidence. SHA256.txt lists all other "
            "delivered files; receipt.json binds the exact source, workflow run and attempt.\n\n"
            f"Source: `{value['source']}`. Run: `{value['run']}`, attempt `{value['attempt']}`.\n").encode()


def checker_output(package):
    return ("NW06_NATIVE_CAPABILITY_OK "
            f"descriptors={package.capability.max_cbv_srv_uav_descriptors_per_frame} "
            f"root_dwords={package.capability.max_root_signature_dword_cost}\n")


def expected_files(value, repo):
    names = {CHECKER, "README.md", "SHA256.txt"}
    for target in value["targets"]:
        prefix = "targets/" + target["id"] + "/"
        names.update(prefix + "source/" + entry["name"] for entry in target["inputs"].values())
        if target["graph_authority"] == "derived-from-tracked-json":
            definition, _, _ = shipping.native_source(repo, value, target)
            names.add(prefix + "source/" + definition["graph"])
        names.add(prefix + "UHD/projected.nwgraph")
        names.update(prefix + "UHD/common/" + name for name in (
            "nodewerk-player.exe", "common.nwp", "link-manifest.json"))
    return names


def build(source, out, template, dxc, repo=ROOT):
    value = request(source, repo)
    shipping.need(os.name == "nt", "ordinary UHD qualification requires the pinned Windows builder")
    import nwp_package as nwp
    import nw05_export as exporter
    import nw13_artifact_measure as measurement
    import nw13_physical_inspection as inspection
    from ci import native_build, release_inputs, runner_budget
    jobs = runner_budget.build_slots()

    out = Path(out).absolute()
    template, dxc = Path(template).resolve(strict=True), Path(dxc).resolve(strict=True)
    shipping.need(not out.exists() and not out.is_symlink() and template.is_file() and dxc.is_file(),
                  "new qualification destination, release template and DXC required")
    template_root = exporter._cmake_build_root_from_template(template)
    facts = release_inputs.configuration(template_root)
    shipping.verify_build_facts(facts, value, repo, native=True)
    entries = release_inputs.cache_entries(template_root)
    cmake = Path(entries["CMAKE_COMMAND"][1])
    shipping.need(cmake.is_absolute() and cmake.is_file() and cmake.name.lower() == "cmake.exe",
                  "release template must name the actual CMake executable")
    subprocess.run([str(cmake), "--build", str(template_root), "--target", "nw06_capability_check",
                    "--parallel", str(jobs)], cwd=repo, check=True, timeout=300)
    checker = template_root / "nw06_capability_check.exe"
    shipping.need(checker.is_file() and not checker.is_symlink(), "native CPU-only checker was not built")
    shipping.need(shipping.same(facts, release_inputs.configuration(template_root)),
                  "CPU-only checker changed the pinned release configuration")
    out.mkdir(parents=True)
    shipping.ordinary_root(out)
    shipping.write_new(out, CHECKER, checker.read_bytes())
    rows = {}
    with tempfile.TemporaryDirectory(prefix="native-uhd-qualification-") as temporary:
        work = shipping.owned_scratch_root(temporary)
        with native_build.controlled_exports(repo, template, dxc, "native-uhd.shared-digest-helper", build_jobs=jobs):
            for target in value["targets"]:
                local, staged = work / target["id"], out / "targets" / target["id"]
                local.mkdir()
                staged.mkdir(parents=True)
                shipping.stage_sources(repo, target, staged)
                definition, original, _ = shipping.native_source(repo, value, target)
                if target["graph_authority"] == "derived-from-tracked-json":
                    shipping.write_new(staged, "source/" + definition["graph"], original)
                graph, audio, projection = shipping.project_native(repo, value, target, PROFILE, local)
                shipping.write_new(staged, "UHD/projected.nwgraph", graph.read_bytes())
                result = measurement._export(graph, local / "export", local / "build", template, dxc, audio,
                                             revision=source)
                observed = measurement._description(result)
                inspection.retain_arm_members(local / "export", observed)
                for source_name, name in ((shipping.members.PLAYER, "nodewerk-player.exe"),
                                         ("common.nwp", "common.nwp"), ("link-manifest.json", "link-manifest.json")):
                    shipping.write_new(staged, "UHD/common/" + name, (local / "export" / source_name).read_bytes())
                package_path = staged / "UHD/common/common.nwp"
                model = nwp.decode_package(package_path.read_bytes(), allow_dev=False)
                checked = subprocess.run([str(checker), str(package_path)], cwd=repo, check=True,
                                         capture_output=True, text=True, timeout=30)
                shipping.need(checked.stdout == checker_output(model) and not checked.stderr,
                              "native CPU-only checker did not validate the actual UHD package")
                rows[target["id"]] = {"profile": {"projection": projection, "arms": {"common": {
                    "directory": "UHD/common", "independent_build": "UHD/common", "content": observed,
                    "inbox_imports": shipping.pe_imports(staged / "UHD/common/nodewerk-player.exe")}}},
                    "native_decoder": {"exit_code": 0, "stdout": checked.stdout, "stderr": checked.stderr}}
    shipping.write_new(out, "README.md", guide(value))
    hashes = shipping.inventory(out)
    shipping.write_new(out, "SHA256.txt", "".join(h + "  " + p + "\n" for p, h in hashes.items()).encode())
    receipt = {**value, "state": "unqualified-build-input", "scope": SCOPE, "build_facts": facts,
               "checker_sha256": shipping.members.sha(out / CHECKER), "cases": rows,
               "files": shipping.inventory(out)}
    shipping.need(set(receipt["files"]) == expected_files(value, repo), "unexpected qualification output")
    shipping.write_new(out, RECEIPT, shipping.encode(receipt))
    return {"role": ROLE, "source": source, "run": value["run"], "attempt": value["attempt"],
            "state": "unqualified-build-input", "receipt_sha256": shipping.members.sha(out / RECEIPT)}


def verify(source, root, receipt_sha256, repo=ROOT):
    import nwp_package as nwp
    value = request(source, repo)
    root = shipping.ordinary_root(root)
    shipping.need(isinstance(receipt_sha256, str) and shipping.HEX64.fullmatch(receipt_sha256) is not None
                  and shipping.members.sha(root / RECEIPT) == receipt_sha256,
                  "qualification receipt differs from the independent job output")
    receipt = shipping.object_json(shipping.members.member(root, RECEIPT).read_bytes())
    expected = {**value, "state": "unqualified-build-input", "scope": SCOPE}
    shipping.need(set(receipt) == {*expected, "build_facts", "checker_sha256", "cases", "files"}
                  and all(shipping.same(receipt[key], item) for key, item in expected.items()),
                  "qualification receipt source/run/attempt/scope differs")
    files = shipping.inventory(root, excluded=(RECEIPT,))
    shipping.need(set(files) == expected_files(value, repo) and shipping.same(receipt["files"], files),
                  "missing, additional or changed qualification file")
    hashes = "".join(h + "  " + p + "\n" for p, h in files.items() if p != "SHA256.txt").encode()
    shipping.need(shipping.members.member(root, "SHA256.txt").read_bytes() == hashes and
                  shipping.members.member(root, "README.md").read_bytes() == guide(value),
                  "qualification file inventory or declared scope differs")
    shipping.need(receipt["checker_sha256"] == files[CHECKER], "native checker identity differs")
    shipping.pe_imports(root / CHECKER)
    shipping.verify_build_facts(receipt["build_facts"], value, repo, native=True)
    shipping.need(isinstance(receipt["cases"], dict) and set(receipt["cases"]) == set(CASES),
                  "qualification case inventory differs")
    with tempfile.TemporaryDirectory(prefix="native-uhd-reopen-") as temporary:
        scratch = shipping.owned_scratch_root(temporary)
        for target in value["targets"]:
            row = receipt["cases"][target["id"]]
            shipping.need(isinstance(row, dict) and set(row) == {"profile", "native_decoder"},
                          "malformed qualification case")
            staged = root / "targets" / target["id"]
            shipping.verify_sources(repo, target, staged)
            if target["graph_authority"] == "derived-from-tracked-json":
                definition, original, _ = shipping.native_source(repo, value, target)
                shipping.need(shipping.members.member(staged, "source/" + definition["graph"]).read_bytes() == original,
                              "qualification derived source differs")
            local = scratch / target["id"]
            local.mkdir()
            shipping.verify_native(repo, value, target, staged, PROFILE, row["profile"], local,
                                   expected_arms=("common",))
            model = nwp.decode_package(shipping.members.member(staged, "UHD/common/common.nwp").read_bytes(), allow_dev=False)
            shipping.need(shipping.same(row["native_decoder"],
                          {"exit_code": 0, "stdout": checker_output(model), "stderr": ""}),
                          "native CPU-only decoder receipt differs from the actual package")
    return {"role": ROLE, "source": source, "run": value["run"], "attempt": value["attempt"],
            "receipt_sha256": receipt_sha256, "cases": list(CASES), "status": "offline-verified"}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("build", "verify"):
        child = commands.add_parser(command)
        child.add_argument("--source", required=True)
        child.add_argument("--out" if command == "build" else "--root", type=Path, required=True)
        if command == "build":
            child.add_argument("--template", type=Path, required=True)
            child.add_argument("--dxc", type=Path, required=True)
        else:
            child.add_argument("--receipt-sha256", required=True)
    args = parser.parse_args(argv)
    try:
        result = (build(args.source, args.out, args.template, args.dxc) if args.command == "build"
                  else verify(args.source, args.root, args.receipt_sha256))
        print(json.dumps(result, sort_keys=True, allow_nan=False))
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as error:
        parser.exit(1, "native UHD qualification rejected: " + str(error) + "\n")


if __name__ == "__main__":
    main()
