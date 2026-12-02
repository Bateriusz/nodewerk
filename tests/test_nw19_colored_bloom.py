"""Half-resolution optional post tests, independent of fixture ordering."""
from copy import deepcopy
from dataclasses import replace
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tools"))
import film_bloom as bloom
import nw03_compiler as compiler
import nw13_film as film
import nwp_package as nwp
import nw05_export as export
import nw05_optimizer as optimizer
from nw15.model import World,box,camera


def _control():
    world=World("Independent half-resolution post",3)
    mat=world.material("panel",(0,0,0),specular=0,emission=(.25,.5,.75))
    world.add("opaque",mat,box(1,.8,1))
    for i,name in enumerate(("before","selected","after")):
        world.shots.append(camera(name,i,i+1,(0,0,-5),(0,0,0)))
    geometry,scene=world.documents()
    row={"shot":"selected","transfer":"direct-linear"}
    production={
        "transport_script":{"freeze_at":24000,"resume_at":100000},
        "rendering":{"width":49,"height":27,"work_profile":"production-v1",
            "samples":1,"max_steps":80,"max_distance":16,"shadows":False,
            "reflection_bounces":0,"epsilon":.002,"miss_radiance":[0.,0.,0.],
            "environment":{"sky_radiance":[0,0,0],"ambient_floor":0}},
        "effects":{"tonemap":{"operator":"reinhard","exposure":1.5,"gamma":1.5},
            "bloom":{"threshold":.02,"intensity":.7,"radius":1},
            "scene_fade":{"start_tick":48000,"end_tick":96000},
            "shot_atmosphere":[row]},
    }
    return geometry,scene,production,row


def _graph(doc,source_name="post.nwgraph"):
    text=film.import_graph(*doc[:3],source_name=source_name)
    graph,issues=compiler.parse_graph_text(text,source_name=source_name)
    assert graph and not issues
    return graph,graph.nodes["film"],text


def _active(doc):
    doc[-1][bloom.OPTION]={"highlight":[.125,.25,.125],"tint":[0.,1.,.5],"gain":.375}
    return doc


def _sample(graph,root,t,crop):
    return film.FrameOracle(graph,root).sample(t,crop)[:2]


def test_colored_bloom_uniform_scene_input_and_odd_crop_partition():
    size=(21,9)
    layout=bloom.Layout(*size)
    extent=(0,0,*size)
    row=bloom.parse({"highlight":[.125,.25,.125],"tint":[0.,1.,.5],"gain":.375})
    count=math.prod(size)
    image=[.25,.5,.75,1.]*count
    out,depth=bloom.compose(layout,row,image,[3.]*count,extent,extent)
    # Highlight energy=1 ⇒ q8 85, fixed tent gain2 ⇒ 170, hence
    # additive intensity (170 / 255)*.375=.25. Red remains untouched.
    assert out==[.25,.75,.875,1.]*count and depth==[3.]*count
    # Zero tint must not round an unchanged CPU channel merely because
    # another channel had genuine bloom. Likewise on zero mask input.
    non_dyadic=.123456789
    bright=[non_dyadic,.8,.8,1.]*count
    dark=[non_dyadic,.1,.1,1.]*count
    p,_=bloom.compose(layout,row,bright,[3.]*count,extent,extent)
    q,_=bloom.compose(layout,row,dark,[3.]*count,extent,extent)
    assert p[0::4]==bright[0::4] and p[1]>.8
    assert q==dark
    assert layout.half==(11,5)
    assert layout.allocation_bytes%16==0
    assert layout.image_bytes+2*layout.plane_bytes<=layout.allocation_bytes<layout.image_bytes+2*layout.plane_bytes+16

    for j in range(count):
        image[4*j:4*j+3]=[(j%9)/8,(j%5)/4,(j%23)/22]
    image[-1]=-1
    image[4]=float("inf")
    full,z=bloom.compose(layout,row,image,[3.]*count,extent,extent)
    assert full[4]==float("inf") and full[7]==-1
    assert full[-1]==z[-1]==-1
    assert 0<sum(a<0 for a in full[3::4])<count
    for rect in ((0,0,4,3),(4,2,11,8),(10,4,21,9),(20,8,21,9)):
        base,_=bloom.crop_plan(layout,rect)
        def flatten(r,components):
            return [components*y*size[0]+components*x+i for y in range(r[1],r[3])
                    for x in range(r[0],r[2]) for i in range(components)]
        sliced=[image[j] for j in flatten(base,4)]
        got,depth=bloom.compose(layout,row,sliced,[3.]*math.prod((base[2]-base[0],base[3]-base[1])),base,rect)
        assert got==[full[j] for j in flatten(rect,4)]
        assert depth==[z[j] for j in flatten(rect,1)]


