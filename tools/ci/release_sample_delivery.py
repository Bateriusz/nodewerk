"""Build the selected public release films once, then verify their exact archives.

The verdict invokes verify on a separate Linux host. It does not execute
downloaded code or promote hosted transport checks to physical evidence.
"""
from pathlib import Path
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import zipfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import nw03_compiler
import nw20_composition
import nw20_whole_film
import nwp_package
from film_pe import embedded_package
from cube_delivery import _render_facts
from whole_film_proof import _build_facts, windows_imports
from product_plan import check, facts, runner_event
import release_samples as rs

ROOT=Path(__file__).resolve().parents[2]
EXTENT=(1920,1080)
HOST="Hosted Windows x64, PowerShell 5.1; no physical RTX, live presentation, cadence or WASAPI measurement."
GUIDE=("# Editable release sample\n\nRun the top-level executable on compatible Windows. "
       "Open the parent .nwgraph in editable/ with Nodewerk Studio. Open the linked visual "
       "child itself to edit its operators, save it to the same path, then reopen the parent. "
       "The exact procedural score and all peer assets are already adjacent, offline. "
       "To rebuild with the regular pinned Nodewerk SDK in its developer shell, run:\n\n"
       "    python <SDK>/tools/nodewerkc.py export editable/{0}.nwgraph {0}.exe --dxc <pinned-dxc.exe>\n\n"
       "See editable/README.md for the authored project and receipt.json for revision and verification scope.\n")
def need(value,message):rs.need(value,message)
def same(a,b):
    # JSON's booleans are not integer receipts.
    return json.dumps(a,sort_keys=True,separators=(",",":"))==json.dumps(b,sort_keys=True,separators=(",",":"))
def filehash(path):
    with path.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
def identity(plan,root):
    event,expected,base,head,_=facts()
    rev=plan["revision"]
    need(rev==expected,"release sample checkout is not the event source")
    if event=="pull_request":
        effective_base=rs.authenticated_pr_base(root,rev,base,head,event=runner_event())
        need(plan["base"]==effective_base,"planner and producer effective PR base differ")
        rev=head
    else:
        effective_base=None
    tree=rs.git(root,"rev-parse","--verify",rev+"^{tree}").decode().strip()
    run,attempt=(os.environ.get(k,"") for k in ("GITHUB_RUN_ID","GITHUB_RUN_ATTEMPT"))
    need(all(re.fullmatch(r"[1-9][0-9]{0,19}",v) for v in (run,attempt)),"missing workflow run/attempt")
    need(plan["jobs"].get(rs.JOB) is True and bool(plan["release_samples"]),"no verified release sample selected")
    source=rs.catalog(root,rev)
    for slug,target in plan["release_samples"].items():
        need(source.get(slug)==target,"PR head editable inputs differ from tested merge; update branch: "+slug)
    return dict(source=rev,source_tree=tree,qualified_merge=plan["revision"],qualified_tree=plan["tree"],
                effective_base=effective_base, event_base=base, plan=plan["id"],run=run,attempt=attempt)
def gitbytes(root,entry):
    data=rs.git(root,"cat-file","blob",entry["blob"])
    oid=hashlib.sha1(b"blob "+str(len(data)).encode()+b"\0"+data).hexdigest()
    need(oid==entry["blob"],"source object mismatch")
    return data
def write_new(path,content):
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open("xb") as f:f.write(content)
def stage_sources(root,target,folder):
    folder.mkdir(parents=True,exist_ok=False)
    for entry in target["inputs"].values():
        write_new(folder/entry["name"],gitbytes(root,entry))
