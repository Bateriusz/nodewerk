"""Transfer only the exact, successful neutral Common reader, never a build tree.

The spatial owner actually compiled and executed the Clang Debug authoring
overlay. The bounded loft owner may reuse that Common-only reader; explicit
Release/physical/independent build qualification cannot use this role.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import sys

import bunt_raster_native as native
import payload
import product_plan as pp

READER = "nodewerk-studio-preview.exe"
FILES = ("receipt.json", "toolchain.json", "source-files.json", "reader-CMakeCache.txt",
         "reader-CMakeCXXCompiler.cmake")
PROFILE = {"CMAKE_BUILD_TYPE": "Debug", "NW_BUILD_PROFILE": "dev", "NW_ENABLE_DLSS": "OFF"}
OBJECTS = "source-objects.json"


def need(ok, message):
    if not ok:
        raise ValueError("neutral Common reader: " + message)


def read(path):
    need(path.is_file() and not path.is_symlink(), "missing or linked evidence member")
    return json.loads(path.read_bytes())


def spatial_identity(plan):
    need(plan.get("verification_policy") == pp.HOSTED_VERIFICATION_POLICY
         and plan["jobs"][pp.NATIVE_RASTER_BASE] is True
         and plan["delivery"] == "none",
         "source plan does not select the neutral raster owner")
    run,attempt = (os.environ[name] for name in ("GITHUB_RUN_ID","GITHUB_RUN_ATTEMPT"))
    need(all(re.fullmatch(r"[1-9][0-9]{0,19}",v) for v in (run,attempt)), "invalid attempt")
    return dict(revision=plan["revision"], tree=plan["tree"], plan=plan["id"], run=run,
                attempt=attempt, repository=os.environ["GITHUB_REPOSITORY"])


def identity(plan):
    need(plan.get("share_common_reader") is True and plan.get("section_loft_contract") is True
         and plan.get("section_loft_proof") is False and plan.get("hosted_render_policy") == "bounded-v1",
         "source plan does not authorize shared neutral reader")
    return spatial_identity(plan)


def validate_spatial_provenance(folder, expected, *, verify_sources):
    receipt=read(folder/"receipt.json")
    need(all(receipt.get(k)==v for k,v in expected.items()) and
         receipt.get("format")=="nodewerk.neutral-spatial-native" and receipt.get("role")=="neutral-spatial-native.v1"
         and receipt.get("status")=="passed" and receipt.get("phase")=="complete"
         and receipt.get("frames_submitted")==receipt.get("frames_captured")==4
         and len(receipt.get("sessions",[]))==3, "foreign or unsuccessful spatial witness")
    need(re.fullmatch(r"[a-f0-9]{64}",receipt["reader"]["sha256"])
         and receipt["reader"]["observer"]=="PackagePlayer.readbackPresentedOutput",
         "invalid reader identity in successful native observation")
    for name,key in (("toolchain.json","toolchain_sha256"),("source-files.json","source_files_sha256")):
        need(native.digest(folder/name)==receipt[key], "changed spatial provenance: "+name)
    tools=read(folder/"toolchain.json")
    sources=read(folder/"source-files.json")
    need(isinstance(sources,dict) and {"src/studio/CMakeLists.txt","src/studio/nw_studio_preview_host.cpp",
         "src/player/package_player.cpp","src/package/nwp_format.cpp"} <= set(sources), "missing reader source closure")
    if verify_sources:
        for name,sha in sources.items():
            source=native.ROOT/name
            need(source.resolve().is_relative_to(native.ROOT.resolve()) and not source.is_symlink()
                 and native.digest(source)==sha,"reader source differs: "+name)
    cache=(folder/"reader-CMakeCache.txt").read_text(encoding="utf-8")
    cmake=(folder/"reader-CMakeCXXCompiler.cmake").read_text(encoding="utf-8")
    for key,value in PROFILE.items():
        need(re.search(r"^"+re.escape(key)+r":[^=\n]+="+re.escape(value)+r"$",cache,re.M) is not None,
             "incompatible reader profile: "+key)
    compilers=re.findall(r'^set\(CMAKE_CXX_COMPILER "([^";]+)"\)$',cmake,re.M)
    need(len(compilers)==1 and compilers[0].replace("\\","/").lower()==
         tools["files"]["clang-cl.exe"]["path"].replace("\\","/").lower(),
         "reader compiler metadata differs")
    return receipt,tools


def validate_observed_reader(folder, reader, expected):
    receipt,tools=validate_spatial_provenance(folder,expected,verify_sources=True)
    need(native.digest(reader)==receipt["reader"]["sha256"],
         "reader bytes differ from successful native observation")
    return receipt,tools


def validate_receipt(folder, reader, plan, *, verify_sources=True):
    receipt,tools=validate_spatial_provenance(folder,identity(plan),verify_sources=verify_sources)
    need(native.digest(reader)==receipt["reader"]["sha256"],
         "reader bytes differ from successful native observation")
    return receipt,tools


def source_objects(sources):
    """Bind the Windows raw-byte source receipt to platform-neutral Git blobs."""
    tracked = {}
    for line in native.git(native.ROOT, "ls-tree", "-r", "HEAD").splitlines():
        header, name = line.split("\t", 1)
        mode, kind, oid = header.split()
        if name in sources:
            need(kind == "blob" and mode in ("100644", "100755"), "nonordinary reader source: "+name)
            tracked[name] = oid
    need(set(tracked)==set(sources), "reader source objects are not the exact tracked inventory")
    # The current checkout was independently authenticated by pp.check().
    # Reject local edits even if Git's line-ending conversion differs from
    # the producer. Do not equate unrelated raw Windows and Linux bytes.
    need(not native.git(native.ROOT, "diff", "--name-only", "HEAD", "--"),
         "reader verification requires clean tracked checkout")
    return tracked


def comparable_tools(tools):
    return {"files":{key:value["sha256"] for key,value in tools["files"].items()},
            **{key:tools[key] for key in ("dxc_banner","windows_sdk_version","identity_rules_sha256")}}


def stage(evidence, dest, plan):
    evidence=evidence.absolute()
    dest=dest.absolute()
    need(evidence.resolve()==evidence and dest.resolve()==dest and not dest.exists(),
         "linked or existing transfer directory")
    reader=evidence.parent/(evidence.name+"-reader-build")/READER
    receipt,_=validate_receipt(evidence,reader,plan)
    need(Path(receipt["reader"]["path"]).resolve()==reader.resolve(),"unexpected observed reader path")
    dest.mkdir()
    for name in FILES:
        shutil.copyfile(evidence/name,dest/name)
    shutil.copyfile(reader,dest/READER)
    (dest/OBJECTS).write_text(json.dumps(source_objects(read(dest/"source-files.json")),sort_keys=True),
                             encoding="utf-8")
    validate_receipt(dest,dest/READER,plan)


def verify(folder, plan, *, expected_loft=None):
    need(folder.resolve()==folder.absolute() and
         {p.name for p in folder.iterdir()}=={*FILES,READER,OBJECTS,payload.FILE},
         "invalid transfer member inventory")
    # The caller independently authenticates the immutable artifact ID and
    # sealed digest. Recompute the exact file inventory again before use.
    need(read(folder/payload.FILE)==payload.bind(folder,plan,pp.COMMON_READER_ROLE),
         "source/attempt/payload receipt differs")
    receipt,tools=validate_receipt(folder,folder/READER,plan,verify_sources=sys.platform=="win32")
    need(read(folder/OBJECTS)==source_objects(read(folder/"source-files.json")),
         "source Git object identity differs")
    if expected_loft is not None:
        loft=read(expected_loft)
        need(loft.get("reader_sha256")==receipt["reader"]["sha256"],"loft did not use the transferred reader")
    return receipt,tools


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode",choices=("stage","admit","verify"))
    parser.add_argument("directory",type=Path)
    parser.add_argument("destination",type=Path,nargs="?")
    parser.add_argument("--dxc",type=Path)
    parser.add_argument("--bootstrap",type=Path)
    parser.add_argument("--loft",type=Path)
    args=parser.parse_args()
    plan=json.loads(os.environ["PLAN"])
    pp.check(plan)
    if args.mode=="stage":
        if args.destination is None:parser.error("stage needs destination")
        stage(args.directory,args.destination,plan)
    else:
        receipt,tools=verify(args.directory,plan,expected_loft=args.loft)
        if args.mode=="admit":
            if args.dxc is None or args.bootstrap is None:parser.error("admit needs pinned toolchain")
            local=native.toolchain(native.ROOT,args.bootstrap.resolve(),args.dxc.resolve(),plan["revision"])
            need(comparable_tools(local)==comparable_tools(tools),"producer and consumer toolchain hashes differ")
        print("Verified neutral Common reader SHA-256="+receipt["reader"]["sha256"],flush=True)


if __name__=="__main__":
    main()
