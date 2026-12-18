"""Temporary explicit Windows Focused witness: linked Stairwell package only."""

from hashlib import sha256
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import sys
import tempfile
import time
from types import SimpleNamespace


ROOT = Path(__file__).resolve().parents[2]
FILE = "tests/pr_focused/nw358_stairwell_linked_readback.py"
SELECTOR = FILE + "::test_stairwell_linked_o2_and_dual_readback"
PRODUCT = "1af6cb372fff317817fe15797e1a761064f2cb2a"
PRODUCT_TREE = "23c78958ca6091e5b0b5bd7aa7fe2b8c942320ac"
BASE = "9e69a37942dabc4c821c6254f0e671266f6e2876"
REPO = "Bateriusz/nodewerk"
REF = "refs/heads/dot/nw45-es06-lamps-current-carry"
PREFIX = "samples/nw45-stairwell/"
MASTER = "nw45-stairwell.nwgraph"
GALLERY = "end-gallery.nwgraph"
SCORE = "passage.song.json"
ATTRS = ".gitattributes"
ATTRS_BLOB = "468c9fcf973cd6fd0effa3b17221f4c90aa5f658"
ATTRS_SHA256 = "b8237f1232b68d431c1904bae2b5c406d530685b3842ffdf5d4712e8a767505c"
SOURCE_ATTRIBUTES = (("text", "set"), ("eol", "lf"), ("filter", "unspecified"),
                     ("working-tree-encoding", "unspecified"), ("ident", "unspecified"),
                     ("crlf", "unspecified"))
ROLE = "nw358-stairwell-linked-o2-readback-v1"
AUD = "eb53c5e16a64b9bf08d12f48e4be3738401befe8360ffdf6ea4b961ad8f693cf"
GRAPH = "sha256:v1:90c00dfb9aea99cdba6819dda2900a4af38fb02b4f08bd42b2c384b916bcf8be"
SOURCE = {
    MASTER: ("4e9574cb0e3b40e81f364db14fdbb3b4169f98a4", "d92b935e33573c46b81b5b4c8a93bb60b34cc8cf470b89fdff5136bd5435b80e"),
    GALLERY: ("a3912beb0a4ff0761810fc9ad25d30c7016d454d", "87923271a81e6401df4a80470bd686a27a32a92689641883ba30890eda465209"),
    "passage.nwgraph": ("1793eb3b2bdf4b3177d1ed65508cb1c3b473aa45", "83df8044416a8787a78f9d4db246234ddf9cd9a95017d742217af16cfc940c5c"),
    "vault.nwgraph": ("68fba247a278e2e52c278feefcf98c13cf4dbee1", "38d966a2fd96c89052e63d64dc4e8c99adb39ae1aa4cb42bbbd7020bee4696ad"),
    "high-stair.nwgraph": ("5d36f7c5c9a9e012772a3d295f32fa73194e79c7", "2390553aea022483287755ac479eb4093028a2dce16446197a7c54e8ca577ceb"),
    "wood-side.nwgraph": ("c988bf1a9774e40f2fb3e0b6b3903b17070a870b", "6e5d62c1a7def3250f9d998d2847d035db0539167031abf5e9c0c4ae6a7124ec"),
    SCORE: ("1529f127a8899f7fab5bc5a9d98830a7160f48bc", "27ccd136bf2061cb2669ec57457c298636758f3b892dcee4acbb64d20abcb7a0"),
}
RAW_SCORE = {"bytes": 8692, "lf": 368, "cr": 0, "crlf": 0, "sha256": SOURCE[SCORE][1]}
SOURCE_PATHS = tuple(PREFIX + name for name in SOURCE)
CUES = (
    (0, 192000, 0, "passage.nwgraph", "Approach / threshold 17164"),
    (192000, 432000, 192000, "passage.nwgraph", "Rising modules / sc.es01"),
    (432000, 576000, 432000, "passage.nwgraph", "Landing return / sc.es02"),
    (576000, 816000, 0, "vault.nwgraph", "The timber half-pipe roof"),
    (816000, 1056000, 240000, "vault.nwgraph", "Across threshold 17155"),
    (1056000, 1344000, 0, "high-stair.nwgraph", "Threshold 17151 / es04"),
    (1344000, 1632000, 288000, "high-stair.nwgraph", "The warm es05 landing"),
    (1632000, 1840000, 0, GALLERY, "Return to the rise / 17138"),
    (1840000, 2048000, 208000, GALLERY, "The last bowed flight / sc.es06"),
    (2048000, 2256000, 416000, GALLERY, "The terminal roof / sc.es07"),
    (2256000, 2484000, 0, "wood-side.nwgraph", "Side threshold / 14790"),
    (2484000, 2708000, 228000, "wood-side.nwgraph", "The separately placed upper frame / sc.en03i"),
    (2708000, 2976000, 452000, "wood-side.nwgraph", "Endlight basin / sc.en03"),
)
SHARED = ("NW_CI_SHARED_DIGEST_HELPER", "NW_CI_SHARED_DIGEST_SHA256", "NW_CI_SHARED_DIGEST_SOURCE")
PACKAGE_MAX = 64 * 1024**2
RECORD_MAX = 1024**2
WORK_CUTOFF, CLEANUP = 940, 20  # seconds from authorized start; leave 240s post-work


