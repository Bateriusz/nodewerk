"""Serialize independent CPU floats alongside (not reconstructed from) display previews."""
import array
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import nw08_editor

def key(graph,tick,size):
    return (hashlib.sha256(nw08_editor.emit_graph_text(graph).encode()).hexdigest(),tick,tuple(size))
def doubles(image):
    a=array.array("d",image)
    if sys.byteorder!="little":a.byteswap()
    return a.tobytes()
def make(repo,path):
    import nw13_production as prod
    path.mkdir(parents=True)
    document=prod.load_production(repo, 'fixtures/nw13/hotel_corridor.production.json')
    records=[]
    def save(graph,tick,size,image):
        relative=f"frame-{tick}.f64le";data=doubles(image); (path/relative).write_bytes(data)
        records.append({"graph":key(graph,tick,size)[0],"tick":tick,"size":size,"file":relative,"sha256":hashlib.sha256(data).hexdigest()})
    prod.render_evidence(repo,document,output_dir='build/nw13-evidence', frame_sink=save)
    obj={"format":"graph-cpu-f64le-v1","revision":subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip(),"frames":records}
    (path/"oracle.json").write_text(json.dumps(obj,indent=2)+"\n",encoding="utf-8")
def load(path,graph,ticks,size,revision):
    data=json.loads((path/"oracle.json").read_text());rows=data["frames"]
    if (data.get("format")!="graph-cpu-f64le-v1" or data.get("revision")!=revision
            or sorted(r["tick"] for r in rows)!=sorted(set(ticks))):raise ValueError("stale/incomplete CPU reference")
    result={}
    for r in rows:
        k=key(graph,r["tick"],size)
        if (r["graph"]!=k[0] or tuple(r["size"])!=tuple(size) or r["file"]!=f"frame-{r['tick']}.f64le"):raise ValueError("CPU semantic identity mismatch")
        raw=(path/r["file"]).read_bytes()
        if len(raw)!=8*4*size[0]*size[1] or hashlib.sha256(raw).hexdigest()!=r["sha256"]:raise ValueError("CPU pixels corrupt")
        a=array.array("d");a.frombytes(raw)
        if sys.byteorder!="little":a.byteswap()
        if not all(map(math.isfinite,a)) or any(v!=1. for v in a[3::4]):raise ValueError("CPU pixels invalid")
        result[k]=a
    return result
if __name__=="__main__":make(Path.cwd(),Path(sys.argv[1]))
