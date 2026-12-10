"""Audit the two enrolled NW-45 archives without running a player or compiler.

The stock reader is in the current-tree archive; the three full input candidates
are in the earlier failed run. Never substitute the isolated rooms. Exit 2
means evidence is missing, exit 1 means evidence disagrees. This first stage
does not emit INPUTS_AUTHENTICATED: it has no independent current Windows
compiler replay for the full program.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import io
import json
from pathlib import Path
import stat
import subprocess
import tempfile
import zipfile

import nw45_rounded_rect_native as nw

ROOT = nw.ROOT
ARMS = ("swatches", "room-before", "room-after")
DERIVED = tuple(nw.stock.DERIVED)
PE = "nodewerk-studio-preview.exe"
COMMON = {"receipt.json", "room-original-before.nwgraph", "room-original-after.nwgraph",
          "swatch-intervals.json"}
for arm in ARMS:
    COMMON.update((f"{arm}/{arm}.nwgraph", f"{arm}/input.nwp"))
OBSERVED = {"events.jsonl", "stats.json", "stderr.txt"}
SWATCH = {f"swatches/{name}" for name in (*OBSERVED, "presented.png", "tick_0.rgba32f")}
READER = {f"reader/{name}" for name in (*DERIVED, PE)}


@dataclass(frozen=True)
class Archive:
    role: str
    size: int
    digest: str
    receipt: str
    run: str
    commit: str
    tree: str
    names: frozenset[str]


HISTORY = Archive(
    nw.ROLE, 194601, "11abc94484c37e0d250a9809257aa76297eca187ca77288cc9fc4616929e37b1",
    "f4559376533d21b864e3fb95bf1a0a0865d570883c3adf006aeca9a917ed0477", "48545624736",
    "a9719a758282330e2968ccf62eb599fc66dba207", "581b0e22ea1a3740178c8e9417c931f93894ea74",
    frozenset(COMMON | SWATCH | {f"room-before/{name}" for name in OBSERVED}))
STOCK = Archive(
    nw.ISOLATED_ROLE, 967392, "e07d00cbfce454a3705636e0830f4056cb50cd0a162854acaa07f0708c12b216",
    "29b9e3c9c779f71075da1ccdc3bb705b9b382e0b2d84a79cd811b9e6f77ea9b8", "48602210142",
    "8857ed179122b880d8a9d770d4a8e73e70a0075f", "bd8472120bdc6277427c98033891ba1f74a2e1eb",
    frozenset(COMMON | SWATCH | READER | {"frozen-wall-roi.json"} |
              {f"{arm}/{name}" for arm in ARMS[1:] for name in (*OBSERVED, "presented.png", "tick_540000.rgba32f")}))
FULL_NWP = {"swatches": (79130, "c60598d321484f0ecd1ed392e1850dae9053e1e42656a41bb00082809e978c52"),
            "room-before": (115038, "78834095eb1471e4b13d90635cb5d37c2cf9d467912735363526b8b7f7e06a89"),
            "room-after": (116078, "5069eccc023f1afe5c5d29db50c1edb5d476addcb3b41291e526995886480213")}
PE_HASH = "e189899babf1b38cfa3eabd583c60e1ae998f0ffc20f6b9524a92e67429f0215"
CLOSURE = {"files": 162, "sha256": "77c9a4f8b9bde2bba617b1bab44440176a2b86b7c5000c1bf5d3b4faab939644"}


def identity(raw):
    return {"bytes": len(raw), "sha256": nw.digest(raw)}


def members(data, names):
    """No extraction; accept exactly the fixed inventory, including full path."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        rows = archive.infolist()
        nw.need(len(rows) == len(names) and {r.filename for r in rows} == names,
                "unexpected or duplicate archive member")
        for r in rows:
            nw.need(r.orig_filename == r.filename and not r.is_dir() and
                    stat.S_IFMT(r.external_attr >> 16) in (0, stat.S_IFREG),
                    "nonordinary archive member")
        return {r.filename: archive.read(r) for r in rows}  # CRC checked by ZipFile