def need(ok, problem):
    if not ok:
        raise ValueError("NW-358 focused: " + problem)


def ordinary(p):
    return not p.is_symlink() and not p.is_junction()


def bounded_file(p, cap=RECORD_MAX):
    need(ordinary(p) and p.is_file() and p.resolve() == p, "foreign or missing ordinary file")
    with p.open("rb") as stream:
        raw = stream.read(cap + 1)
    need(0 < len(raw) <= cap, "file exceeds recorded bound")
    return raw


def hash_file(path, cap=PACKAGE_MAX):
    return sha256(bounded_file(path, cap)).hexdigest()


def write_json(path, value):
    data = (json.dumps(value, sort_keys=True, allow_nan=False) + "\n").encode()
    need(len(data) <= RECORD_MAX, "receipt exceeds bound")
    with path.open("xb") as stream:
        stream.write(data)


def scope(env):
    keys = {"role", "repository", "source_sha", "source_ref", "pr_number", "head_sha",
            "base_sha", "run_id", "run_attempt"}
    d = json.loads(env.get("NW_CI_CONTEXT", "{}"))
    need(type(d) is dict and d.keys() == keys and d["role"] == "focused-tests"
         and d["repository"] == env.get("GITHUB_REPOSITORY") == REPO
         and type(d["pr_number"]) is int and d["pr_number"] == 358
         and type(d["source_sha"]) is str and re.fullmatch("[a-f0-9]{40}", d["source_sha"])
         and d["source_sha"] == d["head_sha"] == env.get("GITHUB_SHA")
         and d["base_sha"] == BASE and d["source_ref"] == env.get("GITHUB_REF") == REF
         and d["run_id"] == env.get("GITHUB_RUN_ID") and d["run_attempt"] == env.get("GITHUB_RUN_ATTEMPT")
         and all(type(d[k]) is str and re.fullmatch("[1-9][0-9]*", d[k])
                 for k in ("run_id", "run_attempt"))
         and env.get("GITHUB_ACTIONS") == "true" and env.get("GITHUB_JOB") == "focused-tests"
         and env.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
         and env.get("GITHUB_WORKFLOW_REF") == REPO + "/.github/workflows/pr-focused-tests.yml@" + d["source_ref"]
         and json.loads(env.get("FOCUSED_TESTS_JSON", "[]")) == [SELECTOR], "not exact Windows Focused selection")
    return d


def stock_cli():
    p = ROOT / "tools/nodewerkc.py"
    need(p.resolve() == p and ordinary(p) and p.is_file(), "wrong stock CLI")
    api = runpy.run_path(str(p), run_name="_nw358_nodewerkc")
    for name in ("nw03_compiler", "nwp_package"):
        p = ROOT / "tools" / (name + ".py")
        need(ordinary(p) and p.is_file() and Path(api[name].__file__).resolve() == p,
             "wrong stock " + name)
    return api


def bounded_source(path, cap):
    # Reject aliases before the raw read; no EOL conversion or object fallback.
    need(path.is_relative_to(ROOT) and all(ordinary(p) for p in path.parents
         if p.is_relative_to(ROOT)) and path.is_file() and ordinary(path)
         and path.lstat().st_nlink == 1, "foreign or missing ordinary source")
    return bounded_file(path, cap)


def verify_source_bytes():
    for name, (_, digest) in SOURCE.items():
        raw = bounded_source(ROOT / PREFIX / name, 16384 if name == SCORE else 2 * RECORD_MAX)
        observed = sha256(raw).hexdigest()
        if name != SCORE:
            need(observed == digest, "raw source changed: " + name)
            continue
        crlf = raw.count(b"\r\n")
        score = {"bytes": len(raw), "lf": raw.count(b"\n") - crlf,
                 "cr": raw.count(b"\r") - crlf, "crlf": crlf, "sha256": observed}
        need(score == RAW_SCORE, "raw source changed: " + SCORE + " "
             + json.dumps(score, sort_keys=True))
    return score


def verify_source_attributes(git):
    expected = "".join(
        path + "\0" + key + "\0" + value + "\0"
        for path in SOURCE_PATHS for key, value in SOURCE_ATTRIBUTES)
    keys = [key for key, _ in SOURCE_ATTRIBUTES]
    declared = {(path, key, value) for path in SOURCE_PATHS
                for key, value in (("text", "set"), ("eol", "lf"))}
    for mode in (("--cached",), ()):
        problem = "foreign effective source attributes: " + ("index" if mode else "worktree")
        actual = git("check-attr", *mode, "-z", *keys, "--", *SOURCE_PATHS)
        need(actual == expected, problem)
        # A queried attribute's literal value "unspecified" can mimic absence.
        # Enumerating declarations rejects such a named driver before status.
        fields = git("check-attr", *mode, "--all", "-z", "--", *SOURCE_PATHS).split("\0")
        need(len(fields) == 3 * len(declared) + 1 and fields[-1] == ""
             and set(zip(fields[0:-1:3], fields[1:-1:3], fields[2:-1:3], strict=True)) == declared,
             problem)


