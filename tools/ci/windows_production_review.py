"""Local NW-54 production route review and fixture assembly, never CI authority."""
from __future__ import annotations

import hashlib
from pathlib import Path
import re
import shutil

from tools.ci import windows_experiment as experiment
from tools.ci import windows_experiment_seam as seam


BASELINE = "93b36b3e6b726152b1cb25b2f9ca9c9966b851dc"
WORKFLOW = ".github/workflows/ci.yml"
WINDOWS_ACTION = ".github/actions/windows-build/action.yml"
STOCK = {
    WORKFLOW: "4476bfa417f966dca025a85b1d2d2c4b51016f4661164dfcf81e6c965a79c6c2",
    WINDOWS_ACTION: "16f645ca873b47d61ecc5057d3e170094ae7159e6436856ef3e7d82152788d13",
}
STOCK_YAML_BLOB = "54a219ab5561fe656b1fbf5b1353a903dd281d36"

# Ordinals count only the YAML steps in this independently pinned source,
# rather than provider-owned setup/post steps or current-attempt job positions.
PRODUCTION = {
    "exact-setup": (1, 2, 3, 4, 5),
    "template-build": (6, 7),
    "template-export": (8, 9, 10, 11),
    "film-probe": (12, 13, 14, 15, 16),
    "canonical": (17, 18, 19, 20),
    "native-dispatch": (21,),
    "readback": (22, 23),
    "cube-single": (24, 25, 26, 27),
    "cube-profiles": (28, 29, 31, 32, 33, 34, 35, 36),
    "historic-pr70": (30, 37, 38, 39, 40, 43, 44),
    "native-payload": (41, 42),
    "ray-diagnostic": (45, 46),
    "inspection": (47,),
    "delivery": (48, 49, 50, 51, 52, 53, 54, 55, 56),
    "diagnostic-sibling": (57, 58),
    "profile-retention": (59,),
    "nw23": (60, 61, 62),
    "production-receipt": (63,),
}
VERDICT = {"native-payload": (8, 9, 10), "cube-single": (11, 12),
           "cube-profiles": (13, 14, 15, 16, 17, 18, 19)}
PYTHON_STEPS_ANCHORS = {
    3: "tools/ci/product_plan.py check",
    5: "./.github/actions/windows-build",
    6: "cmake --preset nw07-release -DNW_ENFORCE_PINNED_TOOLCHAIN=ON",
    7: "cmake --build --preset nw07-release --target nw_procedural_image_player --parallel 2",
    8: "tools/ci/release_inputs.py stage",
    9: "tools/ci/payload.py seal release-template",
    12: "nw11_capability_probe",
    17: "Export both real production artifacts and compare SHA-256 and dependencies",
    21: "tools/ci/native_production.py native",
    22: "tools/film_readback.py --out build/scalable-readback",
    24: "tools/nodewerkc.py export productions/nw20/the_cube.nwgraph",
    41: 'tools/ci/payload.py seal native-common',
    45: "Export targeted native ray diagnostic",
    47: "tools/ci/native_production.py inspection",
    63: "tools/ci/product_plan.py receipt --job windows-production",
}


def sha_bytes(raw):
    return hashlib.sha256(raw).hexdigest()


def expected_files(repo):
    return {name: (repo / name).read_bytes() for name in STOCK}


def pinned_steps(files):
    """Recognize exact stock bytes after CRLF normalization, then split this format.

    Nothing equivalent is inferred about unfamiliar YAML formatting or jobs.
    This deliberately also rejects later guarded workflow insertion until reviewed.
    """
    seam.require(experiment.closed(files, STOCK), "incomplete production stock source")
    normalized = {}
    for name, fingerprint in STOCK.items():
        raw = files[name]
        seam.require(type(raw) is bytes and len(raw) <= 500_000, "invalid stock route bytes")
        raw = raw.replace(b"\r\n", b"\n")
        seam.require(sha_bytes(raw) == fingerprint, f"recognized stock source changed: {name}")
        normalized[name] = raw.decode("utf-8")

    def split(job):
        # Safe only on byte-verified source above; no general YAML parser.
        marker = f"\n  {job}:\n"
        text = normalized[WORKFLOW]
        seam.require(text.count(marker) == 1, "stock job not unique")
        block = re.split(r"\n  [a-z0-9-]+:\n", text.split(marker, 1)[1], maxsplit=1)[0]
        body = block.split("\n    steps:\n", 1)[1]
        body = re.split(r"(?m)^    [a-z][a-z-]*:", body, maxsplit=1)[0]
        return re.split(r"(?m)^    - ", body)[1:]

    production, verdict = split("windows-production"), split("ci-verdict")
    slots = [i for ids in PRODUCTION.values() for i in ids]
    seam.require(len(production) == len(slots) == len(set(slots)) == 63
                 and set(slots) == set(range(1, 64)) and len(verdict) == 33
                 and all(anchor in production[i-1] for i, anchor in PYTHON_STEPS_ANCHORS.items())
                 and "tools/ci/native_production.py verify-set" in verdict[9]
                 and "tools/ci/payload.py verify native-common" in verdict[8],
                 "pinned production sources do not match reviewed leaf catalogue")
    return {"windows-production": production, "ci-verdict": verdict}


