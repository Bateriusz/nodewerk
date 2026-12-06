"""Seal and independently rebind the optional Rings player to its editable source."""
from __future__ import annotations

import argparse
from dataclasses import replace
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE)]

from cube_delivery import _load, _render_facts
import film_pe
import nw13_film
import nw13_render
import nw23_dxr as dxr
from product_plan import FILM_DXR_ROLE, WHOLE_FILM_JOB, check
from whole_film_proof import _build_facts, windows_imports
import whole_film_dxr as rays

ROOT = HERE.parents[1]
GRAPH = Path("fixtures/whole_film/rings.nwgraph")
PLAYER = "rings.exe"
REPORT = "composition.json"
SCORE = "d9ad0c033a09fb8bf5facd05f63f448eda0aea7928c2ebfeef42f5f172a2376b"
EXTENT = (1920, 1080)
REFERENCE_EXTENT = (96, 54)
PREVIEW = ("cue-0-cpu.ppm", "cue-1-cpu.ppm")
FILES = {PLAYER, REPORT, "proof.json", "SHA256.txt", "README.md", *PREVIEW}
SCOPE = "Windows hosted asset/transport checks and separate synthetic-scene WARP; RTX not tested."
README = br"""# Transit Rings: optional inline ray comparison

rings.exe is standalone on compatible Windows. Without arguments it runs Common.
Use PowerShell with the EXE in the current directory:

    .\rings.exe --film-hash common 0,2400,4799,4800,7200,9599,2400
    .\rings.exe --film-hash dxr    0,2400,4799,4800,7200,9599,2400
    .\rings.exe --film-profile common 2400,7200
    .\rings.exe --film-profile dxr    2400,7200
    .\rings.exe --film-play common
    .\rings.exe --film-play dxr

Compare the exact same-player Common/DXR RGBA8 hashes before reading timings.
cue-0-cpu.ppm and cue-1-cpu.ppm are full 96x54 CPU reference previews of this
editable scene at clocks 2400 and 7200 (not 1080p GPU parity proofs). The hosted
64x64 WARP fallback uses a separate synthetic scene, not either Rings cue.
No physical RTX parity, performance, live presentation or audio result is claimed.
"""


def source(plan, root):
    """Read the exact tested checkout, independent of both native and JSON outputs."""
    dxr.require(plan["jobs"].get(WHOLE_FILM_JOB) is True, "Rings proof not selected")

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=root)

    dxr.require(git("rev-parse", "HEAD").decode().strip() == plan["revision"]
                and git("rev-parse", "HEAD^{tree}").decode().strip() == plan["tree"],
                "foreign Rings source tree")

    def tracked(path):
        entry = git("ls-tree", "-z", "HEAD", "--", path.as_posix())
        fields, name = entry.removesuffix(b"\0").split(b"\t", 1)
        mode, kind, oid = fields.decode("ascii").split()
        raw = _load(root / path, 1024*1024)
        dxr.require((mode, kind) == ("100644", "blob") and name.decode("ascii") == path.as_posix()
                    and raw == git("cat-file", "blob", oid),
                    f"working fixture differs from tested Rings source: {path.name}")
        return dict(git_blob=oid, sha256=dxr.digest(raw))

    graph_identity = tracked(GRAPH)
    document, issues = dxr.compiler.parse_graph_text(
        (root / GRAPH).read_text(encoding="utf-8"), source_name=str(root / GRAPH))
    dxr.require(document is not None and not issues, "invalid exact Rings graph")
    peers = []
    film = dxr.composition.read(document, observe_source=peers.append)
    inputs = {GRAPH.as_posix(): graph_identity}
    for dep in peers:
        path = GRAPH.with_name(dep.name)
        if path.as_posix() not in inputs:
            inputs[path.as_posix()] = tracked(path)
        dxr.require(inputs[path.as_posix()]["sha256"] == dep.sha256,
                    "Rings source read disagrees with checkout")
    dxr.require(film.score_end == film.end == 9600 and len(film.clips) == 2 and not film.titles
                and (film.width, film.height) == EXTENT and dxr.digest(film.score) == SCORE,
                "unexpected independent Rings timeline, score or raster")
    return document, film, inputs