def verify_checkout(git, source):
    need(git("rev-parse", "HEAD") == source and git("rev-parse", "HEAD^") == PRODUCT
         and git("rev-parse", "refs/remotes/origin/main") == BASE
         and git("rev-list", "--parents", "-n1", "HEAD").split() == [source, PRODUCT]
         and git("rev-parse", PRODUCT + "^{tree}") == PRODUCT_TREE,
         "foreign checkout or product projection")
    entries = {ATTRS: ATTRS_BLOB, **{PREFIX + name: blob for name, (blob, _) in SOURCE.items()}}
    expected = "".join(f"100644 {blob} 0\t{path}\0" for path, blob in sorted(entries.items()))
    need(git("ls-files", "-s", "-z", "--", *entries) == expected, "foreign source or attributes index entry")
    need(sha256(bounded_source(ROOT / ATTRS, 16384)).hexdigest() == ATTRS_SHA256,
         "raw attributes changed")
    # These probes are filter-free. Run both before status may refresh the index.
    verify_source_attributes(git)
    score = verify_source_bytes()
    need(git("diff", "--name-status", "--no-renames", "--no-ext-diff", "--no-textconv",
             PRODUCT, source) == "A\t" + FILE
         and not git("status", "--porcelain", "--untracked-files=no"), "foreign checkout or product projection")
    return git("rev-parse", "HEAD^{tree}"), score


def helper_env(env, expected, source):
    actual = tuple(env.get(k) for k in SHARED)
    need(actual == tuple(expected) and all(type(v) is str and v for v in actual)
         and actual[2] == source and re.fullmatch("[a-f0-9]{64}", actual[1])
         and not env.get("NODEWERK_NW03_TEST_DIGEST"), "missing or foreign owned NW-02 handoff")
    return Path(actual[0]), actual[1]


def validate_schedule(package, scene_bytes, shader_bindings, template):
    values = lambda op: tuple(a.value for a in op.operands)
    types = lambda op: tuple(a.type for a in op.operands)
    starts = [i for i, op in enumerate(package.frame) if op.opcode == "frame.select_cue"]
    need(len(starts) == len(CUES) and all(types(package.frame[i]) == ("u32",) * 3
         and values(package.frame[i]) == row[:3] for i, row in zip(starts, CUES, strict=True)),
         "wrong ordered linked cue schedule")
    need(len(template) == 12, "invalid source-derived SDF command prefix")
    rows, seen = [], set()
    for ordinal in (7, 8, 9):
        rid = 16 + ordinal
        block = package.frame[starts[ordinal]+1:starts[ordinal+1]]
        need(len(block) >= 12 and block[4].opcode == "frame.set_descriptor_table"
             and types(block[4]) == ("u32", "string", "resource_ref")
             and values(block[4]) == (2, "cbv_srv_uav", rid), "wrong End Gallery scene binding")
        for i in (0, 1, 2, 3, 5, 6, 8, 10):
            # Source-derived clock/root/constants, output/prepared slots and
            # barriers must precede the matching owned prep/refit/primary.
            need((block[i].opcode, types(block[i]), values(block[i])) ==
                 (template[i].opcode, types(template[i]), values(template[i])),
                 "wrong End Gallery clock/root/prepared ownership")
        scene = [p for p in package.parameters if p.name == f"nw.buffer.init.{rid}"]
        need(len(scene) == 1 and (scene[0].parameter_id, scene[0].phase, scene[0].type, scene[0].value)
             == (rid, "initialization", "film_scene_v1", scene_bytes)
             and all(sum(o.opcode == opcode and types(o) == ("resource_ref",)
                         and values(o) == (rid,) for o in package.initialization) == 1
                     for opcode in ("init.create_resource", "init.upload_resource")),
             "wrong packed End Gallery owner")
        entries = []
        for pos, name in ((7, "FilmPrepare"), (9, "FilmRefit"), (11, "CSMain")):
            op = block[pos]
            need(op.opcode == template[pos].opcode == "frame.dispatch"
                 and types(op) == types(template[pos]) == ("u32", "u32", "u32", "shader_ref")
                 and values(op)[:3] == values(template[pos])[:3], "wrong End Gallery dispatch or group extent")
            sid = op.operands[-1].value
            record = [s for s in package.shaders if s.shader_id == sid]
            need(sid not in seen and len(record) == 1 and
                 (record[0].entry_point, record[0].target, record[0].family, record[0].root_signature_id)
                 == (name, "cs_6_0", "compute.math_noise", 1)
                 and (record[0].thread_group_x, record[0].thread_group_y, record[0].thread_group_z, record[0].flags)
                 == (8, 8, 1, 0)
                 and sum(o.opcode == "init.create_pipeline" and types(o) == ("shader_ref", "root_signature_ref")
                         and values(o) == (sid, 1) for o in package.initialization) == 1, "wrong End Gallery role/slot")
            seen.add(sid)
            binding = shader_bindings.get(name)
            need(binding is not None and record[0].blob == binding[1],
                 "End Gallery shader bytes differ from source-keyed fresh stock DXIL")
            entries.append({**record[0].to_dict(), "dispatch": list(values(op)[:3]),
                            "cache_key": binding[0], "hlsl_sha256": binding[2]["hlsl"],
                            "cache_meta_sha256": binding[3]})
        prepare, refit, primary = [r["shader_id"] for r in entries]
        need((prepare, refit) == (primary+1, primary+2)
             and (not rows or primary > rows[-1]["roles"][1]["shader_id"]), "wrong stock consecutive shader allocation")
        rows.append({"cue": ordinal+1, "extent": list(CUES[ordinal][:3]), "resource": rid,
                     "scene_sha256": sha256(scene_bytes).hexdigest(), "roles": entries})
    return rows