def selected_groups(plan):
    groups = plan["groups"]
    keys = ("film", "native", "studio", "geometry", "compact", "gpu", "canonical", "inspection")
    seam.require(all(type(groups.get(k)) is bool for k in keys)
                 and plan["jobs"]["windows-production"] is True
                 and all(type(plan.get(k)) is bool for k in ("cube_player", "release_template"))
                 and groups["native"] and groups["film"] and plan["release_template"]
                 and plan["jobs"]["windows-nw23-proof"] is False,
                 "not a supported full native/readback ordinary production slice")
    profiles = plan["cube_target"]["profiles"] if plan["cube_player"] else []
    seam.require(profiles in ([], ["1080p", "1440p", "2160p"]), "unknown stock Cube profile shape")
    return {
        "exact-setup", "template-build", "template-export", "native-dispatch", "readback",
        "native-payload", "ray-diagnostic", "profile-retention", "production-receipt",
        *({"film-probe"} if not groups["gpu"] else set()),
        *({"canonical", "diagnostic-sibling"} if groups["canonical"] else set()),
        *({"inspection"} if groups["inspection"] else set()),
        *({"cube-profiles" if profiles else "cube-single"} if plan["cube_player"] else set()),
    }


def production_fixture_spec(plan, identity, configs, variant, files):
    steps = pinned_steps(files)
    spec = experiment.describe(plan, identity, configs)
    seam.require(identity["stock_yaml"] == STOCK_YAML_BLOB
                 and variant in spec["policies"] and spec["policies"][variant]["kind"] == "production-target",
                 "production review does not identify the pinned workflow or reviewed variant")
    groups = selected_groups(plan)
    original_targets = {t["id"]: t for t in plan["targets"]}
    targets = {}
    for owner, nodes in spec["arms"][variant].items():
        if owner.startswith("production-target."):
            for node in nodes:
                prefix, separator, name = node.partition(":")
                seam.require(prefix == "production-target" and separator and name in original_targets
                             and name not in targets, "invalid production target placement")
                targets[name] = owner
    seam.require(targets.keys() == original_targets.keys(), "missing target placement")
    result = {}

    def leaf(job, number, group, owner):
        content = steps[job][number - 1]
        key = f"{job}:{number:02}"
        seam.require(key not in result, "stock leaf scheduled more than once")
        result[key] = {"owner": owner, "group": group, "command": sha_bytes(content.encode("utf-8")),
                       "mode": "optional-evidence" if number == 59 and job == "windows-production"
                               else "required"}

    for group in sorted(groups):
        if group == "native-dispatch":
            # In the proposed variant the original stock dispatcher is
            # replaced, not rerun alongside its per-target children.
            continue
        if group in ("template-build", "template-export"):
            owner = "release-template"
        elif group == "readback":
            owner = "readback-1440p"
        elif group == "native-payload":
            owner = "native-aggregate"
        else:
            owner = "windows-production-residual"
        for i in PRODUCTION[group]:
            leaf("windows-production", i, group, owner)
        for i in VERDICT.get(group, ()):
            leaf("ci-verdict", i, group, "independent-stock-verify")
    for name, owner in targets.items():
        result["target:" + name] = {"owner": owner, "group": "native-target", "mode": "required",
                                   "command": experiment.digest({
                                       "stock_dispatch": sha_bytes(steps["windows-production"][20].encode("utf-8")),
                                       "entry": "native_production.build_native_target",
                                       "build_only": True, "target": original_targets[name]})}
    # This is leaf accounting, not launch authorization. A real native-dispatch
    # match would additionally need verified proof of target effect and worker.
    # This records a design substitution, not a proof that a target worker
    # actually ran the stock invocations or produced a qualified native PE.
    replaced = {"windows-production:21": {
        "command": sha_bytes(steps["windows-production"][20].encode("utf-8")),
        "by": sorted(k for k, leaf in result.items()
                     if leaf["group"] in ("native-target", "native-payload")),
    }}
    value = {"baseline": BASELINE, "experiment": spec["digest"], "variant": variant,
             "identity": identity, "leaves": result, "replaced": replaced}
    return value | {"digest": experiment.digest(value)}


