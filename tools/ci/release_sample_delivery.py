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
from film_role_demand import authored_cues, known_material_markers, resolve
import film_solid_surface
import film_screen_layers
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
    if slug in rs.LOCAL_SCORES:
        need(not controls and rs.local_score_end(manifest)==target["end"]
             and nw20_composition.release_sample_end(graph)==target["end"],
             "sample-local score and connected visual endpoint differ")
    if manifest.get("format")==audio_trajectory.MANIFEST:
        def block(peer,limit):
            need(peer in controls and (folder/peer).stat().st_size<=limit,"undeclared/invalid score control")
            return rs.load((folder/peer).read_bytes())
        score=audio_trajectory.compile_authored(manifest,block)
    else:
        need(not controls,"unexpected controls on plain score")
        score=nw13_audio.compile_to_nwas(manifest, max_encoded_bytes=nwp_package.MAX_SECTION_BYTES)
    need(rs.sha(score)==target["score_sha256"],"unexpected source score identity before native build")
    if slug in rs.LOCAL_SCORES:
        need(nw13_audio.decode_nwas(score)["duration_ticks"]==target["end"],
             "decoded score endpoint differs before native build")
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
    if nw20_whole_film.raster_inputs(film):
        # The typed raster path has immutable HLSL inputs, not an NFS table.
        # Check its complete native program before any replay or submission.
        check_raster_program(None,film,package)
    else:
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
def declares_pattern(film):
    return bool(nw20_whole_film.raster_inputs(film)) or any(cue.features for cue in authored_cues(film))


def check_raster_program(document,film,model,lowered=None):
    """Bind every typed record and stage to independent ordinary source lowering."""
    need(bool(nw20_whole_film.raster_inputs(film)),"expected a source-selected raster film")
    if lowered is None:
        lowered=nw20_whole_film.lower_program(document,film,nw20_whole_film.overlay_atlas(film,EXTENT),EXTENT)
    resources,params,init,frame,selected,generated,_=lowered
    need(list(model.resources)==resources and list(model.parameters)==params
         and list(model.initialization)==init and list(model.frame)==frame
         and list(model.root_signatures)==nw20_whole_film.program_roots(selected)
         and model.audio_song==film.score,
         "raster film's resource, parameter, root, initialization or selected-clock/draw schedule disagrees with source")
    need(len(model.shaders)==len(generated),"raster film shader inventory disagrees with source")
    roots=nw20_whole_film.shader_root_ids(init)
    for slot,(actual,want) in enumerate(zip(model.shaders,generated,strict=True),1):
        need(actual==nwp_package.ShaderRecord(slot,want.entry_point,want.target,actual.blob,
              roots[slot],want.family,*want.thread_group),
             f"raster film shader slot {slot} has wrong order, entry, stage, family, group or root")
    return generated


def raster_role_sources(film,model):
    """Bind bank initialization and frame roles to all actual child occurrences."""
    import nwp_raster
    import nwp_retained
    proofs=[]
    retained=nwp_retained.parse_ownership(model) if nwp_retained.present(model) else None
    if retained is not None:proofs.append(retained)
    if nwp_raster.present(model,retained):proofs.append(nwp_raster.parse_ownership(model,retained))
    all_banks=[bank for proof in proofs for bank in proof.banks]
    raster=nw20_whole_film.raster_inputs(film)
    starts=[i for i,op in enumerate(model.frame) if op.opcode=="frame.select_cue"]
    need(len(starts)==len(film.clips)+(film.credit is not None),"raster replay cue count differs from source")
    sources={s.shader_id:[] for s in model.shaders}
    overlay=None
    for ordinal,(start,end) in enumerate(zip(starts,(*starts[1:],len(model.frame)),strict=True)):
        clip=film.clips[ordinal] if ordinal<len(film.clips) else None
        clock=(clip.start,clip.end,clip.local_start) if clip is not None else (film.score_end,film.end,0)
        need(tuple(a.value for a in model.frame[start].operands)==clock,
             "raster replay cue differs from the source-selected local clock")
        body=tuple(model.frame[start+1:end-8])
        if clip is None:
            need(body==(nw20_whole_film.ins("frame.set_timeline",("u32",1),("u64",0)),),
                 "raster coda must contain only the shared timeline and compositor")
            slots=()
        elif ordinal in raster:
            banks=[b for b in all_banks if b.body==body]
            need(len(banks)==1,"raster source occurrence has no unique initialized bank")
            slots=banks[0].shaders
        else:
            slots={a.value for op in body for a in op.operands if a.type=="shader_ref"}
        if clip is not None:
            source=rs.sha(clip.graph.encode("utf-8"))
            for slot in slots:sources[slot].append([ordinal,source])
        suffix=model.frame[end-8:end]
        need(suffix[0].opcode=="frame.global_clock" and suffix[-2].opcode=="frame.dispatch"
             and suffix[-1].opcode=="frame.present","missing shared compositor/Present suffix")
        current=suffix[-2].operands[-1].value
        need(overlay is None or current==overlay,"competing global compositor roles")
        overlay=current
    need(overlay in sources and not sources[overlay]
         and all(value or slot==overlay for slot,value in sources.items()),
         "source-selected raster shader role is missing, orphaned or overlaps the compositor")
    return sources


def raster_program_rows(document,film,model,lowered=None):
    shaders=check_raster_program(document,film,model,lowered)
    origins=raster_role_sources(film,model)
    ordinals={}
    result=[]
    for slot,(actual,shader) in enumerate(zip(model.shaders,shaders,strict=True),1):
        key=(shader.hlsl_sha256,shader.entry_point,shader.target)
        ordinal=ordinals.setdefault(key,len(ordinals))
        result.append(dict(kind="typed-raster-film-v1",slot=slot,entry=shader.entry_point,
            target=shader.target,family=shader.family,group=list(shader.thread_group),root_id=actual.root_signature_id,
            source=film.digest,occurrences=origins[slot],ordinal=ordinal,hlsl=shader.hlsl))
    return result


def declared_patterns(film):
    """The #128 matched control's solid/screen view of canonical authored demands."""
    names=({f.name for f in cue.features} for cue in authored_cues(film))
    return [(film_solid_surface.KEY in features,film_screen_layers.KEY in features) for features in names]


def demanded_primary_slots(film,frame,shaders):
    """Read primary slots from the same resolver used by archive replay."""
    demands=resolve(frame,shaders,tuple(authored_cues(film)),known_markers=known_material_markers())
    return [(r.slot,shaders[r.slot-1]) for r in demands if r.entry=="CSMain"]


def pattern_program(source, image, *, receiver_control=False):
    """Run only with the separately authenticated exact shipping compiler."""
    document=nw03_compiler.load_graph(source)
    film=nw20_composition.read(document)
    raw=embedded_package(image)
    model=nwp_package.decode_package(raw,allow_dev=False)
    atlas=nw20_whole_film.overlay_atlas(film,EXTENT)
    resources,params,init,frame,root,shaders,_=nw20_whole_film.lower_program(document,film,atlas,EXTENT)
    if nw20_whole_film.raster_inputs(film):
        need(model.capability.toolchain_dxc_version=="1.8.2407.7" and
             model.capability.toolchain_identity=="dxc:1.8.2407.7","unexpected Windows DXC for raster proof")
        return raster_program_rows(document,film,model,(resources,params,init,frame,root,shaders,0))
    authored=tuple(authored_cues(film))
    cases=resolve(frame,shaders,authored,known_markers=known_material_markers())
    need(bool(cases)==any(cue.features for cue in authored),"authored patterned role was not emitted")
    if not cases:
        need(not receiver_control,"layered material fixture did not demand any independent role")
        return []
    need(model.capability.toolchain_dxc_version=="1.8.2407.7" and
         model.capability.toolchain_identity=="dxc:1.8.2407.7","unexpected Windows DXC for patterned proof")
    def require_context(candidate):
        need(list(candidate.resources)==resources and list(candidate.parameters)==params and
             list(candidate.frame)==frame and list(candidate.initialization)==init and
             list(candidate.root_signatures)==[root] and candidate.audio_song==film.score,
             "patterned film's embedded scene, root, resource, timing or dispatch disagrees with source")

    require_context(model)
    if receiver_control:
        _postlight_receiver_negative(model,require_context)
    need(len(model.shaders)==len(shaders),"patterned film shader inventory disagrees with source")
    # Index by the canonical dispatch references and require every native
    # entry and binding descriptor to match. Do not select by an archive name.
    for slot,(actual,want) in enumerate(zip(model.shaders,shaders,strict=True),1):
        need(actual==nwp_package.ShaderRecord(slot,want.entry_point,want.target,actual.blob,1,want.family,*want.thread_group),
             f"patterned film's shader slot {slot} has wrong order, entry, model or binding")
    ordinals={}
    for shader in shaders:
        key=shader.hlsl_sha256,shader.entry_point,shader.target
        ordinals.setdefault(key,len(ordinals))
    return [dict(slot=d.slot,cue=d.cue,entry=d.entry,source=d.authored.child_digest,root=d.authored.root,
                 features=[[f.name,f.version,f.binding_digest] for f in d.authored.features],
                 ordinal=ordinals[(sh.hlsl_sha256,sh.entry_point,sh.target)],hlsl=sh.hlsl)
            for d in cases for sh in (shaders[d.slot-1],)]


