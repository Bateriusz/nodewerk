"""Export embedded Common D3D12 packages, one NWAS score and the original title masks."""
import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import math
import subprocess
from pathlib import Path
import zlib

import nw03_compiler as compiler
import nw13_film
import nw20_film_assembly as film


def title_pixels(layer):
    w,h=layer["extent"]
    data=zlib.decompress(base64.b64decode(layer["mask"],validate=True))
    if len(data)!=w*h or not (0<w<=2048 and 0<h<=1024):
        raise ValueError("invalid title intensity map")
    # RNLayer2D fits the unscaled image aspect inside the viewport first.
    scale=min(1080/h,1920/w)
    dx,dy=(s*k*scale for s,k in zip(layer["size"],(w,h)))
    left=layer["center"][0]*1920
    top=layer["center"][1]*1080-dy/2
    x0,y0=math.ceil(left-.5),math.ceil(top-.5)
    width,height=math.ceil(left+dx-.5)-x0,math.ceil(top+dy-.5)-y0
    def taps(i,offset,size,n):
        v=max(0.,min(n-1,(i+.5-offset)*n/size-.5))
        lo=math.floor(v)
        return lo,min(n-1,lo+1),v-lo
    xs=[taps(x,left,dx,w) for x in range(x0,x0+width)]
    mask=bytearray()
    for y in range(y0,y0+height):
        a,b,v=taps(y,top,dy,h)
        for i,j,u in xs:
            p=data[a*w+i]*(1-u)+data[a*w+j]*u
            q=data[b*w+i]*(1-u)+data[b*w+j]*u
            mask.append(round(p*(1-v)+q*v))
    return (x0,y0,width,height),mask


def export(root,out,dxc,native_root=None):
    assembly=film.load(root)
    out.mkdir(parents=True,exist_ok=True)
    (out/"score.nwas").write_bytes(assembly.score)
    resources=[(10,out/"score.nwas")]
    revision=subprocess.check_output(["git","rev-parse","HEAD"],cwd=root,text=True).strip() if native_root else None
    def package(pair):
        number,cue=pair
        spec=json.loads((root/cue.manifest).read_bytes())
        if native_root:
            role=native_root/"targets"/spec["id"]
            candidate=role/"arms/common/common.nwp"
            if candidate.exists():
                arm=json.loads((role/"build.json").read_bytes())["arms"]["common"]
                if arm["revision"]!=revision:raise ValueError("foreign native package: "+spec["id"])
                expected=arm["package_sha256"]
                if sha256(candidate.read_bytes()).hexdigest()!=expected.removeprefix("sha256:"):
                    raise ValueError("native package hash mismatch: "+spec["id"])
                return number,candidate
        graph=out/(spec["id"]+".nwgraph")
        graph.write_text(nw13_film.import_graph(json.loads((root/spec["geometry"]).read_bytes()),
            json.loads((root/spec["scene"]).read_bytes()),spec,source_name=spec["graph"]),encoding="utf-8",newline="\n")
        dest=graph.with_suffix(".nwp")
        compiler.compile_package(graph,dest,dxc_executable=dxc,allow_unpinned_dxc=False)
        return number,dest
    # Prime the shared native digest tool before concurrent compiles.
    if not native_root:compiler._ensure_nw02_digest_binary()
    with ThreadPoolExecutor(max_workers=2) as pool:
        resources.extend(pool.map(package,enumerate(assembly.cues,100)))
    layers=assembly.title_layers
    if len(layers)!=len(assembly.overlays):raise ValueError("missing title layers")
    titles=[]
    for i,(layer,cue) in enumerate(zip(layers,assembly.overlays)):
        if (layer["id"],layer["start"],layer["end"])!=(cue.id,cue.frame_begin,cue.frame_end):
            raise ValueError("title source clock mismatch")
        if layer["fade"]!=[0,.1,.9,1]:raise ValueError("unexpected fade envelope")
        rect,mask=title_pixels(layer)
        path=out/(cue.id+".mask");path.write_bytes(mask);resources.append((200+i,path))
        titles.append((200+i,cue.frame_begin,cue.frame_end,*rect))
    def rows(values):return ",\n".join("    {"+",".join(map(str,row))+"}" for row in values)
    header='''#pragma once
struct Cue { int resource; unsigned begin,end; const char* name; };
struct Title { int resource; unsigned begin,end; int x,y,width,height; };
constexpr Cue cues[] = {\n'''+rows((100+i,c.frame_begin,c.frame_end,json.dumps(c.id,ensure_ascii=True)) for i,c in enumerate(assembly.cues))+"\n};\n"
    header+="constexpr Title titles[] = {\n"+rows(titles)+"\n};\n"
    header+=f"constexpr unsigned presentationEnd={assembly.coda.frame_end};\n"
    header+="constexpr wchar_t credit[]=L"+json.dumps(assembly.coda_title)+";\n"
    header+="constexpr unsigned scoreEnd="+str(assembly.coda.frame_begin)+";\n"
    (out/"cube_assets.h").write_text(header,encoding="ascii")
    (out/"cube_assets.rc").write_text('#pragma code_page(65001)\n'+"".join(f'{i} RCDATA "{p.resolve().as_posix()}"\n' for i,p in resources),encoding="utf-8")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--dxc",required=True)
    parser.add_argument("--native-root",type=Path)
    args=parser.parse_args()
    export(Path(__file__).resolve().parents[1],args.out,args.dxc,args.native_root)
