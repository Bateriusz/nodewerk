"""Build the closed NW-191 diagnostic bundle and independently replay its inputs.

Only the explicit authenticated diagnostic branch workflow calls this entry.
No physical GPU qualification is inferred from this offline/hosted delivery.
"""
from __future__ import annotations
import argparse
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import time
from types import SimpleNamespace
import zipfile

import retained_pso_batch as batch
import retained_pso_inputs as originals
import retained_pso_variants as variants
import retained_pso_reference as reference
import retained_pso_roles as roles
from development import context

REPO=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(REPO/"tools"))
import nw03_compiler as compiler
import nw06_retained as retained
import nw06_retained_mesh as mesh
import nwp_package as nwp

MAX_BUNDLE=256*1024**2
PYTHON_SHA,PYTHON_BYTES,PYTHON_URL=batch.PYTHON_SHA,batch.PYTHON_BYTES,batch.PYTHON_URL

def need(ok,msg):
    if not ok: raise ValueError(msg)

def dump(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,indent=2,sort_keys=True,allow_nan=False)+"\n",encoding="utf-8",newline="\n")

def sha(raw):return hashlib.sha256(raw).hexdigest()

def run(args,*,cwd=REPO,timeout=120):
    p=subprocess.run([str(x) for x in args],cwd=cwd,capture_output=True,timeout=timeout,check=False)
    if p.returncode:
        # Logs stay on the CI runner; no credentials or arbitrary host output enter the bundle.
        raise RuntimeError(f"command failed ({p.returncode}): {Path(str(args[0])).name}: {p.stderr[-4096:].decode('utf-8','replace')}")
    return p.stdout

def root(bindings):
    return nwp.make_root_signature_blob("compute.nw06.retained_init",
        tuple(nwp.RootBinding(name,usage,slot,0,i) for i,(name,usage,slot) in enumerate(bindings)))

def source_scenes():
    path="samples/debris-village-study/retained-facades.nwgraph"
    raw=run(["git","show",batch.BASELINE+":"+path])
    need(originals.git_blob(raw)=="473f7c349035abfa5bc46cf476753a2c911cda39","pinned producer source differs")
    document,diagnostics=compiler.parse_graph_text(raw.decode("utf-8"),source_name=path)
    need(document is not None and not any(d.get("severity")=="error" for d in diagnostics),"historical source parse failed")
    scene=retained.read(document)
    need(len(scene.producers)==2 and [len(p.triangles) for p in scene.producers]==[2580,9402],"historical producer inventory differs")
    return scene.producers

def json_copy(value):
    return json.loads(json.dumps(value,allow_nan=False))

def subset(p,divisor):
    raw=json_copy(p.assembly)
    ordinals={}
    selected=[]
    for row in raw["placements"]:
        key=(row["material"],row.get("source_pass",0))
        n=ordinals.get(key,0);ordinals[key]=n+1
        if n%divisor==0:selected.append(row)
    raw["placements"]=selected
    used={p["prototype"] for p in selected}
    raw["prototypes"]=[p for p in raw["prototypes"] if p["id"] in used]
    # Admission and CPU active faces determine material/range coverage; never truncate table arrays.
    a=retained.assembly(raw,version=raw["version"])
    active=mesh.assembly_faces(a,triangle_limit=retained.contract.MAX_V2_PRODUCER_TRIANGLES)
    keys={(m,a["placements"][i].get("source_pass",0)) for m,i,_ in active}
    if "range_order" in raw:
        raw["range_order"]=[r for r in raw["range_order"] if tuple(r) in keys]
    order=[m["id"] for m in p.palette if any(k[0]==m["id"] for k in keys)]
    return variants.admit(raw,order)

def sweep_neutral(extra=0,tess=None):
    raw=variants.neutral_recipe()
    if tess is not None:raw["prototypes"][1]["tessellation"]=list(tess)
    for _ in range(extra):
        for x in (0.0625,-0.0625):
            raw["placements"][0]["steps"].append(dict(op="position_srt",mask=0,srt=[1,1,1,0,0,0,x,0,0]))
    return variants.admit(raw,[1])

