"""Verify and bind the one whole-film package actually embedded in the EXE."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import struct
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

import nwp_package
from nw20_film_assembly import SCORE_FRAMES, TIMELINE

SCORE_SHA="edd6009fd53fa826f48143808e52626f2d1480f871bd7c46fb34a46a55b4c53d"
from product_plan import check
from production_targets import CUBE_EXTENTS, CUBE_PROFILE_GUIDE

PLAYER="the-cube.exe"
PACKAGE="the_cube.nwp"
RECEIPT="cube-build.json"
README="docs/nw20/playback.md"
ARTIFACT_FILES={PLAYER,"README.md","SHA256.txt",RECEIPT,"ci-payload.json"}
RT_RCDATA=10
PACKAGE_ID=100
IMAGE_MAX=nwp_package.MAX_PACKAGE_BYTES+32*1024*1024
CFA1_MAGIC=0x31414643
CFA1_HEADER=struct.Struct("<7I")
CFA1_ROW=struct.Struct("<7I2fI")
ORIGINAL_TITLE_COUNT=8
OUTRO_SOURCE_TITLE="c_txt_cr5"
OUTRO_FADE=struct.pack("<2f",0.1,0.9)


def _load(path,maximum):
    if path.is_symlink() or not path.is_file() or not 0<path.stat().st_size<=maximum:
        raise ValueError(f"missing, linked or unbounded file: {path.name}")
    raw=path.read_bytes()
    if not 0<len(raw)<=maximum:
        raise ValueError(f"unbounded file: {path.name}")
    return raw


def embedded_package(image):
    """Read exactly one RT_RCDATA/100 from a PE32+ image, never execute it."""
    return embedded_resource(image,RT_RCDATA,PACKAGE_ID,nwp_package.MAX_PACKAGE_BYTES)


def embedded_resource(image,resource_type,resource_id,maximum):
    """Read an exact singleton type/id/language, preserving the RCDATA contract."""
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
    resources=child(entries(0).get(resource_type))
    if set(resources)!={resource_id}:raise ValueError("expected only the whole-film RCDATA resource")
    languages=child(resources[resource_id])
    if len(languages)!=1:raise ValueError("duplicate PE package languages")
    language,entry=next(iter(languages.items()))
    if language>0xffff or entry&0x80000000:raise ValueError("invalid PE resource leaf")
    address,size=take("<II",root+entry,limit)
    if not 0<size<=maximum:raise ValueError("invalid embedded package size")
    found=offset(address,size)
    if not root<=found<=limit-size:raise ValueError("PE package outside its resource extent")
    return image[found:found+size]


def _ink_bounds(atlas,row,min_offset,width,height):
    x,y,w,h,word=row[2:7]
    offset=word*4
    if (not 0<w<=width or not 0<h<=height or x>width-w or y>height-h
            or not min_offset<=offset<=len(atlas)-w*h):
        raise ValueError("outro caption mask outside title atlas")
    left,top,right,bottom=w,h,0,0
    for v in range(h):
        scan=atlas[offset+v*w:offset+(v+1)*w]
        if any(scan):
            left=min(left,next(u for u,value in enumerate(scan) if value))
            right=max(right,w-next(u for u,value in enumerate(reversed(scan)) if value))
            top=min(top,v)
            bottom=v+1
    if not left<right or not top<bottom:
        raise ValueError("empty outro caption ink")
    return [x+left,y+top,x+right,y+bottom]


def _verified_titles(package,timeline,extent):
    # The generic decoder validates all atlas extents, offsets and masks. The
    # release gate separately binds this particular asset to the reference
    # overlay order, shared caption exposure and original film endpoint.
    candidates=[p.value for p in package.parameters
                if p.name=="nw.buffer.init.8" and p.type=="film_overlay_v1"]
    count=ORIGINAL_TITLE_COUNT+1
    min_offset=CFA1_HEADER.size+count*CFA1_ROW.size
    if len(candidates)!=1 or len(candidates[0])<min_offset:
        raise ValueError("missing whole-film title atlas")
    atlas=candidates[0]
    width,height=extent
    if CFA1_HEADER.unpack_from(atlas)!=(CFA1_MAGIC,count,SCORE_FRAMES,SCORE_FRAMES,count,width,height):
        raise ValueError("whole-film title atlas must contain nine overlays at the native extent and end at the score without a coda")
    original=timeline["overlays"]
    if len(original)!=ORIGINAL_TITLE_COUNT or original[-1]["store"]!=OUTRO_SOURCE_TITLE:
        raise ValueError("invalid reference title order for the Cube")
    intervals=[(layer["startTick"],layer["endTick"]) for layer in original]
    expected=intervals+[intervals[-1]]
    rows=[CFA1_ROW.unpack_from(atlas,CFA1_HEADER.size+i*CFA1_ROW.size) for i in range(count)]
    if ([row[:2] for row in rows]!=expected
            or any(struct.pack("<2f",*row[7:9])!=OUTRO_FADE for row in rows[-2:])):
        raise ValueError("whole-film reference title order or shared outro caption exposure changed")
    left,right=(_ink_bounds(atlas,row,min_offset,width,height) for row in rows[-2:])
    # Compare visible nonzero mask pixels, not the padded source rectangles.
    # Ink bottoms need not match: Meeting has a descender; Nodewerk does not.
    if left[0]!=width-right[2] or left[2]>right[0] or left[1]!=right[1]:
        raise ValueError("outro caption ink is not aligned with mirrored margins")
    begin,end=intervals[-1]
    return {"title_overlays":count,"outro_caption_begin_tick":begin,
            "outro_caption_end_tick_exclusive":end,"outro_caption_ink_margin_px":left[0],
            "outro_caption_ink_bounds":{"left":left,"right":right}}


def _profile(plan,profile):
    selected=plan.get("cube_target",{}).get("profiles")
    if selected is None and profile is None:
        return (1920,1080),PLAYER
    if selected!=list(CUBE_EXTENTS) or profile not in CUBE_EXTENTS:
        raise ValueError("unplanned or missing Cube native profile")
    return CUBE_EXTENTS[profile],PLAYER if profile=="1080p" else f"the-cube-{profile}.exe"


def _render_facts(package,extent):
    width,height=extent
    for name,value in (("nw05.present.width",width),("nw05.present.height",height)):
        dims=[p for p in package.parameters if p.name==name]
        if (len(dims)!=1 or dims[0].type!="uint" or dims[0].phase!="initialization"
                or dims[0].component_count!=1 or dims[0].value!=struct.pack("<I",value)):
            raise ValueError("embedded program presentation dimensions disagree with selected profile")
    outputs=[r for r in package.resources if r.resource_id==2]
    output_bytes=16*width*height
    if (len(outputs)!=1 or outputs[0].name!="output" or outputs[0].usage!="uav" or
            outputs[0].size_bytes!=output_bytes):
        raise ValueError("embedded program native render output buffer size disagrees with profile")
    return {"render_extent":[width,height],"render_output_bytes":output_bytes}


def describe(plan,image,root,profile=None):
    if plan.get("cube_player") is not True:
        raise ValueError("whole-film player not selected in the verified CI plan")
    target=plan["cube_target"]
    if (target["id"]!="nw20.the_cube" or target["graph"]!="productions/nw20/the_cube.nwgraph"
            or any(t["id"].startswith("nw20.") for t in plan["targets"])):
        raise ValueError("foreign whole-film target or unexpected standalone Cube target")
    extent,_=_profile(plan,profile)
    raw=embedded_package(image)
    package=nwp_package.decode_package(raw)
    if not package.audio_song or sha256(package.audio_song).hexdigest()!=SCORE_SHA:
        raise ValueError("whole-film package does not contain the approved continuous NWAS v4 trajectory score")
    timeline=json.loads((root/TIMELINE).read_bytes())
    expected=[(cue["startTick"],cue["endTick"],0) for cue in timeline["primary"]]
    if len(expected)!=15 or expected[-1][1]!=SCORE_FRAMES or timeline["durationTicks"]!=SCORE_FRAMES:
        raise ValueError("wrong number or endpoint of original primary cues")
    observed=[tuple(arg.value for arg in op.operands) for op in package.frame if op.opcode=="frame.select_cue"]
    if observed!=expected:raise ValueError("whole-film package changed the intended primary cuts or added a coda")
    title_receipt=_verified_titles(package,timeline,extent)
    render={"render_profile":profile,**_render_facts(package,extent)} if profile is not None else {}
    return {"version":1,"id":target["id"],"revision":plan["revision"],"tree":plan["tree"],
            "graph":target["graph"],"input_git_blobs":target["inputs"],
            "standalone_cube_scene_targets":0,"whole_film_packages":1,"primary_cues":len(expected),
            "score_sha256":SCORE_SHA,"score_nwas_version":4,"presentation_end_tick_exclusive":SCORE_FRAMES,"silent_coda_samples":0,
            **title_receipt,**render,
            "package_bytes":len(raw),"package_sha256":sha256(raw).hexdigest(),
            "executable_bytes":len(image),"executable_sha256":sha256(image).hexdigest()}


def _stats(data):
    names=("unique_shader_sources","shader_cache_hits","shader_dxil_compiles")
    if (not isinstance(data,dict) or any(type(data.get(k)) is not int or data[k]<0 for k in names)
            or not data["unique_shader_sources"]
            or data["shader_cache_hits"]+data["shader_dxil_compiles"]!=data["unique_shader_sources"]
            or any(type(data.get(k)) not in (int,float) or not math.isfinite(data[k]) or data[k]<0
                   for k in ("export_seconds","ninja_link_seconds"))):
        raise ValueError("invalid Cube compiler/linker measurements")
    return {k:data[k] for k in (*names,"export_seconds","ninja_link_seconds")}


def _link_seconds(ninja_log,player):
    # Ninja v5 begins/ends each output-producing edge relative to that build,
    # including a standalone executable's final linker invocation. Shared C++
    # compilation is not attributed three times.
    lines=_load(ninja_log,32*1024*1024).decode("utf-8").splitlines()
    if not lines or lines[0] not in ("# ninja log v5","# ninja log v6","# ninja log v7"):
        raise ValueError("unsupported Ninja timing log")
    wanted=player.resolve()
    matches=[]
    for line in lines[1:]:
        fields=line.split("\t")
        if len(fields)==5 and (ninja_log.parent/fields[3]).resolve()==wanted:
            first,last=map(int,fields[:2])
            if not 0<=first<=last:raise ValueError("invalid Ninja link edge duration")
            matches.append((last-first)/1000)
    if not matches:raise ValueError(f"no Ninja link duration for {player.name}")
    return matches[-1]


def stage(plan,root,assets,player,out,profile=None,ninja_log=None):
    if assets.is_symlink() or not assets.is_dir():raise ValueError("missing or linked Cube export")
    members=list(assets.rglob("*"))
    if any(p.is_symlink() for p in members):raise ValueError("linked Cube export member")
    packages={p.relative_to(assets).as_posix() for p in members if p.is_file() and p.suffix.lower()==".nwp"}
    if packages!={PACKAGE}:raise ValueError("Cube export must produce exactly one whole-film package")
    image=_load(player,IMAGE_MAX)
    if embedded_package(image)!=_load(assets/PACKAGE,nwp_package.MAX_PACKAGE_BYTES):
        raise ValueError("the executable does not embed the package produced by ordinary export")
    record=describe(plan,image,root,profile)
    _,filename=_profile(plan,profile)
    timing=None
    if profile is not None:
        report=json.loads(_load(assets/"composition.json",256*1024))
        for key in ("package_bytes","package_sha256","score_sha256","render_profile","render_extent","render_output_bytes"):
            if report.get(key)!=record[key]:
                raise ValueError(f"ordinary export and embedded Cube program disagree: {key}")
        if (report.get("target")!=record["id"] or report.get("native_packages")!=1 or
                report.get("standalone_cue_builds")!=0):
            raise ValueError("unexpected Cube export coverage")
        if ninja_log is None:raise ValueError("profile timing requires actual Ninja link log")
        compiler_stats=json.loads(_load(assets/"cube_profile_stats.json",8192))
        if (compiler_stats.get("render_profile")!=profile
                or compiler_stats.get("unique_shader_sources")!=report.get("unique_shader_sources")):
            raise ValueError("Cube compiler timing belongs to a different profile/export")
        timing=_stats({**compiler_stats,"ninja_link_seconds":_link_seconds(ninja_log,player)})
    out.mkdir(parents=True)
    (out/filename).write_bytes(image)
    if timing is not None:
        (out/Path(CUBE_PROFILE_GUIDE).name).write_bytes((root/CUBE_PROFILE_GUIDE).read_bytes())
        (out/"profile-timing.json").write_text(json.dumps(timing,sort_keys=True)+"\n",encoding="utf-8",newline="\n")
        print(f"NW21_RENDER_PROFILE={profile} PACKAGE_SHA256={record['package_sha256']} "
              f"EXE_SHA256={record['executable_sha256']} OBSERVED_BUILD={json.dumps(timing,sort_keys=True)}")
        if summary:=os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(summary,"a",encoding="utf-8") as f:
                print(f"- **{profile}**: native {record['render_extent']}; ordinary export {timing['export_seconds']:.2f} s "
                      f"({timing['shader_dxil_compiles']} DXC compiles, {timing['shader_cache_hits']} exact cache hits); "
                      f"final Ninja link {timing['ninja_link_seconds']:.3f} s; {record['executable_bytes']:,} EXE bytes.",file=f)
    (out/"README.md").write_bytes((root/README).read_bytes())
    (out/"SHA256.txt").write_text(record["executable_sha256"]+"\n",encoding="ascii",newline="\n")
    (out/RECEIPT).write_text(json.dumps(record,indent=2,sort_keys=True)+"\n",encoding="utf-8",newline="\n")
    print("NW20_CI_TARGET=nw20.the_cube WHOLE_FILM_PACKAGES=1 STANDALONE_CUBE_SCENE_TARGETS=0")
    print(f"NW20_PRESENTATION_END_TICK_EXCLUSIVE={record['presentation_end_tick_exclusive']} "
          f"NW20_TITLE_OVERLAYS={record['title_overlays']} "
          f"NW20_SCORE_NWAS_VERSION={record['score_nwas_version']} "
          f"NW20_OUTRO_CAPTION_BEGIN_TICK={record['outro_caption_begin_tick']} "
          f"NW20_OUTRO_CAPTION_END_TICK_EXCLUSIVE={record['outro_caption_end_tick_exclusive']} "
          f"NW20_OUTRO_INK_MARGIN_PX={record['outro_caption_ink_margin_px']} "
          f"NW20_SILENT_CODA_SAMPLES={record['silent_coda_samples']}")


def verify(plan,root,directory,profile=None):
    _,filename=_profile(plan,profile)
    members=(ARTIFACT_FILES-{PLAYER})|{filename}
    if profile is not None:members.update(("profile-timing.json",Path(CUBE_PROFILE_GUIDE).name))
    if (directory.is_symlink() or not directory.is_dir()
            or {f.name for f in directory.iterdir()}!=members
            or any(p.is_symlink() or not p.is_file() for p in directory.iterdir())):
        raise ValueError("unexpected whole-film deliverable contents")
    image=_load(directory/filename,IMAGE_MAX)
    expected=describe(plan,image,root,profile)
    if profile is not None:
        _stats(json.loads(_load(directory/"profile-timing.json",8192)))
        if _load(directory/Path(CUBE_PROFILE_GUIDE).name,256*1024)!=(root/CUBE_PROFILE_GUIDE).read_bytes():
            raise ValueError("native profile instructions do not match planned source")
    if (json.loads(_load(directory/RECEIPT,64*1024))!=expected
            or _load(directory/"SHA256.txt",80)!=expected["executable_sha256"].encode()+b"\n"
            or _load(directory/"README.md",256*1024)!=(root/README).read_bytes()):
        raise ValueError("whole-film metadata, exact source, or executable SHA-256 mismatch")


    return expected


def verify_set(plan,root,directory):
    if plan.get("cube_target",{}).get("profiles")!=list(CUBE_EXTENTS):
        raise ValueError("unexpected native profile set")
    if directory.is_symlink() or not directory.is_dir() or {p.name for p in directory.iterdir()}!=set(CUBE_EXTENTS):
        raise ValueError("missing or unexpected Cube native profile delivery")
    records=[verify(plan,root,directory/name,name) for name in CUBE_EXTENTS]
    for key in ("package_sha256","executable_sha256"):
        if len({r[key] for r in records})!=len(records):
            raise ValueError("shared package or executable in distinct native profile deliveries")
    base,*others=records
    # Compare visible ink in normalized canvas coordinates, not padded mask
    # rectangles. Allow one native and one reference texel for sampled ink bounds.
    for r in others:
        scale=r["render_extent"][1]/base["render_extent"][1]
        for side in ("left","right"):
            a,b=(x["outro_caption_ink_bounds"][side] for x in (base,r))
            if any(abs(new-old*scale)>1+scale for old,new in zip(a,b)):
                raise ValueError("native outro caption framing changed across profiles")
    return records


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    action=parser.add_subparsers(dest="mode",required=True)
    staging=action.add_parser("stage")
    staging.add_argument("--assets",required=True,type=Path)
    staging.add_argument("--player",required=True,type=Path)
    staging.add_argument("--out",required=True,type=Path)
    verify_parser=action.add_parser("verify")
    verify_parser.add_argument("--root",required=True,type=Path)
    staging.add_argument("--profile",choices=CUBE_EXTENTS)
    staging.add_argument("--ninja-log",type=Path)
    verify_parser.add_argument("--profile",choices=CUBE_EXTENTS)
    all_profiles=action.add_parser("verify-set")
    all_profiles.add_argument("--root",required=True,type=Path)
    args=parser.parse_args()
    plan=json.loads(os.environ["PLAN"])
    check(plan)
    root=Path(__file__).resolve().parents[2]
    if args.mode=="stage":stage(plan,root,args.assets,args.player,args.out,args.profile,args.ninja_log)
    elif args.mode=="verify-set":verify_set(plan,root,args.root)
    else:verify(plan,root,args.root,args.profile)


if __name__=="__main__":
    main()