def _postlight_receiver_negative(model,require_context):
    from dataclasses import replace
    import struct

    from film_scene_table import HEADER, OBJECT

    tables=[i for i,p in enumerate(model.parameters) if p.type=="film_scene_v1"]
    need(len(tables)==5,"wrong layered material fixture scene count")
    rows=list(model.parameters)
    index=tables[1]
    data=bytearray(rows[index].value)
    offset=HEADER.unpack_from(data)[7]  # 32-bit NFS1 object table offset
    receiver=lambda i:offset+i*OBJECT.size+2*4
    a,b=(struct.unpack_from("<I",data,receiver(i))[0] for i in (0,1))
    need((a,b)==(0,2),"wrong layered material fixture receiver slots")
    struct.pack_into("<I",data,receiver(0),b)
    struct.pack_into("<I",data,receiver(1),a)
    rows[index]=replace(rows[index],value=bytes(data))
    mutant=nwp_package.decode_package(nwp_package.encode_package(replace(model,parameters=rows)),allow_dev=False)
    need(mutant.parameters!=model.parameters and mutant.shaders==model.shaders,
         "invalid receiver-only substitution")
    try:
        require_context(mutant)
    except ValueError as exc:
        need("embedded scene, root, resource, timing or dispatch disagrees with source" in str(exc),
             f"wrong layered material receiver negative failure: {exc}")
    else:
        raise ValueError("layered material replay unexpectedly accepted a receiver-slot swap")
    print("Independent layered material receiver-slot swap rejected",file=sys.stderr,flush=True)


def check_pattern_inventory(authored,candidates):
    """Require authenticated source demand for each scheduled role."""
    expected={(i,entry) for i,cue in enumerate(authored) for f in cue.features for entry in f.entries}
    metadata=all("entry" in row for row in candidates)
    if metadata:
        seen={(row["cue"],row["entry"]) for row in candidates}
        need(len(seen)==len(candidates) and seen==expected,"incorrect source-selected cue/role replay inventory")
    else:
        # Only the historical static v1 primary-only lowering may supply
        # the old list shape. Never downgrade a multi-role v2 cue.
        need(all("entry" not in row for row in candidates) and
             all(f.name=="solid_surface" and f.version==1 and f.entries==("CSMain",)
                 for cue in authored for f in cue.features),
             "source-selected replay metadata is missing")
    return metadata


def replay_patterns(root,ident,source,player,work,replay,slug,film):
    sdk=work/"shipping"
    # Checked commit IDs are hashes fixed by identity(), not an archive ref.
    rs.git(root,"-c","core.autocrlf=false","worktree","add","--detach",str(sdk),ident["source"])
    try:
        need(rs.git(sdk,"rev-parse","HEAD").decode().strip()==ident["source"],"wrong replay checkout")
        # Strip the potentially ambient Python/module paths and git credentials
        # from this independently staged lowering process.
        env={key:os.environ[key] for key in ("PATH","TMPDIR","LANG","LC_ALL") if key in os.environ}
        env["PYTHONDONTWRITEBYTECODE"]="1"
        probe=[sys.executable,"-B",str(sdk/"tools/ci/release_sample_delivery.py"),
               "_pattern-program","--source",str(source),"--image",str(player)]
        if slug==rs.POSTLIGHT_FIXTURE:
            probe.append("--receiver-control")
        result=subprocess.run(probe,cwd=sdk,env=env,check=True,stdout=subprocess.PIPE,timeout=120)
        candidates=json.loads(result.stdout)
    finally:
        rs.git(root,"worktree","remove","--force",str(sdk))
    if nw20_whole_film.raster_inputs(film):
        model=nwp_package.decode_package(embedded_package(player.read_bytes()),allow_dev=False)
        replay_raster_candidates(film,model,candidates,replay,slug)
        return
    if slug==rs.SOLID_SURFACE_FIXTURE:
        need(len(candidates)>=2,"the two patterned surface fixture consumers are required")
    need(bool(candidates),"source-selected patterned film lacks an independently lowered primary")
    authored=tuple(authored_cues(film))
    metadata=check_pattern_inventory(authored,candidates)
    model=nwp_package.decode_package(embedded_package(player.read_bytes()),allow_dev=False)
    seen_slots=set()
    for row in candidates:
        slot=row["slot"]
        entry=row.get("entry","CSMain")
        need(type(slot) is int and 0<slot<=len(model.shaders) and slot not in seen_slots and
             model.shaders[slot-1].shader_id==slot and model.shaders[slot-1].entry_point==entry,
             "patterned role slot is absent, repeated or has a different entry")
        seen_slots.add(slot)
        if metadata:
            cue=authored[row["cue"]]
            need(row["source"]==cue.child_digest and row["root"]==cue.root and
                 row["features"]==[[f.name,f.version,f.binding_digest] for f in cue.features],
                 "source-selected replay child, root or binding digest mismatch")
        receipt=replay.verify(hlsl=row["hlsl"],slot=row["ordinal"],actual_dxil=model.shaders[slot-1].blob,
                             entry_point=entry)
        print("Patterned role replay",slug,"slot",slot,entry,json.dumps(receipt,sort_keys=True),flush=True)
    if slug==rs.SOLID_SURFACE_FIXTURE:
        fixture_pattern_negatives(model,candidates,replay)
    if slug==rs.PROJECTED_FIXTURE:
        fixture_projected_negatives(model,candidates,replay)
    if slug==rs.SCREEN_LAYERS_FIXTURE:
        fixture_screen_layer_negatives(model,candidates,replay,source)
    if slug==rs.JOINT_FIXTURE:
        fixture_joint_negatives(root,ident["source"],model,candidates,replay,film)
    if slug==rs.POSTLIGHT_FIXTURE:
        fixture_postlight_negatives(model,candidates,replay)
    print("Independently matched patterned material slots",slug,[row["slot"] for row in candidates],
          "sealed package",rs.sha(embedded_package(player.read_bytes())),flush=True)


