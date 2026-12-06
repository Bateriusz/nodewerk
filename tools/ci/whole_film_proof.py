"""Publish only the verified, ordinary Windows export of the authored Signal fixture."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile
import time

# The PE reader is content-neutral despite its historical consumer's module name.
from cube_delivery import _load, _render_facts
from film_pe import embedded_package
import nwp_package
import nw11_pe_dependencies
from product_plan import WHOLE_FILM_GRAPH, WHOLE_FILM_JOB, WHOLE_FILM_ROLE, check
from production_targets import WHOLE_FILM_FIXTURE_DOC

PLAYER = "signal.exe"
GRAPH = Path(WHOLE_FILM_GRAPH)
EXE_LIMIT = 64 * 1024 * 1024
PACKAGE_LIMIT = 16 * 1024 * 1024
RECEIPT_LIMIT = 64 * 1024
SMOKE_LIMIT = 16 * 1024
SCORE_SHA = "d9ad0c033a09fb8bf5facd05f63f448eda0aea7928c2ebfeef42f5f172a2376b"
CUES = ((0, 4800, 0), (4800, 9600, 4800))
LABELS = ("Amber pulse", "Cyan echo")
END = 9600
EXTENT = (1920, 1080)
SMOKE = {
    "--verify-assets": f"NW_FILM_ASSETS=verified cues:2 titles:0 score_end:{END} presentation_end:{END}",
    "--verify-transport": f"NW_FILM_TRANSPORT=natural segments:2 score_end:{END} presentation_end:{END}",
}
COMPILER = "composition.json"
EVIDENCE = "proof.json"
REJECTION = "corrupt-package"
CHECKSUM_DIAGNOSTIC = "package_checksum_mismatch: package integrity checksum does not match"
WINDOWS_SOURCE = "Windows hosted; no display/GPU/audio endpoint requested"
CONFIG = {
    "CMAKE_GENERATOR": "Ninja", "CMAKE_BUILD_TYPE": "MinSizeRel",
    "NW_BUILD_PROFILE": "release", "NW_ENFORCE_PINNED_TOOLCHAIN": "ON",
    "NW_USE_INBOX_UCRT": "ON", "NW_BUILD_AUDIO": "ON",
    "NW07_CAPTURE_CONTROLS": "OFF",
}
TOOLCHAIN = Path("benchmarks/toolchain-manifest.v1.json")
FILES = {PLAYER, COMPILER, EVIDENCE, "SHA256.txt", "ci-payload.json"}


def _tracked_inputs(root):
    """Require raw working fixture bytes to agree with the exact source tree."""
    prefix = GRAPH.parent.as_posix()
    args = {"cwd": root}
    tree = subprocess.check_output(["git", "ls-tree", "-rz", "HEAD", "--", prefix], **args)
    files = {}
    if not tree:
        raise ValueError("authored Signal input is absent from the source tree")
    for entry in tree.rstrip(b"\0").split(b"\0"):
        meta, name = entry.split(b"\t", 1)
        mode, kind, oid = meta.decode("ascii").split()
        path = name.decode("ascii")
        if path == WHOLE_FILM_FIXTURE_DOC:
            continue
        if ((mode, kind) != ("100644", "blob") or not path.startswith(prefix + "/")
                or not re.fullmatch(r"[a-z0-9_./-]+", path) or ".." in Path(path).parts):
            raise ValueError("unexpected whole-film fixture member")
        _load(root / path, PACKAGE_LIMIT)
        actual = subprocess.check_output(["git", "hash-object", "--no-filters", "--", path], **args)
        if oid != actual.decode("ascii").strip():
            raise ValueError(f"whole-film fixture differs from tested tree: {path}")
        files[path] = oid
    if WHOLE_FILM_GRAPH not in files:
        raise ValueError("authored Signal input is absent from the source tree")
    return files


def windows_imports(player):
    return nw11_pe_dependencies.collect([player])["executables"][0]["dlls"]


def describe(plan, root, image):
    if plan["jobs"].get(WHOLE_FILM_JOB) is not True:
        raise ValueError("Signal fixture proof was not independently selected")
    raw = embedded_package(image)
    if len(raw) > PACKAGE_LIMIT:
        raise ValueError("unbounded Signal package")
    package = nwp_package.decode_package(raw, max_total_bytes=PACKAGE_LIMIT)
    cues = tuple(tuple(a.value for a in op.operands) for op in package.frame
                 if op.opcode == "frame.select_cue")
    if cues != CUES:
        raise ValueError("embedded Signal package changed its two cue windows or added a coda")
    if not package.audio_song or sha256(package.audio_song).hexdigest() != SCORE_SHA:
        raise ValueError("embedded Signal score differs from the accepted fixture")
    atlas = [p.value for p in package.parameters
             if p.name == "nw.buffer.init.8" and p.type == "film_overlay_v1"]
    if atlas != [struct.pack("<7I", 0x31414643, 0, END, END, 0, *EXTENT)]:
        raise ValueError("Signal title atlas added an overlay or changed the score end")
    return {
        "version": 1, "role": WHOLE_FILM_ROLE, "target": "signal",
        "source": plan["revision"], "tree": plan["tree"], "plan": plan["id"],
        "graph": WHOLE_FILM_GRAPH, "input_git_blobs": _tracked_inputs(root),
        "package_sha256": sha256(raw).hexdigest(), "package_bytes": len(raw),
        "score_sha256": SCORE_SHA, "score_end": END, "presentation_end": END,
        "silent_frames": 0, "title_count": 0, "clip_count": len(CUES),
        "native_packages": 1, "standalone_cue_builds": 0,
        "executable_sha256": sha256(image).hexdigest(), "executable_bytes": len(image),
        **_render_facts(package, EXTENT),
    }


def verify_compiler_report(report, expected):
    for key in ("target", "package_sha256", "package_bytes", "score_sha256", "score_end", "presentation_end",
                "silent_frames", "title_count", "clip_count", "native_packages", "standalone_cue_builds",
                "executable_sha256", "executable_bytes", "render_extent", "render_output_bytes"):
        if report.get(key) != expected[key] or type(report[key]) is not type(expected[key]):
            raise ValueError(f"ordinary export and embedded Signal program disagree: {key}")
    clips = report.get("clips", [])
    if (report.get("format") != "nwgraph.film-composition-export" or report.get("package_file") != "film.nwp"
            or report.get("delivery_state") != "whole-film-executable" or report.get("native_assets_verified") is not True
            or report.get("source") != GRAPH.name or report.get("ok") is not True or report.get("coda_title") is not None
            or not isinstance(clips, list)
            or tuple((c.get("begin"), c.get("end"), c.get("local_begin")) for c in clips) != CUES
            or tuple(c.get("label") for c in clips) != LABELS):
        raise ValueError("ordinary export did not preserve the authored Signal cue list")


def _identity(expected):
    return f"NW_FILM_PACKAGE_SHA256={expected['package_sha256']} NW_FILM_SCORE_SHA256={expected['score_sha256']}"


def _expected_markers(mode, expected):
    if mode == REJECTION:
        return [CHECKSUM_DIAGNOSTIC]
    markers = [SMOKE["--verify-assets"], _identity(expected)]
    if mode == "--verify-transport":
        markers.append(SMOKE[mode])
    return markers


def _check_markers(mode, lines, expected):
    markers = [line for line in lines if line.startswith(("NW_FILM_", "package_checksum_mismatch:"))]
    if sorted(markers) != sorted(_expected_markers(mode, expected)):
        raise ValueError(f"{mode}: missing, duplicate or wrong native Signal evidence")


def _run_smoke(player, mode, expected):
    start = time.monotonic()
    negative = mode == REJECTION
    option = "--verify-assets" if negative else mode
    with tempfile.TemporaryFile() as output:
        try:
            proc = subprocess.run([str(player.resolve()), option], cwd=player.parent,
                                  stdout=output, stderr=subprocess.STDOUT, timeout=30, check=False)
        except subprocess.TimeoutExpired as error:
            raise ValueError(f"{mode}: exceeded the 30-second bounded native smoke") from error
        output.seek(0)
        data = output.read(SMOKE_LIMIT + 1)
        if proc.returncode != (70 if negative else 0):
            raise ValueError(f"{mode}: unexpected native process exit {proc.returncode}; first bytes: {data[:512]!r}")
        if len(data) > SMOKE_LIMIT:
            raise ValueError(f"{mode}: unbounded native process output")
    lines = data.decode("utf-8").splitlines()
    _check_markers(mode, lines, expected)
    markers = _expected_markers(mode, expected)
    print(f"{mode}: {'; '.join(markers)}")
    return {"exit_code": proc.returncode, "markers": markers,
            "elapsed_ms": round((time.monotonic()-start)*1000)}


def _corrupt_checksum(image, raw):
    # The independently extracted bytes must occur exactly once. Change only
    # one checksum byte of the RCDATA payload, not the executable code or PE.
    if image.count(raw) != 1:
        raise ValueError("cannot locate the singleton negative-control payload")
    at = image.index(raw)+len(raw)-1
    return image[:at]+bytes([image[at]^1])+image[at+1:]


def _toolchain_manifest_sha256(root):
    data = _load(root / TOOLCHAIN, 128*1024)
    tracked = subprocess.check_output(["git", "show", "HEAD:" + TOOLCHAIN.as_posix()], cwd=root)
    if data != tracked:
        raise ValueError("toolchain manifest bytes differ from the tested tree")
    return sha256(data).hexdigest()


def _build_facts(root, build=None):
    if build is not None:
        text = _load(build / "CMakeCache.txt", 1024*1024).decode("utf-8")
        entries = (re.fullmatch(r"(\w+):\w+=(.*)", line) for line in text.splitlines())
        matches = [(m[1], m[2]) for m in entries if m is not None and m[1] in CONFIG]
        if len(matches) != len(CONFIG) or dict(matches) != CONFIG:
            raise ValueError("Signal was not built by the pinned release configuration")
    return {"cache_values": CONFIG, "toolchain_manifest_sha256": _toolchain_manifest_sha256(root),
            "windows_powershell": "5.1"}


def stage(plan, root, player, directory, build):
    assets = player.with_name("signal.export")
    if not assets.is_dir() or assets.is_symlink():
        raise ValueError("ordinary Signal export directory missing")
    members = tuple(assets.rglob("*"))
    if (any(p.is_symlink() for p in members)
            or {p.relative_to(assets).as_posix() for p in members if p.is_file() and p.suffix.lower() == ".nwp"}
            != {"film.nwp"}):
        raise ValueError("ordinary export must produce exactly one whole-film package")
    image = _load(player, EXE_LIMIT)
    raw = _load(assets / "film.nwp", PACKAGE_LIMIT)
    if embedded_package(image) != raw:
        raise ValueError("ordinary export's package does not match the actual executable resource")
    expected = describe(plan, root, image)
    report = _load(assets / COMPILER, RECEIPT_LIMIT)
    verify_compiler_report(json.loads(report), expected)
    imports = windows_imports(player)
    config = _build_facts(root, build)
    smoke = {option: _run_smoke(player, option, expected) for option in SMOKE}
    with tempfile.TemporaryDirectory(prefix="signal-negative-", dir=player.parent) as temp:
        corrupt = Path(temp) / PLAYER
        corrupt.write_bytes(_corrupt_checksum(image, raw))
        smoke[REJECTION] = _run_smoke(corrupt, REJECTION, expected)
    if _load(player, EXE_LIMIT) != image:
        raise ValueError("Signal executable changed during native smoke")
    directory.mkdir(parents=True)
    (directory / PLAYER).write_bytes(image)
    (directory / COMPILER).write_bytes(report)
    (directory / "SHA256.txt").write_text(f"{expected['executable_sha256']}  {PLAYER}\n",
                                            encoding="ascii", newline="\n")
    evidence = {**expected, "hosted_checks": smoke, "physical_preview": "not tested",
                "host": WINDOWS_SOURCE, "inbox_imports": imports, "build": config}
    (directory / EVIDENCE).write_text(json.dumps(evidence, indent=2, sort_keys=True) + "\n",
                                       encoding="utf-8", newline="\n")


def verify(plan, root, directory):
    if {p.name for p in directory.iterdir()} != FILES or any(
            p.is_symlink() or not p.is_file() for p in directory.iterdir()):
        raise ValueError("unexpected Signal artifact inventory")
    expected = describe(plan, root, _load(directory / PLAYER, EXE_LIMIT))
    verify_compiler_report(json.loads(_load(directory / COMPILER, RECEIPT_LIMIT)), expected)
    if _load(directory / "SHA256.txt", 256) != f"{expected['executable_sha256']}  {PLAYER}\n".encode("ascii"):
        raise ValueError("Signal executable hash list is not exact")
    receipt = json.loads(_load(directory / EVIDENCE, RECEIPT_LIMIT))
    if (receipt.pop("physical_preview") != "not tested"
            or receipt.pop("host") != WINDOWS_SOURCE
            or receipt.pop("inbox_imports") != windows_imports(directory / PLAYER)
            or receipt.pop("build") != _build_facts(root)):
        raise ValueError("wrong whole-film proof scope")
    native = receipt.pop("hosted_checks")
    if set(native) != set(SMOKE) | {REJECTION} or receipt != expected or any(
            type(receipt[k]) is not type(expected[k]) for k in expected):
        raise ValueError("Signal receipt does not match the exact decoded executable")
    for option, check in native.items():
        if (set(check) != {"exit_code", "markers", "elapsed_ms"}
                or type(check["exit_code"]) is not int or check["exit_code"] != (70 if option == REJECTION else 0)
                or type(check["elapsed_ms"]) is not int or not 0 <= check["elapsed_ms"] <= 60_000
                or not isinstance(check["markers"], list) or not all(isinstance(line, str) for line in check["markers"])):
            raise ValueError(f"{option}: invalid native proof")
        _check_markers(option, check["markers"], expected)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["preflight", "stage", "verify"])
    parser.add_argument("--directory", type=Path)
    parser.add_argument("--player", type=Path)
    parser.add_argument("--build-tree", type=Path)
    args = parser.parse_args()
    plan = json.loads(os.environ["PLAN"])
    check(plan)
    root = Path(__file__).resolve().parents[2]
    if args.command == "preflight":
        if plan["jobs"].get(WHOLE_FILM_JOB) is not True:
            parser.error("whole-film proof is not selected")
        _tracked_inputs(root)
        _toolchain_manifest_sha256(root)
        return
    if args.directory is None:
        parser.error("stage/verify requires --directory")
    if args.command == "stage":
        if os.name != "nt" or args.player is None or args.player.name != PLAYER or args.build_tree is None:
            parser.error("stage requires an actual Windows export named signal.exe and its build tree")
        stage(plan, root, args.player, args.directory, args.build_tree)
    else:
        verify(plan, root, args.directory)


if __name__ == "__main__":
    main()
