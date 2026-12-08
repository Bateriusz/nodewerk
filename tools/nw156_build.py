"""One-shot diagnostic artifact build; never starts a native renderer."""
from __future__ import annotations
import hashlib, json, os, shutil, subprocess, sys
from pathlib import Path
from dataclasses import replace
import nw03_compiler as compiler
import nw05_export
import nw13_film
import nw13_history
import nw13_production as production
import nw13_artifact_measure as measure
import nw13_evidence as evidence
import nw156_instrument as instrument
import nwp_package as nwp

ROOT=Path(__file__).resolve().parents[1]
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def git(*args):return subprocess.check_output(["git",*args],cwd=ROOT,text=True).strip()
def main():
    os.chdir(ROOT)
    revision=git("rev-parse","HEAD")
    out=ROOT/"build/nw156-bundle";work=ROOT/"build/nw156-work"
    out.mkdir(parents=True,exist_ok=False);work.mkdir(parents=True,exist_ok=False)
    template=ROOT/"build/nw07-release/staging/procedural_image_player/nw_procedural_image_player.exe"
    dxc=Path(shutil.which("dxc.exe") or "").resolve()
    if not template.is_file() or not dxc.is_file():raise RuntimeError("Missing pinned template/DXC")
    doc=json.loads((ROOT/"fixtures/nw13/hotel_corridor.production.json").read_text())
    graph=ROOT/doc["graph"]
    parsed,_=production.film_graph(ROOT,doc)
    audio=production.playback_song(ROOT,doc,graph=parsed)
    root=compiler._reachable_shader_roots(parsed)[0]
    data,dispatch,_=nw13_film.admit_film(parsed,root)
    _,_,_,scene,settings,_=data
    if dispatch.profile!="verification-v1" or dispatch.extent!=(48,27) or tuple(dispatch.thread_group)!=(8,8,1) or len(scene.objects)!=17 or len(scene.lights)!=2:
        raise ValueError("NW156 diagnostic fixture changed")
    spec=nw13_history.read_feedback(parsed)
    timing,_=nw13_film.film_timing(scene,settings)
    # This is an offline build selection, not a claimed queried capability.
    matrix=evidence.optional_lowering_matrix()["dxr_inline_ray_query"]
    selection={k:matrix[k] for k in ("profile_id","requirements_digest","lowering","shader_model","fallback_artifact_id")}
    selection.update(feature="dxr_inline_ray_query",capabilities={"status":"not-queried-build-only"})
    timeline, onsets = nw13_film.film_timing(scene, settings)
    qualification_ticks = sorted({*doc["fixed_ticks"], *(event["presentation_tick"] for event in timeline.events
                                  if event["kind"] in {"cut", "freeze", "reverse", "resume"}), *onsets})
    if not 1 <= len(qualification_ticks) <= 32 or 148800 not in qualification_ticks:
        raise ValueError("NW156 invalid native proof tick set")
    manifests={}
    for role in ("common","dxr-a","dxr-b","trace"):
        print("NW156_BUILD",role,flush=True)
        private=work/role; private.mkdir()
        payload=private/"ray"
        extra={}
        if role!="common":
            original=compiler.compile_generated_shader
            def compile_sample(shader, path, *args, **kwargs):
                if role=="trace":
                    changed=instrument.sample(shader.hlsl)
                    (payload/"nw156_sample.hlsl").write_text(changed,encoding="utf-8",newline="\n")
                    shader=replace(shader,hlsl=changed)
                return original(shader,path,*args,**kwargs)
            compiler.compile_generated_shader=compile_sample
            try:
                info=nw13_film.compile_inline_ray_payload(parsed,payload,dxc)
            finally:compiler.compile_generated_shader=original
            if role=="trace":
                fb=instrument.feedback(nw13_history.emit_composite(spec,scene,timing,*dispatch.extent))
                (payload/"nw156_feedback.hlsl").write_text(fb,encoding="utf-8",newline="\n")
                gen=compiler.GeneratedShader(specialization_id="nw156.feedback",entry_point="FilmFeedback",
                    target="cs_6_0",family=compiler.PASS_FAMILY,hlsl=fb,source_map=(),root_expression="",
                    root_node_ids=(spec.node_id,),thread_group=dispatch.thread_group)
                original(gen,payload/"nw156_feedback.dxil",dxc_executable=str(dxc))
                fb_bytes=(payload/"nw156_feedback.dxil").read_bytes()
                header=payload/"nw13_inline_ray_payload.h"
                with header.open("a",encoding="utf-8",newline="\n") as f:
                    f.write("\n#define NW156_TRACE 1\ninline constexpr unsigned char kNw156FeedbackDxil[]={\n")
                    for i in range(0,len(fb_bytes),24):f.write(",".join(f"0x{x:02x}" for x in fb_bytes[i:i+24])+",\n")
                    f.write("};\n")
                info["payload_sha256"]="sha256:"+sha(header)
                info["diagnostic_feedback_sha256"]="sha256:"+sha(payload/"nw156_feedback.dxil")
            extra={"film_optional_provenance":{**selection,**info,"revision":revision,
                   "command_abi_profile":nwp.COMMON_PROFILE_ID,"runtime_dependencies":["d3d12","dxgi"]}}
        result=nw05_export.export_graph(graph,private/"export",
            settings=nw05_export.ExportSettings(byte_ceiling=None,memory_budget=measure.film_memory_budget(graph),
                player_template=str(template),specialized_build_root=str(private/"native"),
                film_inline_ray_payload_dir=str(payload) if role!="common" else ""),
            dxc_executable=str(dxc),cache_dir=str(private/"cache"),audio_song_payload=audio,**extra)
        art=result.artifacts[nwp.COMMON_PROFILE_ID]
        target=out/role;target.mkdir()
        (target/"player.exe").write_bytes(art.executable_bytes)
        (target/"common.nwp").write_bytes(art.package_bytes)
        (target/"manifest.json").write_bytes(nw05_export.optimizer.manifest_bytes(art.manifest))
        if role!="common":
            for f in payload.iterdir():
                if f.is_file() and f.suffix in (".dxil",".hlsl",".h"):shutil.copy2(f,target/f.name)
        manifests[role]={"exe":sha(target/"player.exe"),"nwp":sha(target/"common.nwp"),
                        "manifest":sha(target/"manifest.json")}
    if len({v["nwp"] for v in manifests.values()})!=1:raise RuntimeError("Stock/diagnostic package bytes diverged")
    for name in ("collect.py","run.ps1","README.md"):shutil.copy2(ROOT/"tools/nw156"/name,out/name)
    info={"format":"nw156-diagnostic-bundle-v1","status":"BUILT_NOT_EXECUTED","revision":revision,
          "tree":git("rev-parse","HEAD^{tree}"),"run":os.environ.get("GITHUB_RUN_ID"),
          "attempt":os.environ.get("GITHUB_RUN_ATTEMPT"),"graph_sha256":sha(graph),
          "dxc_sha256":sha(dxc),"roles":manifests,
          "qualification_ticks":qualification_ticks,
          "files":{f.relative_to(out).as_posix():sha(f) for f in sorted(out.rglob("*")) if f.is_file()}}
    (out/"bundle.json").write_text(json.dumps(info,indent=2)+"\n",encoding="utf-8")
    print("NW156_BUILD_COMPLETE",json.dumps(info["roles"]),flush=True)
if __name__=="__main__":main()