def preflight_sources(folder,slug,target):
    # No C++ semantic-digest helper or native SDK may be assumed before the
    # windows-build setup. Inspect authored peers and compile the accepted
    # score in pure Python, then use full composer admission after setup.
    import audio_trajectory
    import nw13_audio
    graph=nw03_compiler.load_graph(folder/(slug+".nwgraph"))
    expected=lambda role:{v["name"] for v in target["inputs"].values() if v["role"]==role}
    clips=set();titles=set();scores=[]
    for node in graph.nodes.values():
        if node.operator_id=="nw.film.clip":clips.add(node.params["production"][0])
        if node.operator_id in {"nw.film.title","nw.film.title_mirror"}:titles.add(node.params["source"][0])
        if node.operator_id=="nw.film.score":scores.append((node.params["source"][0],node.params["sha256"][0]))
    name=Path(target["score"]).name
    need(clips==expected("children") and titles==expected("titles") and scores==[(name,target["score_sha256"])],
         "declared roles differ from the actual parent graph")
    manifest=rs.load((folder/name).read_bytes())
    controls=expected("control")
    if manifest.get("format")==audio_trajectory.MANIFEST:
        def block(peer,limit):
            need(peer in controls and (folder/peer).stat().st_size<=limit,"undeclared/invalid score control")
            return rs.load((folder/peer).read_bytes())
        score=audio_trajectory.compile_authored(manifest,block)
    else:
        need(not controls,"unexpected controls on plain score")
        score=nw13_audio.compile_to_nwas(manifest)
    need(rs.sha(score)==target["score_sha256"],"unexpected source score identity before native build")
def composition(folder,slug,target):
    seen={}
    def observe(dep):
        value=(dep.size,dep.sha256)
        need(dep.name not in seen or seen[dep.name]==value,"source changed while resolving film")
        seen[dep.name]=value
    film=nw20_composition.read(nw03_compiler.load_graph(folder/(slug+".nwgraph")),observe_source=observe)
    expected={v["name"] for v in target["inputs"].values() if v["role"] in rs.RUNTIME-{"graph"}}
    need(set(seen)==expected,"declared peers differ from actual editable dependency closure")
    for name,(size,h) in seen.items():
        p=folder/name
        need(p.stat().st_size==size and filehash(p)==h,"source changed while reading "+name)
    need((film.width,film.height)==EXTENT and film.rate==48000 and film.score_end==target["end"]==film.end
         and rs.sha(film.score)==target["score_sha256"],"wrong native raster, soundtrack or endpoint")
    return film
def describe(slug,target,film,image,report):
    raw=embedded_package(image)
    package=nwp_package.decode_package(raw,allow_dev=False)
    need(package.audio_song==film.score,"embedded native score disagrees with editable source")
    atlas=nw20_whole_film.overlay_atlas(film,EXTENT)
    need([p.value for p in package.parameters if p.name=="nw.buffer.init.8" and p.type=="film_overlay_v1"]==[atlas],
         "embedded titles/timeline differ from editable film")
    # Re-lower each ordinary editable scene to its typed data, without DXC
    # or a second executable build. A package for a different scene with the
    # same sound, raster and cue intervals is not this film.
    next_shader=1
    for i,clip in enumerate(film.clips):
        index=16+i
        data,_,shaders,_=nw20_whole_film.scene_program(clip,i,index,next_shader,EXTENT,
             partition_stack=False,near_first=False,height_cache=False,pre_height_cache=False,portable_scene=True)
        next_shader+=len(shaders)
        actual=[p.value for p in package.parameters if p.name==f"nw.buffer.init.{index}" and p.type=="film_scene_v1"]
        need(actual==[data],"embedded scene differs from the editable visual graph: "+clip.label)
    cues=[[c.start,c.end,c.local_start] for c in film.clips]
    encoded=[[a.value for a in op.operands] for op in package.frame if op.opcode=="frame.select_cue"]
    need(encoded==cues,"embedded cue order/ticks differ from editable film")
    fields=dict(format="nwgraph.film-composition-export",version=1,ok=True,success=True,
        delivery_state="whole-film-executable",native_assets_verified=True,source=slug+".nwgraph",
        semantic_digest=film.digest,package_file="film.nwp",package_bytes=len(raw),package_sha256=rs.sha(raw),
        render_profile="1080p",**_render_facts(package,EXTENT),clip_count=len(cues),title_count=len(film.titles),
        score_sha256=target["score_sha256"],score_end=film.score_end,presentation_end=film.end,
        silent_frames=0,coda_title=None,title_sha256=rs.sha(atlas),native_packages=1,standalone_cue_builds=0,
        executable_bytes=len(image),executable_sha256=rs.sha(image),
        clips=[dict(label=c.label,begin=c.start,end=c.end,local_begin=c.local_start,source_sha256=c.sources) for c in film.clips])
    for key,value in fields.items():
        need(key in report and same(value,report[key]),"compiler/embedded/author disagreement: "+key)
    return fields