def positive_file(p):
    return p.is_absolute() and p.resolve() == p and ordinary(p) and p.is_file()


def helper_copy(c, path, digest, scratch):
    clone = c._NW02_DIGEST_BINARY
    need(isinstance(clone, Path) and positive_file(clone) and clone.is_relative_to(scratch)
         and clone.name == "nw_graph_cli.exe" and not clone.samefile(path)
         and c._NW02_WINDOWS_ROOT is not None
         and Path(c._NW02_WINDOWS_ROOT.name).resolve() == clone.parent
         and hash_file(clone) == digest and c._NW02_WINDOWS_SHA256 == digest
         and c._PARALLEL_DIGEST_HELPER.get() is None, "foreign child-private NW-02 copy")
    return clone


def owned_compile(scratch, parent, dxc_sha):
    context = scope(os.environ)
    admitted_score = verify_source_bytes()
    need(isinstance(parent, list) and len(parent) == 3, "missing owner tuple")
    path, digest = helper_env(os.environ, parent, context["source_sha"])
    need(positive_file(path) and hash_file(path) == digest, "producer helper changed")
    api = stock_cli()
    c = api["nw03_compiler"]
    need(c._NW02_DIGEST_BINARY is None and c._NW02_WINDOWS_ROOT is None
         and c._NW02_WINDOWS_IDENTITY is None and c._NW02_WINDOWS_SHA256 is None
         and not c._NW02_DIGEST_CACHE and c._PARALLEL_DIGEST_HELPER.get() is None
         and c._ci_shared_digest_binary() == path, "compiler module is not a clean child")
    dxc = Path(shutil.which("dxc.exe") or "").resolve()
    need(positive_file(dxc) and hash_file(dxc) == dxc_sha, "foreign active child DXC")
    tmp = (scratch / "tmp").resolve(strict=True)
    need(Path(tempfile.gettempdir()).resolve() == tmp and ordinary(tmp), "foreign child TEMP")
    need(c._ensure_windows_nw02_digest_binary() is not None, "pinned helper was not copied")
    lived = helper_copy(c, path, digest, tmp)
    package, report = scratch/"stairwell.nwp", scratch/"build.json"
    need(not package.exists() and not report.exists(), "package staging is not fresh")
    cache = scratch / "cache"
    cache.mkdir()  # exclusive fresh directory, no alternate lookup source
    need(cache.resolve() == cache and ordinary(cache) and not any(cache.iterdir()), "cache was not cold")
    score_before = verify_source_bytes()
    need(score_before == admitted_score, "source changed before stock compile")
    code = api["main"](["compile-package", str(ROOT / PREFIX / MASTER), str(package),
                        "--report", str(report), "--dxc", str(dxc), "--optimization", "O2",
                        "--cache-dir", str(cache)])
    score_after = verify_source_bytes()
    need(score_after == score_before, "source changed after stock compile")
    need(code == 0 and helper_copy(c, path, digest, tmp).samefile(lived)
         and hash_file(path) == digest and hash_file(dxc) == dxc_sha,
         "stock compiler failed or live copy changed")
    master = c.load_graph(ROOT / PREFIX / MASTER)
    native_key = sha256(c._canonical_source_text(master).encode("utf-8")).hexdigest()
    native = c._NW02_DIGEST_CACHE.get(native_key)
    need(native == GRAPH, "stock CLI did not observe the pinned native master identity")
    write_json(scratch / "compiler.json", {"stock_exit": code, "child_copy_sha256": digest,
                "master_nw02_identity": native,
                "producer_sha256": digest, "dxc_sha256": dxc_sha,
                "source": context["source_sha"], "package_sha256": hash_file(package),
                "initially_empty_private_shader_cache": True,
                "raw_score_before": score_before, "raw_score_after": score_after})