def test_colored_bloom_not_a_widened_trace_and_preserves_cut_and_fade():
    controls=_control()
    source=deepcopy(controls)
    g,r,_=_graph(_active(controls))
    a,b,_=_graph(source)
    plain,post=film.FrameOracle(a,b),film.FrameOracle(g,r)
    for t in (0,47999,96000,143999,144000):
        assert plain.sample(t,(23,10,26,15))==post.sample(t,(23,10,26,15))
    # No new rays, geometry, particles or topology. Output pixel red,
    # primary depth and validity stay unchanged; fade happens AFTER post.
    t=72000
    assert post.timing.at(t)["action_tick"]==24000
    empty,ed=_sample(a,b,t,(24,13,25,14))
    color,d=_sample(g,r,t,(24,13,25,14))
    assert color[0]==empty[0] and color[1]>empty[1] and color[2]>empty[2]
    assert color[3]==empty[3]==1 and d==ed
    not_faded,_=_sample(g,r,48000,(24,13,25,14))
    assert color==[v*.5 for v in not_faded[:3]]+[1.]
    data,shape,proof=film.admit_film(g,r)
    p=film.admit_film(a,b)[2]
    layout=bloom.Layout(*shape.extent)
    assert proof["scene_samples_per_pass"]==p["scene_samples_per_pass"]
    assert proof["group_shared_bytes"]==p["group_shared_bytes"]
    assert proof["prepared_scene_bytes"]==p["prepared_scene_bytes"]
    assert proof["work_limit"]==p["work_limit"]
    assert proof["work_units"]==p["work_units"]+proof["colored_bloom_work_per_pixel"]
    assert proof["colored_bloom_output_bytes"]==layout.allocation_bytes
    assert proof["colored_bloom_dispatch_groups"][0]==[4,2,1]
    assert proof["colored_bloom_dispatch_groups"][-1]==[7,4,1]
    assert proof["colored_bloom_scratch_bytes"]==layout.extra_bytes
    assert proof["shot_atmosphere_constant_bytes"]==p["shot_atmosphere_constant_bytes"]==48
    source,_=compiler.lower_to_fused_hlsl(g)
    assert "if(filmBloomConfig(t).active==0u)" in source[0].hlsl
    compose=film.emit_bloom_stage(data[3],layout,bloom.STAGES[-1])
    assert compose.index("sum=value.xyz+added")<compose.index("if(t>48000u)color*=")<compose.index("outputImage.Store4")


def test_colored_bloom_rejects_bad_inputs_and_unpaid_resource_claims():
    for key,value in (("tint",[-1,0,1]),("highlight",[0,.4]),("gain",0),("gain",17),("gain",True)):
        doc=_active(_control())
        doc[-1][bloom.OPTION][key]=value
        g,r,_=_graph(doc)
        with pytest.raises(ValueError,match="colored_bloom"):
            film.admit_film(g,r)
    doc=_active(_control())
    doc[-1]["transfer"]="inherit"
    doc[-1]["fog"]={"near":2,"span":3,"density":.5,"color":[1.,1.,1.]}
    with pytest.raises(ValueError,match="requires direct-linear"):
        film.admit_film(*_graph(doc)[:2])
    for profile in ("verification-v1","inspection-v1"):
        doc=_active(_control());doc[2]["rendering"]["work_profile"]=profile
        with pytest.raises(ValueError,match="production-v1"):
            film.admit_film(*_graph(doc)[:2])
    doc=_active(_control())
    g,r,_=_graph(doc)
    proof=film.admit_film(g,r)[2]
    rejects=(
        ("max_surface_bytes",proof["colored_bloom_output_bytes"]-1,"colored-bloom RGBA32F"),
        ("max_pixel_iterations",proof["work_units"]-1,"worst pixel traversal"),
        ("max_scene_bytes",proof["scene_table_bytes"]+48+proof["colored_bloom_constant_bytes"]-1,
         "immutable scene table and analytic constants"),
    )
    for key,n,message in rejects:
        mutant=deepcopy(doc)
        mutant[2]["rendering"]["resource_budget"]={key:n}
        with pytest.raises(ValueError,match=message):
            film.admit_film(*_graph(mutant)[:2])


