"""Reproducible host-side growth experiment, not a frame-time qualification."""
from pathlib import Path
import argparse,hashlib,json,subprocess,time
import film_readback,nw13_film,nw03_compiler,nw05_export,nwp_package
from nw08_editor import emit_graph_text

def measure(out,dxc):
    out.mkdir(parents=True,exist_ok=True);rows=[]
    for count in (70,256,1024):
        directory=out/str(count);directory.mkdir()
        graph=directory/"scale.nwgraph";graph.write_text(film_readback.make_graph(128,72),encoding="utf-8")
        d=nw03_compiler.load_graph(graph);r=nw03_compiler._reachable_shader_roots(d)[0]
        doc=json.loads(r.params["scene"][0]);doc["bounds"]={"minimum":[-10000,-10000,-10000],"maximum":[10000,10000,10000]}
        # Same camera, visible controls, quality, score-free/History-free draw;
        # only add distant spatial cohorts, reusing existing field/material.
        for i in range(count-len(doc["objects"])):
            doc["objects"].append({"id":f"distant_{i}","geometry":"orb","material":"night",
               "transform":{"position":[250+i%31*260,200+i//31*260,-180]}})
        r.params["scene"]=[json.dumps(doc,separators=(",",":"))];graph.write_text(emit_graph_text(d),encoding="utf-8")
        d=nw03_compiler.load_graph(graph);r=nw03_compiler._reachable_shader_roots(d)[0]
        t=time.perf_counter();data,dispatch,usage=nw13_film.admit_film(d,r);pre=time.perf_counter()-t
        # The Linux compiler from the official release reports its native build
        # string (not the pinned Windows DLL identity). Do not fake that identity
        # to obtain a shipping package. Record offline codegen/compile instead.
        shader=directory/"scene.hlsl";shader.write_text(nw13_film.emit(d,r,entry_point="Main"))
        t=time.perf_counter();dxil=directory/"scene.dxil";subprocess.run([str(dxc),"-T","cs_6_0","-E","Main","-O2",str(shader),"-Fo",str(dxil)],check=True)
        code_s=time.perf_counter()-t
        stage_dxil={}
        for entry in ("FilmPrepare","FilmRefit"):
            out_stage=directory/(entry+".dxil")
            t=time.perf_counter()
            subprocess.run([str(dxc),"-T","cs_6_0","-E",entry,"-O2",str(shader),"-Fo",str(out_stage)],check=True)
            stage_dxil[entry]={"bytes":out_stage.stat().st_size,"compile_s":time.perf_counter()-t,
                               "sha256":hashlib.sha256(out_stage.read_bytes()).hexdigest()}
        import os
        package={}
        if os.name=="nt":
            t=time.perf_counter();result=nw05_export.export_graph(graph,directory/"export",dxc_executable=str(dxc),
                                         settings=nw05_export.ExportSettings(byte_ceiling=None))
            a=result.artifacts[nwp_package.COMMON_PROFILE_ID];package={"package_B":len(a.package_bytes),
                   "package_sha256":hashlib.sha256(a.package_bytes).hexdigest(),"export_s":time.perf_counter()-t}
        t=time.perf_counter();oracle=nw13_film.FrameOracle(d,r);rgb={k:oracle.render_crop(800,(x,y,x+1,y+1)) for k,(x,y) in film_readback.controls(128,72).items()};cpu=time.perf_counter()-t
        rows.append({"instances":count,"scene_B":usage["scene_table_bytes"],"preflight_s":pre,"dxc_s":code_s,
            "dxil_B":dxil.stat().st_size,"dxil_sha256":hashlib.sha256(dxil.read_bytes()).hexdigest(),**package,
            "unique_march_fields":len(nw13_film._field_ids(data[3])),
            "auxiliary_dxil":stage_dxil,"prepared_scene_B":usage["prepared_scene_bytes"],
            "refit_branch_visits":usage["max_bvh_refit_branch_visits"],
            "ray_nodes_bound":usage["ray_bvh_tests"],"live_field_weight":usage["live_field_weight"],"actual_reference_pixels":rgb,
            "cpu_oracle_with_setup_s":cpu})
        print(json.dumps(rows[-1]),flush=True)
    return rows
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--out",type=Path,required=True);p.add_argument("--dxc",type=Path,required=True);a=p.parse_args()
    (a.out/"host-measurements.json").write_text(json.dumps(measure(a.out,a.dxc),indent=2)+"\n")