def exact_gallery_projection(api):
    from nw20_composition import Clip
    import nw20_whole_film as whole

    raw = bounded_file(ROOT / PREFIX / GALLERY, 2 * RECORD_MAX)
    need(sha256(raw).hexdigest() == SOURCE[GALLERY][1], "gallery source changed before projection")
    compiler = api["nw03_compiler"]
    doc = compiler.load_graph(ROOT / PREFIX / MASTER)
    # This candidate is the ordinary portable FHD SDF route, not a reference
    # UHD promotion. Raw pinned graph inputs contain no raster clip or Glare.
    need(not whole.reference_delivery(doc) and GRAPH !=
         "sha256:v1:95c78a5332aeaa44b5e5bcf17352b63c48863ec1dc107d41b8ece99174bdf891",
         "wrong reference admission")
    begin, end, local, target, label = CUES[7]
    clip = Clip("cue8", label, target, begin, end, local, raw.decode("utf-8"),
                {"graph": SOURCE[GALLERY][1]})
    # Stock linked lowering gives packed immutable scene bytes and exact HLSL.
    # Per-occurrence ordinal/resource/slot affect schedule and specialization
    # labels, not this ordinary FHD shader content. No DXC or helper call here.
    data, _, shaders, commands = whole.scene_program(
        clip, 7, 23, 1, (1920, 1080), near_first=False, height_cache=False,
        pre_height_cache=False, partition_stack=False, portable_scene=True, observer=False)
    need([x.entry_point for x in shaders[:3]] == ["CSMain", "FilmPrepare", "FilmRefit"]
         and data.startswith(b"NFS1"), "wrong source-derived linked role set")
    return data, shaders[:3], commands[1:13]


def stock_cache_meta(shader, version, canonical):
    meta = {"whole_film_shader_cache": 1, "dxc": version, "optimization": "O2",
            "hlsl": shader.hlsl_sha256, "entry": shader.entry_point, "target": shader.target}
    return sha256(canonical(meta)).hexdigest(), meta


def read_stock_bindings(cache, generated, version, nwp, compiler):
    need(cache.resolve() == cache and ordinary(cache) and cache.is_dir(), "foreign stock shader cache")
    bound, total = {}, 0
    for shader in generated:
        key, expected = stock_cache_meta(shader, version, nwp.canonical_json_bytes)
        raw_meta = bounded_file(cache/(key+".json"), 16384)
        meta = json.loads(raw_meta)
        blob = bounded_file(cache/(key+".dxil"), PACKAGE_MAX)
        total += len(blob) + len(raw_meta)
        need(total <= PACKAGE_MAX and meta == {**expected, "blob_sha256": sha256(blob).hexdigest()},
             "missing exact source-derived stock cache metadata or bytes")
        check = compiler.validate_dxil_container(blob, reject_debug_reflection=True)
        need(check.get("shader_model") == expected["target"] and not check.get("is_test_container")
             and expected["entry"] not in bound, "foreign or synthetic stock cache shader")
        bound[expected["entry"]] = (key, blob, expected, sha256(raw_meta).hexdigest())
    need(set(bound) == {"CSMain", "FilmPrepare", "FilmRefit"}, "incomplete End Gallery cache binding")
    return bound

def validate_report(report, raw):
    need(report.get("ok") is True and report.get("success") is True
         and report.get("format") == "nwgraph.film-composition-export"
         and report.get("semantic_digest") == GRAPH and report.get("source") == MASTER
         and report.get("delivery_state") == "whole-film-package" and report.get("package_bytes") == len(raw)
         and report.get("package_sha256") == sha256(raw).hexdigest() and report.get("render_profile") == "1080p"
         and report.get("render_extent") == [1920, 1080] and report.get("score_sha256") == AUD
         and report.get("score_end") == report.get("presentation_end") == 2976000
         and report.get("native_packages") == 1 and report.get("standalone_cue_builds") == 0
         and report.get("executable_bytes") == 0 and report.get("clip_count") == len(CUES),
         "wrong linked package report")
    expected = [{"label": label, "begin": a, "end": b, "local_begin": local,
                 "source_sha256": {"graph": SOURCE[src][1]}} for a, b, local, src, label in CUES]
    need(report.get("clips") == expected, "stock report does not bind all exact clip sources")


