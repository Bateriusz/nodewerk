"""Additive #218 source and capture-fixture contract; no native or hosted entry."""
from __future__ import annotations

import argparse
from copy import deepcopy
from dataclasses import replace
from fractions import Fraction
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "ci"))
import start004_projection_native as stock

SOURCE_API = "nodewerk.start004-small-source.v1"
CAPTURE_FIXTURE_API = "nodewerk.start004-small-capture-fixture.v1"
REVIEW_API = "nodewerk.start004-small-fixture-review.v1"
BASE = "a875904884f52fc455e301bd6efb0287c161e6c7"
BASE_TREE = "8c6c2a58087449bfd4ba14c2bd76e252d3381fb5"
PINNED = {
    "fixtures/whole_film/projection-translation/neutral.nwgraph": "e5eb089101d50649b63f051bb912be81ebeb218d",
    "tools/ci/start004_projection_native.py": "0159ba4d737c62b391b431858816b26488aba86a",
    "tools/ci/bunt_film_native.py": "fad5b2d676f9a9a814fd79b3b5cb7374c45c15ca",
}
ROLES = ("neutral", "neutral-edited", "neutral-wrong-clock")
TICK, WIDTH, HEIGHT, FRAME_BYTES = 10000, 64, 48, 64*48*16
FENCE_MS = 5000
SHA = re.compile(r"[a-f0-9]{40}")
HASH = re.compile(r"[a-f0-9]{64}")
COLOR_FAILURE = re.compile(r"start004 projection: neutral authored endpoint color differs at pixel (\d+)")


def require(value, problem):
    if not value:
        raise ValueError(problem)


def closed(row, keys):
    return type(row) is dict and set(row) == set(keys)


def matches(rule, value):
    return type(value) is str and rule.fullmatch(value) is not None


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def load_json(path, *, bound=64*1024):
    def pairs(fields):
        value = dict(fields)
        require(len(value) == len(fields), "duplicate source/capture field")
        return value
    return json.loads(read_exact(path, bound), object_pairs_hook=pairs)


def ordinary(path):
    return path.is_absolute() and path.resolve() == path and not path.is_symlink() and path.is_file()


def read_exact(path, bounds):
    require(ordinary(path), "missing or linked fixture input")
    with path.open("rb") as stream:
        raw = stream.read(bounds + 1)
    require(len(raw) <= bounds, "fixture input exceeds byte bound")
    return raw


def authenticated_checkout(revision, tree, *, root=ROOT):
    require(matches(SHA, revision) and matches(SHA, tree), "invalid expected Git revision/tree")
    require(root.is_absolute() and root.resolve() == root and root.is_dir(), "invalid checkout root")
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    def git(*argv):
        return subprocess.check_output(["git", "-C", str(root), *argv],
                                       text=True, env=env, timeout=30).strip()
    require(Path(git("rev-parse", "--show-toplevel")).resolve() == root
            and git("rev-parse", "HEAD") == revision and git("rev-parse", "HEAD^{tree}") == tree
            and not git("status", "--porcelain=v1", "--untracked-files=all"), "not the exact clean planned checkout")
    for relative, blob in PINNED.items():
        name = root / relative
        require(ordinary(name) and git("rev-parse", f"HEAD:{relative}") == blob
                and git("hash-object", "--path", relative, relative) == blob,
                f"pinned start004 input changed: {relative}")
    return {"revision": revision, "tree": tree}


def track(*, edited=False, wrong=False):
    return {
        "version": 2, "pass": 1, "stage": 0,
        "clock": {"numerator": 2 if wrong else 3, "denominator": 1 if wrong else 2,
                  "samples_per_beat": 30000},
        "start_q16": -8192, "end_q16": 139264 if edited else 24576,
        "windows": [{"local_begin": 8333 if wrong else 0, "local_end": 38333 if wrong else 40000,
                     "master_begin": 0, "cut_begin_q16": 0, "cut_end_q16": 131072}],
    }