def read_archive(path, spec):
    nw.need(not path.is_symlink() and path.is_file(), f"{spec.role}: not an ordinary archive")
    with path.open("rb") as stream:
        raw = stream.read(spec.size + 1)
    nw.need(len(raw) == spec.size and nw.digest(raw) == spec.digest, f"{spec.role}: service ZIP mismatch")
    files = members(raw, spec.names)
    nw.need(nw.digest(files["receipt.json"]) == spec.receipt, f"{spec.role}: receipt mismatch")
    receipt = json.loads(files["receipt.json"])
    nw.need((receipt["role"], receipt["workflow_run"], receipt["workflow_attempt"],
             receipt["source_commit"], receipt["source_tree"]) ==
            (spec.role, spec.run, "1", spec.commit, spec.tree), f"{spec.role}: wrong provenance")
    nw.need(receipt["arm_order"] == list(ARMS) and receipt["extent"] == [160, 90],
            f"{spec.role}: wrong arm sequence or extent")
    return files, receipt


def stock_inventory(files, receipt, root, revision):
    actual = nw.stock.reader_sources(root, revision, checkout=root)
    nw.need(actual == CLOSURE == receipt["reader"]["source_closure"], "current reader source closure changed")
    outputs = receipt["reader"]["outputs"]
    nw.need(set(outputs) == {*DERIVED, PE}, "incorrect reader output set")
    for name in outputs:
        nw.need(identity(files["reader/" + name]) == outputs[name], f"reader output changed: {name}")
    nw.need(outputs[PE] == {"bytes": 819200, "sha256": PE_HASH}, "obsolete stock reader")
    return outputs[PE]


def sources(root, revision):
    before, after = nw.source_pair(root, revision)
    nw.need(nw.digest(after) == nw.ISOLATED_ORIGINAL["after"], "unexpected editable room revision")
    control, old_course = nw.swatch_source(before, after)
    graphs = {"swatches": control}
    for arm, original in zip(ARMS[1:], (before, after), strict=True):
        graph = nw.room_observer(original)
        _, _, scene, _ = nw.parsed(graph)
        nw.need(nw.digest(graph) == nw.ISOLATED_NEAR[arm.removeprefix("room-")] and
                (len(scene["objects"]), len(scene["lights"])) == (200, 6), "not the full near-camera room")
        graphs[arm] = graph
    return (before, after), graphs, nw.intervals(control, old_course)


def compare_lowering(raw, graph_path, historical):
    """Verify live CPU lowering and HLSL roles, not a fresh DXIL compile."""
    doc, program = nw.observer_source(graph_path)
    atlas = nw.whole.overlay_atlas(program, nw.EXTENT, observer=True)
    res, params, init, frame, root, shaders, _ = nw.whole.lower_program(
        doc, program, atlas, nw.EXTENT, observer=True)
    package = nw.nwp.decode_package(raw, allow_dev=False)
    nw.need(nw.nwp.encode_package(package) == raw and not package.history and
            package.capability.profile_id == nw.nwp.COMMON_PROFILE_ID and
            package.capability.emitted_shader_targets == ("cs_6_0",), "noncanonical Common package")
    nw.need((list(package.resources), list(package.parameters), list(package.initialization),
             list(package.frame), list(package.root_signatures), package.audio_song) ==
            (res, params, init, frame, [root], program.score), "current package lowering differs")
    nw.need(len(shaders) == len(package.shaders) == len(historical["shaders"]), "shader count differs")
    entries = []
    for i, (src, wire, record) in enumerate(zip(shaders, package.shaders, historical["shaders"], strict=True), 1):
        nw.need(wire == nw.nwp.ShaderRecord(i, src.entry_point, src.target, wire.blob, 1, nw.whole.FAMILY,
                                           *src.thread_group), f"current shader descriptor differs at {i}")
        row = {"slot": i, "entry": src.entry_point, "hlsl_sha256": src.hlsl_sha256,
               "dxil_sha256": nw.digest(wire.blob)}
        nw.need(row == record, f"current HLSL / historical DXIL inventory differs at slot {i}")
        entries.append(row["entry"])
    nw.need(set(entries) == {"CSMain", "FilmPrepare", "FilmRefit", "FilmCompose"}, "wrong Common shader roles")
    cue, = nw.authored_cues(program)
    tick = dict(nw.ARM_TICKS)[graph_path.stem]
    nw.need(cue.begin <= tick < cue.end and tick - cue.begin + cue.local_start ==
            historical["source_tick"] == historical["global_tick"] == tick, "wrong playback coordinate")
    return entries