def replay_raster_candidates(film,model,candidates,tooling,slug):
    from raster_shader_verify import RasterShaderReplay
    origins=raster_role_sources(film,model)
    fields={"kind","slot","entry","target","family","group","root_id","source","occurrences","ordinal","hlsl"}
    need(len(candidates)==len(model.shaders),"missing source-selected raster shader role")
    need(model.capability.toolchain_dxc_version=="1.8.2407.7"
         and model.capability.toolchain_identity=="dxc:1.8.2407.7","unexpected sealed raster compiler identity")
    # Share the already pinned installer and validator, but retain an isolated
    # closed stage grammar and cache. Legacy SDF replay remains unchanged.
    if not hasattr(tooling,"raster_replay"):
        tooling.raster_replay=RasterShaderReplay(tooling)
    replay=tooling.raster_replay
    for slot,(row,shader) in enumerate(zip(candidates,model.shaders,strict=True),1):
        need(isinstance(row,dict) and set(row)==fields and row["kind"]=="typed-raster-film-v1"
             and type(row["slot"]) is int and row["slot"]==slot==shader.shader_id
             and (row["entry"],row["target"],row["family"],row["root_id"])==
                 (shader.entry_point,shader.target,shader.family,shader.root_signature_id)
             and same(row["group"],[shader.thread_group_x,shader.thread_group_y,shader.thread_group_z])
             and row["source"]==film.digest and same(row["occurrences"],origins[slot]),
             "source-selected raster role inventory, child occurrences or typed binding mismatch")
        receipt=replay.verify(hlsl=row["hlsl"],slot=row["ordinal"],actual_dxil=shader.blob,
            entry_point=row["entry"],target=row["target"],thread_group=row["group"],family=row["family"])
        print("Raster film role replay",slug,"slot",slot,row["entry"],json.dumps(receipt,sort_keys=True),flush=True)
    fixture_raster_shader_negatives(model,candidates,replay)
    print("Independently matched raster film roles",slug,len(candidates),flush=True)


def fixture_raster_shader_negatives(model,candidates,replay):
    """Valid same-stage donor bytes cannot inherit a source/bank approval."""
    from dataclasses import replace
    for entry in ("RasterSeedCS","RasterMipCS","RasterPS",
                  "RetainedArgsCS","RetainedMipCS","RetainedProducerPS","RetainedLightPS","RetainedShadowVS"):
        selected=[row for row in candidates if row["entry"]==entry]
        if len(selected)<2:continue
        target=selected[0]
        slot=target["slot"]-1
        donors=[row for row in selected[1:] if model.shaders[row["slot"]-1].blob!=model.shaders[slot].blob]
        if not donors:continue
        shaders=list(model.shaders)
        shaders[slot]=replace(shaders[slot],blob=model.shaders[donors[0]["slot"]-1].blob)
        changed=nwp_package.decode_package(nwp_package.encode_package(replace(model,shaders=shaders)),allow_dev=False)
        need((changed.resources,changed.parameters,changed.root_signatures,changed.initialization,changed.frame,changed.audio_song)==
             (model.resources,model.parameters,model.root_signatures,model.initialization,model.frame,model.audio_song),
             "raster donor negative changed the typed program")
        try:
            replay.verify(hlsl=target["hlsl"],slot=target["ordinal"],actual_dxil=changed.shaders[slot].blob,
                entry_point=entry,target=target["target"],thread_group=target["group"],family=target["family"])
        except ValueError as exc:
            need("differs from independently compiled program" in str(exc),"wrong raster donor rejection: "+str(exc))
        else:
            raise ValueError("different same-role raster shader inherited source approval")

def fixture_pattern_negatives(model,candidates,replay):
    from dataclasses import replace
    slots=[s for s in model.shaders if s.entry_point=="CSMain"]
    need(len(slots)==5 and [c["slot"] for c in candidates]==[s.shader_id for s in (*slots[:3],slots[4])],
         "wrong patterned fixture clip/primary order")
    tables=[p.value for p in model.parameters if p.type=="film_scene_v1"]
    need(len(tables)==5 and tables[:4]==[tables[0]]*4,"fixture color/bump controls do not have the same NFS1")
    first=candidates[0]
    slot=first["slot"]-1
    prep=next(s for s in model.shaders if s.entry_point=="FilmPrepare")
    for label,wrong in zip(("color","bump","stale-stock","wrong-entry"),(*slots[1:4],prep),strict=True):
        # Exercise only private negative packages, never modified or uploaded
        # archives. These are real Windows programs from this actual same-run
        # artifact, with valid package integrity and unchanged dispatch.
        records=list(model.shaders)
        records[slot]=replace(records[slot],blob=wrong.blob)
        reencoded=nwp_package.encode_package(replace(model,shaders=records))
        mutated=nwp_package.decode_package(reencoded,allow_dev=False)
        need((mutated.parameters,mutated.frame,mutated.initialization,mutated.audio_song,mutated.root_signatures,mutated.resources)
             ==(model.parameters,model.frame,model.initialization,model.audio_song,model.root_signatures,model.resources),
             "invalid same-scene negative fixture")
        try:
            replay.verify(hlsl=first["hlsl"],slot=first["ordinal"],actual_dxil=mutated.shaders[slot].blob)
        except ValueError as exc:
            expected = ("not the scheduled Common primary entry" if label=="wrong-entry"
                        else "sealed primary differs from independently compiled program")
            need(expected in str(exc),f"wrong patterned negative failure ({label}): {exc}")
        else:
            raise ValueError(f"patterned shader replay unexpectedly accepted {label} control")
    print("Independent same-scene patterned controls rejected: color, bump, stale-stock, wrong-entry",flush=True)

def fixture_postlight_negatives(model,candidates,replay):
    from dataclasses import replace

    slots={(row["cue"],row["entry"]):row for row in candidates}
    primaries=[shader for shader in model.shaders if shader.entry_point=="CSMain"]
    tables=[p.value for p in model.parameters if p.type=="film_scene_v1"]
    need(len(primaries)==len(tables)==5 and len(slots)==11 and all(data==tables[0] for data in tables),
         "wrong layered material fixture role and shared scene inventory")
    active=slots[1,"CSMain"]
    stale=slots[2,"CSMain"]
    repeated=slots[4,"CSMain"]
    need(active["features"]==repeated["features"]!=stale["features"] and
         primaries[1].blob==primaries[4].blob!=primaries[2].blob,
         "layered material fixture did not establish exact repeat and same-scene stale control")
    substitutions=(
        ("stock",primaries[0],"sealed primary differs"),
        ("stale-wash",primaries[2],"sealed primary differs"),
        ("wrong-entry",model.shaders[slots[1,"FilmPrepare"]["slot"]-1],"not the scheduled Common primary entry"),
    )
    index=active["slot"]-1
    for label,wrong,reason in substitutions:
        records=list(model.shaders)
        records[index]=replace(records[index],blob=wrong.blob)
        mutant=nwp_package.decode_package(nwp_package.encode_package(replace(model,shaders=records)),allow_dev=False)
        need((mutant.parameters,mutant.frame,mutant.initialization,mutant.audio_song,mutant.root_signatures,mutant.resources)
             ==(model.parameters,model.frame,model.initialization,model.audio_song,model.root_signatures,model.resources),
             "invalid layered material shader substitution")
        try:
            replay.verify(hlsl=active["hlsl"],slot=active["ordinal"],actual_dxil=mutant.shaders[index].blob,
                          entry_point=active["entry"])
        except ValueError as exc:
            need(reason in str(exc),f"wrong layered material negative failure ({label}): {exc}")
        else:
            raise ValueError(f"layered material replay unexpectedly accepted {label} control")
    print("Independent layered material controls rejected:",", ".join(t[0] for t in substitutions),flush=True)