def owned_python_read(scratch, version):
    scope(os.environ)
    raw_score = verify_source_bytes()
    # This is the stock Python reader used by nodewerkc inspect, including the
    # release integrity and leakage checks; do not decode a second time.
    api = stock_cli()
    nwp = api["nwp_package"]
    raw = bounded_file(scratch / "stairwell.nwp", PACKAGE_MAX)
    validate_report(json.loads(bounded_file(scratch / "build.json")), raw)
    observed = nwp.inspect_package_bytes(raw, allow_dev=False, require_integrity=True)
    p = observed.package
    need(observed.valid and p is not None and observed.package_sha256 == sha256(raw).hexdigest()
         and p.capability.toolchain_dxc_version == version and p.capability.toolchain_identity == "dxc:"+version
         and p.flags & 1 and not p.stateful and p.capability.profile_id == nwp.COMMON_PROFILE_ID
         and p.audio_song is not None and sha256(p.audio_song).hexdigest() == AUD
         and nwp.leak_scan_report(raw)["valid"], "Python release validation did not pass")
    from nw20_whole_film import BINDINGS, FAMILY
    compiler = api["nw03_compiler"]
    need(p.root_signatures == [nwp.RootSignatureRecord(1, FAMILY, compiler.ROOT_SIGNATURE_CONVENTION, 7,
                  nwp.make_root_signature_blob(FAMILY, BINDINGS), BINDINGS)], "wrong actual Common film root")
    scene, generated, prefix = exact_gallery_projection(api)
    bindings = read_stock_bindings(scratch/"cache", generated, version, nwp, compiler)
    rows = validate_schedule(p, scene, bindings, prefix)
    # These are different failure classes. Only the first uses a malformed
    # wire package; neither changes the positive NWP given to the C++ reader.
    corrupt = raw[:-1] + bytes((raw[-1] ^ 1,))
    bad = nwp.inspect_package_bytes(corrupt, allow_dev=False, require_integrity=True)
    need(not bad.valid and any(d.get("code") == "package_checksum_mismatch"
                               for d in bad.diagnostics), "checksum negative unexpectedly admitted")
    from dataclasses import replace
    target = rows[0]["roles"][2]["shader_id"]
    original = next(row for row in p.shaders if row.shader_id == target)
    donor = next((row for row in p.shaders if
                  row.shader_id not in {r["roles"][2]["shader_id"] for r in rows}
                  and (row.entry_point, row.target, row.family, row.root_signature_id, row.flags)
                  == (original.entry_point, original.target, original.family, original.root_signature_id, original.flags)
                  and (row.thread_group_x, row.thread_group_y, row.thread_group_z)
                  == (original.thread_group_x, original.thread_group_y, original.thread_group_z)
                  and len(row.blob) <= len(original.blob) and row.blob != original.blob), None)
    need(donor is not None, "no same-entry different-blob control")
    wrong = replace(p, shaders=[replace(s, blob=donor.blob) if s.shader_id == target else s
                                for s in p.shaders])
    # Stock reseal/stock release decode must succeed first. The independent
    # source-keyed role binding, not the checksum or the name, rejects it.
    resealed = nwp.encode_package(wrong)
    decoded = nwp.inspect_package_bytes(resealed, allow_dev=False, require_integrity=True)
    need(decoded.valid and decoded.package is not None and resealed != raw, "role negative is not stock-readable")
    try:
        validate_schedule(decoded.package, scene, bindings, prefix)
    except ValueError as exc:
        need(str(exc) == "NW-358 focused: End Gallery shader bytes differ from source-keyed fresh stock DXIL",
             "wrong role negative cause")
    else:
        raise ValueError("NW-358 focused: same-entry alternate DXIL was admitted")
    write_json(scratch / "python-reader.json", {"package_sha256": observed.package_sha256,
               "cue_roles": rows, "root_signatures": [r.to_dict() for r in p.root_signatures],
               "score_sha256": AUD, "raw_score": raw_score,
               "checksum_negative": "package_checksum_mismatch",
               "role_negative": {"kind": "stock-readable resealed same-entry alternate DXIL rejected",
                   "slot": target, "donor_slot": donor.shader_id,
                   "donor_blob_sha256": sha256(donor.blob).hexdigest(),
                   "resealed_sha256": sha256(resealed).hexdigest()},
               "cache_keys": sorted(b[0] for b in bindings.values())})


def owned_call(owner, family, name, args, cwd, env, *, phase="build", timeout=None):
    out, err = bytearray(), bytearray()
    exceeded = False

    def collect(buf, chunk):
        nonlocal exceeded
        if not exceeded and len(buf) + len(chunk) <= RECORD_MAX:
            buf.extend(chunk)
        else:
            exceeded = True

    result = owner.call(name, family, list(map(str, args)), cwd=cwd, env=env, phase=phase, timeout=timeout,
                        emit=lambda chunk: collect(out, chunk), emit_stderr=lambda chunk: collect(err, chunk))
    need(not exceeded and result.returncode == 0 and result.safe_to_release, "child output or retirement not admitted")
    return SimpleNamespace(returncode=0, stdout=out.decode("utf-8", "strict"), stderr=err.decode("utf-8", "strict"))


def admission_budget(now, started_ms):
    need(type(started_ms) is str and re.fullmatch("[0-9]{13}", started_ms), "missing Focused start")
    elapsed = now - int(started_ms)/1000
    need(0 <= elapsed <= WORK_CUTOFF-180, "insufficient existing Focused budget")
    return WORK_CUTOFF-elapsed


