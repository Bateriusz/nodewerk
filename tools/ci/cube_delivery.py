"""Verify and bind the one whole-film package actually embedded in the EXE."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import struct
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

import nwp_package
from nw20_film_assembly import SCORE_FRAMES, SCORE_SHA, SILENCE_FRAMES, TIMELINE
from product_plan import check

PLAYER="the-cube.exe"
PACKAGE="the_cube.nwp"
RECEIPT="cube-build.json"
README="docs/nw20/playback.md"
ARTIFACT_FILES={PLAYER,"README.md","SHA256.txt",RECEIPT,"ci-payload.json"}
RT_RCDATA=10
PACKAGE_ID=100
IMAGE_MAX=nwp_package.MAX_PACKAGE_BYTES+32*1024*1024


def _load(path,maximum):
    if path.is_symlink() or not path.is_file() or not 0<path.stat().st_size<=maximum:
        raise ValueError(f"missing, linked or unbounded file: {path.name}")
    raw=path.read_bytes()
    if not 0<len(raw)<=maximum:
        raise ValueError(f"unbounded file: {path.name}")
    return raw


def embedded_package(image):
    """Read exactly one RT_RCDATA/100 from a PE32+ image, never execute it."""
    def take(fmt,at,end):
        size=struct.calcsize(fmt)
        if not 0<=at<=end-size:
            raise ValueError("truncated PE resource directory")
        return struct.unpack_from(fmt,image,at)
    end=len(image)
    if image[:2]!=b"MZ":raise ValueError("not a Windows executable")
    pe,=take("<I",0x3c,end)
    if image[pe:pe+4]!=b"PE\0\0":raise ValueError("invalid PE signature")
    machine,count=take("<HH",pe+4,end)
    optional_size,=take("<H",pe+20,end)
    optional=pe+24
    headers=optional+optional_size
    magic,=take("<H",optional,end)
    if machine!=0x8664 or magic!=0x20b or not 1<=count<=96 or not optional_size>=136:
        raise ValueError("expected bounded AMD64 PE32+ headers")
    number,=take("<I",optional+108,end)
    if number<3:raise ValueError("missing PE resource directory")
    rva,length=take("<II",optional+128,end)
    if not length or length>IMAGE_MAX:raise ValueError("missing PE resource directory")
    layout=[]
    for i in range(count):
        virtual,size,raw=take("<III",headers+i*40+12,end)
        if size and not 0<raw<=end-size:raise ValueError("invalid PE section extent")
        layout.append((virtual,size,raw))
    def offset(address,size):
        hits=[raw+address-virtual for virtual,bound,raw in layout
              if 0<=address-virtual<=bound-size]
        if len(hits)!=1:raise ValueError("invalid or overlapping PE resource mapping")
        return hits[0]
    root=offset(rva,length)
    limit=root+length
    def entries(relative):
        at=root+relative
        names,ids=take("<HH",at+12,limit)
        count=names+ids
        if not 1<=count<=4096:raise ValueError("invalid PE resource table length")
        result=[take("<II",at+16+8*i,limit) for i in range(count)]
        if len({key for key,_ in result})!=count:raise ValueError("duplicate PE resource identity")
        return dict(result)
    def child(entry):
        if entry is None or not entry&0x80000000:raise ValueError("missing PE resource table")
        return entries(entry&0x7fffffff)
    resources=child(entries(0).get(RT_RCDATA))
    if set(resources)!={PACKAGE_ID}:raise ValueError("expected only the whole-film RCDATA resource")
    languages=child(resources[PACKAGE_ID])
    if len(languages)!=1:raise ValueError("duplicate PE package languages")
    language,entry=next(iter(languages.items()))
    if language>0xffff or entry&0x80000000:raise ValueError("invalid PE resource leaf")
    address,size=take("<II",root+entry,limit)
    if not 0<size<=nwp_package.MAX_PACKAGE_BYTES:raise ValueError("invalid embedded package size")
    found=offset(address,size)
    if not root<=found<=limit-size:raise ValueError("PE package outside its resource extent")
    return image[found:found+size]


def describe(plan,image,root):
    if plan.get("cube_player") is not True:
        raise ValueError("whole-film player not selected in the verified CI plan")
    target=plan["cube_target"]
    if (target["id"]!="nw20.the_cube" or target["graph"]!="productions/nw20/the_cube.nwgraph"
            or any(t["id"].startswith("nw20.") for t in plan["targets"])):
        raise ValueError("foreign whole-film target or unexpected standalone Cube target")
    raw=embedded_package(image)
    package=nwp_package.decode_package(raw)
    if not package.audio_song or sha256(package.audio_song).hexdigest()!=SCORE_SHA:
        raise ValueError("whole-film package does not contain the accepted continuous NWAS score")
    timeline=json.loads((root/TIMELINE).read_bytes())
    expected=[(cue["startTick"],cue["endTick"],0) for cue in timeline["primary"]]
    if len(expected)!=15:raise ValueError("wrong number of original primary cues")
    expected.append((SCORE_FRAMES,SCORE_FRAMES+SILENCE_FRAMES,0))
    observed=[tuple(arg.value for arg in op.operands) for op in package.frame if op.opcode=="frame.select_cue"]
    if observed!=expected:raise ValueError("whole-film package changed the intended primary cuts or coda")
    return {"version":1,"id":target["id"],"revision":plan["revision"],"tree":plan["tree"],
            "graph":target["graph"],"input_git_blobs":target["inputs"],
            "standalone_cube_scene_targets":0,"whole_film_packages":1,"primary_cues":len(expected)-1,
            "score_sha256":SCORE_SHA,"silent_coda_samples":SILENCE_FRAMES,
            "package_bytes":len(raw),"package_sha256":sha256(raw).hexdigest(),
            "executable_bytes":len(image),"executable_sha256":sha256(image).hexdigest()}


def stage(plan,root,assets,player,out):
    if assets.is_symlink() or not assets.is_dir():raise ValueError("missing or linked Cube export")
    members=list(assets.rglob("*"))
    if any(p.is_symlink() for p in members):raise ValueError("linked Cube export member")
    packages={p.relative_to(assets).as_posix() for p in members if p.is_file() and p.suffix.lower()==".nwp"}
    if packages!={PACKAGE}:raise ValueError("Cube export must produce exactly one whole-film package")
    image=_load(player,IMAGE_MAX)
    if embedded_package(image)!=_load(assets/PACKAGE,nwp_package.MAX_PACKAGE_BYTES):
        raise ValueError("the executable does not embed the package produced by ordinary export")
    record=describe(plan,image,root)
    out.mkdir(parents=True)
    (out/PLAYER).write_bytes(image)
    (out/"README.md").write_bytes((root/README).read_bytes())
    (out/"SHA256.txt").write_text(record["executable_sha256"]+"\n",encoding="ascii",newline="\n")
    (out/RECEIPT).write_text(json.dumps(record,indent=2,sort_keys=True)+"\n",encoding="utf-8",newline="\n")
    print("NW20_CI_TARGET=nw20.the_cube WHOLE_FILM_PACKAGES=1 STANDALONE_CUBE_SCENE_TARGETS=0")


def verify(plan,root,directory):
    if (directory.is_symlink() or not directory.is_dir()
            or {f.name for f in directory.iterdir()}!=ARTIFACT_FILES
            or any(p.is_symlink() or not p.is_file() for p in directory.iterdir())):
        raise ValueError("unexpected whole-film deliverable contents")
    image=_load(directory/PLAYER,IMAGE_MAX)
    expected=describe(plan,image,root)
    if (json.loads(_load(directory/RECEIPT,64*1024))!=expected
            or _load(directory/"SHA256.txt",80)!=expected["executable_sha256"].encode()+b"\n"
            or _load(directory/"README.md",256*1024)!=(root/README).read_bytes()):
        raise ValueError("whole-film metadata, exact source, or executable SHA-256 mismatch")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    action=parser.add_subparsers(dest="mode",required=True)
    staging=action.add_parser("stage")
    staging.add_argument("--assets",required=True,type=Path)
    staging.add_argument("--player",required=True,type=Path)
    staging.add_argument("--out",required=True,type=Path)
    verify_parser=action.add_parser("verify")
    verify_parser.add_argument("--root",required=True,type=Path)
    args=parser.parse_args()
    plan=json.loads(os.environ["PLAN"])
    check(plan)
    root=Path(__file__).resolve().parents[2]
    if args.mode=="stage":stage(plan,root,args.assets,args.player,args.out)
    else:verify(plan,root,args.root)


if __name__=="__main__":
    main()