def markers(fields):
    end=fields["score_end"]; n=fields["clip_count"]
    common=[f'NW_FILM_ASSETS=verified cues:{n} titles:{fields["title_count"]} score_end:{end} presentation_end:{end}',
            f'NW_FILM_PACKAGE_SHA256={fields["package_sha256"]} NW_FILM_SCORE_SHA256={fields["score_sha256"]}']
    return {"--verify-assets":common,"--verify-transport":[*common,f"NW_FILM_TRANSPORT=natural segments:{n} score_end:{end} presentation_end:{end}"]}
def verify_native(player,fields):
    for option,wanted in markers(fields).items():
        proc=subprocess.run([str(player.resolve()),option],cwd=player.parent,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                            timeout=90,check=False)
        lines=[l for l in proc.stdout.decode("utf-8").splitlines() if l.startswith("NW_FILM_")]
        need(proc.returncode==0 and sorted(lines)==sorted(wanted),f"{option}: native process {proc.returncode}, markers do not match")
def receipt(slug,target,identity,fields,config,imports):
    return {"version":1,"slug":slug,**identity,"scope":HOST,"toolchain":config,
            "source_inputs":target["inputs"],"content":fields,"inbox_imports":imports,"hosted_native_markers":markers(fields)}
def paths(slug,target):
    return {slug+".exe","OPEN.md","composition.json","receipt.json",*("editable/"+v["name"] for v in target["inputs"].values())}
def package_one(root,sdk,slug,target,ident,dest,work,dxc):
    local=work/slug
    source=local/"editable"
    stage_sources(root,target,source); film=composition(source,slug,target)
    player=local/"bin"/(slug+".exe"); player.parent.mkdir()
    # Reconfigure only the per-film resources, reusing the generic pinned toolchain/object build.
    build=work/"shared-pinned-ninja"
    subprocess.run([sys.executable,str(sdk/"tools/nodewerkc.py"),"export",str(source/(slug+".nwgraph")),str(player),
                    "--dxc",str(dxc),"--film-build-dir",str(build)],cwd=sdk,check=True)
    exported=player.with_suffix(".export")
    nwps=[p.relative_to(exported).as_posix() for p in exported.rglob("*.nwp")]
    image=player.read_bytes()
    need(nwps==["film.nwp"] and embedded_package(image)==(exported/"film.nwp").read_bytes(),
         "exactly one matching embedded whole-film package required")
    report=(exported/"composition.json").read_bytes(); fields=describe(slug,target,film,image,rs.load(report))
    verify_native(player,fields)
    native_facts=_build_facts(sdk,build)
    cfg=toolchain(root,ident["source"])
    need(all(cfg[key]==val for key,val in native_facts.items()),"native build cache/toolchain disagrees with source")
    evidence=receipt(slug,target,ident,fields,cfg,windows_imports(player))
    with zipfile.ZipFile(dest/(slug+"-fhd.zip"),"x",compression=zipfile.ZIP_STORED) as z:
        z.writestr(slug+".exe",image); z.writestr("OPEN.md",GUIDE.format(slug).encode())
        z.writestr("composition.json",report); z.writestr("receipt.json",(json.dumps(evidence,sort_keys=True,indent=2)+"\n").encode())
        for entry in target["inputs"].values():z.write(source/entry["name"],"editable/"+entry["name"])