def integer_prediction(row, tick=TICK):
    """Independent exact floor/division stages and ties-to-even Q16 result."""
    window, = [w for w in row["windows"] if w["local_begin"] <= tick < w["local_end"]]
    clock = row["clock"]
    master = window["master_begin"] + tick - window["local_begin"]
    sample = master * clock["numerator"] // clock["denominator"]
    beat = sample * 65536 // clock["samples_per_beat"]
    phase = ((beat - window["cut_begin_q16"]) * 65536
             // (window["cut_end_q16"] - window["cut_begin_q16"]))
    require(0 <= phase < 65536, "predicted tick outside closed projection interval")
    lerp = Fraction(row["start_q16"]) + Fraction((row["end_q16"] - row["start_q16"]) * phase, 65536)
    return {"phase_q16": phase, "x_q16": round(lerp)}


def graph_bytes(document):
    return stock.compiler.emit_semantic_graph_text(document).encode("utf-8")


def descriptors(document):
    return stock.descriptor(document, "marker_material")


def store(document, descriptor):
    stock.store_track(document, descriptor, "marker_material")


def check_sources(documents):
    """Check the actual ordinary lowerer without changing the stock comparator."""
    require(closed(documents, ROLES), "wrong start004 source-role inventory")
    expected = (track(), track(edited=True), track(edited=True, wrong=True))
    baseline_document = documents[ROLES[0]]
    stock_bytes = graph_bytes(baseline_document)
    trusted, _ = stock.neutral_documents()
    require(stock_bytes == graph_bytes(trusted), "neutral baseline differs from pinned ordinary source")
    lowered = []
    projections = {}
    for role, wanted in zip(ROLES, expected, strict=True):
        source = documents[role]
        require(canonical(descriptors(source)) == canonical(wanted), f"wrong closed track delta: {role}")
        scene = stock.raster.read(source)
        require((scene.width, scene.height) == (WIDTH, HEIGHT), "not the exact 64x48 neutral extent")
        unchanged = deepcopy(source)
        store(unchanged, expected[0])
        require(graph_bytes(unchanged) == stock_bytes, f"unexpected change outside the tracked role: {role}")
        lowered.append(stock.raster.lower_program(source))
        projections[role] = integer_prediction(wanted)
    base, edited, mutant = lowered
    stock.only_changed_role(base, edited, "RasterVS")
    actual_windows = tuple({name: getattr(w, name) for name in (
        "local_begin", "local_end", "master_begin", "cut_begin_q16", "cut_end_q16")}
        for w in mutant.projection_windows)
    require(actual_windows == tuple(expected[2]["windows"])
            and mutant.projection_windows != edited.projection_windows, "wrong lowered clock window")
    # Verify only the exact independently checked window delta here. The
    # stock comparator stays unchanged and still rejects that delta directly.
    stock.only_changed_role(edited, replace(mutant, projection_windows=edited.projection_windows), "RasterVS")
    require(tuple((p["phase_q16"], p["x_q16"]) for p in projections.values()) ==
            ((16384, 0), (16384, 28672), (3641, 0)), "independent projection predictions changed")
    return projections


def lowered_sources():
    baseline, edited = stock.neutral_documents()
    mutant = deepcopy(edited)
    wanted = descriptors(mutant)
    wanted["clock"].update(numerator=2, denominator=1)
    wanted["windows"][0].update(local_begin=8333, local_end=38333)
    store(mutant, wanted)
    documents = dict(zip(ROLES, (baseline, edited, mutant), strict=True))
    projections = check_sources(documents)
    return {role: graph_bytes(documents[role]) for role in ROLES}, projections


def source_payload(identity):
    require(closed(identity, ("revision", "tree")) and all(matches(SHA, v) for v in identity.values()),
            "invalid local source identity")
    sources, projections = lowered_sources()
    scope = {"format": SOURCE_API, "enabled": False, "identity": identity,
             "baseline": BASE, "baseline_tree": BASE_TREE, "pinned_blobs": PINNED.copy(),
             "tick": TICK, "extent": [WIDTH, HEIGHT], "fence_ms": FENCE_MS,
             "raw_frame_bytes": FRAME_BYTES, "roles": list(ROLES),
             "sources": {role: sha(sources[role]) for role in ROLES}, "projection": projections}
    return sources, scope | {"digest": sha(canonical(scope))}


def first_difference(left, right):
    return next((i for i, (a, b) in enumerate(zip(left, right, strict=True)) if a != b), None)


def verify_fixtures(identity, fixture, folder):
    """Use real stock byte validators but never interpret fixtures as native capture."""
    _, scope = source_payload(identity)
    names = {role + ".rgba32f" for role in ROLES}
    require(folder.is_absolute() and folder.resolve() == folder and folder.is_dir()
            and {p.name for p in folder.iterdir()} in (names, names | {"observations.json"}),
            "incomplete or foreign local frame fixture inventory")
    require(closed(fixture, ("format", "source_digest", "observations"))
            and fixture["format"] == CAPTURE_FIXTURE_API and fixture["source_digest"] == scope["digest"]
            and type(fixture["observations"]) is list and len(fixture["observations"]) == len(ROLES),
            "invalid or foreign local capture fixture")
    rows = fixture["observations"]
    reader_hash = None
    packages = set()
    seen = {}
    detail = {}
    with tempfile.TemporaryDirectory(prefix="start004-small-fixture-") as scratch:
        for ordinal, (role, row) in enumerate(zip(ROLES, rows, strict=True)):
            require(closed(row, ("role", "ordinal", "tick", "outcome", "source_sha256", "package_sha256",
                                 "reader_sha256", "frame_sha256"))
                    and row["role"] == role and type(row["ordinal"]) is int and row["ordinal"] == ordinal
                    and type(row["tick"]) is int and row["tick"] == TICK and row["outcome"] == "capture-retired"
                    and row["source_sha256"] == scope["sources"][role]
                    and all(matches(HASH, row[k]) for k in ("package_sha256", "reader_sha256", "frame_sha256")),
                    f"missing successful typed local observation: {role}")
            require((reader_hash is None or reader_hash == row["reader_sha256"])
                    and row["package_sha256"] not in packages, "foreign reader or duplicate role package")
            reader_hash = row["reader_sha256"]
            packages.add(row["package_sha256"])
            raw = read_exact(folder / (role + ".rgba32f"), FRAME_BYTES)
            require(len(raw) == FRAME_BYTES and sha(raw) == row["frame_sha256"], "fixture frame custody differs")
            # Both stock validators consume the same local private snapshot.
            path = Path(scratch) / (role + ".rgba32f")
            path.write_bytes(raw)
            scan = stock.capture.scan_frame(path, width=WIDTH, height=HEIGHT)
            # For the mutant this positively checks blue and the whole plate
            # before attempting the red predicate. Invalid/partial capture
            # or a missing plate is never a passed causality negative.
            color = stock.neutral_pixels(path, edited=(role == "neutral-edited"))
            if role == "neutral-wrong-clock":
                try:
                    stock.neutral_pixels(path, edited=True)
                except ValueError as error:
                    cause = COLOR_FAILURE.fullmatch(str(error))
                    require(cause is not None, "mutant rejected for unrelated cause")
                else:
                    raise ValueError("wrong-clock blue passed the red endpoint check")
                offset = first_difference(raw, seen["neutral-edited"])
                require(offset is not None, "wrong-clock mutant and edited frame are byte-identical")
                detail["negative"] = {"rejected": True, "cause": "authored red endpoint color",
                                      "first_rejected_pixel": int(cause[1]), "first_differing_byte": offset}
            seen[role] = raw
            detail[role] = scan | color
    return {"format": REVIEW_API, "enabled": False, "source_digest": scope["digest"],
            "claim": "local source and capture fixtures only, no native or Windows qualification",
            "evidence": detail}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode", required=True)
    for name in ("describe", "stage", "verify-fixtures"):
        arm = sub.add_parser(name)
        arm.add_argument("--revision", required=True)
        arm.add_argument("--tree", required=True)
        if name != "describe":
            arm.add_argument("--directory", type=Path, required=True)
    args = parser.parse_args(argv)
    require(os.environ.get("GITHUB_ACTIONS") != "true", "start004 small BUILD fixture is not a workflow entry")
    identity = authenticated_checkout(args.revision, args.tree)
    if args.mode == "verify-fixtures":
        out = verify_fixtures(identity, load_json(args.directory / "observations.json"), args.directory)
    else:
        sources, out = source_payload(identity)
        if args.mode == "stage":
            dst = args.directory
            require(dst.is_absolute() and dst.resolve() == dst and not dst.exists()
                    and dst.parent.is_dir() and not dst.is_relative_to(ROOT), "stage needs fresh external scratch")
            dst.mkdir()
            for role, payload in sources.items():
                (dst / (role + ".nwgraph")).write_bytes(payload)
            (dst / "source.json").write_bytes(canonical(out) + b"\n")
    print(canonical(out).decode("ascii"))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        raise SystemExit("start004 small contract refused: " + str(error))