def rebind(document, film, common, side, *, dev=False):
    """Re-lower the scene/commands/fingerprint, then rebuild the exact NWD2 structure."""
    model = dxr.nwp.decode_package(common, allow_dev=dev)
    if not dev:
        dxr.require(dxr.compiler.load_pinned_dxc_version(ROOT) in model.capability.toolchain_dxc_version,
                    "Rings did not use the pinned DXC")
    _, cases = dxr.ordinary_sources(document, film, model, EXTENT, generic=True)
    records, slots = dxr.inspect_sidecar(side, common)
    _, _, nc, ns, nb, nw, _, _, _ = dxr.HEADER.unpack_from(side)
    start = dxr.HEADER.size + nc*dxr.CUE.size
    end = start + ns*dxr.ROW.size
    at = end + nb*dxr.BOX.size + nw*dxr.WORD.size
    actual_variants = [(slot, cue, side[at+offset:at+offset+size])
                       for slot, cue, offset, size in dxr.ROW.iter_unpack(side[start:end])]
    dxr.require(side == dxr.pack_sidecar(common, cases, actual_variants),
                "Rings ray boxes, ancestry or slots differ from the independently lowered graph")
    routes = [dict(index=c["index"], begin=c["begin"], end=c["end"], route=c["ray_route"],
                   slots=c["ray_slots"]) for c in cases]
    dxr.require(len(records) == len(film.clips), "missing Rings NWD2 cue")
    return model, routes, slots


def inspect(sample, image, report):
    document, film, inputs = sample
    common = film_pe.embedded_package(image)
    side = film_pe.embedded_resource(image, dxr.PE_TYPE, dxr.PE_ID, dxr.SIDE_MAX)
    model, routes, slots = rebind(document, film, common, side)
    dxr.require(len(common) <= 16*1024**2, "oversized Rings Common package")
    pixels = _render_facts(model, EXTENT)
    info = report["dxr_comparison"]
    clips = [dict(label=c.label, begin=c.start, end=c.end, local_begin=c.local_start, source_sha256=c.sources)
             for c in film.clips]
    compiled = dict(target=GRAPH.stem, source=GRAPH.name, package_file="film.nwp", render_profile="1080p",
                    format="nwgraph.film-composition-export", version=1, ok=True, success=True,
                    native_assets_verified=True, delivery_state="whole-film-executable", native_packages=1,
                    standalone_cue_builds=0, silent_frames=0, coda_title=None, title_count=0, mirrored_titles=[],
                    clip_count=len(clips), clips=clips, package_sha256=dxr.digest(common), package_bytes=len(common),
                    executable_sha256=dxr.digest(image), executable_bytes=len(image),
                    semantic_digest=film.digest, presentation_end=film.end, score_end=film.score_end,
                    score_sha256=dxr.digest(film.score),
                    title_sha256=dxr.digest(dxr.whole.overlay_atlas(film, EXTENT)), **pixels)
    for k, v in compiled.items():
        dxr.require(k in report and type(report[k]) is type(v) and report[k] == v,
                    f"Rings compiler receipt differs from the exact program: {k}")
    dxr.require(info["default_backend"] == "common" and info["hardware"] == "not_run"
                and info["cues"] == routes and info["shader_slots"] == slots,
                "Rings receipt disagrees with independently lowered ray routes or shader slots")
    assets = rays.verify_image(image, common, info)
    identities = {k: compiled[k] for k in ("package_sha256", "executable_sha256", "score_sha256")}
    return dict(graph=GRAPH.as_posix(), input_blobs=inputs, **identities,
                compiler_fingerprint=model.capability.compiler_fingerprint,
                sidecar_sha256=dxr.digest(side), render_extent=list(EXTENT), routes=routes, shader_slots=slots,
                hosted=dict(assets=assets, root_serializer=dxr.ROOT_SERIALIZER,
                            transport=f"NW_FILM_TRANSPORT=natural segments:{len(clips)} score_end:{film.score_end} presentation_end:{film.end}",
                            optional_tamper_exit=70, separate_warp_fallback=dxr.smoke_receipt(info["warp"])))