def verify_one(root,slug,target,ident,archive,work,config):
    folder=work/"editable"; folder.mkdir()
    with zipfile.ZipFile(archive) as z:
        members=z.infolist()
        need(len(members)==len(paths(slug,target)) and {i.filename for i in members}==paths(slug,target)
             and all(i.compress_type==zipfile.ZIP_STORED and not i.flag_bits & 1 and not i.is_dir()
                     and (i.external_attr>>16)&0o170000 in (0,0o100000) for i in members),
             "unexpected, duplicate, linked or compressed sample archive member")
        for entry in target["inputs"].values():
            data=gitbytes(root,entry); key="editable/"+entry["name"]
            need(z.getinfo(key).file_size==len(data) and z.read(key)==data,"archive source mismatch: "+key)
            write_new(folder/entry["name"],data)
        need(z.read("OPEN.md")==GUIDE.format(slug).encode(),"unexpected offline build instructions")
        film=composition(folder,slug,target)
        image=z.read(slug+".exe"); player=work/(slug+".exe");write_new(player,image)
        fields=describe(slug,target,film,image,rs.load(z.read("composition.json")))
        need(same(rs.load(z.read("receipt.json")),receipt(slug,target,ident,fields,config,windows_imports(player))),
             "release archive identity/embedded evidence mismatch")
def toolchain(root,revision):
    from whole_film_proof import CONFIG,TOOLCHAIN
    # Setup ran on the qualified merge, export will run in the event head.
    # Prove every consumed setup entry has the same exact Git bytes and mode.
    rows=rs.git(root,"ls-tree","-rz",revision,"--",*rs.PINNED_SETUP_INPUTS).split(b"\0")
    setup={}
    for row in filter(None,rows):
        meta,name=row.split(b"\t",1)
        mode,kind,oid=meta.decode().split()
        need(mode in ("100644","100755") and kind=="blob","non-file pinned setup input")
        setup[name.decode()]=[mode,oid]
    need(set(setup)==set(rs.PINNED_SETUP_INPUTS),"pinned setup input missing")
    return {"cache_values":CONFIG,"toolchain_manifest_sha256":rs.sha(rs.git(root,"show",revision+":"+TOOLCHAIN.as_posix())),
            "setup_inputs":setup,"windows_powershell":"5.1"}
def run(command,plan,root,output,dxc=None):
    need(not output.is_symlink(),"linked release output")
    ident=identity(plan,root); targets=plan["release_samples"]; rev=ident["source"]
    cfg=toolchain(root,rev)
    need(cfg==toolchain(root,ident["qualified_merge"]),"PR head toolchain differs from tested checkout")
    if command=="build":
        need(os.name=="nt" and dxc is not None and dxc.is_file(),"real pinned Windows toolchain required")
        output.mkdir(parents=True,exist_ok=False)
        with tempfile.TemporaryDirectory(prefix="nw32-") as temp:
            work=Path(temp).resolve(); sdk=root
            if rev!=ident["qualified_merge"]:
                sdk=work/"sdk"
                rs.git(root,"-c","core.autocrlf=false","worktree","add","--detach",str(sdk),rev)
            try:
                need(rs.git(sdk,"rev-parse","HEAD").decode().strip()==rev,"wrong shipping checkout")
                for slug,target in sorted(targets.items()):package_one(root,sdk,slug,target,ident,output,work,dxc)
            finally:
                if sdk!=root:rs.git(root,"worktree","remove","--force",str(sdk))
    if command in ("build","verify"):
        inventory={slug+"-fhd.zip" for slug in targets}
        if command=="verify":inventory.add("ci-payload.json")
        need(output.is_dir() and {p.name for p in output.iterdir()}==inventory and
             all(p.is_file() and not p.is_symlink() for p in output.iterdir()),"wrong selected sample artifact inventory")
        for slug,target in sorted(targets.items()):
            with tempfile.TemporaryDirectory(prefix="nw32-verify-") as temp:
                verify_one(root,slug,target,ident,output/(slug+"-fhd.zip"),Path(temp),cfg)
    else:
        for slug,target in sorted(targets.items()):
            with tempfile.TemporaryDirectory(prefix="nw32-preflight-") as temp:
                p=Path(temp)/"editable";stage_sources(root,target,p);preflight_sources(p,slug,target)
    label="editable graph/score closure only; no native execution" if command=="preflight" else HOST
    print("Release sample "+command+": "+", ".join(sorted(targets))+"; "+label)
def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("command",choices=["preflight","build","verify"])
    parser.add_argument("--out",type=Path,required=True);parser.add_argument("--dxc",type=Path)
    args=parser.parse_args();plan=rs.load(os.environ["PLAN"]);check(plan)
    run(args.command,plan,ROOT,args.out.resolve(),args.dxc)
if __name__=="__main__":main()