def fixture_projected_negatives(model,candidates,replay):
    from dataclasses import replace
    slots={(row["cue"],row["entry"]):row for row in candidates}
    primaries=[shader for shader in model.shaders if shader.entry_point=="CSMain"]
    tables=[p.value for p in model.parameters if p.type=="film_scene_v1"]
    need(len(primaries)==len(tables)==6 and len(slots)==13 and
         all(tables[i]==tables[0] for i in (0,2,3,4,5)),
         "wrong mixed projected fixture source/role inventory or scene-table controls")
    normal=slots[2,"CSMain"]
    prepare=slots[2,"FilmPrepare"]
    prepared=model.shaders[prepare["slot"]-1].blob
    old_prepare=next((shader for shader in model.shaders if shader.entry_point=="FilmPrepare"
                      and shader.blob!=prepared),None)
    need(old_prepare is not None,"missing genuine alternative camera/time producer negative")
    tests=(
        ("stock",normal,primaries[0],"sealed primary differs"),
        ("normal-only",normal,primaries[3],"sealed primary differs"),
        ("stale-phase",normal,primaries[4],"sealed primary differs"),
        ("stale-camera-time-producer",prepare,old_prepare,"sealed FilmPrepare differs"),
        ("wrong-entry",normal,model.shaders[prepare["slot"]-1],"not the scheduled Common primary entry"),
    )
    for label,selected,wrong,reason in tests:
        index=selected["slot"]-1
        records=list(model.shaders)
        records[index]=replace(records[index],blob=wrong.blob)
        mutant=nwp_package.decode_package(nwp_package.encode_package(replace(model,shaders=records)),allow_dev=False)
        need((mutant.parameters,mutant.frame,mutant.initialization,mutant.audio_song,mutant.root_signatures,mutant.resources)
             ==(model.parameters,model.frame,model.initialization,model.audio_song,model.root_signatures,model.resources),
             "invalid mixed projected shader substitution")
        try:
            replay.verify(hlsl=selected["hlsl"],slot=selected["ordinal"],actual_dxil=mutant.shaders[index].blob,
                          entry_point=selected["entry"])
        except ValueError as exc:
            need(reason in str(exc),f"wrong projected negative failure ({label}): {exc}")
        else:
            raise ValueError(f"projected replay unexpectedly accepted {label} control")
    print("Independent projected controls rejected:",", ".join(t[0] for t in tests),flush=True)
def check_screen_layer_sources(film):
    """Match the two stage subjects in authenticated editable cue order."""
    from screen_layer_rgba_proof import CUES, MATCHED_OFF, MIXED, ORDERED, REPEAT

    need(tuple((c.start,c.end,c.local_start) for c in film.clips)==CUES,
         "screen-layer fixture cue clocks differ from the matched control")
    need(declared_patterns(film)==[(False,False),(False,True),(False,True),
                                   (True,True),(False,True),(True,False)],
         "screen-layer fixture feature arms differ from the matched control")
    need(film.clips[ORDERED].sources==film.clips[REPEAT].sources,
         "screen-layer offset repeat is not the same child")
    need(rs.sha(film.score)=="bf44bd3a2c13f93e7068c71c48b1ac47c88cd4cc27169f689421a7c12b834c9e" and
         rs.sha(nw20_whole_film.overlay_atlas(film,EXTENT))==
         "146eac9b5230874920732898486b9c32fc6b80c52f6dd88874667e570c4659b6",
         "screen-layer fixture score or title changed")

    def production(clip):
        prefix="  param production "
        lines=clip.graph.splitlines(keepends=True)
        choices=[i for i,line in enumerate(lines) if line.startswith(prefix)]
        need(len(choices)==1,"screen-layer matched control must have one authored production")
        i=choices[0]
        row=film_solid_surface.strict_production(json.loads(lines.pop(i)[len(prefix):]),
                                                 extra_keys=(film_screen_layers.KEY,))
        return i,lines,row

    on_at,on_text,on=production(film.clips[MIXED])
    off_at,off_text,off=production(film.clips[MATCHED_OFF])
    on.pop(film_screen_layers.KEY)
    need(on_at==off_at and on_text==off_text and same(on,off),
         "screen-layer matched control must differ only by removing screen_layers")


def fixture_screen_layer_negatives(model,candidates,replay,source):
    from dataclasses import replace
    from screen_layer_rgba_proof import CUES, MATCHED_OFF, MIXED, ORDERED, REPEAT, STOCK, REVERSED, bindings

    check_screen_layer_sources(nw20_composition.read(nw03_compiler.load_graph(source)))
    scheduled=bindings(model)
    slots=[model.shaders[r["primary_slot"]-1] for r in scheduled]
    need([c["slot"] for c in candidates]==[s.shader_id for s in slots[1:]],
         "wrong screen-layer fixture clip/primary order")
    tables=[p.value for p in model.parameters if p.type=="film_scene_v1"]
    need(len(tables)==len(CUES) and all(t==tables[0] for t in tables),
         "screen-layer controls must share NFS1 scene bytes")
    # These are actual compiled native programs in the delivered artifact.
    # A change in the non-primary producers cannot be silently certified by
    # a primary-only proof. Fail closed if adding layers changes their bytes.
    for entry in ("FilmPrepare","FilmRefit"):
        producers=[s for s in model.shaders if s.entry_point==entry]
        need(len(producers)==len(CUES) and
             all(producers[i].blob==producers[STOCK].blob for i in (ORDERED,REVERSED,REPEAT)) and
             producers[MIXED].blob==producers[MATCHED_OFF].blob,
             "screen_layers changed an ordinary non-primary program: "+entry)
    by_slot={c["slot"]:c for c in candidates}
    ordered,combined=(by_slot[slots[i].shader_id] for i in (ORDERED,MIXED))
    prep=model.shaders[scheduled[ORDERED]["dispatch_slots"][0]-1]
    controls=((ordered,"stale-stock",slots[STOCK]),(ordered,"reversed-layers",slots[REVERSED]),
              (ordered,"wrong-material-variant",slots[MIXED]),(ordered,"wrong-entry",prep),
              (combined,"matched-patterned-off",slots[MATCHED_OFF]))
    for expected_role,label,wrong in controls:
        slot=expected_role["slot"]-1
        records=list(model.shaders)
        records[slot]=replace(records[slot],blob=wrong.blob)
        raw=nwp_package.encode_package(replace(model,shaders=records))
        mutated=nwp_package.decode_package(raw,allow_dev=False)
        need((mutated.parameters,mutated.frame,mutated.initialization,mutated.audio_song,mutated.root_signatures,mutated.resources)
             ==(model.parameters,model.frame,model.initialization,model.audio_song,model.root_signatures,model.resources),
             "invalid same-scene screen-layer negative fixture")
        try:
            replay.verify(hlsl=expected_role["hlsl"],slot=expected_role["ordinal"],actual_dxil=mutated.shaders[slot].blob)
        except ValueError as exc:
            expected=("not the scheduled Common primary entry" if label=="wrong-entry"
                      else "sealed primary differs from independently compiled program")
            need(expected in str(exc),f"wrong screen-layer negative failure ({label}): {exc}")
        else:
            raise ValueError(f"screen-layer shader replay unexpectedly accepted {label} control")
    print("Independent same-scene screen-layer controls rejected: stock, reversed, material variant, "
          "wrong entry, matched patterned-off; ordinary/matched producers agreed",flush=True)


def fixture_joint_negatives(root,source_revision,model,candidates,replay,film):
    import joint_material_native as proof

    proof.require_trusted_helper(root,source_revision)
    proof.check_sources(film)
    rows,_=proof.bindings(model)
    by_role={(c["cue"],c["entry"]):c for c in candidates}
    expected={(i,s.entry_point):s.shader_id for i in
              (proof.PROJECTED,proof.BOTH,proof.RETURN) for s in rows[i][:3]}
    expected[proof.LAYERS,"CSMain"]=rows[proof.LAYERS][2].shader_id
    need({k:v["slot"] for k,v in by_role.items()}==expected and len(by_role)==len(candidates),
         "joint fixture exact source replay did not cover all demanded roles")
    anchor=proof.common_anchor(model)
    for label,mutant in proof.wrong_packages(model):
        if label=="prepare-both-stock-arms":
            s,l=(rows[i][0].shader_id for i in (proof.STOCK,proof.LAYERS))
            need(mutant.shaders[s-1].blob==mutant.shaders[l-1].blob,"invalid shared Prepare negative")
            try:
                proof.common_anchor(mutant)
            except ValueError as exc:
                need(str(exc)=="sealed FilmPrepare differs from common matched anchor",
                     f"wrong source-anchor negative failure: {exc}")
            else:
                raise ValueError("common preparation anchor accepted the same wrong S/L Prepare")
            expected_role=by_role[proof.PROJECTED,"FilmPrepare"]
            wrong_blob=mutant.shaders[s-1].blob
            reason="sealed FilmPrepare differs from independently compiled program"
        else:
            expected_role=by_role[proof.BOTH,"CSMain"]
            wrong_blob=mutant.shaders[expected_role["slot"]-1].blob
            reason="sealed primary differs from independently compiled program"
        try:
            replay.verify(hlsl=expected_role["hlsl"],slot=expected_role["ordinal"],
                          actual_dxil=wrong_blob,entry_point=expected_role["entry"])
        except ValueError as exc:
            need(reason in str(exc),f"wrong joint fixture negative failure ({label}): {exc}")
        else:
            raise ValueError(f"joint fixture replay accepted {label}")
    print("Independent joint fixture source and prepared anchors:",
          json.dumps(anchor,sort_keys=True),"; wrong S/L Prepare and P-/L-only CSMain rejected",flush=True)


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
def _stock_graph_key(slug,target):
    return slug,tuple(sorted((p,x["role"],x["name"],x["blob"])
                             for p,x in target["inputs"].items()))

