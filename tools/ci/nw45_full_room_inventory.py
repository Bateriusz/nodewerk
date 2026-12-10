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
import hashlib
import io
import json
from pathlib import Path
import stat
import subprocess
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
    nw.need(stat.S_ISREG(path.lstat().st_mode), f"{spec.role}: not an ordinary archive")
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


# Only read existing Git objects. An unavailable Git object / local file is
# not evidence of divergent bytes. Keep checking other independent inputs.
class Gaps:
    def __init__(self):
        self.items = []

    def read(self, label, fn, *args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (OSError, subprocess.SubprocessError):
            self.items.append(label)
            return None


def git_read(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], check=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout


def ordinary_bytes(path):
    nw.need(stat.S_ISREG(path.lstat().st_mode), "nonordinary checkout input")
    return path.read_bytes()


def stock_inventory(files, receipt):
    outputs = receipt["reader"]["outputs"]
    nw.need(set(outputs) == {*DERIVED, PE}, "incorrect reader output set")
    for name in outputs:
        nw.need(identity(files["reader/" + name]) == outputs[name], f"reader output changed: {name}")
    nw.need(outputs[PE] == {"bytes": 819200, "sha256": PE_HASH}, "obsolete stock reader")
    nw.need(receipt["reader"]["source_closure"] == CLOSURE, "incorrect reader closure")
    return outputs[PE]


def reader_closure(root, revision, gaps):
    raw = gaps.read("Git reader build closure", git_read, root, "ls-tree", "-rz", revision, "--",
                    *nw.stock.BUILD_TREE)
    if raw is None:
        return
    index = {}
    for entry in filter(None, raw.split(b"\0")):
        meta, name = entry.split(b"\t", 1)
        mode, kind, oid = meta.decode("ascii").split()
        path = name.decode("ascii")
        nw.need(mode in ("100644", "100755") and kind == "blob" and path not in index,
                "nonordinary reader build source")
        index[path] = [mode, oid]
        body = gaps.read("reader source: " + path, ordinary_bytes, root/path)
        if body is not None:
            prefix = b"blob " + str(len(body)).encode() + b"\0"
            nw.need(hashlib.sha1(prefix + body).hexdigest() == oid, "reader checkout differs: " + path)
    digest = nw.digest(json.dumps(index, sort_keys=True, separators=(",", ":")).encode())
    nw.need({"files": len(index), "sha256": digest} == CLOSURE, "current reader source closure changed")


def check_room_pin(name, graph):
    nw.need(nw.digest(graph) == nw.ISOLATED_NEAR[name], "wrong full near-camera room: " + name)
    _, _, scene, _ = nw.parsed(graph)
    nw.need((len(scene["objects"]), len(scene["lights"])) == (200, 6), "wrong full room topology: " + name)


def check_room(name, original, loaded):
    graph = nw.room_observer(original)
    check_room_pin(name, graph)
    if HISTORY.role in loaded:
        arm = "room-" + name
        nw.need(loaded[HISTORY.role][0][f"{arm}/{arm}.nwgraph"] == graph, f"{arm}: wrong full derived graph")


def paired_swatches(before, after):
    control, old_course = nw.swatch_source(before, after)
    return control, nw.intervals(control, old_course)


def historical_package(raw, source, arm, receipt, version):
    """Check stored release wire against its authenticated *historical* inventory."""
    model = nw.nwp.decode_package(raw, allow_dev=False)
    cap = model.capability
    nw.need(nw.nwp.encode_package(model) == raw and not model.history and
            cap.profile_id == nw.nwp.COMMON_PROFILE_ID and cap.emitted_shader_targets == ("cs_6_0",) and
            cap.toolchain_dxc_version == version and cap.toolchain_identity == "dxc:" + version,
            "noncanonical historical Common package")
    roles = ("CSMain", "FilmPrepare", "FilmRefit", "FilmCompose")
    tick = dict(nw.ARM_TICKS)[arm]
    record = receipt["replay"]
    nw.need(len(model.shaders) == len(record["shaders"]) == len(roles), "wrong shader count")
    for i, (entry, wire, row) in enumerate(zip(roles, model.shaders, record["shaders"], strict=True), 1):
        nw.need(wire == nw.nwp.ShaderRecord(i, entry, "cs_6_0", wire.blob, 1, nw.whole.FAMILY, 8, 8, 1)
                and (row["slot"], row["entry"], row["dxil_sha256"]) == (i, entry, nw.digest(wire.blob)),
                f"historical DXIL/descriptor differs at slot {i}")

    def ops(seq, name):
        return [tuple(arg.value for arg in op.operands) for op in seq if op.opcode == name]

    end = 2400 if arm == "swatches" else 624000
    nw.need(ops(model.initialization, "init.create_pipeline") == [(s, 1) for s in range(1, 5)] and
            [row[-1] for row in ops(model.frame, "frame.dispatch")] == [2, 3, 1, 4] and
            ops(model.frame, "frame.select_cue") == [(0, end, 0)] and
            model.frame[-1].opcode == "frame.present", "wrong historical pipeline topology")
    nw.need(receipt["tick"] == record["source_tick"] == record["global_tick"] == tick and
            record["cue_range"] == [0, end] and record["cue_local_start"] == 0 and
            receipt["source"] == identity(source) and record["source_sha256"] == nw.digest(source) and
            record["score_sha256"] == nw.digest(model.audio_song), "wrong historical source/score binding")
    return {**identity(raw), "tick": tick, "entries": roles}


def inspect(full_zip, reader_zip):
    gaps = Gaps()
    loaded = {}
    for spec, path in ((HISTORY, full_zip), (STOCK, reader_zip)):
        value = gaps.read(spec.role, read_archive, path, spec)
        if value is not None:
            loaded[spec.role] = value
    result = {"status": "UNAVAILABLE"}
    if not loaded:
        return {**result, "unavailable": gaps.items}

    revision = gaps.read("Git HEAD", git_read, ROOT, "rev-parse", "HEAD")
    if revision is not None:
        revision = revision.decode("ascii").strip()
        result["source"] = revision

    # Archive-internal facts do not depend on other archives, Git history or
    # compiler availability. Never mask a contradiction using an earlier gap.
    if STOCK.role in loaded:
        stock, current = loaded[STOCK.role]
        result["reader"] = stock_inventory(stock, current)
        if revision is not None:
            reader_closure(ROOT, revision, gaps)
            for path in nw.rs.PINNED_SETUP_INPUTS:
                blob = gaps.read("reader setup: " + path, git_read, ROOT, "show", revision + ":" + path)
                if blob is not None:
                    nw.need(nw.digest(blob) == current["setup"][path], "reader setup changed: " + path)
    if HISTORY.role in loaded:
        full, history = loaded[HISTORY.role]
        packages = {}
        for arm in ARMS:
            package = full[f"{arm}/input.nwp"]
            nw.need((len(package), nw.digest(package)) == FULL_NWP[arm] and
                    history["arms"][arm]["package"] == identity(package), f"{arm}: wrong full package")
            graph = full[f"{arm}/{arm}.nwgraph"]
            if arm != "swatches":
                check_room_pin(arm.removeprefix("room-"), graph)
            packages[arm] = historical_package(package, graph, arm,
                                               history["arms"][arm], history["dxc_version"])
        result["historical_full_package_inventory"] = packages

    # Independently anchor each original. The immutable before blob can be
    # missing in a shallow checkout; this says nothing about available after bytes.
    before = gaps.read("original before Git blob", git_read, ROOT, "cat-file", "blob", nw.BEFORE_BLOB)
    after = None if revision is None else gaps.read("original after Git blob", git_read, ROOT, "show",
                                                     revision + ":" + nw.SOURCE)
    checkout = gaps.read("editable room checkout", ordinary_bytes, ROOT/nw.SOURCE)
    for name, body in (("before", before), ("after", after), ("after", checkout)):
        if body is not None:
            nw.need(nw.digest(body) == nw.ISOLATED_ORIGINAL[name], "unexpected original " + name)
            for files, _ in loaded.values():
                nw.need(files[f"room-original-{name}.nwgraph"] == body, "wrong original " + name)
    # Each full room is a one-input transform. The pinned checkout can also
    # substantiate the after derivation, but does not replace a missing Git object.
    # Both byte sources were independently checked against the pinned after
    # digest above. A checkout-only operand can veto a conflicting derivation;
    # it cannot clear an unavailable Git object or authorize the native replay.
    after_operand = after if after is not None else checkout
    for name, body in (("before", before), ("after", after_operand)):
        if body is not None:
            gaps.read("portable room derivation: " + name, check_room, name, body, loaded)
    if before is not None and after_operand is not None:
        derived = gaps.read("paired swatch derivation", paired_swatches, before, after_operand)
        if derived is not None:
            compare_swatches(loaded, *derived)
    if HISTORY.role in loaded and STOCK.role in loaded:
        nw.need(history["dxc"] == current["dxc"] and history["dxc_version"] == current["dxc_version"],
                "historical and reader compiler identities differ")
    # observer_source / whole.lower_program call the canonical NW-02 native
    # graph-identity helper (and may build it). Do not invoke either here or
    # replace canonical identity with a historical, caller-supplied or test digest.
    return {**result, "unavailable": gaps.items + ["current canonical graph identity and source lowering",
                                                   "independent current pinned Windows DXIL replay"]}


def compare_swatches(loaded, control, intervals):
    for files, _ in loaded.values():
        nw.need(files["swatches/swatches.nwgraph"] == control and
                json.loads(files["swatch-intervals.json"]) == json.loads(nw.encode(intervals)),
                "wrong swatch or intervals")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--full-archive", required=True, type=Path)
    parser.add_argument("--reader-archive", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        result = inspect(args.full_archive, args.reader_archive)
    except (ValueError, KeyError, zipfile.BadZipFile) as exc:
        print(json.dumps({"status": "INVALID", "reason": str(exc)}))
        return 1
    print(json.dumps(result, sort_keys=True))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