class Builder:
    def __init__(self,out,work,validator):
        self.out=out;self.work=work;self.validator=validator
        self.dxc=compiler.resolve_dxc()
        need(self.dxc and compiler.PINNED_DXC_VERSION in compiler.query_dxc_version(self.dxc),"pinned DXC not available")
        self.dxcompiler=Path(self.dxc).parent/"dxcompiler.dll"
        need(self.dxcompiler.is_file(),"pinned DXC library missing")
        self.compiled={};self.compile_records=[];self.exec={};self.smoke={}
    def put(self,name,data):
        path=self.out/name;path.parent.mkdir(parents=True,exist_ok=True)
        if path.exists():need(path.read_bytes()==data,"content-addressed payload differs")
        else:path.write_bytes(data)
        return name
    def blob(self,data,suffix):
        return self.put("blobs/"+sha(data)+suffix,data)
    def compile(self,hlsl,entry="RetainedProducerCS",optimization="O2"):
        key=(hlsl,entry,optimization)
        if key in self.compiled:return self.compiled[key]
        i=len(self.compiled)
        work=self.work/f"shader-{i:02d}"
        work.mkdir(parents=True)
        generated=compiler.GeneratedShader("nw191-"+str(i),entry,"cs_6_0","compute.nw06.retained_init",hlsl,(),"",())
        t=time.monotonic()
        result=compiler.compile_generated_shader(generated,work/"shader.dxil",dxc_executable=self.dxc,optimization=optimization)
        raw=result["blob"]
        run([self.validator,self.dxcompiler,work/"shader.dxil"],timeout=60)
        disassembly=run([self.dxc,"-dumpbin",work/"shader.dxil"],timeout=60)
        need(len(disassembly)<=16*1024**2 and len(raw)<=16*1024**2,"variant compiler result outside diagnostic budget")
        path=self.blob(raw,".dxil")
        source=self.blob(hlsl.encode("utf-8"),".hlsl")
        # No absolute paths or compile timing in the reproducible variant record.
        self.compile_records.append({"entry":entry,"optimization":optimization,"dxil":path,"source":source,
            "dxil_bytes":len(raw),"hlsl_bytes":len(hlsl.encode("utf-8")),"flags":result["dxc_flags"],
            "validator":"native-IDxcValidator-success","dxc_version":result["measured_dxc_version"],
            "ir_lines":len(disassembly.splitlines()),"ir_globals":len(re.findall(rb"^@",disassembly,re.M)),
            "ir_gep":disassembly.count(b"getelementptr"),"ir_dynamic_extract":disassembly.count(b"extractelement")})
        print(f"NW191 compile {i} {entry} {optimization}: {len(raw)} bytes, {time.monotonic()-t:.3f}s",flush=True)
        self.compiled[key]=path
        need(len(self.compiled)<=18,"variant compile inventory exceeded")
        return path
    def root_blob(self,data):
        return self.blob(data,".root")
    def pair(self,row):
        return ("blobs/"+row["root_sha256"]+".root","blobs/"+row["dxil_sha256"]+".dxil")
    def spec(self,id_,rows,*,backend="HW",policy="hold",expected=None,neutral=False,smoke=False):
        target=self.smoke if smoke else self.exec
        need(id_ not in target,"duplicate executable case")
        spec=self.put("specs/"+id_+".txt",("\n".join(rows)+"\n").encode("ascii"))
        target[id_]={"argv":["bin/nw191_pso_probe.exe",backend,spec,policy],"kind":"probe",
                     "expected":expected,"neutral":neutral}
    def simple(self,id_,pair,*,backend="HW",ordinal=0,sid=1,rid=1,dispatch=None,smoke=False):
        rows=[f"R {ordinal} {rid} {pair[0]}",f"P {ordinal} {sid} {rid} {pair[1]}"]
        expected=None;neutral=False
        if dispatch:
            kind,count,recipe,expected,neutral=dispatch
            rows.append(f"D {kind} {count} {recipe} work/{id_}.bin")
        self.spec(id_,rows,backend=backend,expected=expected,neutral=neutral,smoke=smoke)
    def archived(self,id_,row,*,backend="HW",dispatch=None):
        self.simple(id_,self.pair(row),backend=backend,ordinal=row["ordinal"],sid=row["shader"],rid=row["root"],dispatch=dispatch)
    def geometry(self,name,scene):
        static,srv,recipe,layout=variants.generate(scene)
        variants.verify_buffer(recipe,layout,variants.expected_tables(scene))
        raw,mask=reference.generate(scene)
        need(len(mask)==3*len(scene.triangles),"reference triangle inventory differs")
        recipe_file=self.blob(recipe,".recipe")
        raw_file=self.blob(raw,".geometry")
        mask_file=self.blob(mask,".mask")
        self.put("recipes/"+name+".json",(json.dumps({"layout":layout,"recipe":recipe_file,
            "geometry":raw_file,"mask":mask_file,"vertices":len(mask)},sort_keys=True)+"\n").encode())
        return SimpleNamespace(static=static,srv=srv,recipe=recipe_file,recipe_bytes=recipe,
            layout=layout,count=len(mask),expected={"kind":"geometry","bytes":raw_file,"mask":mask_file})
    def geometry_dispatch(self,g,expanded=False,neutral=False):
        return ("geometry",g.count,g.recipe if expanded else "-",g.expected,neutral)
    def projection(self,id_,sequence,policy):
        rows=[]
        for item in sequence:
            root="blobs/"+item["root_sha256"]+".root"
            if item["op"]=="root":rows.append(f"R {item['ordinal']} {item['root']} {root}")
            else:rows.append(f"P {item['ordinal']} {item['shader']} {item['root']} blobs/{item['dxil_sha256']}.dxil")
        self.spec(id_,rows,policy=policy)
    def generate(self,receipt):
        p0=receipt["profiles"]["P0/FHD"];p1=receipt["profiles"]["P1/FHD"]
        f0=p0["roles"]["G1"];f1=p1["roles"]["G1"];g2=p1["roles"]["G2"]
        a=root([("vertices","uav",0),("indices","uav",1)])
        aplus=root([("vertices","uav",0),("indices","uav",1),("recipe","srv",0)])
        need(all((self.out/self.pair(row)[0]).read_bytes()==a for row in (f0,f1,g2)),"original geometry root differs from matched base")
        A=self.root_blob(a);AP=self.root_blob(aplus)
        T=self.root_blob(root([("words","uav",0)]))
        W=self.root_blob(root([("words","uav",0),("recipe","srv",0)]))
        trivial=self.compile("RWBuffer<uint> Words:register(u0);\n[numthreads(64,1,1)]\nvoid TrivialCS(uint3 id:SV_DispatchThreadID){Words[id.x]=id.x^0x12345678u;}\n","TrivialCS")
        trivial_expected={"kind":"words","bytes":self.blob(struct.pack("<64I",*(i^0x12345678 for i in range(64))),".words")}
        td=("trivial",64,"-",trivial_expected,False)
        self.simple("I01",(T,trivial),dispatch=td)
        self.archived("I02",receipt["profiles"]["K/FHD"]["roles"]["K"])
        self.archived("I03",f0);self.archived("I04",f1)
        for id_,role in (("H02","P0"),("H03","P1")):
            self.exec[id_]={"argv":[role+"/FHD/nodewerk-player.exe"],"kind":"ordinary","expected":None,"neutral":False}
        for id_,role in (("C01","P1"),("C02","P0")):
            self.exec[id_]={"argv":["bin/nw191_context.exe","context",role+"/FHD/film.nwp"],"kind":"context","expected":None,"neutral":False}
        red,clothing=source_scenes()
        G1=self.geometry("G1",red);G2=self.geometry("G2",clothing);N=self.geometry("N",sweep_neutral())
        self.archived("I05",f1,dispatch=self.geometry_dispatch(G1))
        self.archived("I06",g2,dispatch=self.geometry_dispatch(G2))
        self.archived("I07",p1["roles"]["receiver"])
        ns=self.compile(N.static);nr=self.compile(N.srv)
        for id_,pair,expanded in (("N01",(A,ns),False),("N02",(AP,ns),True),("N03",(AP,nr),True)):
            self.simple(id_,pair,dispatch=self.geometry_dispatch(N,expanded,True))
            self.simple("host-"+id_,pair,backend="WARP",dispatch=self.geometry_dispatch(N,expanded,True),smoke=True)
        for first,g in ((1,G1),(5,G2)):
            static=self.compile(g.static);srv=self.compile(g.srv);alternate=self.compile(g.static,optimization="O1")
            for j,pair,expanded in ((0,(A,static),False),(1,(AP,static),True),(2,(AP,srv),True),(3,(A,alternate),False)):
                self.simple(f"R{first+j:02d}",pair,dispatch=self.geometry_dispatch(g,expanded))
        self.projection("O01",p0["projection"],"reuse")
        self.projection("O02",p1["projection"],"reuse")
        self.projection("O03",p1["projection"],"release")
        roots=[f"R 0 {f1['root']} {self.pair(f1)[0]}",f"R 1 {g2['root']} {self.pair(g2)[0]}"]
        prods=[f"P {r['ordinal']} {r['shader']} {r['root']} {self.pair(r)[1]}" for r in (f1,g2)]
        self.spec("O04",roots+prods);self.spec("O05",roots+prods[::-1])
        self.archived("D01",f0,backend="HW+debug");self.archived("D02",f1,backend="HW+debug")
        self.simple("D03",(T,trivial),backend="WARP",dispatch=td)
        self.archived("D04",f0,backend="WARP");self.archived("D05",f1,backend="WARP")
        for i,s in enumerate((subset(red,4),subset(red,2),subset(clothing,4),subset(clothing,2),
                            sweep_neutral(4),sweep_neutral(16),sweep_neutral(tess=(2,2,1)),sweep_neutral(tess=(8,8,1))),1):
            id_=f"S{i:02d}"
            g=self.geometry(id_,s);code=self.compile(g.static)
            self.simple(id_,(A,code),dispatch=self.geometry_dispatch(g,neutral=i>=5))
        self.exec["H01"]={"kind":"unavailable","reason":batch.H01_REASON,"evidence":batch.H01_EVIDENCE}
        for id_,extent in receipt["extent_roles"].items():
            if extent["status"]=="ALIAS_BYTE_EQUAL":
                self.exec[id_]={"kind":"byte_identity","proof":extent}
            else:self.archived(id_,extent["candidate"])
        self.archived("X01",f0)
        # Raw-table read and an independently rejected semantic mutation.
        read=self.compile(variants.table_read_shader(len(N.recipe_bytes)//4),"ReadRecipeCS")
        expected={"kind":"words","bytes":N.recipe}
        self.simple("host-words",(W,read),backend="WARP",dispatch=("words",len(N.recipe_bytes)//4,N.recipe,expected,False),smoke=True)
        raw=bytearray(N.recipe_bytes)
        ro=N.layout[1]["offset"];tr=N.layout[2]["offset"]
        candidates=[(a,b) for a in range(ro,ro+N.layout[1]["stride"],4)
                    for b in range(tr,tr+N.layout[2]["stride"],4) if raw[a:a+4]!=raw[b:b+4]]
        need(candidates,"no distinct word negative")
        a,b=candidates[0];raw[a:a+4],raw[b:b+4]=raw[b:b+4],raw[a:a+4]
        bad=self.blob(bytes(raw),".recipe")
        wrong=deepcopy(N.layout);wrong[1]["offset"],wrong[2]["offset"]=wrong[2]["offset"],wrong[1]["offset"]
        for payload,layout in ((N.recipe_bytes,wrong),(bytes(raw),N.layout)):
            try:variants.verify_buffer(payload,layout,variants.expected_tables(sweep_neutral()))
            except ValueError:pass
            else:raise ValueError("independent table negative accepted")
        self.simple("host-bad-words",(W,read),backend="WARP",dispatch=("words",len(raw)//4,bad,expected,False),smoke=True)
        self.smoke["host-bad-words"]["negative"]="readback"
        self.simple("host-bad-geometry",(AP,nr),backend="WARP",dispatch=("geometry",N.count,bad,N.expected,True),smoke=True)
        self.smoke["host-bad-geometry"]["negative"]="readback"
        badroot=self.blob(b"invalid serialized root",".root")
        self.simple("host-bad-root",(badroot,trivial),backend="WARP",smoke=True)
        self.smoke["host-bad-root"]["negative"]="root"
        self.simple("host-trivial",(T,trivial),backend="WARP",dispatch=td,smoke=True)
        need(set(self.exec)=={c.id for c in batch.CASES},"incomplete frozen execution inventory")
        dump(self.out/"execution.json",{"cases":self.exec,"hosted":self.smoke,"compile_records":self.compile_records})
        dump(self.out/"plan.json",batch.plan())

def independent_roles(out,receipt):
    """Derive case input identities from admitted sources and compile records,
    not the builder's case IDs, recipe files, or execution spec assignments."""
    e=json.loads((out/"execution.json").read_bytes())
    records={}
    for r in e["compile_records"]:
        key=(r["source"],r["entry"],r["optimization"])
        need(key not in records,"duplicate compiler variant")
        need(r["source"]==roles.blob((out/r["source"]).read_bytes(),".hlsl") and
             r["dxil"]==roles.blob((out/r["dxil"]).read_bytes(),".dxil"),"compiled variant content address differs")
        records[key]=r
    used=set()
    def compiled(hlsl,entry="RetainedProducerCS",opt="O2"):
        key=(roles.blob(hlsl.encode("utf-8"),".hlsl"),entry,opt)
        r=records[key];used.add(key)
        need(r["flags"]==["-T","cs_6_0","-E",entry,"-HV","2021","-"+opt,"-Qstrip_reflect","-Qstrip_debug"] and
             r["validator"]=="native-IDxcValidator-success","variant compile identity differs")
        return r["dxil"]
    def geom(name,scene):
        static,srv,recipe,layout=variants.generate(scene)
        variants.verify_buffer(recipe,layout,variants.expected_tables(scene))
        expected,mask=reference.generate(scene)
        paths={"recipe":roles.blob(recipe,".recipe"),"geometry":roles.blob(expected,".geometry"),"mask":roles.blob(mask,".mask")}
        for key,data in (("recipe",recipe),("geometry",expected),("mask",mask)):
            need((out/paths[key]).read_bytes()==data,"independent witness differs: "+name)
        wanted={"layout":layout,**paths,"vertices":len(mask)}
        need(json.loads((out/("recipes/"+name+".json")).read_bytes())==wanted,"recipe role differs: "+name)
        result={"recipe":paths["recipe"],"count":len(mask),"neutral":name=="N" or name in ("S05","S06","S07","S08"),
                "expected":{"kind":"geometry","bytes":paths["geometry"],"mask":paths["mask"]},
                "static_O2":compiled(static)}
        if name in ("N","G1","G2"):result["srv_O2"]=compiled(srv)
        if name in ("G1","G2"):result["static_O1"]=compiled(static,opt="O1")
        return result
    red,clothing=source_scenes()
    scenes={"G1":red,"G2":clothing,"N":sweep_neutral()}
    for i,scene in enumerate((subset(red,4),subset(red,2),subset(clothing,4),subset(clothing,2),
                            sweep_neutral(4),sweep_neutral(16),sweep_neutral(tess=(2,2,1)),sweep_neutral(tess=(8,8,1))),1):
        scenes[f"S{i:02d}"]=scene
    geometry={name:geom(name,scene) for name,scene in scenes.items()}
    roots={}
    for name,bindings in (("A",[("vertices","uav",0),("indices","uav",1)]),
                          ("AP",[("vertices","uav",0),("indices","uav",1),("recipe","srv",0)]),
                          ("T",[("words","uav",0)]),("W",[("words","uav",0),("recipe","srv",0)])):
        raw=root(bindings);roots[name]=roles.blob(raw,".root")
        need((out/roots[name]).read_bytes()==raw,"matched root differs")
    t=compiled("RWBuffer<uint> Words:register(u0);\n[numthreads(64,1,1)]\nvoid TrivialCS(uint3 id:SV_DispatchThreadID){Words[id.x]=id.x^0x12345678u;}\n","TrivialCS")
    tw=struct.pack("<64I",*(i^0x12345678 for i in range(64)))
    trivial={"dxil":t,"count":64,"neutral":False,"expected":{"kind":"words","bytes":roles.blob(tw,".words")}}
    need((out/trivial["expected"]["bytes"]).read_bytes()==tw,"trivial witness differs")
    n=geometry["N"];data=bytearray((out/n["recipe"]).read_bytes())
    words={"dxil":compiled(variants.table_read_shader(len(data)//4),"ReadRecipeCS"),"count":len(data)//4,
           "neutral":False,"expected":{"kind":"words","bytes":n["recipe"]}}
    layout=json.loads((out/"recipes/N.json").read_bytes())["layout"]
    ro,tr=layout[1:3]
    a,b=next((x,y) for x in range(ro["offset"],ro["offset"]+ro["stride"],4)
             for y in range(tr["offset"],tr["offset"]+tr["stride"],4) if data[x:x+4]!=data[y:y+4])
    data[a:a+4],data[b:b+4]=data[b:b+4],data[a:a+4]
    mutated=roles.blob(data,".recipe")
    need((out/mutated).read_bytes()==data and used==set(records),"variant or mutation inventory differs")
    result={"geometry":geometry,"roots":roots,"trivial":trivial,"words":words,"mutated":mutated}
    roles.verify_roles(out,e,receipt,result)
    dump(out/"variant-roles.json",result)


def validate_original_dxil(out,receipt,validator,dxcompiler):
    """Keep actual validator outcome on original payloads distinct from PSO evidence."""
    hashes={r["dxil_sha256"] for p in receipt["profiles"].values() for r in p["roles"].values()}
    result={}
    for h in sorted(hashes):
        path=out/"blobs"/(h+".dxil")
        need(sha(path.read_bytes())==h,"original validator input differs")
        proc=subprocess.run([str(validator),str(dxcompiler),str(path)],capture_output=True,timeout=60)
        need(proc.returncode in (0,4),"original validator infrastructure failure")
        result[h]={"bytes":path.stat().st_size,"validator_exit":proc.returncode,
                   "status":"VALID" if proc.returncode==0 else "INVALID"}
    dump(out/"archived-dxil-validation.json",result)


def native_verify(out,exe):
    for package in sorted(out.glob("*/*/film.nwp")):
        model=nwp.decode_package(package.read_bytes(),allow_dev=False)
        expected=originals.projection(model)
        output=run([exe,"verify",str(package.resolve())],timeout=60)
        rows=[json.loads(line[6:]) for line in output.decode("utf-8").splitlines() if line.startswith("NW191 ")]
        observed=[(r["ordinal"],r["operation"],r["id"],r["root"],r["sha256"]) for r in rows if r["event"]=="payload"]
        wanted=[(r["ordinal"],r["op"],r.get("shader",r["root"]),r["root"],
                 r["dxil_sha256"] if r["op"]=="compute" else r["root_sha256"]) for r in expected]
        need(observed==wanted and rows[-1]=={"event":"completed"},"independent native reader projection differs")
        init=[r for r in rows if r["event"]=="init_operand"]
        need(init==[dict(event="init_operand",ordinal=i,operation=op.opcode,sha256=originals.instruction_digest(op))
                    for i,op in enumerate(model.initialization)],"native reader INIT operand digest differs")

def context_route(out,receipt,native):
    """Bind actual native compilation/configuration to both pinned Common receipts.

    The diagnostic sibling intentionally differs in window ownership, audio
    transport and one checked tick/retirement. Never call it the original EXE.
    """
    cache={}
    for line in (native/"CMakeCache.txt").read_text(encoding="utf-8").splitlines():
        m=re.fullmatch(r"([A-Za-z0-9_]+):[^=]+=(.*)",line)
        if m:cache[m[1]]=m[2]
    want={"NW_BUILD_PROFILE":"release","NW05_FROZEN_EMBEDDED_SPECIALIZATION":"OFF",
          "NW10_COMPACT_PACKAGE":"OFF","NW_ENABLE_DLSS":"OFF"}
    actual={k:cache.get(k) for k in want}
    actual["NW_FILM_DXR_COMPARISON"]=cache.get("NW_FILM_DXR_COMPARISON","OFF")
    need(all(actual[k]==v for k,v in want.items()) and actual["NW_FILM_DXR_COMPARISON"]=="OFF"
         and cache.get("NW191_DIAGNOSTIC_BATCH")=="ON" and cache.get("CMAKE_BUILD_TYPE")=="MinSizeRel"
         and not cache.get("NW05_GENERATED_PLAYER_SOURCE"),"incompatible native sibling build")
    toolchain_keys=("NW_PINNED_TOOLCHAIN_ID","NW_PINNED_CLANG_VERSION","NW_PINNED_MSVC_VERSION",
                    "NW_PINNED_MSVC_LINKER_VERSION","NW_PINNED_WINDOWS_SDK_VERSION","NW_PINNED_DXC_VERSION",
                    "NW_PINNED_CMAKE_VERSION","NW_PINNED_NINJA_VERSION")
    toolchain={k:cache.get(k) for k in toolchain_keys}
    need(cache.get("NW_ENFORCE_PINNED_TOOLCHAIN")=="ON" and all(toolchain.values()),"pinned native toolchain not proven")
    effective={}
    commands=json.loads((native/"compile_commands.json").read_bytes())
    for name,target in (("package_player.cpp","nw_player_bootstrap"),("resource_plan.cpp","nw_player_bootstrap"),("context.cpp","nw191_context")):
        matches=[row for row in commands if Path(row["file"]).name==name and target+".dir" in row["command"]]
        need(len(matches)==1,"missing effective native compile command")
        cmd=matches[0]["command"]
        defines=sorted(set(re.findall(r'(?:^|\s)[/-]D([A-Za-z_][A-Za-z_0-9]*(?:=[A-Za-z0-9_]+)?)(?=\s|$)',cmd)))
        need(any(d in ("NW191_DIAGNOSTIC_BATCH","NW191_DIAGNOSTIC_BATCH=1") for d in defines),"diagnostic compilation not enabled")
        need(not any(d in ("NW10_COMPACT_PACKAGE=1","NW05_FROZEN_EMBEDDED_SPECIALIZATION=1","NW_PACKAGE_AUDIO=0","NW_ENABLE_DLSS=1","NW23_WHOLE_FILM_DXR=1") for d in defines),"native compile route differs")
        effective[name]={"defines":defines,"static_crt":bool(re.search(r"(?:^|\s)[/-]MT(?:\s|$)",cmd))}
        need(effective[name]["static_crt"],"diagnostic compile CRT differs")
    effective_runtime={}
    for role in ("P0","P1"):
        package=out/role/"FHD/film.nwp"
        raw=run([native/"nw191_context.exe","verify",str(package.resolve())],timeout=60)
        configs=[json.loads(line[6:]) for line in raw.decode("utf-8").splitlines() if line.startswith("NW191 ") and '"event":"context_config"' in line]
        need(len(configs)==1,"native sibling effective configuration unavailable")
        effective_runtime[role]=configs[0]
        expected_config={"event":"context_config","package_sha256":receipt["profiles"][role+"/FHD"]["package_sha256"],
            "width":1920,"height":1080,"create_window":1,"visible_window":0,"borrowed_window":0,"borderless_window":1,
            "present_sync_interval":1,"frames_in_flight":2,"wait_for_gpu_each_frame":1,"allow_audio_package":1,
            "allow_software_adapter":0,"enable_validation":0,"headless":0,"profile_gpu_stages":0,"force_non_aliased_plan":0}
        need(configs[0]==expected_config,"native context package/config differs")
        historical=receipt["archives"][role]["build_facts"]["effective"]
        need(all(historical.get(k)==v for k,v in actual.items()),"historical Common build incompatible")
    dump(out/"context-route.json",{"kind":"instrumented-context-distinct-from-original",
        "effective":actual,"compile":effective,"runtime":effective_runtime,"pinned_toolchain":toolchain,
        "historical_build_facts":{r:receipt["archives"][r]["build_facts"] for r in ("P0","P1")},
        "differences":["current source and diagnostic trace","own window hidden during INIT and shown before first tick rather than borrowed monitor-selected HWND",
                       "single fixed tick and checked synchronous retirement rather than asynchronous playback",
                       "audio package admitted without ordinary audio transport","no shipping executable identity claim"]})


def check_imports(exe):
    # Diagnostic executables must not depend on Debug CRT or DXC/SDK DLLs.
    output=run(["dumpbin","/DEPENDENTS",exe],timeout=30).decode("utf-8","replace")
    names={x.lower() for x in re.findall(r"^\s+([A-Za-z0-9_.-]+\.dll)\s*$",output,re.M|re.I)}
    need(names and not any(x.startswith(("vcruntime","msvcp","ucrtbased","dxcompiler","dxil")) for x in names),
         "diagnostic executable has non-clean-system import")
    return sorted(names)

def runtime(out,archive):
    raw=archive.read_bytes()
    need(len(raw)==PYTHON_BYTES and sha(raw)==PYTHON_SHA,"portable Python archive differs")
    with zipfile.ZipFile(archive) as z:
        names=set();total=0
        for info in z.infolist():
            name=originals.flat_name(info.filename)
            need(name.casefold() not in names and not info.is_dir() and info.file_size<=16*1024**2,"invalid portable Python member")
            names.add(name.casefold());total+=info.file_size
            need(total<=64*1024**2,"portable Python expansion exceeds bound")
            (out/"runtime"/name).write_bytes(z.read(info))
    need((out/"runtime/python.exe").is_file() and (out/"runtime/python312._pth").is_file(),"portable interpreter missing")
    for path in (REPO/"tools/hardware_evidence_host.py",REPO/"tools/hardware_evidence_devices.py",
                 REPO/"tools/ci/retained_pso_batch.py",REPO/"tools/ci/retained_pso_reference.py",
                 REPO/"tools/ci/retained_pso_collect.py",REPO/"tools/ci/retained_pso_process.py",
                 REPO/"tools/ci/retained_pso_roles.py"):
        shutil.copyfile(path,out/"runtime"/path.name)
    shutil.copyfile(REPO/"fixtures/nw191/Run-Diagnostics.ps1",out/"Run-Diagnostics.ps1")
    shutil.copyfile(REPO/"fixtures/nw191/README.md",out/"README.md")

def inventory(out):
    files={}
    for path in sorted(out.rglob("*")):
        if path.is_file():
            name=path.relative_to(out).as_posix()
            if name=="manifest.json":continue
            need(not path.is_symlink(),"linked diagnostic payload")
            files[name]={"sha256":sha(path.read_bytes()),"bytes":path.stat().st_size}
    need(sum(x["bytes"] for x in files.values())<=MAX_BUNDLE,"diagnostic payload budget exceeded")
    return files

def build(args):
    identity=context()
    need(identity.get("profile")==batch.PROFILE and identity.get("role")=="diagnostic","wrong diagnostic profile")
    work=args.work.resolve();out=args.bundle.resolve()
    out.parent.mkdir(parents=True,exist_ok=True);work.mkdir(parents=True,exist_ok=True)
    receipt=originals.stage_originals(args.archives.resolve(),out)
    stage_measurement(args,out)
    native_verify(out,args.native/"nw191_context.exe")
    builder=Builder(out,work/"compile",args.native/"nw191_dxil_validate.exe")
    builder.generate(receipt)
    independent_roles(out,receipt)
    verify_measured_variants(out)
    validate_original_dxil(out,receipt,builder.validator,builder.dxcompiler)
    context_route(out,receipt,args.native)
    (out/"bin").mkdir();(out/"runtime").mkdir()
    imports={}
    for name in ("nw191_context.exe","nw191_pso_probe.exe"):
        source=args.native/name
        imports[name]=check_imports(source)
        shutil.copyfile(source,out/"bin"/name)
    runtime(out,args.python_zip)
    dump(out/"manifest.json",{"kind":"retained-pso-diagnostic-not-qualification","identity":identity,
        "runtime":{"url":PYTHON_URL,"sha256":PYTHON_SHA,"bytes":PYTHON_BYTES},
        "imports":imports,"files":inventory(out)})
    print("NW191 staged complete frozen role inventory",flush=True)

def verify(args):
    # Rebuild historic input admission and independently recompile every unique
    # diagnostic shader into a separate directory; no copied builder manifests.
    out=args.bundle.resolve();args.work.resolve().mkdir(parents=True,exist_ok=True);other=args.work.resolve()/"independent"
    need(not other.exists(),"independent staging must be fresh")
    receipt=originals.stage_originals(args.archives.resolve(),other)
    stage_measurement(args,other)
    native_verify(other,args.native/"nw191_context.exe")
    builder=Builder(other,args.work.resolve()/"independent-compile",args.native/"nw191_dxil_validate.exe")
    builder.generate(receipt)
    independent_roles(other,receipt)
    verify_measured_variants(other)
    validate_original_dxil(other,receipt,builder.validator,builder.dxcompiler)
    context_route(other,receipt,args.native)
    for path in sorted(other.rglob("*")):
        if path.is_file():
            rel=path.relative_to(other)
            need((out/rel).is_file() and (out/rel).read_bytes()==path.read_bytes(),"independent source/role replay differs: "+str(rel))
    m=json.loads((out/"manifest.json").read_text(encoding="utf-8"))
    need(m["identity"]==context() and m["files"]==inventory(out),"bundle identity/inventory differs")
    expected=set(inventory(other))|{"bin/nw191_context.exe","bin/nw191_pso_probe.exe","README.md","Run-Diagnostics.ps1"}
    runtime_check=args.work.resolve()/"runtime-check";runtime_check.mkdir();(runtime_check/"runtime").mkdir()
    runtime(runtime_check,args.python_zip)
    expected.update(inventory(runtime_check))
    need(set(m["files"])==expected,"unexpected independent bundle role")
    for path in runtime_check.rglob("*"):
        if path.is_file():need((out/path.relative_to(runtime_check)).read_bytes()==path.read_bytes(),"runtime closure differs")
    for name in ("nw191_context.exe","nw191_pso_probe.exe"):
        need((out/"bin"/name).read_bytes()==(args.native/name).read_bytes(),"native executable differs")
        need(m["imports"][name]==check_imports(args.native/name),"native import receipt differs")
    # Keep the independent expected closure outside the publishable staging
    # directory, and pin the receipt itself in the verifier step output.
    raw=(out/"manifest.json").read_bytes()
    receipt={"role":"independently-verified-diagnostic-closure","identity":context(),
             "manifest":{"sha256":sha(raw),"bytes":len(raw)},"files":m["files"]}
    path=args.work.resolve()/"verified-closure.json"
    with path.open("x",encoding="utf-8",newline="\n") as f:
        json.dump(receipt,f,sort_keys=True,allow_nan=False);f.write("\n")
    if os.environ.get("GITHUB_OUTPUT"):
        with Path(os.environ["GITHUB_OUTPUT"]).open("a",encoding="utf-8") as f:
            f.write("closure_sha256="+sha(path.read_bytes())+"\n")
    print("NW191 independent exact-source/variant/native-reader/runtime verification succeeded",flush=True)

def measure(args):
    """Bounded real-tool preflight in the same workflow, before native build."""
    identity=context()
    need(identity.get("profile")==batch.PROFILE,"wrong diagnostic profile")
    dxc=compiler.resolve_dxc()
    need(dxc and compiler.PINNED_DXC_VERSION in compiler.query_dxc_version(dxc),"pinned DXC not available")
    red,_=source_scenes();samples={}
    work=args.work.resolve()
    for name,scene in (("neutral",sweep_neutral()),("red",red)):
        start=time.monotonic()
        static,_,_,_=variants.generate(scene)
        path=work/name/"shader.dxil";path.parent.mkdir(parents=True,exist_ok=True)
        shader=compiler.GeneratedShader("nw191-measure-"+name,"RetainedProducerCS","cs_6_0","compute.nw06.retained_init",static,(),"",())
        result=compiler.compile_generated_shader(shader,path,dxc_executable=dxc,optimization="O2")
        raw=result["blob"];source=static.encode("utf-8")
        need(0<len(raw)<=16*1024**2 and 0<len(source)<=16*1024**2,"measured payload outside bound")
        need(path.read_bytes()==raw,"measured compiler output differs")
        (path.parent/"shader.hlsl").write_bytes(source)
        samples[name]={"seconds":time.monotonic()-start,"dxil_bytes":len(raw),"dxil_sha256":sha(raw),
                       "hlsl_bytes":len(source),"hlsl_sha256":sha(source)}
        print("NW191 measured DXC "+name+": "+json.dumps(samples[name],sort_keys=True),flush=True)
    preliminary=batch.compile_measurement_gate(samples)
    dump(work/"samples.json",{"identity":identity,"samples":samples,"compile_decision":preliminary})
    print("NW191 pre-native measured compile gate: "+json.dumps(preliminary,sort_keys=True),flush=True)
    need(preliminary["decision"]=="PROCEED","measured compiler spike does not admit native build")


def gate(args):
    """Run the already-planned host-N01 early, before the remaining variants."""
    gate_start=time.monotonic()
    import retained_pso_collect as collector
    work=args.work.resolve();identity=context()
    measured=json.loads((work/"samples.json").read_bytes())
    need(measured["identity"]==identity and set(measured["samples"])=={"neutral","red"},"measurement identity differs")
    samples=measured["samples"]
    need(measured["compile_decision"]==batch.compile_measurement_gate(samples) and
         measured["compile_decision"]["decision"]=="PROCEED","rejected pre-native compile gate")
    dxc=compiler.resolve_dxc()
    need(dxc and compiler.PINNED_DXC_VERSION in compiler.query_dxc_version(dxc),"pinned DXC not available")
    dll=Path(dxc).parent/"dxcompiler.dll"
    for name,row in samples.items():
        path=work/name/"shader.dxil";source=path.parent/"shader.hlsl"
        need(path.stat().st_size==row["dxil_bytes"] and sha(path.read_bytes())==row["dxil_sha256"] and
             source.stat().st_size==row["hlsl_bytes"] and sha(source.read_bytes())==row["hlsl_sha256"],"measured sample custody differs")
        start=time.monotonic()
        run([args.native/"nw191_dxil_validate.exe",dll,path],timeout=30)
        ir=run([dxc,"-dumpbin",path],timeout=30)
        row.update(validation_seconds=time.monotonic()-start,ir_bytes=len(ir))
    preliminary=batch.measured_gate(samples)
    print("NW191 preliminary measured decision: "+json.dumps(preliminary,sort_keys=True),flush=True)
    if any(x!="neutral_warp_missing" for x in preliminary["reasons"]):
        dump(work/"decision.json",{"identity":identity,"samples":samples,"neutral":None,"decision":preliminary})
        raise ValueError("measured DXC budget does not admit remaining variants")
    scratch=work/"neutral-witness";scratch.mkdir()
    private=work/"neutral-private";(private/"logs").mkdir(parents=True)
    (scratch/"work").mkdir()
    scene=sweep_neutral();static,_,_,_=variants.generate(scene)
    need(sha(static.encode("utf-8"))==samples["neutral"]["hlsl_sha256"],"neutral measured source differs")
    expected,mask=reference.generate(scene)
    def put(name,data):
        path=scratch/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(data);return name
    def blob(data,suffix):return put(roles.blob(data,suffix),data)
    a=blob(root([("vertices","uav",0),("indices","uav",1)]),".root")
    dxil=blob((work/"neutral/shader.dxil").read_bytes(),".dxil")
    raw=blob(expected,".geometry");m=blob(mask,".mask")
    exe="bin/nw191_pso_probe.exe";put(exe,(args.native/"nw191_pso_probe.exe").read_bytes())
    id_="host-N01"
    spec="specs/"+id_+".txt"
    put(spec,("\n".join(" ".join(op) for op in roles.simple_pair(a,dxil)+
        [["D","geometry",str(len(mask)),"-","work/"+id_+".bin"]])+"\n").encode("ascii"))
    row={"argv":[exe,"WARP",spec,"hold"],"kind":"probe","expected":{"kind":"geometry","bytes":raw,"mask":m},"neutral":True}
    dump(work/"neutral-row.json",row)
    # Do not start a child whose bounded execution/cleanup can overrun
    # this step. Account for validation, generation and all elapsed setup.
    elapsed=time.monotonic()-gate_start
    cap=min(60,int(batch.CI_EARLY_GATE_SECONDS-batch.CI_EARLY_OTHER_SECONDS-elapsed))
    if cap<10:
        stopped=dict(preliminary,reasons=preliminary["reasons"]+["early_gate_budget_exhausted_before_neutral"])
        dump(work/"decision.json",{"identity":identity,"samples":samples,"neutral":None,
                                   "gate_elapsed_seconds":elapsed,"decision":stopped})
        raise ValueError("early gate remaining budget cannot admit bounded neutral witness")
    start=time.monotonic()
    try:
        result=collector.execute(id_,row,scratch,private,cap,None,{},True)
    except (ValueError,OSError,RuntimeError,KeyError) as exc:
        result=collector.partial(id_,private,"execution_or_evidence_error")
    seconds=time.monotonic()-start
    neutral={"seconds":seconds,"gate_elapsed_seconds":time.monotonic()-gate_start,
             "passed":collector.hosted_witness_ok(row,result),
             "status":result["status"],"receipt_complete":result.get("receipt_complete",False),
             "readback":result.get("readback"),"process":result.get("process"),
             "first_failed_call":result.get("first_failed_call"),"outstanding_call":result.get("outstanding_call")}
    decision=batch.measured_gate(samples,neutral)
    record={"identity":identity,"samples":samples,"neutral":neutral,"decision":decision}
    dump(work/"decision.json",record)
    print("NW191 measured stop gate: "+json.dumps(record,sort_keys=True,allow_nan=False),flush=True)
    need(decision["decision"]=="PROCEED","measured gate stopped before remaining variant generation")


def verify_measured_variants(out):
    measurement=json.loads((out/"measurement.json").read_bytes())
    variants_=json.loads((out/"variant-roles.json").read_bytes())
    execution=json.loads((out/"execution.json").read_bytes())
    for name,role in (("neutral","N"),("red","G1")):
        row=measurement["samples"][name]
        dxil=variants_["geometry"][role]["static_O2"]
        need(dxil=="blobs/"+row["dxil_sha256"]+".dxil" and
             (out/dxil).stat().st_size==row["dxil_bytes"],"measured sample differs from generated role")
        source="blobs/"+row["hlsl_sha256"]+".hlsl"
        need((out/source).stat().st_size==row["hlsl_bytes"] and
             any(r["source"]==source and r["dxil"]==dxil and r["optimization"]=="O2"
                 for r in execution["compile_records"]),"measured source differs from generated role")


def stage_measurement(args,out):
    """Recheck the same-attempt measurement and exact staged historic extent."""
    work=args.measurement.resolve()
    record=json.loads((work/"decision.json").read_bytes())
    need(record["identity"]==context() and record["decision"]==batch.measured_gate(record["samples"],record["neutral"]) and
         record["decision"]["decision"]=="PROCEED","missing or rejected measured gate")
    historical_bytes=sum(x["bytes"] for x in inventory(out).values())
    decision=batch.measured_gate(record["samples"],record["neutral"],historical_bytes=historical_bytes)
    print("NW191 measured staged extent gate: "+json.dumps(decision,sort_keys=True),flush=True)
    need(decision["decision"]=="PROCEED","measured/staged bundle budget exceeds cap")
    record.update(historical_bytes=historical_bytes,staged_decision=decision)
    dump(out/"measurement.json",record)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("command",choices=("build","verify","measure","gate"))
    parser.add_argument("--archives",type=Path,required=True)
    parser.add_argument("--bundle",type=Path,required=True)
    parser.add_argument("--work",type=Path,required=True)
    parser.add_argument("--native",type=Path,required=True)
    parser.add_argument("--python-zip",type=Path,required=True)
    parser.add_argument("--measurement",type=Path)
    args=parser.parse_args()
    if args.command in ("build","verify") and args.measurement is None:
        parser.error("--measurement is required for build/verify")
    args.native=args.native.resolve()
    {"build":build,"verify":verify,"measure":measure,"gate":gate}[args.command](args)
if __name__=="__main__":main()
