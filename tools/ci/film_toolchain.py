"""Verify matching exact installed Windows toolchain bytes for the opt-in film trial."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil

TRIALS = ("full", "msvc-only")
EXE = {"msvc": "cl.exe", "link": "link.exe", "cmake": "cmake.exe", "ninja": "ninja.exe", "dxc": "dxc.exe"}
# These are actual film inputs selected through INCLUDE and LIB, not a claim
# that the entire SDK directories were recursively hashed.
SDK = {
    "windows.h": ("INCLUDE", "Include", "um"),
    "d3d12.h": ("INCLUDE", "Include", "um"),
    "dxgi1_6.h": ("INCLUDE", "Include", "shared"),
    "sdkddkver.h": ("INCLUDE", "Include", "shared"),
    "corecrt.h": ("INCLUDE", "Include", "ucrt"),
    "kernel32.lib": ("LIB", "Lib", "um", "x64"),
    "d3d12.lib": ("LIB", "Lib", "um", "x64"),
    "dxgi.lib": ("LIB", "Lib", "um", "x64"),
    "ucrt.lib": ("LIB", "Lib", "ucrt", "x64"),
}
DIRECT_TRIAL = ".github/workflows/ci.yml"
PORTABLE_SOURCES = {"preinstalled-exact", "runner-preinstalled-after-transient-download-failure",
                    "cached-pinned-artifact", "downloaded-pinned-artifact"}
MSVC_SOURCES = {"preinstalled-exact", "runner-preinstalled-after-transient-download-failure",
                "modified-existing-vs-instance", "installed-vs-buildtools-components"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read(path):
    value = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    require(isinstance(value, dict), "expected an object for film setup proof")
    return value


def trial_context(env, mode):
    """The mode can change provisioning only, never the trusted plan."""
    require(mode in TRIALS, "unsupported film toolchain trial mode")
    require(env["GITHUB_ACTIONS"] == "true" and env["GITHUB_EVENT_NAME"] == "workflow_dispatch"
            and env["GITHUB_JOB"] == "windows-film"
            and env["GITHUB_WORKFLOW_REF"].split("@", 1)[0].casefold()
            == f"{env['GITHUB_REPOSITORY']}/{DIRECT_TRIAL}".casefold(),
            "film provisioning trial requires direct Continuous Integration dispatch")
    event = read(env["GITHUB_EVENT_PATH"])
    plan = json.loads(env["PLAN"])
    inputs = event.get("inputs") or {}
    workers = inputs.get("film_build_workers")
    jobs = inputs.get("film_build_jobs", "2")
    require(inputs.get("film_toolchain_setup") == mode
            and not any(inputs.get(key) for key in ("source", "delivery", "profile"))
            and workers in ("1", "2") and jobs in ("1", "2", "4") and int(workers) * int(jobs) <= 4
            and plan.get("delivery") == "none" and plan.get("event") == "workflow_dispatch"
            and plan["groups"].get("film") is True
            and plan["revision"] == env["CI_REVISION"] == env["GITHUB_SHA"],
            "film provisioning trial requires ordinary exact source and controlled film workers")
    run, attempt = env["GITHUB_RUN_ID"], env["GITHUB_RUN_ATTEMPT"]
    require(all(re.fullmatch(r"[1-9][0-9]*", value) for value in (run, attempt))
            and all(re.fullmatch(r"[0-9a-f]{40}", plan[key]) for key in ("revision", "tree")),
            "invalid film provisioning trial identity")
    return {"mode": mode, "revision": plan["revision"], "tree": plan["tree"],
            "run": run, "attempt": attempt, "film_build_workers": workers, "film_build_jobs": jobs}


def file_at(value):
    path = Path(value)
    require(path.is_absolute() and path.is_file(), "missing or non-absolute film toolchain file")
    return path.resolve(strict=True)


def path_binary(env, executable):
    selected = shutil.which(executable, path=env["PATH"])
    require(selected is not None, f"activated PATH did not select {executable}")
    path = file_at(selected)
    require(path.name.casefold() == executable, f"foreign resolved executable for {executable}")
    return path


def sdk_file(env, sdk_dir, version, name, key, kind, *parts):
    expected_path = sdk_dir / kind / version / Path(*parts) / name
    require(expected_path.is_file(), f"missing exact SDK input: {name}")
    expected = file_at(expected_path)
    # First match on the activated compiler/linker search list must be
    # precisely this version's x64 SDK member. An earlier foreign member fails.
    for directory in env[key].split(";"):
        if directory.strip():
            candidate = Path(directory.strip().strip('"')) / name
            if candidate.is_file():
                require(file_at(candidate) == expected, f"foreign SDK input on {key}: {name}")
                return expected
    raise ValueError(f"exact SDK input is not present on {key}: {name}")


def pinned_files(env, contract, provenance, identity):
    pins = contract["pinned_dependencies"]
    msvc = next(item for item in contract["evaluated_toolchains"] if item["toolchain_id"] == "msvc-ltcg")
    llvm = next(item for item in contract["evaluated_toolchains"] if item["toolchain_id"] == "clang-cl-lld")
    sdk_version = pins["windows_sdk_version"]
    require(provenance.get("source_commit") == identity["revision"]
            and provenance["visual_studio"]["windows_sdk_version"] == sdk_version
            and env["WindowsSDKVersion"].rstrip("\\/") == sdk_version,
            "bootstrap or activated Windows SDK/source does not equal the exact pin")

    files = {key: path_binary(env, name) for key, name in EXE.items()}
    vc = Path(env["VCToolsInstallDir"])
    require(vc.is_absolute() and vc.is_dir(), "missing or non-absolute pinned MSVC environment")
    owned = (vc / "bin" / "Hostx64" / "x64").resolve(strict=True)
    for key in ("msvc", "link"):
        require(files[key].parent == owned, "MSVC compiler/linker is outside pinned x64 host")
    tools = provenance["tools"]
    sources = {}
    for key, record, version in (
        ("msvc", "MSVC/Windows SDK", f"{msvc['compiler_version']} / {sdk_version}"),
        ("cmake", "CMake", pins["cmake_version"]),
        ("ninja", "Ninja", pins["ninja_version"]),
        ("dxc", "DXC", pins["dxc_version"]),
    ):
        observation = tools[record]
        sources[key] = observation["source"]
        require(sources[key] in (MSVC_SOURCES if key == "msvc" else PORTABLE_SOURCES)
                and observation["expected_version"] == version
                and file_at(observation["executable"]) == files[key],
                f"activated {record} disagrees with exact bootstrap selection")
    llvm_proof = tools["LLVM clang-cl/lld-link"]
    skipped = llvm_proof["source"] == "not-required-msvc-only" and llvm_proof["executable"] is None
    require(llvm_proof["expected_version"] == llvm["compiler_version"]
            and skipped == (identity["mode"] == "msvc-only"),
            "actual LLVM bootstrap provenance disagrees with the film trial mode")
    if not skipped:
        require(llvm_proof["source"] in PORTABLE_SOURCES
                and file_at(llvm_proof["executable"]) == path_binary(env, "clang-cl.exe"),
                "activated LLVM disagrees with exact full bootstrap selection")

    dxc_root = files["dxc"].parent
    for name in ("dxcompiler.dll", "dxil.dll"):
        files[name] = file_at(dxc_root / name)
    sdk_dir = Path(env["WindowsSdkDir"])
    require(sdk_dir.is_absolute() and sdk_dir.is_dir(), "missing or non-absolute pinned Windows SDK root")
    for name, spec in SDK.items():
        files[name] = sdk_file(env, sdk_dir, sdk_version, name, *spec)
    versions = {
        "msvc": msvc["compiler_version"], "link": msvc["linker_version"], "sdk": sdk_version,
        "cmake": pins["cmake_version"], "ninja": pins["ninja_version"], "dxc": pins["dxc_version"],
    }
    return files, versions, sources


def snapshot(env, mode, contract, provenance):
    identity = trial_context(env, mode)
    files, versions, sources = pinned_files(env, contract, provenance, identity)
    hashes = {}
    for key, path in files.items():
        with path.open("rb") as stream:
            hashes[key] = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"version": 1, **identity, "versions": versions, "sha256": hashes, "provisioning": sources}


def write_new(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(value, stream, sort_keys=True)
        stream.write("\n")


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("phase", choices=("authorize", "capture", "verify"))
    cli.add_argument("mode", choices=TRIALS)
    args = cli.parse_args(argv)
    env = os.environ
    if args.phase == "authorize":
        trial_context(env, args.mode)
        print(f"[NW18] selected windows-film setup trial: {args.mode}")
        return
    temporary = Path(env["RUNNER_TEMP"]).resolve(strict=True)
    repo = Path(__file__).resolve().parents[2]
    result = snapshot(env, args.mode, read(repo / "benchmarks/toolchain-manifest.v1.json"),
                      read(temporary / "nw01-bootstrap-provenance.json"))
    receipt = temporary / "nw18-film-toolchain-pins.json"
    if args.phase == "capture":
        write_new(receipt, result)
    else:
        require(read(receipt) == result, "activated film toolchain hashes or source changed since pinned capture")
        write_new(temporary / "ci-profile" / "film-toolchain-trial.json", result)
        print(f"[NW18] verified actual windows-film setup: {result['mode']}; exact versions and SHA-256")


if __name__ == "__main__":
    main()
