"""Transactional Windows link for a complete graph. No per-production source files."""
from __future__ import annotations

from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time

import film_pe
import nw03_compiler
import nw05_export
import nwp_package

ROOT = Path(__file__).resolve().parents[1]
# This build-directory option is exclusively for the CLI export target.
# Explicitly remove legacy inputs from older uses of that same build cache.
_LEGACY_SELECTORS = ("NW_CUBE_ASSETS", "NW_CUBE_ASSETS_1440P", "NW_CUBE_ASSETS_2160P",
                     "NW23_CUBE_DXR_ASSETS")


def _check_windows():
    if os.name != "nt":
        raise nw05_export.ExportError("whole-film EXE linking requires Windows x64, the pinned "
                                      "nw07-release toolchain and a Visual Studio developer shell; "
                                      "use .nwp for portable package export")


def _run(arguments, *, cwd):
    hosted_build = (os.name == "nt" and os.environ.get("GITHUB_ACTIONS") == "true"
                    and Path(arguments[0]).name.lower() in ("cmake", "cmake.exe"))
    if hosted_build:
        began = time.monotonic()
        print("START whole-film CMake " + " ".join(map(str, arguments)), flush=True)
        # Production owns this complete export process; emit live Ninja/link
        # output to that owner rather than waiting until CMake has terminated.
        # Only a bounded error tail is needed for configure/build (their
        # return value is not consumed). Other commands keep the full output.
        tail = ""
        with subprocess.Popen(arguments, cwd=cwd, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, encoding="utf-8", errors="replace") as process:
            for line in process.stdout:
                print("[whole-film] " + line.rstrip(), flush=True)
                tail = (tail + line)[-8000:]
            code = process.wait()
        print(f"{'FAIL' if code else 'END'} whole-film CMake elapsed={time.monotonic()-began:.3f}s exit={code}", flush=True)
        if code:
            raise nw05_export.ExportError(f"{Path(arguments[0]).name} failed ({code}): " + tail)
        return tail.splitlines()
    process = subprocess.run(arguments, cwd=cwd, stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, encoding="utf-8", errors="replace", check=False)
    if process.returncode:
        raise nw05_export.ExportError(f"{Path(arguments[0]).name} failed ({process.returncode}): "
                                      + process.stdout[-8000:])
    return process.stdout.splitlines()


_OWNED_CMAKE_MARKER = ".nodewerk-owned-cmake"


def _owned_film_owner(bounds):
    from ci.runner_budget import OwnedBuilds, child_environment

    revision = os.environ.get("CI_REVISION", "")
    if (os.name != "nt" or os.environ.get("GITHUB_ACTIONS") != "true" or
            os.environ.get("NW_CI_CURRENT_BUILD_SCHEDULE") != "true" or
            not re.fullmatch(r"[a-f0-9]{40}", revision)):
        raise nw05_export.ExportError("owned whole-film CMake requires the exact current hosted build route")
    owner = OwnedBuilds(*bounds)
    family = owner.family()
    raw = bytearray()

    def capture(chunk):
        room = 256 - len(raw)
        raw.extend(chunk[:room])
        if len(chunk) > room:
            raise ValueError("unexpected whole-film source response size")

    owner.call("whole-film/source", family, ["git", "rev-parse", "HEAD"], cwd=ROOT,
               env=child_environment(1), phase="source", emit=capture)
    if raw.strip() != revision.encode("ascii"):
        raise nw05_export.ExportError("foreign exact revision for owned whole-film CMake")
    return owner, family


def _check_build_quarantine(build):
    marker = build / _OWNED_CMAKE_MARKER
    if marker.is_symlink() or marker.exists():
        raise nw05_export.ExportError("whole-film build tree is owned or quarantined; use a different verified build directory")
    return marker


