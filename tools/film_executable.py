"""Transactional Windows link for a complete graph. No per-production source files."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

import film_pe
import nw03_compiler
import nw05_export
import nwp_package

ROOT = Path(__file__).resolve().parents[1]


def _run(arguments, *, cwd):
    process = subprocess.run(arguments, cwd=cwd, stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, encoding="utf-8", errors="replace", check=False)
    if process.returncode:
        raise nw05_export.ExportError(f"{Path(arguments[0]).name} failed ({process.returncode}): "
                                      + process.stdout[-8000:])
    return process.stdout.splitlines()


def link(graph, output, asset_directory, *, build_directory, export_options, report_path):
    """Build against a private stage; a failed compile/link/check never replaces the EXE."""
    if os.name != "nt":
        raise nw05_export.ExportError("whole-film EXE linking requires Windows x64, the pinned "
                                      "nw07-release toolchain and a Visual Studio developer shell; "
                                      "use .nwp for portable package export")
    if export_options.get("allow_unpinned_dxc") or export_options.get("allow_test_payloads"):
        raise nw05_export.ExportError("standalone whole-film export requires release DXIL")
    output, assets = Path(output).absolute(), Path(asset_directory).absolute()
    if any(c in assets.as_posix() for c in '"\r\n') or output.is_symlink() or assets.is_symlink():
        raise nw05_export.ExportError("unsupported or linked whole-film output location")
    graph_path = Path(graph).resolve()
    if graph_path.is_relative_to(assets.resolve()):
        raise nw05_export.ExportError("input project is inside the replaceable film output directory")
    extra = Path(report_path).absolute() if report_path else None
    if extra is not None and extra == assets / "composition.json":
        extra = None
    if extra is not None and (extra.is_symlink() or extra.resolve() in (output.resolve(),graph_path)
                              or extra.resolve().is_relative_to(assets.resolve())):
        raise nw05_export.ExportError("report must be separate from the graph, executable and asset directory")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".film-link-", dir=output.parent) as tmp:
        stage = Path(tmp)
        staged_assets = stage / "assets"
        result = nw05_export.export_graph(graph, staged_assets, **export_options)
        manifest = dict(result.report)
        package_name = manifest["package_file"]
        reference = package_name == "the_cube.nwp"
        target = "nw_cube_player" if reference else "nw_film_player"
        selector = "NW_CUBE_ASSETS" if reference else "NW_FILM_ASSETS"
        build = Path(build_directory).absolute() if build_directory else stage / "build"
        if build == assets or build.is_relative_to(assets) or assets.is_relative_to(build):
            raise nw05_export.ExportError("the film build tree and export directory must be separate")
        dxc = nw03_compiler.resolve_dxc(export_options.get("dxc_executable"))
        if not dxc:
            raise nw05_export.ExportError("release DXC is unavailable for the player")
        _run(["cmake","--preset","nw07-release","-B",str(build),"-DNW_BUILD_AUDIO=ON",
              "-DNW_ENFORCE_PINNED_TOOLCHAIN=ON",f"-DNW_DXC_EXECUTABLE={Path(dxc).resolve().as_posix()}",
              f"-D{selector}={staged_assets.as_posix()}"], cwd=ROOT)
        _run(["cmake","--build",str(build),"--target",target,"--parallel","2"], cwd=ROOT)
        exe = build / (target+".exe")
        if not exe.is_file() or exe.is_symlink():
            raise nw05_export.ExportError("linker did not produce the release executable")
        image = exe.read_bytes()
        ceiling = export_options["settings"].byte_ceiling
        if ceiling is not None and len(image)>ceiling:
            raise nw05_export.ExportError(f"whole-film EXE requires {len(image)} bytes (explicit ceiling {ceiling})")
        package = (staged_assets/package_name).read_bytes()
        if film_pe.embedded_package(image) != package:
            raise nw05_export.ExportError("embedded PE package differs from the graph export")
        decoded = nwp_package.decode_package(package, allow_dev=False)
        score_hash = hashlib.sha256(decoded.audio_song or b"").hexdigest()
        package_hash = hashlib.sha256(package).hexdigest()
        if (not decoded.audio_song or package_hash != manifest["package_sha256"]
                or score_hash != manifest["score_sha256"]):
            raise nw05_export.ExportError("export metadata disagrees with embedded media identity")
        checked = _run([str(exe),"--verify-assets"],cwd=stage)
        if reference:
            matched = (f"NW20_VERIFIED_PACKAGES=1 NW20_OFFLINE_AUDIO_CUTS=4,5 NW20_PACKAGE_SHA256={package_hash}"
                       in checked and any(line.endswith(" NW20_SCORE_SHA256="+score_hash) for line in checked))
        else:
            matched = (f"NW_FILM_PACKAGE_SHA256={package_hash} NW_FILM_SCORE_SHA256={score_hash}" in checked
                       and (f"NW_FILM_ASSETS=verified cues:{manifest['clip_count']} titles:{manifest['title_count']} "
                            f"score_end:{manifest['score_end']} presentation_end:{manifest['presentation_end']}") in checked)
        if not matched:
            raise nw05_export.ExportError("native verifier did not confirm the linked package and graph identity")
        manifest.update(delivery_state="whole-film-executable", executable_bytes=len(image),
                        executable_sha256=hashlib.sha256(image).hexdigest(), native_assets_verified=True)
        encoded = (json.dumps(manifest, indent=2, sort_keys=True)+"\n").encode()
        (staged_assets/"composition.json").write_bytes(encoded)
        # Rebuilds from the published resource directory must not point into our temp stage.
        rc = staged_assets / ("cube_assets.rc" if reference else "film_assets.rc")
        rc.write_text(f'#pragma code_page(65001)\n100 RCDATA "{(assets/package_name).as_posix()}"\n',
                      encoding="utf-8", newline="\n")
        staged_exe = stage/"verified.exe"
        staged_exe.write_bytes(image)
        old_assets = stage/"previous-assets"
        if assets.exists():
            if not assets.is_dir():
                raise nw05_export.ExportError("film export companion path is not a directory")
            os.replace(assets,old_assets)
        try:
            os.replace(staged_assets,assets)
            os.replace(staged_exe,output)
        except OSError:
            if assets.exists():
                os.replace(assets,staged_assets)
            if old_assets.exists():
                os.replace(old_assets,assets)
            raise
        if extra:
            nw05_export._write_bytes(extra,encoded)
    return manifest