def references(film, out):
    """Render two full, small CPU previews with the authored scene/camera/action and aspect."""
    rows = []
    width, height = REFERENCE_EXTENT
    for name, clip in zip(PREVIEW, film.clips, strict=True):
        document, issues = dxr.compiler.parse_graph_text(clip.graph, source_name=clip.target)
        dxr.require(document is not None and not issues, "invalid Rings CPU clip")
        root, = dxr.compiler._reachable_shader_roots(document)
        settings = json.loads(root.params["production"][0])
        settings["rendering"].update(width=width, height=height)
        settings_raw = json.dumps(settings, sort_keys=True, separators=(",", ":"), allow_nan=False)
        projected = replace(root, params={**root.params, "production": [settings_raw]})
        document = replace(document, nodes={**document.nodes, root.node_id: projected},
                           settings={**document.settings, "nw05_output_width": str(width),
                                     "nw05_output_height": str(height)})
        oracle = nw13_film.FrameOracle(document, projected)
        offset = (clip.end - clip.start)//2
        nw13_render.to_ppm(oracle.render(clip.local_start+offset), width, height, out / name)
        data = (out / name).read_bytes()
        rows.append(dict(file=name, tick=clip.start+offset, local_tick=clip.local_start+offset,
                         label=clip.label, extent=list(REFERENCE_EXTENT), sha256=dxr.digest(data)))
    dxr.require(len({r["sha256"] for r in rows}) == len(rows), "identical Rings CPU previews")
    return rows


def stage(plan, root, player, ordinary, build, directory):
    image = _load(player, 64*1024**2)
    package = film_pe.embedded_package(image)
    assets = player.with_suffix(".export")
    report = _load(assets / REPORT, 128*1024)
    parsed = json.loads(report)
    info = parsed["dxr_comparison"]
    side = film_pe.embedded_resource(image, dxr.PE_TYPE, dxr.PE_ID, dxr.SIDE_MAX)
    dxr.require(_load(assets / "film.nwp", 16*1024**2) == package
                and _load(assets / rays.SIDE, dxr.SIDE_MAX) == side,
                "Rings staged assets are not the linked PE")
    sample = source(plan, root)
    facts = inspect(sample, image, parsed)
    rays.verify_native(player, image, package, info)
    signal = film_pe.embedded_package(_load(ordinary, 64*1024**2))
    try:
        dxr.inspect_sidecar(side, signal)
    except dxr.ComparisonContractError as err:
        if "Common SHA mismatch" not in str(err):
            raise
    else:
        raise ValueError("unrelated ordinary film accepted the sidecar")
    lines = dxr.linked_probe(player, "--verify-transport", 30).stdout.splitlines()
    dxr.require(lines.count(facts["hosted"]["transport"]) == 1
                and f"NW_FILM_PACKAGE_SHA256={facts['package_sha256']} NW_FILM_SCORE_SHA256={facts['score_sha256']}" in lines,
                "linked Rings ordinary transport did not verify")
    # Change only the optional resource; default Common must still verify.
    i = image.find(side)
    if i < 0 or image.find(side, i + 1) != -1:
        raise ValueError("ambiguous optional payload mutation")
    with tempfile.TemporaryDirectory() as temp:
        damaged = Path(temp) / "changed.exe"
        bad = bytearray(image)
        bad[i+32] ^= 1
        damaged.write_bytes(bad)
        dxr.linked_probe(damaged, "--verify-assets", 30)
        proc = subprocess.run([str(damaged), "--verify-dxr-assets"], timeout=30, capture_output=True)
        if proc.returncode != 70 or b"NW23_DXR_ASSETS=verified" in proc.stdout:
            raise ValueError(f"foreign sidecar was not rejected by the native linker contract: {proc.returncode}")
    dxr.require(dxr.verify_warp_fallback(player, info["warp"]) == facts["hosted"]["separate_warp_fallback"],
                "different native WARP asset result")
    dxr.require(_load(player, 64*1024**2) == image, "Rings binary changed during native checks")
    directory.mkdir(parents=True)
    receipts = references(sample[1], directory)
    (directory / PLAYER).write_bytes(image)
    (directory / REPORT).write_bytes(report)
    (directory / "README.md").write_bytes(README)
    (directory / "SHA256.txt").write_bytes(f"{facts['executable_sha256']}  {PLAYER}\n".encode("ascii"))
    proof = dict(**facts, source=plan["revision"], tree=plan["tree"], plan=plan["id"], role=FILM_DXR_ROLE,
                 build=_build_facts(root, build), inbox_imports=windows_imports(player),
                 cpu_previews=receipts, scope=SCOPE)
    (directory / "proof.json").write_text(json.dumps(proof, indent=2, sort_keys=True) + "\n",
                                          encoding="utf-8", newline="\n")