def _stock_bound_film(slug,target,bound):
    # This path must never call graph parsing, composition, or a cache-backed
    # semantic digest. The mandatory parent already evaluated this exact closure.
    need(type(bound) is tuple and len(bound)==3 and bound[0]==_stock_graph_key(slug,target)
         and isinstance(bound[2],nw20_composition.Composition)
         and type(bound[1]) is str and re.fullmatch(r"sha256:v1:[0-9a-f]{64}",bound[1])
         and bound[2].digest==bound[1] and os.environ.get("NODEWERK_NW03_TEST_DIGEST")!="1",
         "missing exact ordinary graph identity")
    return bound[2]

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
    if slug in ("chromatic-transit",rs.JOINT_FIXTURE):
        return _stock_graph_key(slug,target),film.digest,film

def verify_one(root,slug,target,ident,archive,work,config,*,replay=None,bound_graph=False):
    folder=work/"editable"; folder.mkdir()
    proof_digest=filehash(archive) if slug in (rs.JOINT_FIXTURE,rs.POSTLIGHT_FIXTURE,rs.BUNT_FIXTURE,"theta") else None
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
        film=(composition(folder,slug,target) if bound_graph is False
              else _stock_bound_film(slug,target,bound_graph))
        image=z.read(slug+".exe"); player=work/(slug+".exe");write_new(player,image)
        fields=describe(slug,target,film,image,rs.load(z.read("composition.json")))
        need(same(rs.load(z.read("receipt.json")),receipt(slug,target,ident,fields,config,windows_imports(player))),
             "release archive identity/embedded evidence mismatch")
        replay_fixtures={rs.SOLID_SURFACE_FIXTURE,rs.SCREEN_LAYERS_FIXTURE,rs.PROJECTED_FIXTURE,rs.JOINT_FIXTURE,rs.POSTLIGHT_FIXTURE}
        if replay is not None and (slug in replay_fixtures or declares_pattern(film)):
            replay_patterns(root,ident,folder/(slug+".nwgraph"),player,work,replay,slug,film)
    if proof_digest is not None:
        need(filehash(archive)==proof_digest,"ordinary evidence ZIP changed during independent readback")
        return image,fields,proof_digest
    if bound_graph is not False:
        return image,fields,None

def freeze_joint(root,target,ident,archive,work,cfg,*,verified=None,sdk=None):
    """Bind the literal ordinary archive before starting the capture reader."""
    import joint_material_native as joint

    if verified is None:
        work.mkdir()
        verified=verify_one(root,rs.JOINT_FIXTURE,target,ident,archive,work,cfg)
    image,fields,digest=verified
    if sdk is not None:
        # Before any submitted Windows readback, independently lower the
        # exact authenticated linked source using the shipping SDK itself.
        # This checks all parameter/resource/root/schedule bytes and expected
        # feature roles, not Windows pixels or signed program equality.
        source=work/"editable"/(rs.JOINT_FIXTURE+".nwgraph")
        player=work/(rs.JOINT_FIXTURE+".exe")
        env={k:v for k,v in os.environ.items() if k not in ("PYTHONPATH","PYTHONHOME")}
        env["PYTHONDONTWRITEBYTECODE"]="1"
        probe=subprocess.run([sys.executable,"-B",str(sdk/"tools/ci/release_sample_delivery.py"),
                 "_pattern-program","--source",str(source),"--image",str(player)],
                cwd=sdk,env=env,check=True,stdout=subprocess.PIPE,timeout=120)
        actual={(r["cue"],r["entry"],r["slot"]) for r in rs.load(probe.stdout)}
        need(actual==set(joint.EXPECTED_DEMANDS),"wrong prelaunch shipping source role closure")
        need(filehash(player)==fields["executable_sha256"],"frozen ordinary player changed during shipping readback preflight")
    result=joint.ordinary_identity(digest,image,fields)
    need(filehash(archive)==digest,"ordinary joint ZIP changed during verification")
    return result

def freeze_bunt(root,target,ident,archive,work,cfg,*,verified=None,sdk=None,slug=rs.BUNT_FIXTURE):
    """Freeze the ordinary mixed artifact and compare its exact direct child sources."""
    import bunt_film_native as bunt

    case=bunt.proof_for(slug)
    if verified is None:
        work.mkdir()
        verified=verify_one(root,slug,target,ident,archive,work,cfg)
    else:
        stage_sources(root,target,work/"editable")
    image,fields,digest=verified
    source=work/"editable"/(slug+".nwgraph")
    film=composition(source.parent,slug,target)
    if slug=="theta":
        import theta_film_native as theta
        theta.trust(root,ident["source"])
        theta_hashes=theta.check_sources(film)
    else:
        bunt.check_sources(film,rs.git(root,"show",ident["source"]+":samples/candytron-opening/bunt.nwgraph"),
                       rs.git(root,"show",ident["source"]+":fixtures/release-samples/joint-material-layers/stock.nwgraph"))
    if sdk is not None:
        player=work/(slug+".exe")
        env={k:v for k,v in os.environ.items() if k not in ("PYTHONPATH","PYTHONHOME")}
        env["PYTHONDONTWRITEBYTECODE"]="1"
        probe=subprocess.run([sys.executable,"-B",str(sdk/"tools/ci/release_sample_delivery.py"),
                 "_pattern-program","--source",str(source),"--image",str(player)],
                cwd=sdk,env=env,check=True,stdout=subprocess.PIPE,timeout=120)
        need(same(rs.load(probe.stdout),pattern_program(source,image)),
             "wrong prelaunch Bunt shipping source role closure")
        need(filehash(player)==fields["executable_sha256"],"frozen Bunt player changed during source preflight")
    source_hashes={role:filehash(source.parent/name) for role,name in case.sources.items()}
    if slug=="theta":need(same(theta_hashes,source_hashes),"direct child sources differ from the selected master")
    result=bunt.ordinary_identity(digest,image,fields,source_hashes,roles=case.sources)
    need(filehash(archive)==digest,"ordinary Bunt ZIP changed during verification")
    return result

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
_NW144_REPO="Bateriusz/nodewerk"
_NW144_BASE="c6d9020c04bb3f3d7eb95c4f8557652ae379adda"
_NW144_STAGE1_BASE="0f0d829452f624f198c784b1baec45e78a7c2e6b"
_NW144_BEFORE="ea7f54d87ddcf41c19be594172450cecce75a9a7"
_NW144_R4="dfd17288194d4af27c7b699f483a673f8f499b4f"
_NW144_R3="6e388fb48792c77f41dd3f8c1fed2caddc64c46a"
_NW144_STAGE1="3758945489e8a33e81bb4e101d520ba14bb55527"
_NW144_HELPER="tools/ci/nw144_stock_warp.py"
_NW144_SELECTOR="tools/ci/nw144_stock_warp_adapter.cpp"
_NW144_CALLER="tools/ci/release_sample_delivery.py"
_NW144_TRANSITION=frozenset({_NW144_CALLER,_NW144_HELPER,_NW144_SELECTOR,
                              "tests/test_nw13_stock_warp_feasibility.py"})