def _configure_and_build(configure, compile, *, cwd, build, jobs, bounds, quarantine):
    if bounds is None:
        _check_build_quarantine(build)
        _run(configure, cwd=cwd)
        _run(compile, cwd=cwd)
        return

    from ci.runner_budget import BoundedCommandFailure, child_environment

    try:
        owner, family = _owned_film_owner(bounds)
    except (BoundedCommandFailure, ValueError) as exc:
        raise nw05_export.ExportError(str(exc)) from exc

    # A reusable build root must not be used by a later invocation if
    # a failed command still owns files. Do not remove a previous marker.
    env = child_environment(jobs)
    build.mkdir(parents=True, exist_ok=True)
    marker = _check_build_quarantine(build)
    try:
        with marker.open("x", encoding="ascii") as lease:
            lease.write("Remove only after confirming the old command tree and output pipes have retired.\n")
    except FileExistsError as exc:
        raise nw05_export.ExportError("whole-film build tree is already owned or quarantined") from exc

    try:
        owner.call("whole-film/configure", family, configure, cwd=cwd, env=env, phase="configure")
        owner.call("whole-film/build", family, compile, cwd=cwd, env=env, phase="build")
    except BoundedCommandFailure as exc:
        cleanup = None
        if exc.result.safe_to_release:
            try:
                marker.unlink()
            except OSError as release:
                cleanup = release
                quarantine.append(build)
        else:
            quarantine.append(build)
        # A marker removal failure is secondary to the first process fault.
        detail = str(exc) + (f"; secondary marker cleanup: {cleanup}" if cleanup else "")
        raise nw05_export.ExportError(detail) from exc
    except BaseException:
        # Without a verified terminal result the workspace is not reusable.
        quarantine.append(build)
        raise
    else:
        try:
            marker.unlink()
        except OSError:
            quarantine.append(build)
            raise


def _discard_stage(stage, quarantine):
    if quarantine:
        print(f"whole-film build scratch retained for unconfirmed retirement: {stage}", flush=True)
    else:
        shutil.rmtree(stage, ignore_errors=True)


def _publish(files):
    """Replace the complete output set, staging on each destination filesystem.

    Nothing is written to the final paths until all data is staged. Restore
    prior files in reverse order if any atomic replacement fails. If the
    filesystem rejects even rollback, leave recoverable bytes in place and
    identify their backup directories rather than dropping the old release.
    """
    journal = []
    backups = []
    rollback_errors = []
    try:
        # Prepare independent backups before attempting any replacement.
        for source, target in files:
            backup = Path(tempfile.mkdtemp(prefix=".film-rollback-", dir=target.parent))
            backups.append(backup)
            journal.append((source, target, backup / target.name, False, False))
        for index,(source,target,backup,_,_) in enumerate(journal):
            had_previous = target.exists()
            if had_previous:
                os.replace(target,backup)
            journal[index] = (source,target,backup,had_previous,False)
            os.replace(source,target)
            journal[index] = (source,target,backup,had_previous,True)
    except OSError as initial:
        for source,target,backup,had_previous,installed in reversed(journal):
            try:
                if installed:
                    os.replace(target,source)
                if had_previous:
                    os.replace(backup,target)
            except OSError as failure:
                rollback_errors.append(f"{target.name}: {failure}; backup: {backup.parent}")
        if rollback_errors:
            raise nw05_export.ExportError("whole-film publication and rollback failed: " +
                                          "; ".join(rollback_errors)) from initial
        raise
    finally:
        if not rollback_errors:
            for backup in backups:
                # A deferred deletion is not a publication failure. It can
                # occur when a Windows process still owns a read-only handle.
                shutil.rmtree(backup, ignore_errors=True)