def test_stairwell_linked_o2_and_dual_readback():
    need(sys.platform == "win32", "explicit hosted Windows selector only")
    identity = scope(os.environ)
    need(not any(k in os.environ for k in (*SHARED, "NODEWERK_NW03_TEST_DIGEST")), "inherited helper or test identity")
    budget = admission_budget(time.time(), os.environ["NW_CI_FOCUSED_STARTED_MS"])
    hard = time.monotonic() + budget + CLEANUP
    temp_root = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    stage = Path(tempfile.mkdtemp(prefix="nw358-readback-", dir=temp_root)).resolve(strict=True)
    need(ordinary(stage) and not stage.is_relative_to(ROOT), "foreign private scratch")
    api = stock_cli()
    from ci import bunt_raster_native, independent_builds, runner_budget

    owner = runner_budget.OwnedBuilds(budget, 180, 640, CLEANUP, hard_end=hard)
    source = owner.family()
    env = runner_budget.child_environment(1)
    env.pop("PYTHONPATH", None)
    env["PYTHONDONTWRITEBYTECODE"] = "1"

    def git(*args):
        return owned_call(owner, source, "nw358/source", ["git", *args], ROOT, env, phase="source").stdout.strip()

    tree, raw_score = verify_checkout(git, identity["source_sha"])
    dxc = Path(shutil.which("dxc.exe") or "").resolve(strict=True)
    sdk = temp_root / "nw01-bootstrap-provenance.json"
    need(positive_file(dxc) and positive_file(sdk), "unqualified Windows tool")
    toolset = api["nw03_compiler"]._active_windows_digest_tools()
    need(toolset is not None, "pinned x64 compiler/linker not admitted")
    cl, link, *_ = toolset
    toolchain = bunt_raster_native.toolchain(ROOT, sdk, dxc, identity["source_sha"],
        probe=lambda name, args, **kw: owned_call(owner, source, name, args, kw["cwd"], env,
                                                phase="source", timeout=kw["timeout"]))
    source_dxc = toolchain["files"]["dxc.exe"]["sha256"]
    # Stock offline_shader_pack.query_dxc_version takes the first version
    # token from this otherwise independently authenticated exact banner.
    token = re.search(r"([0-9]+\.[0-9]+\.[0-9]+(?:\.[0-9]+)?)", toolchain["dxc_banner"])
    need(token is not None and "1.8.2407" in token.group(1), "wrong toolchain version for cache")
    version = token.group(1)
    native_tools = {name: hash_file(Path(path).resolve()) for name, path in (("cl", cl), ("link", link))}

    product, reader_build = stage/"product", stage/"reader"
    for path in (product, product/"tmp", reader_build):
        path.mkdir()
    reader = reader_build / "film-numeric-reader.exe"

    def compile_master(slots, family):
        shared = independent_builds.prepare_shared_digest_for_checkout(stage, (120, 10),
                                                                     identity["source_sha"], parent=owner)
        private = {**runner_budget.child_environment(slots), **shared,
                   "PYTHONDONTWRITEBYTECODE": "1",
                   **{name: str(product/"tmp") for name in ("TMP", "TEMP", "TMPDIR")}}
        need(not any(not shared.get(k) for k in SHARED), "missing predecessor fields")
        private.pop("PYTHONPATH", None)
        owned_call(owner, family, "nw358/master", [sys.executable, "-I", "-S", "-B", ROOT/FILE,
                   "--owned-compile", product, json.dumps([shared[k] for k in SHARED]), source_dxc], ROOT, private)
        return shared

    def compile_reader(slots, family):
        private = {**runner_budget.child_environment(slots), **{name: str(reader_build)
                   for name in ("TMP", "TEMP", "TMPDIR")}}
        files = [ROOT / "tests/nw13_film_numeric.cpp", ROOT / "src/package/nwp_format.cpp"]
        owned_call(owner, family, "nw358/reader-compile", [cl, "/nologo", "/c", "/std:c++20", "/EHsc",
                   "/O2", "/MT", "/I"+str(ROOT/"src"), *files], reader_build, private)
        owned_call(owner, family, "nw358/reader-link", [link, "/NOLOGO", "/MACHINE:X64",
                   "/OUT:"+str(reader), *[reader_build/(p.stem+".obj") for p in files]], reader_build, private)

    shared, _ = runner_budget.run_independent_owned(
        [("master", "master", compile_master), ("native-reader", "native-reader", compile_reader)],
        owner=owner, max_workers=2).require_success()
    read = owner.family()
    package = product / "stairwell.nwp"
    digest, reader_sha = hash_file(package), hash_file(reader)
    read_identity = json.loads(bounded_file(product/"compiler.json"))
    need(read_identity == {"stock_exit": 0, "source": identity["source_sha"],
         "package_sha256": digest, "child_copy_sha256": shared[SHARED[1]],
         "producer_sha256": shared[SHARED[1]], "dxc_sha256": source_dxc,
         "initially_empty_private_shader_cache": True, "master_nw02_identity": GRAPH,
         "raw_score_before": raw_score, "raw_score_after": raw_score},
         "missing actual compiler copy, native identity or cold-cache proof")
    read_env = {**env, **{name: str(product/"tmp") for name in ("TMP", "TEMP", "TMPDIR")}}
    owned_call(owner, read, "nw358/python-release-reader", [sys.executable, "-I", "-S", "-B",
               ROOT/FILE, "--owned-read", product, version], ROOT, read_env)
    need(hash_file(package) == digest, "Python reader changed the package")
    owned_call(owner, read, "nw358/cxx-release-reader", [reader, package], reader_build, read_env)
    need(hash_file(package) == digest and hash_file(reader) == reader_sha
         and hash_file(Path(shared[SHARED[0]])) == shared[SHARED[1]]
         and all(hash_file(Path(path).resolve()) == native_tools[name]
                 for name, path in (("cl", cl), ("link", link)))
         and hash_file(dxc) == source_dxc and verify_checkout(git, identity["source_sha"]) == (tree, raw_score),
         "artifact, tools or source changed after reader retirement")
    py = json.loads(bounded_file(product/"python-reader.json"))
    need(py.get("package_sha256") == digest and py.get("score_sha256") == AUD
         and py.get("raw_score") == raw_score, "reader receipt does not bind NWP and authored score")
    pending = stage / "sealed"
    pending.mkdir()
    keys = py.get("cache_keys")
    need(type(keys) is list and len(keys) == len(set(keys)) == 3
         and all(type(k) is str and re.fullmatch("[a-f0-9]{64}", k) for k in keys),
         "reader did not seal three exact cache keys")
    covered = {key: set() for key in keys}
    for cue in py["cue_roles"]:
        for row in cue["roles"]:
            covered[row["cache_key"]].add((row["blob_sha256"], row["cache_meta_sha256"]))
    for key, observed in covered.items():
        need(len(observed) == 1, "cache evidence not uniquely bound to reader")
        pair, = observed
        for ext, digest in zip((".dxil", ".json"), pair, strict=True):
            need(owner.clock()+5 < owner.work_end, "late cache evidence staging")
            path = product/"cache"/(key+ext)
            raw = bounded_file(path, PACKAGE_MAX if ext == ".dxil" else 16384)
            need(sha256(raw).hexdigest() == digest, "stock cache evidence drifted from reader")
            with (pending/(key+ext)).open("xb") as stream:
                stream.write(raw)
            need(hash_file(pending/(key+ext)) == digest, "private stock cache copy changed")
    for name in ("stairwell.nwp", "build.json", "compiler.json", "python-reader.json"):
        need(owner.clock()+5 < owner.work_end, "late evidence staging")
        from_path = product / name
        shutil.copyfile(from_path, pending / name)
        need(hash_file(from_path) == hash_file(pending/name), "private packet copy changed")
    write_json(pending/"receipt.json", {"identity": {**identity, "tree": tree, "selector": SELECTOR},
               "role": ROLE, "product_tree": PRODUCT_TREE, "source_inputs": SOURCE, "optimization": "O2",
               "source_custody": {"attributes_blob": ATTRS_BLOB, "attributes_sha256": ATTRS_SHA256,
                                  "raw_authored_score": raw_score, "compiled_score_sha256": AUD},
               "toolchain": {k:v for k,v in toolchain.items() if k != "files"},
               "tool_hashes": {**native_tools, **{k:v["sha256"] for k,v in toolchain["files"].items()}},
               "cxx_reader_sha256": reader_sha, "cxx_reader_exit": 0, "package_sha256": digest,
               "termination": "all positive child commands retired"})
    write_json(pending/"ci-payload.json", {"role": ROLE, "identity": {**identity, "tree": tree, "selector": SELECTOR},
               "files": {p.name: hash_file(p) for p in sorted(pending.iterdir())}})
    # Existing upload runs even on failure. Only rename a complete directory
    # after positive retirement, never copy into the collection path.
    out = ROOT/"build/pr-focused/evidence"
    need(out.resolve() == out and all(ordinary(p) for p in (out.parent.parent, out.parent, out))
         and owner.clock()+5 < owner.work_end, "unsafe or late evidence publication")
    out.mkdir(parents=True, exist_ok=True)
    final = out/ROLE
    need(not final.exists() and ordinary(final) and pending.stat().st_dev == out.stat().st_dev,
         "evidence target is occupied or not on same volume")
    # Atomic rename is the last operation: no clock gate or fallible work after placement.
    os.rename(pending, final)


if __name__ == "__main__":
    need(sys.platform == "win32" and len(sys.argv) in (4, 5), "unowned selector entry")
    scratch = Path(sys.argv[2])
    temp_root = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    need(scratch.is_absolute() and scratch.resolve() == scratch and ordinary(scratch)
         and scratch.name == "product" and scratch.parent.name.startswith("nw358-readback-")
         and scratch.parent.parent == temp_root, "foreign child scratch")
    if len(sys.argv) == 5 and sys.argv[1] == "--owned-compile":
        owned_compile(scratch, json.loads(sys.argv[3]), sys.argv[4])
    elif len(sys.argv) == 4 and sys.argv[1] == "--owned-read":
        need(re.fullmatch(r"1\.8\.2407(?:\.[0-9]+)?", sys.argv[3]), "foreign cache compiler version")
        owned_python_read(scratch, sys.argv[3])
    else:
        raise ValueError("unapproved selector child command")