_NW144_SUCCESSOR_PATHS=_NW144_TRANSITION-{_NW144_SELECTOR}
_NW144_STAGE1_PATHS=frozenset({"tools/film_static_chart.py","tests/test_nw13_static_chart.py"})
_NW144_PLAN_PATHS=_NW144_TRANSITION|_NW144_STAGE1_PATHS

def _nw144_stock_selected(plan,ident,event):
    """Only the authorized first attempt of the exact R6 successor."""
    obj=lambda x:x if type(x) is dict else {}
    pr=obj(event.get("pull_request")) if type(event) is dict else {}
    head,base=obj(pr.get("head")),obj(pr.get("base"))
    if not all(type(v) is dict for v in (plan,ident,event)):
        return False
    paths,source=plan.get("paths"),ident.get("source")
    return (plan.get("event")=="pull_request" and plan.get("delivery")=="none"
            and plan.get("routing_error") is None
            and plan.get("base")==ident.get("event_base")==ident.get("effective_base")==base.get("sha")==_NW144_BASE
            and type(source) is str and re.fullmatch(r"[a-f0-9]{40}",source) is not None
            and source not in (_NW144_BEFORE,_NW144_R4,_NW144_R3,_NW144_STAGE1) and plan.get("revision")==ident.get("qualified_merge")
            and ident.get("attempt")=="1"
            and obj(event.get("repository")).get("full_name")==_NW144_REPO
            and all(type(n) is int and n==145 for n in (event.get("number"),pr.get("number")))
            and event.get("action")=="synchronize" and event.get("before")==_NW144_BEFORE
            and event.get("after")==source==head.get("sha")
            and head.get("ref")=="nw144/canonical-static-chart" and base.get("ref")=="main"
            and obj(head.get("repo")).get("full_name")==obj(base.get("repo")).get("full_name")==_NW144_REPO
            and obj(plan.get("jobs")).get("windows-release-samples") is True
            and all(type(obj(plan.get("release_samples")).get(slug)) is dict
                    for slug in ("chromatic-transit",rs.JOINT_FIXTURE))
            and type(paths) is list and len(paths)==len(_NW144_PLAN_PATHS)
            and all(type(p) is str for p in paths) and set(paths)==_NW144_PLAN_PATHS)

def _nw144_stock_blob(tree,revision,name):
    entry=rs.git(tree,"ls-tree","-z",revision,"--",name)
    m=re.fullmatch(rb"100644 blob ([0-9a-f]{40})\t"+re.escape(name.encode("ascii"))+rb"\0",entry)
    need(m is not None,"invalid stock diagnostic source entry")
    oid=m[1].decode("ascii")
    b=gitbytes(tree,{"blob":oid})
    need(0<len(b)<=131072 and b"\r" not in b and b"\0" not in b and not b.startswith(b"\xef\xbb\xbf"),
         "stock diagnostic source must be bounded UTF-8/LF Git bytes")
    b.decode("utf-8")
    return oid,b

def _nw144_stock_diff(tree,old,new,paths=()):
    fields=rs.git(tree,"diff","--name-status","--no-renames","-z",old,new,"--",*sorted(paths))
    tokens=fields.decode("ascii").split("\0")
    need(tokens[-1]=="" and len(tokens)%2==1,"invalid stock diagnostic diff")
    rows=list(zip(tokens[1::2],tokens[:-1:2]))
    need(len(dict(rows))==len(rows),"duplicate stock diagnostic paths")
    return dict(rows)

def _nw144_stock_source(root,sdk,ident,executed_caller):
    source,merge=ident["source"],ident["qualified_merge"]
    for tree,rev,tree_id in ((root,merge,ident["qualified_tree"]),(sdk,source,ident["source_tree"])):
        need(rs.git(tree,"rev-parse","--verify","HEAD").decode("ascii").strip()==rev
             and rs.git(tree,"rev-parse","--verify","HEAD^{tree}").decode("ascii").strip()==tree_id,
             "wrong stock proof checkout identity")
    need(rs.git(root,"rev-list","--parents","-n","1",merge).decode("ascii").split()
         ==[merge,_NW144_BASE,source],"unexpected stock proof tested merge")
    need(rs.git(sdk,"rev-list","--parents","-n","1",source).decode("ascii").split()
         ==[source,_NW144_BEFORE] and
         rs.git(sdk,"rev-list","--parents","-n","1",_NW144_BEFORE).decode("ascii").split()
         ==[_NW144_BEFORE,_NW144_R4] and
         rs.git(sdk,"rev-list","--parents","-n","1",_NW144_R4).decode("ascii").split()
         ==[_NW144_R4,_NW144_R3] and
         rs.git(sdk,"rev-list","--parents","-n","1",_NW144_R3).decode("ascii").split()
         ==[_NW144_R3,_NW144_STAGE1,_NW144_BASE],
         "unexpected stock proof integration transition")
    need(_nw144_stock_diff(sdk,_NW144_BEFORE,source)==dict.fromkeys(_NW144_SUCCESSOR_PATHS,"M") and
         _nw144_stock_diff(sdk,_NW144_R4,_NW144_BEFORE)==dict.fromkeys(_NW144_SUCCESSOR_PATHS,"M") and
         _nw144_stock_diff(sdk,_NW144_R3,_NW144_R4)==dict.fromkeys(_NW144_SUCCESSOR_PATHS,"M"),
         "unexpected stock proof successor changed paths")
    need(rs.git(sdk,"rev-list","--parents","-n","1",_NW144_STAGE1).decode("ascii").split()
         ==[_NW144_STAGE1,_NW144_STAGE1_BASE] and
         rs.git(sdk,"merge-base","--all",_NW144_STAGE1,_NW144_BASE).decode("ascii").split()
         ==[_NW144_STAGE1_BASE],"unexpected stock proof Stage 1 ancestry")
    stage1=dict.fromkeys(_NW144_STAGE1_PATHS,"A")
    need(_nw144_stock_diff(sdk,_NW144_STAGE1_BASE,_NW144_STAGE1)==stage1 and
         not _nw144_stock_diff(sdk,_NW144_STAGE1_BASE,_NW144_BASE,_NW144_STAGE1_PATHS),
         "stock proof Stage 1 files are not disjoint additions")
    transition=dict.fromkeys(_NW144_TRANSITION,"A")
    transition[_NW144_CALLER]="M"
    expected={**stage1,**transition}
    # With checked disjoint Stage 1 additions, current base plus the exact
    # Stage 1 blobs is the clean merge tree without changing the object store.
    need(_nw144_stock_diff(sdk,_NW144_BASE,source)==expected and
         _nw144_stock_diff(root,_NW144_BASE,merge)==expected,
         "unexpected stock proof changed paths")
    for name in sorted(_NW144_STAGE1_PATHS):
        proof=_nw144_stock_blob(sdk,_NW144_STAGE1,name)
        need(proof==_nw144_stock_blob(sdk,_NW144_R3,name)==_nw144_stock_blob(sdk,_NW144_R4,name)
             ==_nw144_stock_blob(sdk,_NW144_BEFORE,name)
             ==_nw144_stock_blob(sdk,source,name)
             ==_nw144_stock_blob(root,merge,name),
             "stock diagnostic Stage 1 Git blob changed")
    data={}
    for name in sorted(_NW144_TRANSITION):
        proof=_nw144_stock_blob(sdk,source,name)
        need(proof==_nw144_stock_blob(root,merge,name),
             "stock diagnostic Git blob differs in tested merge")
        if name==_NW144_SELECTOR:
            need(proof==_nw144_stock_blob(sdk,_NW144_BEFORE,name)==_nw144_stock_blob(sdk,_NW144_R4,name)
                 ==_nw144_stock_blob(sdk,_NW144_R3,name),
                 "stock selector source changed")
        data[name]=proof[1]
    # The existing caller, unlike the optional sources, is already executing
    # from the runner worktree. Accept only the literal canonical LF blob or
    # its exact Git-for-Windows CRLF checkout (not arbitrary normalization).
    expected=root/_NW144_CALLER
    b=data[_NW144_CALLER]
    crlf=b.replace(b"\n",b"\r\n")
    need(executed_caller.absolute()==expected and expected.is_file()
         and not expected.is_symlink() and expected.resolve()==expected
         and expected.stat().st_size in (len(b),len(crlf))
         and expected.read_bytes() in (b,crlf),
         "executed stock diagnostic caller differs from its Git blob")
    return data