def link(graph, output, asset_directory, *, build_directory, export_options, report_path,
         dxr_comparison=False, owned_build_bounds=None, _prepared_assets=None, _candidate_prepared_request=None,
         _qualification_request=None):
    """Build against a private stage; a failed compile/link/check never replaces the EXE."""
    _check_windows()
    if export_options.get("allow_unpinned_dxc") or export_options.get("allow_test_payloads"):
        raise nw05_export.ExportError("standalone whole-film export requires release DXIL")
    if _candidate_prepared_request is not None and _qualification_request is not None:
        raise nw05_export.ExportError("ambiguous prepared film authority")
    request = _qualification_request if _qualification_request is not None else _candidate_prepared_request
    if request is not None and (_prepared_assets is None or dxr_comparison or report_path is not None):
        raise nw05_export.ExportError("invalid internal candidate prepared linkage")
    output, assets = Path(output).absolute(), Path(asset_directory).absolute()
    if any(c in assets.as_posix() for c in '"\r\n') or output.is_symlink() or assets.is_symlink():
        raise nw05_export.ExportError("unsupported or linked whole-film output location")
    graph_path, asset_path, executable_path = Path(graph).resolve(), assets.resolve(), output.resolve()
    if graph_path.is_relative_to(asset_path):
        raise nw05_export.ExportError("input project is inside the replaceable film output directory")
    extra = Path(report_path).absolute() if report_path else None
    extra_path = extra.resolve() if extra is not None else None
    if extra_path == asset_path / "composition.json" and not extra.is_symlink():
        extra, extra_path = None, None
    if extra_path is not None and (extra.is_symlink() or
            any(extra_path.is_relative_to(p) or p.is_relative_to(extra_path)
                for p in (graph_path,executable_path,asset_path))):
        raise nw05_export.ExportError("report must be separate from the graph, executable and asset directory")
    for target, check in ((assets, Path.is_dir),(output,Path.is_file),(extra,Path.is_file)):
        if target is not None and target.exists() and not check(target):
            raise nw05_export.ExportError(f"invalid whole-film destination type: {target.name}")
    reuse = Path(build_directory).resolve() if build_directory else None
    if reuse is not None and any(reuse.is_relative_to(p) or p.is_relative_to(reuse)
                                 for p in (graph_path,executable_path,asset_path,extra_path) if p is not None):
        raise nw05_export.ExportError("the film build tree must be separate from input and output paths")
    output.parent.mkdir(parents=True, exist_ok=True)
    with ExitStack() as cleanup:
        quarantine = []
        if owned_build_bounds is None:
            stage = Path(cleanup.enter_context(tempfile.TemporaryDirectory(prefix=".film-link-", dir=output.parent,
                                                                              ignore_cleanup_errors=True)))
        else:
            stage = Path(tempfile.mkdtemp(prefix=".film-link-", dir=output.parent))
            cleanup.callback(_discard_stage, stage, quarantine)
        if extra is not None:
            extra.parent.mkdir(parents=True,exist_ok=True)
            external_stage = Path(cleanup.enter_context(
                tempfile.TemporaryDirectory(prefix=".film-report-", dir=extra.parent, ignore_cleanup_errors=True)))
        else:
            external_stage = None
        staged_assets = stage / "assets"
        if _prepared_assets is None:
            result = nw05_export.export_graph(graph, staged_assets,
                                              composition_generic_assets=True, **export_options)
            manifest = dict(result.report)
        else:
            # Only the internal, source/attempt-bound production scheduler may
            # supply a sealed package from an earlier owned preparation process.
            # Ordinary CLI exports never accept arbitrary prepared assets.
            if request is None:
                if (os.environ.get("GITHUB_ACTIONS") != "true" or
                        os.environ.get("GITHUB_EVENT_NAME") != "push" or
                        os.environ.get("GITHUB_REF") != "refs/heads/main" or dxr_comparison):
                    raise nw05_export.ExportError("prepared whole-film assets require the hosted production route")
            else:
                if _qualification_request is not None:
                    from ci.production_distribution import admit_qualification_prepared as admit
                else:
                    from ci.film_local_delivery import admit_candidate_prepared as admit
                def check_candidate():
                    return admit(Path(request), graph=graph_path,
                        prepared=Path(_prepared_assets), output=output, assets=assets,
                        build=reuse, options=export_options)
                candidate_preparation = check_candidate()
            prepared = Path(_prepared_assets).resolve(strict=True)
            if not prepared.is_dir() or Path(_prepared_assets).is_symlink():
                raise nw05_export.ExportError("invalid prepared whole-film directory")
            shutil.copytree(prepared, staged_assets)
            manifest = json.loads((staged_assets / "composition.json").read_bytes())
            if (manifest.get("delivery_state") != "whole-film-package" or
                    manifest.get("source") != graph_path.name or
                    manifest.get("render_profile") != export_options.get("composition_render_profile") or
                    hashlib.sha256((staged_assets / "film.nwp").read_bytes()).hexdigest() != manifest.get("package_sha256")):
                raise nw05_export.ExportError("prepared whole-film package/profile identity differs")
            # Resource compiler must read the staged immutable package, not the
            # preparer's earlier output directory.
            (staged_assets / "film_assets.rc").write_text(
                f'#pragma code_page(65001)\n100 RCDATA "{(staged_assets / "film.nwp").as_posix()}"\n',
                encoding="utf-8", newline="\n")
        package_name = "film.nwp"
        if manifest.get("package_file") != package_name:
            raise nw05_export.ExportError("whole-film exporter did not emit the standard linkage inputs")
        target = "nw_film_player"
        build = reuse if reuse is not None else stage / "build"
        dxc = nw03_compiler.resolve_dxc(export_options.get("dxc_executable"))
        if not dxc:
            raise nw05_export.ExportError("release DXC is unavailable for the player")
        comparison = None
        if dxr_comparison:
            import whole_film_dxr
            comparison = whole_film_dxr.prepare(graph, staged_assets, manifest, dxc,
                                                 export_options.get("optimization","O2"))
        jobs, link_budget = 2, []
        if os.name == "nt" and os.environ.get("GITHUB_ACTIONS") == "true":
            from ci.runner_budget import hosted_build_slots
            jobs = hosted_build_slots()
            link_budget = [f"-DNW_CI_SINGLE_LINK_TARGET={target}",
                           f"-DNW_CI_SINGLE_LINK_THREADS={jobs}"]
            print(f"whole-film build: Ninja={jobs} link-budget={jobs}", flush=True)
        _configure_and_build(
            ["cmake","--preset","nw07-release","-B",str(build),"-DNW_BUILD_AUDIO=ON",
             "-DNW_ENFORCE_PINNED_TOOLCHAIN=ON",f"-DNW_DXC_EXECUTABLE={Path(dxc).resolve().as_posix()}",
             f"-DNW_FILM_ASSETS={staged_assets.as_posix()}",
             f"-DNW_FILM_DXR_COMPARISON:BOOL={'ON' if dxr_comparison else 'OFF'}",
             *(f"-D{key}:PATH=" for key in _LEGACY_SELECTORS), *link_budget],
            ["cmake","--build",str(build),"--target",target,"--parallel",str(jobs)],
            cwd=ROOT, build=build, jobs=jobs, bounds=owned_build_bounds, quarantine=quarantine)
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
        matched = (f"NW_FILM_PACKAGE_SHA256={package_hash} NW_FILM_SCORE_SHA256={score_hash}" in checked
                   and (f"NW_FILM_ASSETS=verified cues:{manifest['clip_count']} titles:{manifest['title_count']} "
                        f"score_end:{manifest['score_end']} presentation_end:{manifest['presentation_end']}") in checked)
        if not matched:
            raise nw05_export.ExportError("native verifier did not confirm the linked package and graph identity")
        if comparison is not None:
            whole_film_dxr.verify_native(exe, image, package, comparison)
            manifest["dxr_comparison"] = comparison
        manifest.update(delivery_state="whole-film-executable", executable_bytes=len(image),
                        executable_sha256=hashlib.sha256(image).hexdigest(), native_assets_verified=True)
        encoded = (json.dumps(manifest, indent=2, sort_keys=True)+"\n").encode()
        (staged_assets/"composition.json").write_bytes(encoded)
        # Rebuilds from the published resource directory must not point into our temp stage.
        rc = staged_assets / "film_assets.rc"
        rc.write_text(whole_film_dxr.resource_script(assets) if comparison is not None else
                      f'#pragma code_page(65001)\n100 RCDATA "{(assets/package_name).as_posix()}"\n',
                      encoding="utf-8", newline="\n")
        staged_exe = stage/"verified.exe"
        staged_exe.write_bytes(image)
        files = [(staged_assets, assets),(staged_exe,output)]
        if external_stage is not None:
            staged_report = external_stage / "report.json"
            staged_report.write_bytes(encoded)
            files.append((staged_report,extra))
        if request is not None and check_candidate() != candidate_preparation:
            raise nw05_export.ExportError("candidate preparation changed during native link")
        _publish(files)
    return manifest
