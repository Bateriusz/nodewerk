"""Export selected actual production, including independent builds and native oracle crops."""
import argparse
import json
import os
from pathlib import Path
import shutil
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import nw13_physical_film as handoff
import nw13_physical_inspection as inspection
import nw13_evidence as evidence
import subprocess

def qualify(repo, revision, source, out, dest):
    """Admit only the native profile, never a small peer/inspection stand-in."""
    record=handoff.json_object((out/handoff.INSPECTION_INPUT).read_bytes())
    tree=subprocess.check_output(["git","rev-parse",revision+"^{tree}"],cwd=repo,text=True).strip()
    if (record!=evidence.seal_bundle(record) or record.get("format")!="nw13.inspection-build"
            or record.get("revision")!=revision or record.get("tree")!=tree
            or record.get("hosted_execution")!="not_run" or record.get("render_size")!=[1920,1080]
            or record.get("image_reference")!=handoff.CROPS or set(record["arms"])!=set(handoff.ARMS)):
        raise ValueError("not a complete independent native Full HD build")
    sources=record["measured_sources"]
    if set(sources)!={"production","graph","song"} or sources["production"]["path"]!=source:
        raise ValueError("unexpected native authored source")
    checked={}
    for name, item in sources.items():
        raw=handoff.source_bytes(repo,revision,item["path"])
        if handoff.digest(raw)!=handoff.hash_value(item["sha256"]):raise ValueError("foreign native source")
        checked[name]=raw
    definition=handoff.json_object(checked["production"])
    if (definition["rendering"]["work_profile"]!=handoff.NATIVE_PROFILE
            or [definition["rendering"][k] for k in ("width","height")]!=[1920,1080]
            or any(definition[k]!=sources[k]["path"] for k in ("graph","song"))):
        raise ValueError("wrong native production graph/song or admission profile")
    ticks=record["ticks"]
    if (not isinstance(ticks,list) or not 1<=len(ticks)<=32 or sorted(set(ticks))!=ticks
            or any(type(t)!=int or not 0<=t<=0xffffffff for t in ticks) or not set(definition["fixed_ticks"])<=set(ticks)):
        raise ValueError("missing native proof ticks")
    dest.mkdir()
    for name, raw in checked.items():handoff.copy_member(dest,"source/"+sources[name]["path"],raw)
    song=handoff.hash_value(sources["song"]["nwas_sha256"])
    identity=("executable_sha256","package_sha256","manifest_file_sha256","dependency_identities")
    if any(record["arms"]["common"][k]!=record["arms"]["fallback"][k] for k in identity):
        raise ValueError("Common/Fallback independent builds differ")
    for arm,path in handoff.ARMS.items():
        obs=record["arms"][arm]
        if obs.get("measurement_status")!="built_only" or obs.get("revision")!=revision:raise ValueError("invalid arm provenance")
        desc={"link_manifest_sha256":obs["manifest_sha256"],"song_sha256":song}
        for role,f,key in (("executable",handoff.PLAYER,"executable_sha256"),("manifest","link-manifest.json","manifest_file_sha256"),("package","common.nwp","package_sha256")):
            payload=handoff.member(out,path+"/"+f).read_bytes()
            if handoff.digest(payload)!=handoff.hash_value(obs[key]):raise ValueError("arm hash mismatch")
            desc[role]="arms/"+arm+"/"+f;desc[role+"_sha256"]=obs[key]
            handoff.copy_member(dest,desc[role],payload)
        handoff.arm_bytes(dest,arm,desc,song,[1920,1080],revision)
        if handoff.pe.forbidden(handoff.pe.imports(dest/desc["executable"])):raise ValueError("non-inbox native dependency")
    for t in ticks:
        for i,(x0,y0,x1,y1) in enumerate(handoff.crop_layout([1920,1080])):
            item=handoff.crop_name(t,i); file=handoff.member(out,item)
            handoff.read_frame(file,[x1-x0,y1-y0])
            handoff.copy_member(dest,item,file.read_bytes())
    shutil.copy2(dest/"arms"/"common"/handoff.PLAYER,dest/"nodewerk-player.exe")
    shutil.copy2(out/handoff.INSPECTION_INPUT,dest/"build.json")


def main():
    p=argparse.ArgumentParser(); p.add_argument("profile",choices=["inspection","native"])
    p.add_argument("--template",type=Path,required=True);p.add_argument("--dxc",type=Path,required=True); p.add_argument("--revision",required=True)
    args=p.parse_args();repo=Path.cwd()
    source="fixtures/nw14/hotel_corridor.production.json" if args.profile=="native" else "fixtures/nw13/hotel_corridor.inspection.production.json"
    out=repo/"build"/("film-"+args.profile)
    inspection.build(repo,Path(source),out,args.template,args.dxc,args.revision)
    record=handoff.json_object((out/handoff.INSPECTION_INPUT).read_bytes())
    if not record["arms"] or record["revision"]!=args.revision:raise ValueError("missing exact independent production")
    if args.profile=="native":
        qualify(repo,args.revision,source,out,repo/"build/current-production")
if __name__=="__main__":main()