def _dump_run(cmd,**kwargs):
    r=subprocess.run(cmd,capture_output=True,encoding="utf-8",timeout=120,**kwargs)
    assert r.returncode==0,r.stdout+r.stderr
    return r


def _contract_mutations(package):
    marker=lambda x:x.name==bloom.LAYOUT_PARAMETER
    yield replace(package,parameters=[r for r in package.parameters if not marker(r)])
    yield replace(package,resources=[replace(r,size_bytes=r.size_bytes-16) if r.resource_id==2 else r for r in package.resources])
    yield replace(package,frame=package.frame[:-2]+package.frame[-1:])
    wrong=list(package.frame)
    wrong[-3]=replace(wrong[-3],operands=(nwp.InstructionOperand("u32",1),*wrong[-3].operands[1:]))
    yield replace(package,frame=wrong)
    swapped=list(package.frame)
    swapped[-3],swapped[-5]=swapped[-5],swapped[-3]
    yield replace(package,frame=swapped)
    no_stage=list(package.shaders); no_stage[-1]=replace(no_stage[-1],entry_point="OrdinaryShader")
    yield replace(package,shaders=no_stage)


def test_colored_bloom_real_compile_and_inline_share_ordered_package_tail(tmp_path):
    dxc=shutil.which("dxc")
    if not dxc:
        return
    graph,root,text=_graph(_active(_control()))
    graph_path=tmp_path/"proof.nwgraph"
    graph_path.write_text(text,encoding="utf-8",newline="\n")
    packed=tmp_path/"normal.nwp"
    cli=ROOT/"tools/nodewerkc.py"
    args=[] if os.name=="nt" else ["--allow-unpinned-dxc"]
    compiled=_dump_run([sys.executable,str(cli),"compile-package",str(graph_path),str(packed),"--dxc",dxc,*args])
    _dump_run([sys.executable,str(cli),"inspect",str(packed),"--allow-dev"])
    package=nwp.decode_package(packed.read_bytes(),allow_dev=True)
    assert tuple(s.entry_point for s in package.shaders[-len(bloom.STAGES):])==bloom.STAGES
    layout=bloom.Layout(49,27)
    assert package.resources[1].size_bytes==layout.allocation_bytes
    assert set(r.resource_id for r in package.resources)=={1,2,6,7}
    for mutant in _contract_mutations(package):
        assert any(e["code"]=="package_film_colored_bloom" for e in nwp.validate_package_model(mutant))
    proof=film.compile_inline_ray_payload(graph,tmp_path/"inline",dxc,allow_unpinned_dxc=os.name!="nt")
    assert proof["bounds_count"]==1
    assert proof["film_workload"]["colored_bloom_output_bytes"]==layout.allocation_bytes
    assert "RWByteAddressBuffer outputImage : register(u0);" in (tmp_path/"inline/film_inline_ray.hlsl").read_text()


    # Exercise the actual NW05 graph-derived assembler over real DXIL
    # artifacts. Release CLI toolchain qualification remains independent.
    rebaked=export._build_graph_derived_package(graph,optimizer.optimize_graph(graph),package,
        json.loads(compiled.stdout)["report"],width=49,height=27,dispatch_groups=(7,4,1))
    rebaked=replace(rebaked,flags=package.flags)
    assert not nwp.validate_package_model(rebaked)
    count=1+2*len(bloom.STAGES)+2
    assert rebaked.frame[-count:]==package.frame[-count:]
    assert rebaked.resources[1].size_bytes==layout.allocation_bytes
    rebaked_path=tmp_path/"nw05.nwp"
    rebaked_path.write_bytes(nwp.encode_package(rebaked))

    # Native package decoder and validator, not a D3D12 execution claim.
    host=next((x for name in ("clang++","g++","c++") if (x:=shutil.which(name))),None)
    if os.name!="nt" and host:
        harness=tmp_path/"bloom_package_check.cpp"
        harness.write_text(r'''#include "nwp_format.h"
#include <algorithm>
#include <cstdio>
#include <fstream>
#include <iterator>
#include <vector>

using nw::package::Package;
using nw::package::Diagnostic;
using nw::package::ValidatePackage;
int main(int argc, char** argv) {
  if(argc!=2) return 2;
  std::ifstream in(argv[1],std::ios::binary);
  std::vector<std::uint8_t> bytes((std::istreambuf_iterator<char>(in)),{});
  std::vector<Diagnostic> errors;
  Package original;
  if(!nw::package::DecodePackage(bytes.data(),bytes.size(),original,errors,true)) {
    for(const auto& d:errors)std::fprintf(stderr,"%s: %s\n",d.code.c_str(),d.message.c_str());
    return 3;
  }
  const auto reject=[&](const Package& p){
    errors.clear();
    return !ValidatePackage(p,errors,true) && std::any_of(errors.begin(),errors.end(),
        [](const auto& d){return d.code=="package_film_colored_bloom";});
  };
  auto tampered=original;
  tampered.frame.erase(tampered.frame.end()-2);
  if(!reject(tampered))return 4;
  tampered=original;
  tampered.frame[tampered.frame.size()-3].operands[0].u32=1;
  if(!reject(tampered))return 5;
  tampered=original;
  tampered.resources[1].size_bytes-=16;
  if(!reject(tampered))return 6;
  tampered=original;
  tampered.shaders.back().entry_point="OrdinaryShader";
  if(!reject(tampered))return 7;
  tampered=original;
  std::erase_if(tampered.parameters,
      [](const auto& p){return p.name=="nw13.film.colored_bloom.v1";});
  if(!reject(tampered))return 8;
  return 0;
}
''',encoding="utf-8",newline="\n")
        executable=tmp_path/"bloom-package-check"
        path=ROOT/"src/package"
        _dump_run([host,"-std=c++20","-O1","-I",str(path),str(harness),str(path/"nwp_format.cpp"),"-o",str(executable)])
        _dump_run([str(executable),str(packed)])
        _dump_run([str(executable),str(rebaked_path)])