def _nw144_shipping_recipe(root,sdk,ident,helper):
    path=helper.RECIPE["path"]
    try:
        main=_nw144_stock_blob(root,_NW144_BASE,path)
        source=_nw144_stock_blob(sdk,ident["source"],path)
        tested=_nw144_stock_blob(root,ident["qualified_merge"],path)
    except (ValueError,OSError,subprocess.SubprocessError) as e:
        raise helper.Failure("toolchain/recipe","source") from e
    oid,raw=source
    if not (source==main==tested and oid==helper.RECIPE["blob"] and len(raw)==helper.RECIPE["bytes"]
            and helper.sha(raw)==helper.RECIPE["sha256"]):
        raise helper.Failure("toolchain/recipe","source")
    return raw


def _nw144_existing_inputs(root,ident,output,cfg,bound,targets,verification,helper):
    # No semantic-digest cache lookup or optional executable is involved.
    import joint_material_native as joint
    def verify_step(code, fn, *args, **kwargs):
        try:
            return fn(*args,**kwargs)
        except helper.Failure:
            raise
        except (ValueError,OSError,RuntimeError,zipfile.BadZipFile) as e:
            raise helper.Failure("reader",code) from e
    stock,joint_slug=helper.FIXTURE,rs.JOINT_FIXTURE
    need(type(bound) is dict and all(slug in bound for slug in (stock,joint_slug)),
         "missing ordinary graph binding")
    for slug in (stock,joint_slug):
        _stock_bound_film(slug,targets[slug],bound[slug])
    verify_step("source_closure",joint.require_trusted_helper,root,ident["source"])
    snapshot=verification/"joint.zip"
    verification.mkdir()
    original={slug:output/(slug+"-fhd.zip") for slug in (stock,joint_slug)}
    original["joint-proof"]=output/joint.PROOF_FILE
    for p in original.values():
        helper.regular(p,32<<20,"reader","archive")
    hashes={slug:filehash(p) for slug,p in original.items()}
    for slug in (stock,joint_slug):
        with zipfile.ZipFile(original[slug]) as z:
            need(len(z.infolist())<=128 and
                 all(0<i.file_size<=16<<20 for i in z.infolist()) and
                 sum(i.file_size for i in z.infolist())<=32<<20,
                 "unbounded ordinary sample used by optional reader")
    sj=verification/"joint-ordinary"
    sj.mkdir()
    verified=verify_step("ordinary_binding",verify_one,root,joint_slug,targets[joint_slug],ident,
                         original[joint_slug],sj,cfg,bound_graph=bound[joint_slug])
    image,fields,joint_sha=verified
    frozen,raw,anchor=verify_step("ordinary_binding",joint.ordinary_identity,joint_sha,image,fields)
    st=verification/"stock-ordinary"
    st.mkdir()
    _,stock_fields,_=verify_step("ordinary_binding",verify_one,root,stock,targets[stock],ident,
                                 original[stock],st,cfg,bound_graph=bound[stock])
    stock_raw,stock_inputs=helper.stock_archive(original[stock])
    need(stock_fields["package_sha256"]==stock_inputs["package"]
         and stock_fields["executable_sha256"]==stock_inputs["sample_exe"],
         "different ordinary stock package")
    exact=original["joint-proof"].read_bytes()
    need(hashlib.sha256(exact).hexdigest()==hashes["joint-proof"],"changed joint proof archive")
    write_new(snapshot,exact)
    verify_work=verification/"verify-native"
    verify_work.mkdir()
    verify_step("joint_verification",joint.verify,root,ident,cfg,snapshot,frozen,raw,anchor,verify_work)
    body,files=verify_step("archive",joint.read_proof,snapshot)
    with zipfile.ZipFile(snapshot) as z:
        receipt_bytes=z.read(joint.RECEIPT)
    reader=files[joint.READER]
    need(snapshot.read_bytes()==exact and hashes=={k:filehash(p) for k,p in original.items()},
         "changed ordinary input while verifying reuse")
    reuse={"joint_zip":hashes["joint-proof"],"joint_ordinary_zip":joint_sha,
           "joint_receipt":hashlib.sha256(receipt_bytes).hexdigest(),
           "source_closure":body["reader"]["source_closure"],
           "reader_bytes":len(reader),"reader_sha":hashlib.sha256(reader).hexdigest()}
    return stock_raw,stock_inputs,reader,reuse

def _nw144_stock_probe(plan,ident,root,sdk,output,work,dxc,cfg,bound):
    # Protected optional scratch is independent from ordinary worktree cleanup.
    selected=False
    custody=None
    private=None
    try:
        if type(plan) is not dict or plan.get("event")!="pull_request":
            return
        selected=_nw144_stock_selected(plan,ident,runner_event())
        if not selected:
            return
        from types import ModuleType
        import shutil
        inputs=_nw144_stock_source(root,sdk,ident,Path(__file__))
        private=Path(tempfile.mkdtemp(prefix="nw144-stock-r6-")).resolve()
        need(not private.is_relative_to(work) and not private.is_relative_to(root),
             "unexpected diagnostic scratch parent")
        helper_file=private/Path(_NW144_HELPER).name
        selector_file=private/Path(_NW144_SELECTOR).name
        write_new(helper_file,inputs[_NW144_HELPER])
        write_new(selector_file,inputs[_NW144_SELECTOR])
        checked=helper_file.read_bytes()
        need(checked==inputs[_NW144_HELPER] and
             selector_file.read_bytes()==inputs[_NW144_SELECTOR],"stock diagnostic materialization differs")
        helper=ModuleType("nw144_stock_warp")
        helper.__file__=str(helper_file)
        exec(compile(checked,helper.__file__,"exec"),helper.__dict__)
        # Once the typed helper is authenticated, preserve bounded failures
        # rather than making ordinary build success stand for feasibility.
        def prepare():
            proof=_nw144_existing_inputs(root,ident,output,cfg,bound,plan["release_samples"],
                                          private/"parent-verification",helper)
            shutil.rmtree(private/"parent-verification")
            return proof
        hashes={k:helper.sha(inputs[k]) for k in (_NW144_CALLER,_NW144_HELPER,_NW144_SELECTOR)}
        custody=helper.Containment(private)
        result=helper.produce(ident,private,selector_file,custody,prepare,
                              lambda lease:helper.selector_tools(work/"shared-pinned-ninja",sdk,dxc,lease,
                                  _nw144_shipping_recipe(root,sdk,ident,helper)),
                              hashes)
        line=helper.wire(result)
        need(type(line) is bytes and 0<len(line)<=12288 and b"\n" not in line and b"\r" not in line,
             "invalid stock diagnostic receipt")
        if not custody.unsafe:
            shutil.rmtree(private)
            private=None
        else:
            need(result.get("outcome")=="blocked","unretired proof cannot be positive")
        print(helper.PREFIX+line.decode("ascii"),flush=True)
    except Exception:
        if selected:
            try:
                if private is not None and (custody is None or not custody.unsafe):
                    import shutil
                    shutil.rmtree(private)
            except OSError:
                pass
            try:
                print("NW144_STOCK_R6_PROBE_COLLECTION_UNAVAILABLE",flush=True)
            except OSError:
                pass