def verify(plan, root, directory):
    dxr.require(directory.is_dir() and not directory.is_symlink() and
                {p.name for p in directory.iterdir()} == FILES | {"ci-payload.json"} and
                all(p.is_file() and not p.is_symlink() for p in directory.iterdir()), "unexpected Rings artifact inventory")
    sample = source(plan, root)
    image = _load(directory / PLAYER, 64*1024**2)
    report = json.loads(_load(directory / REPORT, 128*1024))
    facts = inspect(sample, image, report)
    with tempfile.TemporaryDirectory() as temp:
        preview_root = Path(temp)
        rows = references(sample[1], preview_root)
        header = f"P6\n{REFERENCE_EXTENT[0]} {REFERENCE_EXTENT[1]}\n255\n".encode("ascii")
        size = len(header) + 3*REFERENCE_EXTENT[0]*REFERENCE_EXTENT[1]
        for row in rows:
            data = _load(directory / row["file"], size)
            expected = (preview_root / row["file"]).read_bytes()
            # Libm round-off at an 8-bit RGB quantization boundary may differ across hosts.
            dxr.require(len(data) == size and data.startswith(header)
                        and max(abs(a-b) for a,b in zip(data,expected,strict=True)) <= 1,
                        "Rings CPU preview differs from the independently rendered cue")
            row["sha256"] = dxr.digest(data)
    expected = dict(**facts, source=plan["revision"], tree=plan["tree"], plan=plan["id"], role=FILM_DXR_ROLE,
                    build=_build_facts(root), inbox_imports=windows_imports(directory / PLAYER),
                    cpu_previews=rows, scope=SCOPE)
    actual = json.loads(_load(directory / "proof.json", 128*1024))
    dxr.require(dxr.nwp.canonical_json_bytes(actual) == dxr.nwp.canonical_json_bytes(expected)
                and _load(directory / "README.md", 4096) == README
                and _load(directory / "SHA256.txt", 256) == f"{facts['executable_sha256']}  {PLAYER}\n".encode("ascii"),
                "Rings artifact evidence disagrees with the exact source/PE")
    print("NW37_FILM_DXR=verified graph:rings cpu_previews:2 separate_fallback:WARP hardware:not_run")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["stage", "verify"])
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--player", type=Path)
    parser.add_argument("--ordinary", type=Path)
    parser.add_argument("--build-tree", type=Path)
    args = parser.parse_args()
    plan = json.loads(os.environ["PLAN"])
    check(plan)
    if args.command == "stage":
        if os.name != "nt" or args.player is None or args.player.name != PLAYER or not args.ordinary or not args.build_tree:
            parser.error("stage requires an actual Windows rings.exe, ordinary Signal and build tree")
        stage(plan, ROOT, args.player.resolve(), args.ordinary.resolve(), args.build_tree.resolve(), args.directory.resolve())
    else:
        verify(plan, ROOT, args.directory.absolute())


if __name__ == "__main__":
    main()