def test_colored_bloom_reaches_beyond_trace_halo_without_dropping_status():
    # Fixed independent physical coordinates, not a crop expanded from
    # or recalibrated to the implementation's reported offset.
    w,h=257,1080
    layout=bloom.Layout(w,h)
    row=bloom.parse({"highlight":[.5,.5,.5],"tint":[0.,1.,1.],"gain":1.})
    def evaluate(x,bad):
        rect=(x,542,x+1,543)
        guard,_=bloom.crop_plan(layout,rect)
        rgba=[]
        for yy in range(guard[1],guard[3]):
            for xx in range(guard[0],guard[2]):
                bright=88<=xx<112 and 528<=yy<552
                rgba.extend([float(bright)]*3+[-1. if bright and bad else 1.])
        return bloom.compose(layout,row,rgba,[3.]*(len(rgba)//4),guard,rect)
    good,z=evaluate(151,False)
    assert good[0]==0. and good[1]==good[2]>0 and good[3]==1. and z==[3.]
    uncertain,z=evaluate(151,True)
    # Highlight magnitude can disappear, but its dependency cannot.
    assert uncertain==[0.,0.,0.,-1.] and z==[-1.]
    beyond,z=evaluate(220,True)
    assert beyond==[0.,0.,0.,1.] and z==[3.]