def run(command,plan,root,output,dxc=None,*,layered_native=False):
    need(type(layered_native) is bool,"layered native request must be boolean")
    need(not layered_native or command in ("build","verify"),
         "layered native qualification requires build or verify")
    need(not output.is_symlink(),"linked release output")
    ident=identity(plan,root); targets=plan["release_samples"]; rev=ident["source"]
    need(not layered_native or rs.POSTLIGHT_FIXTURE in targets,
         "layered native qualification requires the selected layered-solid-material fixture")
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
                bound={}
                for slug,target in sorted(targets.items()):
                    result=package_one(root,sdk,slug,target,ident,output,work,dxc)
                    if result is not None:
                        bound[slug]=result
                if rs.JOINT_FIXTURE in targets:
                    import joint_material_native as joint
                    slug=rs.JOINT_FIXTURE
                    archive=output/(slug+"-fhd.zip")
                    joint.produce(root,sdk,ident,cfg,output,work,
                                  lambda p,shipping:freeze_joint(root,targets[slug],ident,archive,p,cfg,sdk=shipping),
                                  dxc=dxc)
                reader_cache={}
                for slug in (rs.BUNT_FIXTURE,"theta"):
                    if slug in targets:
                        import bunt_film_native as bunt
                        archive=output/(slug+"-fhd.zip")
                        bunt.produce(root,sdk,ident,cfg,output,work,
                                     lambda p,shipping:freeze_bunt(root,targets[slug],ident,archive,p,cfg,sdk=shipping,slug=slug),
                                     dxc=dxc,slug=slug,reader_cache=reader_cache)
                if layered_native:
                    import layered_material_native as layered
                    slug=rs.POSTLIGHT_FIXTURE
                    archive=output/(slug+"-fhd.zip")
                    def freeze_layered(p):
                        p.mkdir()
                        return verify_one(root,slug,targets[slug],ident,archive,p,cfg)
                    layered.produce(root,sdk,ident,cfg,output,work,archive,freeze_layered,dxc=dxc)
                _nw144_stock_probe(plan,ident,root,sdk,output,work,dxc,cfg,bound)
            finally:
                if sdk!=root:rs.git(root,"worktree","remove","--force",str(sdk))
    if command in ("build","verify"):
        inventory={slug+"-fhd.zip" for slug in targets}
        if command=="verify":inventory.add("ci-payload.json")
        if rs.JOINT_FIXTURE in targets:
            # An intact outer artifact with a missing or failed joint proof
            # must still complete ordinary verification before failing joint.
            proof_name=rs.JOINT_FIXTURE+"-native.zip"
            if (output/proof_name).exists():inventory.add(proof_name)
        for slug in (rs.BUNT_FIXTURE,"theta"):
            if slug in targets:
                import bunt_film_native as bunt
                proof_name=bunt.proof_for(slug).archive
                if (output/proof_name).exists():inventory.add(proof_name)
        if layered_native:
            import layered_material_native as layered
            # A typed diagnostic no-go is distinct from ordinary release
            # verification; even a missing envelope is checked after peers.
            if (output/layered.PROOF_FILE).exists():inventory.add(layered.PROOF_FILE)
        need(output.is_dir() and {p.name for p in output.iterdir()}==inventory and
             all(p.is_file() and not p.is_symlink() for p in output.iterdir()),"wrong selected sample artifact inventory")
        from contextlib import nullcontext
        if command=="verify":
            from solid_surface_shader_verify import SolidSurfaceReplay
            check_shaders=SolidSurfaceReplay()
        else:
            check_shaders=nullcontext(None)
        joint_input=layered_input=None
        raster_inputs={}
        with check_shaders as replay:
            for slug,target in sorted(targets.items()):
                with tempfile.TemporaryDirectory(prefix="nw32-verify-") as temp:
                    archive=output/(slug+"-fhd.zip")
                    verified=verify_one(root,slug,target,ident,archive,Path(temp),cfg,replay=replay)
                    if slug==rs.JOINT_FIXTURE and command=="verify":
                        joint_input=(archive,verified)
                    if slug in (rs.BUNT_FIXTURE,"theta") and command=="verify":
                        raster_inputs[slug]=(archive,verified)
                    if layered_native and slug==rs.POSTLIGHT_FIXTURE and command=="verify":
                        layered_input=verified
            # A malformed or unqualified new proof cannot suppress the
            # existing mandatory joint verdict after ordinary ZIP verification.
            if joint_input is not None:
                import joint_material_native as joint
                print("All ordinary selected sample ZIPs independently verified; checking separate joint proof.",flush=True)
                with tempfile.TemporaryDirectory(prefix="nw32-joint-verify-") as temp:
                    p=Path(temp)
                    archive,verified=joint_input
                    frozen,raw,anchor=freeze_joint(root,targets[rs.JOINT_FIXTURE],ident,archive,p,cfg,verified=verified)
                    result=joint.verify(root,ident,cfg,output/joint.PROOF_FILE,frozen,raw,anchor,p)
                    print("Joint Windows headless RGBA:",json.dumps(result,sort_keys=True),flush=True)
            for slug,(archive,verified) in raster_inputs.items():
                import bunt_film_native as bunt
                print("All ordinary sample ZIPs verified; checking separate native proof for "+slug,flush=True)
                with tempfile.TemporaryDirectory(prefix="nw-raster-verify-") as temp:
                    p=Path(temp)
                    frozen,raw=freeze_bunt(root,targets[slug],ident,archive,p,cfg,verified=verified,slug=slug)
                    result=bunt.verify(root,ident,cfg,output/bunt.proof_for(slug).archive,frozen,raw,p/"editable",p,replay,slug)
                    print(slug+" Windows direct/linked RGBA:",json.dumps(result,sort_keys=True),flush=True)
            if layered_input is not None:
                slug=rs.POSTLIGHT_FIXTURE
                print("All ordinary selected sample ZIPs independently verified; checking separate layered proof.",flush=True)
                with tempfile.TemporaryDirectory(prefix="nw32-layered-verify-") as temp:
                    p=Path(temp)
                    stage_sources(root,targets[slug],p/"editable")
                    result=layered.verify(root,ident,cfg,output/layered.PROOF_FILE,layered_input,
                                          p/"editable"/(slug+".nwgraph"),p,replay)
                    print("Layered Windows Common readback:",json.dumps(result,sort_keys=True),flush=True)
            if replay is not None and replay.compile_count:
                print("Patterned primary verifier:",json.dumps(replay.metrics(),sort_keys=True),flush=True)
    else:
        if "theta" in targets:
            import theta_film_native as theta
            theta.trust(root,ident["source"])
        if rs.JOINT_FIXTURE in targets:
            import joint_material_native as joint
            joint.require_trusted_helper(root,ident["source"])
        if rs.BUNT_FIXTURE in targets:
            import bunt_film_native as bunt
            bunt.require_trusted_helper(root,ident["source"])
        if rs.POSTLIGHT_FIXTURE in targets:
            import layered_material_native as layered
            layered.trust(root,ident["source"])
        for slug,target in sorted(targets.items()):
            with tempfile.TemporaryDirectory(prefix="nw32-preflight-") as temp:
                p=Path(temp)/"editable";stage_sources(root,target,p);preflight_sources(p,slug,target)
    if rs.POSTLIGHT_FIXTURE in targets and not layered_native:
        print("Layered native qualification not requested; no native claim.",flush=True)
    label="editable graph/score closure only; no native execution" if command=="preflight" else HOST
    print("Release sample "+command+": "+", ".join(sorted(targets))+"; "+label)
def main():
    if len(sys.argv)>1 and sys.argv[1]=="_pattern-program":
        probe=argparse.ArgumentParser(description="Internal independent exact shipping-source lowering")
        probe.add_argument("--source",type=Path,required=True)
        probe.add_argument("--image",type=Path,required=True)
        probe.add_argument("--receiver-control",action="store_true")
        args=probe.parse_args(sys.argv[2:])
        print(json.dumps(pattern_program(args.source,args.image.read_bytes(),receiver_control=args.receiver_control),
                         separators=(",",":")))
        return
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("command",choices=["preflight","build","verify"])
    parser.add_argument("--out",type=Path,required=True);parser.add_argument("--dxc",type=Path)
    parser.add_argument("--layered-native",action="store_true",
                        help="explicitly request the selected layered-material native qualification (build/verify only)")
    args=parser.parse_args();plan=rs.load(os.environ["PLAN"]);check(plan)
    run(args.command,plan,ROOT,args.out.resolve(),args.dxc,layered_native=args.layered_native)
if __name__=="__main__":main()