def inspect(full_zip, reader_zip):
    loaded, missing = {}, []
    for spec, path in ((HISTORY, full_zip), (STOCK, reader_zip)):
        if not path.exists() and not path.is_symlink():
            missing.append(spec.role)
        else:
            loaded[spec.role] = read_archive(path, spec)
    if missing:
        return {"status": "UNAVAILABLE", "missing_archives": missing}
    full, history = loaded[HISTORY.role]
    stock, current = loaded[STOCK.role]
    revision = nw.rs.git(ROOT, "rev-parse", "HEAD").decode("ascii").strip()
    reader = stock_inventory(stock, current, ROOT, revision)
    setup = {p: nw.digest(nw.rs.git(ROOT, "show", f"{revision}:{p}")) for p in nw.rs.PINNED_SETUP_INPUTS}
    nw.need(current["setup"] == setup, "reader setup differs from current pinned build inputs")
    if subprocess.run(["git", "-C", str(ROOT), "cat-file", "-e", nw.BEFORE_BLOB + "^{blob}"],
                      capture_output=True, check=False).returncode:
        return {"status": "UNAVAILABLE", "reason": "original before Git blob unavailable"}
    originals, graphs, rows = sources(ROOT, revision)
    for role, original in zip(("before", "after"), originals, strict=True):
        path = f"room-original-{role}.nwgraph"
        nw.need(full[path] == stock[path] == original, "original room bytes differ from Git")
    nw.need(full["swatch-intervals.json"] == stock["swatch-intervals.json"] and
            json.loads(full["swatch-intervals.json"]) == json.loads(nw.encode(rows)), "wrong swatch intervals")
    nw.need(history["dxc"] == current["dxc"] and history["dxc_version"] == current["dxc_version"],
            "historical and reader compiler identities differ")
    packages = {}
    with tempfile.TemporaryDirectory() as tmp:
        for arm in ARMS:
            package = full[f"{arm}/input.nwp"]
            nw.need((len(package), nw.digest(package)) == FULL_NWP[arm] and
                    history["arms"][arm]["package"] == identity(package), f"{arm}: wrong full package")
            name = f"{arm}/{arm}.nwgraph"
            nw.need(full[name] == graphs[arm], f"{arm}: wrong derived graph")
            graph = Path(tmp) / (arm + ".nwgraph")
            graph.write_bytes(graphs[arm])
            entries = compare_lowering(package, graph, history["arms"][arm]["replay"])
            packages[arm] = {**identity(package), "tick": dict(nw.ARM_TICKS)[arm], "entries": entries}
    return {"status": "UNAVAILABLE", "reason": "current independent pinned Windows DXIL replay missing",
            "source": revision, "reader": reader, "full_package_inventory": packages}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--full-archive", required=True, type=Path)
    parser.add_argument("--reader-archive", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        result = inspect(args.full_archive, args.reader_archive)
    except (ValueError, KeyError, OSError, zipfile.BadZipFile) as exc:
        print(json.dumps({"status": "INVALID", "reason": str(exc)}))
        return 1
    print(json.dumps(result, sort_keys=True))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
