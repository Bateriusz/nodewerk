#!/usr/bin/env python3
"""Offline physical RTX experiment. Never uploads anything or changes system settings."""
import argparse, array, hashlib, json, math, os, re, struct, subprocess, sys, time
from pathlib import Path
from datetime import datetime, timezone
from zipfile import ZipFile, ZIP_DEFLATED

ROOT=Path(__file__).resolve().parent
W,H=48,27
FRAME=W*H*16
SLOT=1696
SAMPLE=4800*SLOT
TRACE=SAMPLE+W*H*128
TOTAL=TRACE+5*FRAME
TICK=148800
def sha(data):return hashlib.sha256(data).hexdigest()
def require(value,msg):
    if not value:raise ValueError(msg)
def words(data):return struct.unpack("<"+"I"*(len(data)//4),data)
def rgba(data,opaque=True):
    require(len(data)==FRAME,"frame extent")
    vals=struct.unpack("<"+"f"*(FRAME//4),data)
    require(all(math.isfinite(x) for x in vals),"nonfinite frame")
    if opaque:require(all(x==1. for x in vals[3::4]),"alpha")
    return vals
def metrics(a,b):
    a=rgba(a);b=rgba(b);d=[abs(x-y) for x,y in zip(a,b)]
    mx=max(d);rms=math.sqrt(sum(x*x for x in d)/len(d))
    peaks=sorted(range(W*H),key=lambda p:max(d[4*p:4*p+3]),reverse=True)[:16]
    return {"exact":not any(d),"max":mx,"rms":rms,"pass":mx<=.02 and rms<=.01,
        "different_pixels":sum(any(d[i:i+4]) for i in range(0,len(d),4)),
        "peaks":[{"xy":[p%W,p//W],"a":a[4*p:4*p+4],"b":b[4*p:4*p+4]} for p in peaks]}
def at(data,p):return data[p*16:p*16+16]
def validate_trace(data,final):
    require(len(data)==TOTAL,"trace extent")
    surfaces=[data[TRACE+i*FRAME:TRACE+(i+1)*FRAME] for i in range(5)]
    for i,s in enumerate(surfaces):rgba(s,opaque=i==4)
    require(surfaces[0]==surfaces[1],"predecessor copy mismatch")
    require(surfaces[2]==surfaces[3],"current copy mismatch")
    require(surfaces[4]==final,"final capture mismatch")
    invalid=[];seen=0;ray_count=0;wall_count=0
    for phase in range(2):
        for group in range(24):
            for slot in range(100):
                base=((phase*24+group)*100+slot)*SLOT
                r=words(data[base:base+SLOT]); gx,gy=group%6,group//6
                x,y=gx*8-1+slot%10,gy*8-1+slot//10
                valid=0<=x<W and 0<=y<H
                require(r[:4]==(0x15650001,148400+400*phase,143600+400*phase,slot%64),"sample marker/tick/action/lane")
                require(r[4:10]==(x&0xffffffff,y&0xffffffff,gx,gy,slot,int(valid)),"slot owner")
                if valid and 1<=slot%10<=8 and 1<=slot//10<=8:
                    require(data[base+80:base+96]==at(surfaces[phase*2],y*W+x),"sample emitted RGB/depth join")
                    seen+=1
                for role in range(6):
                    off=base+160+role*256; q=words(data[off:off+256])
                    if q[0]==0:
                        require(not any(q),"unwritten ray has data")
                        continue
                    ray_count+=1
                    require(valid and q[0]==0x156A0001 and q[1]==role and q[3] in (2,3,4),"ray identity/status")
                    if q[15]:invalid.append([phase,group,slot,role,q[15]])
                    for w in (0,1):
                        z=q[24+w*20:44+w*20]
                        if z[0]:
                            wall_count+=1
                            require(z[0]==0x156B0001 and z[1]==w+1 and z[2] in (2,3,4),"wall status")
                        else:require(not any(z),"unwritten wall has data")
    require(seen==2*W*H,"owner coverage")
    for p in range(W*H):
        off=SAMPLE+p*128; q=words(data[off:off+128])
        require(q[:4]==(0x156F0001,TICK,p%W,p//W),"feedback owner/tick")
        require(data[off+16:off+32]==at(surfaces[3],p),"feedback current join")
        require(data[off+80:off+96]==at(surfaces[4],p),"feedback final join")
        require(q[8] in (0,1,2),"feedback status")
        if q[8]:
            x,y=q[9:11];require(x<W and y<H,"prior q")
            prior=at(surfaces[1],y*W+x)
            require(q[11]==words(prior)[3],"prior depth join")
            if q[8]==2:require(data[off+64:off+76]==prior[:12],"prior RGB join")
            else:require(not any(q[16:20]),"unobserved prior RGB")
        else:require(not any(q[16:20]),"unobserved prior RGB")
    return {"surface_sha256":[sha(s) for s in surfaces],"owners":seen,"rays":ray_count,"wall_attempts":wall_count,
            "invalid_candidates":invalid[:100],"invalid_count":len(invalid)}
def differences(a,b):
    result=[]; counts={}
    def add(stage,key,x,y):
        if x==y:return
        counts[stage]=counts.get(stage,0)+1
        if len(result)<100:
            result.append({"stage":stage,"key":key,"a_words":list(words(x)),"b_words":list(words(y))})
    for phase in range(2):
        for g in range(24):
            for s in range(100):
                base=((phase*24+g)*100+s)*SLOT
                for role in range(6):
                    off=base+160+role*256
                    add("ray_and_wall", [phase,g,s,role],a[off:off+256],b[off:off+256])
                for name,offset,size in (("shading",96,48),("tile_dust",48,16),("bloom",64,16),("sample_output",80,16)):
                    add(name,[phase,g,s],a[base+offset:base+offset+size],b[base+offset:base+offset+size])
        for epoch in (phase*2,phase*2+1):
            off=TRACE+epoch*FRAME
            for p in range(W*H):
                add("surface"+str(epoch),[p%W,p//W],a[off+p*16:off+(p+1)*16],b[off+p*16:off+(p+1)*16])
    for p in range(W*H):
        off=SAMPLE+p*128
        add("feedback",[p%W,p//W],a[off:off+128],b[off:off+128])
    return {"counts":counts,"first_records_in_scan_order":result}
def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--adapter",help="Optional actual DXGI LUID HIGH:LOW")
    ap.add_argument("--repeats",type=int,default=3,choices=range(2,7))
    args=ap.parse_args()
    require(os.name=="nt","Windows physical RTX required")
    meta=json.loads((ROOT/"bundle.json").read_text())
    require(meta["format"]=="nw156-diagnostic-bundle-v1","bundle format")
    for name,digest in meta["files"].items():
        path=ROOT/name;require(path.is_file() and sha(path.read_bytes())==digest,"bundle mismatch: "+name)
    ticks=meta["qualification_ticks"]
    require(isinstance(ticks,list) and all(type(t) is int and t>=0 for t in ticks)
            and ticks==sorted(set(ticks)) and 1<=len(ticks)<=32 and TICK in ticks,
            "invalid qualification tick set")
    out=ROOT/("NW156-"+datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%SZ"))
    out.mkdir()
    report={"bundle":meta,"observations":[],"comparisons":{},"status":"INCOMPLETE"}
    # Only actual selection from the first child may lock the remaining children.
    adapter=args.adapter.upper() if args.adapter else None
    if adapter:require(re.fullmatch(r"[0-9A-F]{8}:[0-9A-F]{8}",adapter),"LUID syntax")
    try:
        try:
            r=subprocess.run(["nvidia-smi","--query-gpu=name,pci.device_id,driver_version","--format=csv,noheader"],
                capture_output=True,text=True,timeout=10)
            report["nvidia_smi"]=r.stdout.strip() if r.returncode==0 else "unavailable"
        except (OSError,subprocess.TimeoutExpired):report["nvidia_smi"]="unavailable"
        def capture(role,name,tick=TICK):
            nonlocal adapter
            dest=out/name;dest.mkdir(); image=dest/"final.rgba32f"; trace=dest/"trace.bin"
            env=os.environ.copy();env.pop("NODEWERK_NW156_TRACE",None);env.pop("NODEWERK_ADAPTER_LUID",None)
            if adapter:env["NODEWERK_ADAPTER_LUID"]=adapter
            if role=="trace":
                require(tick==TICK,"trace is specialized to the original tick")
                env["NODEWERK_NW156_TRACE"]=str(trace)
            cmd=[str(ROOT/role/"player.exe"),"--tick",str(tick),"--headless","--film-capture",str(image)]
            obs={"role":role,"name":name,"tick":tick,"exe":meta["roles"][role]["exe"],"nwp":meta["roles"][role]["nwp"]}
            report["observations"].append(obs)
            print("Capture",name,flush=True)
            t=time.perf_counter()
            with (dest/"stdout.txt").open("wb") as stdout,(dest/"stderr.txt").open("wb") as stderr:
                try:r=subprocess.run(cmd,cwd=dest,env=env,stdout=stdout,stderr=stderr,timeout=120)
                except subprocess.TimeoutExpired:
                    obs["status"]="timeout";raise ValueError("child timed out: "+name)
            obs["elapsed_seconds"]=time.perf_counter()-t;obs["exit"]=r.returncode
            logs=(dest/"stderr.txt").read_text(errors="replace")+"\n"+(dest/"stdout.txt").read_text(errors="replace")
            ids=re.findall(r"NODEWERK_SELECTED_ADAPTER_LUID=([0-9A-Fa-f]{8}:[0-9A-Fa-f]{8})",logs)
            ds=re.findall(r"NW156_ADAPTER=([0-9A-Fa-f]{8}),([0-9A-Fa-f]{8}),([0-9A-Fa-f]{8}),([0-9A-Fa-f]{8})",logs)
            require(r.returncode==0 and len(ids)==len(ds)==1,"child failed or missing actual adapter: "+name)
            actual=ids[0].upper();vendor,device,subsys,flags=map(lambda x:int(x,16),ds[0])
            require(vendor==0x10DE and not flags&2 and (adapter is None or adapter==actual),"not matched nonsoftware NVIDIA adapter")
            adapter=actual;obs.update(adapter=actual,vendor=vendor,device=device,subsys=subsys,flags=flags)
            raw=image.read_bytes();rgba(raw);obs["frame_sha256"]=sha(raw)
            tr=None
            if role=="trace":
                require(f"NW156_TRACE_RETIRED={TOTAL},31" in logs,"missing retirement")
                tr=trace.read_bytes();obs["trace_sha256"]=sha(tr)
                try:obs["trace_validation"]=validate_trace(tr,raw)
                except ValueError as exc:obs["trace_validation_error"]=str(exc)
            obs["as_receipts"]=[s for s in logs.splitlines() if s.startswith(("NW156_AS=","NW156_AABB=","NW13_AS_COMMITTED_BYTES="))]
            obs["status"]="captured"
            (dest/"receipt.json").write_text(json.dumps(obs,indent=2)+"\n")
            return raw,tr,obs
        common,_,_=capture("common","common")
        a,_,_=capture("dxr-a","dxr-a-first")
        b,_,_=capture("dxr-b","dxr-b-first")
        report["comparisons"]["first_A_B"]=metrics(a,b)
        report["comparisons"]["first_Common_A"]=metrics(common,a)
        report["comparisons"]["first_Common_B"]=metrics(common,b)
        # Seal first files before repeats; never overwrite or replace them.
        (out/"first.json").write_text(json.dumps(report,indent=2)+"\n")
        stocks=[("dxr-a-first",a),("dxr-b-first",b)]
        for i in range(1,args.repeats):
            for role in ("dxr-a","dxr-b"):
                name=f"{role}-repeat-{i}"
                raw,_,_=capture(role,name);stocks.append((name,raw))
                report["comparisons"]["common_"+name]=metrics(common,raw)
        traces=[]
        for i in range(args.repeats):
            raw,tr,obs=capture("trace",f"trace-{i}")
            traces.append((raw,tr,obs))
            report["comparisons"][f"common_trace-{i}"]=metrics(common,raw)
        # A trace clean enough to serve as a comparison must match a good,
        # uninstrumented stock capture bit for bit and pass all operand joins.
        good=[(n,r) for n,r in stocks if metrics(common,r)["pass"]]
        bad=[(n,r) for n,r in stocks if not metrics(common,r)["pass"]]
        clean=[(r,t,o) for r,t,o in traces if "trace_validation" in o and not o["trace_validation"]["invalid_count"] and any(r==s for _,s in good)]
        anomalous=[(r,t,o) for r,t,o in traces if "trace_validation" in o and any(r==s for _,s in bad)]
        if clean and anomalous:
            report["trace_comparison"]=differences(clean[0][1],anomalous[0][1])
            report["status"]="MATCHED_TRACE_DIVERGENCE_CAPTURED"
        elif not bad and len({sha(r) for _,r in stocks})==1:
            report["status"]="INCONCLUSIVE_NOT_REPRODUCED"
        else:
            report["status"]="INCONCLUSIVE_NO_MATCHED_TRACE_PAIR"
        report["stock_distinct_hashes"]=sorted({sha(r) for _,r in stocks})
        # Keep the original incident classification independent of the sweep.
        report["incident_status"]=report["status"]
        sweep={"expected_ticks":ticks,"rows":[],"status":"INCOMPLETE"}
        report["qualification_sweep"]=sweep
        for tick in ticks:
            if tick==TICK:
                c,x,y=common,a,b
            else:
                prefix=f"qualification-{tick:06d}"
                c,_,_=capture("common",prefix+"-common",tick)
                x,_,_=capture("dxr-a",prefix+"-dxr-a",tick)
                y,_,_=capture("dxr-b",prefix+"-dxr-b",tick)
            row={"tick":tick,"common_sha256":sha(c),"dxr_a_sha256":sha(x),"dxr_b_sha256":sha(y),
                 "first_A_B":metrics(x,y),"Common_A":metrics(c,x),"Common_B":metrics(c,y),
                 "A_B_byte_identical":x==y}
            row["pass"]=row["A_B_byte_identical"] and row["Common_A"]["pass"] and row["Common_B"]["pass"]
            sweep["rows"].append(row)
            # Save the first observations before any subsequent tick; never substitute repeats.
            (out/f"qualification-{tick:06d}.json").write_text(json.dumps(row,indent=2)+"\n")
        sweep["failed_ticks"]=[row["tick"] for row in sweep["rows"] if not row["pass"]]
        sweep["status"]="DIVERGENCE_OBSERVED" if sweep["failed_ticks"] else "NO_DIVERGENCE_OBSERVED"
        if sweep["failed_ticks"] and report["status"]=="INCONCLUSIVE_NOT_REPRODUCED":
            report["status"]="INCONCLUSIVE_SWEEP_DIVERGENCE"
    except (OSError,ValueError,RuntimeError,struct.error) as exc:
        report["error"]=str(exc)
        report["status"]="INCOMPLETE_CAPTURE"
    finally:
        report["adapter_luid"]=adapter
        (out/"report.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
        # No raw user paths/hostnames are exported automatically. Retain all
        # originals locally; the owner may share the archive in a private chat.
        archive=out.with_suffix(".zip")
        with ZipFile(archive,"w",compression=ZIP_DEFLATED) as z:
            for f in sorted(out.rglob("*")):
                if f.is_file():z.write(f,f.relative_to(out).as_posix())
        print(report["status"],"\nEvidence:",archive,"\nSHA256:",sha(archive.read_bytes()),flush=True)
    return 0 if report["status"]!="INCOMPLETE_CAPTURE" else 1
if __name__=="__main__":sys.exit(main())