def check_fixture_outcomes(plan, identity, configs, variant, files, outcomes):
    expected = production_fixture_spec(plan, identity, configs, variant, files)
    leaves = expected["leaves"]
    seam.require(type(outcomes) is list and len(outcomes) == len(leaves), "incomplete leaf outcome inventory")
    seen = set()
    for row in outcomes:
        seam.require(experiment.closed(row, ("scope", "leaf", "owner", "command", "conclusion"))
                     and type(row["leaf"]) is str and row["leaf"] in leaves and row["leaf"] not in seen
                     and row["scope"] == expected["digest"], "duplicate or foreign production leaf outcome")
        leaf = leaves[row["leaf"]]
        acceptable = {"success"} if leaf["mode"] == "required" else {"success", "no-files"}
        seam.require(row["owner"] == leaf["owner"] and row["command"] == leaf["command"]
                     and type(row["conclusion"]) is str and row["conclusion"] in acceptable,
                     "selected production command did not match its verified owner/outcome")
        seen.add(row["leaf"])
    return {"enabled": False, "leaves": len(seen), "claim": "local non-authority fixture outcomes only"}


def assemble_production_fixture(plan, identity, configs, variant, files, evidence, output):
    """Exercise real ordinary stock assembly and independent verification.

    Caller invokes only on previously verified private fixture paths. This
    method does not authenticate GitHub upload/producer identities or launch.
    """
    from tools.ci import native_production
    import payload

    expected = production_fixture_spec(plan, identity, configs, variant, files)
    by_lane = {}
    for name, leaf in expected["leaves"].items():
        if leaf["group"] == "native-target":
            by_lane.setdefault(leaf["owner"], set()).add(name.removeprefix("target:"))
    seam.fresh_path(output)
    seam.require(experiment.closed(evidence, by_lane), "partial or foreign production shard set")
    sources, inventories = {}, {}
    for lane, names in by_lane.items():
        row = evidence[lane]
        seam.require(experiment.closed(row, ("scope", "targets")) and row["scope"] == expected["digest"]
                     and experiment.closed(row["targets"], names), "foreign or incomplete target set")
        for name, item in row["targets"].items():
            seam.require(experiment.closed(item, ("path", "files")) and isinstance(item["path"], Path),
                         "malformed target artifact")
            source = item["path"]
            seam.require(source.is_absolute() and source.resolve() == source
                         and source.is_dir() and not output.is_relative_to(source)
                         and not any(source.is_relative_to(p) or p.is_relative_to(source) for p in sources.values())
                         and not any(seam.is_link(p) or not (p.is_file() or p.is_dir())
                                     for p in source.rglob("*"))
                         and not (source / payload.FILE).exists()
                         and payload.inventory(source) == item["files"],
                         "linked, aliased or tampered target artifact")
            sources[name] = source
            inventories[name] = item["files"]
    # Isolate closure before output exists. Full PE verification belongs to
    # the unchanged stock verifier; a caller must never substitute this for it.
    (output / "targets").mkdir(parents=True)
    for name, source in sources.items():
        target = output / "targets" / name
        shutil.copytree(source, target, symlinks=True)
        seam.require(not any(seam.is_link(p) for p in target.rglob("*"))
                     and not (target / payload.FILE).exists()
                     and payload.inventory(target) == inventories[name],
                     "target bytes changed during fixture assembly")
    native_production.assemble(plan, output)
    native_production.verify_set(plan, output, build_only=True)
