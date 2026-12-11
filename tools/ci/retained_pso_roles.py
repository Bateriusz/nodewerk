"""Independent NW-191 role relationships and observed PSO receipts.

This is not another shader builder. The offline verifier supplies source-derived
variant identities; the collector checks the same relationships and exact native
operation prefixes against the authenticated execution specs.
"""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import struct
import retained_pso_batch as batch

HOSTED={"host-N01","host-N02","host-N03","host-words","host-bad-words","host-bad-geometry","host-bad-root","host-trivial"}

def need(ok,msg):
    if not ok: raise ValueError(msg)

def digest(raw):return hashlib.sha256(raw).hexdigest()

def blob(raw,suffix):return "blobs/"+digest(raw)+suffix

def pair(row):return ("blobs/"+row["root_sha256"]+".root","blobs/"+row["dxil_sha256"]+".dxil")

def exact_pair(row):
    a,b=pair(row)
    return [["R",str(row["ordinal"]),str(row["root"]),a],
            ["P",str(row["ordinal"]),str(row["shader"]),str(row["root"]),b]]

def simple_pair(a,b):
    return [["R","0","1",a],["P","0","1","1",b]]

def projection(rows):
    return [["R",str(r["ordinal"]),str(r["root"]),"blobs/"+r["root_sha256"]+".root"] if r["op"]=="root" else
            ["P",str(r["ordinal"]),str(r["shader"]),str(r["root"]),"blobs/"+r["dxil_sha256"]+".dxil"] for r in rows]

def read_spec(root,row):
    return [line.split() for line in (root/row["argv"][2]).read_text(encoding="ascii").splitlines()]

def check_probe_binding(root,row,want,ops,id_):
    need(row==want and read_spec(root,row)==ops,"role relationship differs: "+id_)

def verify_roles(root,e,original,v):
    """Check all relationships without calling Builder.generate."""
    cases=e["cases"];host=e["hosted"]
    need(set(cases)=={c.id for c in batch.CASES} and set(host)==HOSTED and not set(cases)&set(host),"role inventory differs")
    rows={**cases,**host}
    p0=original["profiles"]["P0/FHD"];p1=original["profiles"]["P1/FHD"]
    f0=p0["roles"]["G1"];f1=p1["roles"]["G1"];g2=p1["roles"]["G2"];k=original["profiles"]["K/FHD"]["roles"]["K"]
    need((f0["ordinal"],f0["shader"],f0["root"],f1["ordinal"],f1["shader"],f1["root"])==(200,85,2,265,112,2)
         and f0["dxil_sha256"]==f1["dxil_sha256"]==batch.RED_DXIL_SHA and f0["root_sha256"]==f1["root_sha256"]==batch.RED_ROOT_SHA,"historical failing identity differs")
    A,AP,T,W=(v["roots"][x] for x in ("A","AP","T","W"))
    need(A==pair(f0)[0]==pair(f1)[0]==pair(g2)[0] and A!=AP,"base and expanded root identity differs")
    checked=set()
    def probe(id_,ops,backend="HW",policy="hold",g=None,recipe="-",kind="geometry",negative=None):
        row=rows[id_];checked.add(id_)
        if g is None:
            expected=None;neutral=False
        else:
            expected=g["expected"];neutral=g["neutral"]
            ops=ops+[["D",kind,str(g["count"]),recipe,"work/"+id_+".bin"]]
        want={"argv":["bin/nw191_pso_probe.exe",backend,"specs/"+id_+".txt",policy],
              "kind":"probe","expected":expected,"neutral":neutral}
        if negative is not None:want["negative"]=negative
        check_probe_binding(root,row,want,ops,id_)
    for id_,source,kind in (("H02","P0","ordinary"),("H03","P1","ordinary"),("C01","P1","context"),("C02","P0","context")):
        argv=[source+"/FHD/nodewerk-player.exe"] if kind=="ordinary" else ["bin/nw191_context.exe","context",source+"/FHD/film.nwp"]
        need(rows[id_]=={"argv":argv,"kind":kind,"expected":None,"neutral":False},"original executable role differs: "+id_)
        checked.add(id_)
    for id_,row,backend in (("I02",k,"HW"),("I03",f0,"HW"),("I04",f1,"HW"),
        ("I07",p1["roles"]["receiver"],"HW"),("D01",f0,"HW+debug"),("D02",f1,"HW+debug"),
        ("D04",f0,"WARP"),("D05",f1,"WARP"),("X01",f0,"HW")):
        probe(id_,exact_pair(row),backend)
    trivial=v["trivial"]
    for id_,backend in (("I01","HW"),("D03","WARP"),("host-trivial","WARP")):
        probe(id_,simple_pair(T,trivial["dxil"]),backend,g=trivial,kind="trivial")
    for id_,row,name in (("I05",f1,"G1"),("I06",g2,"G2")):
        probe(id_,exact_pair(row),g=v["geometry"][name])
    for id_,name,root_name,opt,expanded in (
        ("N01","N",A,"static_O2",False),("N02","N",AP,"static_O2",True),("N03","N",AP,"srv_O2",True),
        ("R01","G1",A,"static_O2",False),("R02","G1",AP,"static_O2",True),("R03","G1",AP,"srv_O2",True),("R04","G1",A,"static_O1",False),
        ("R05","G2",A,"static_O2",False),("R06","G2",AP,"static_O2",True),("R07","G2",AP,"srv_O2",True),("R08","G2",A,"static_O1",False)):
        g=v["geometry"][name];ops=simple_pair(root_name,g[opt]);recipe=g["recipe"] if expanded else "-"
        probe(id_,ops,g=g,recipe=recipe)
        if name=="N":probe("host-"+id_,ops,"WARP",g=g,recipe=recipe)
    for i in range(1,9):
        id_=f"S{i:02d}";g=v["geometry"][id_]
        probe(id_,simple_pair(A,g["static_O2"]),g=g)
    for id_,source,policy in (("O01",p0,"reuse"),("O02",p1,"reuse"),("O03",p1,"release")):
        probe(id_,projection(source["projection"]),policy=policy)
    roots=[["R","0",str(f1["root"]),pair(f1)[0]],["R","1",str(g2["root"]),pair(g2)[0]]]
    psos=[exact_pair(x)[1] for x in (f1,g2)]
    probe("O04",roots+psos);probe("O05",roots+psos[::-1])
    need(rows["H01"]=={"kind":"unavailable","reason":batch.H01_REASON,"evidence":batch.H01_EVIDENCE},"H01 disposition differs")
    checked.add("H01")
    keys=("dxil_sha256","dxil_bytes","root_sha256","root_bytes","target","entry","group","root_dword_cost","root_layout")
    for i,(profile,g) in enumerate(((p,g) for p in ("QHD","UHD") for g in ("G1","G2")),1):
        id_=f"E{i:02d}";a=p1["roles"][g];b=original["profiles"]["P1/"+profile]["roles"][g]
        equal=all(a[x]==b[x] for x in keys)
        proof={"baseline":a,"candidate":b,"status":"ALIAS_BYTE_EQUAL" if equal else "REQUIRES_EXECUTION"}
        need(original["extent_roles"][id_]==proof,"extent provenance differs")
        if equal:
            need(rows[id_]=={"kind":"byte_identity","proof":proof},"extent alias differs");checked.add(id_)
        else:probe(id_,exact_pair(b))
    words=v["words"];n=v["geometry"]["N"]
    probe("host-words",simple_pair(W,words["dxil"]),"WARP",g=words,recipe=n["recipe"],kind="words")
    probe("host-bad-words",simple_pair(W,words["dxil"]),"WARP",g=words,recipe=v["mutated"],kind="words",negative="readback")
    probe("host-bad-geometry",simple_pair(AP,n["srv_O2"]),"WARP",g=n,recipe=v["mutated"],negative="readback")
    probe("host-bad-root",simple_pair(blob(b"invalid serialized root",".root"),trivial["dxil"]),"WARP",negative="root")
    need(checked==set(rows),"unchecked role relationship")

def payloads(root,ops):
    """Expected ordered payload identities from actual authenticated spec bytes."""
    result=[]
    for op in ops:
        if op[0] not in ("R","P"):continue
        ordinal,id_=map(int,op[1:3])
        rid=id_ if op[0]=="R" else int(op[3])
        raw=(root/op[-1]).read_bytes()
        result.append(dict(event="payload",ordinal=ordinal,operation="root" if op[0]=="R" else "compute",
                           id=id_,root=rid,bytes=len(raw),sha256=digest(raw)))
    return result

def probe_receipt(root,row,trace,exit_code):
    """Bind each root/compute call and result to its expected ordered prefix.

    Typed failure at the final observed call is valid; success requires the
    entire sequence and dispatch witness. No missing or substituted hash can
    be repaired by the process exit code.
    """
    ops=read_spec(root,row);want=payloads(root,ops)
    actual=[t for t in trace if t["event"]=="payload"]
    if not actual or len(actual)>len(want) or actual!=want[:len(actual)]:return False
    indices=[i for i,t in enumerate(trace) if t["event"]=="payload"]
    seen=set();retained=0
    for i,p in enumerate(actual):
        window=trace[indices[i]+1:indices[i+1] if i+1<len(indices) else len(trace)]
        name="CreateRootSignature" if p["operation"]=="root" else "CreateComputePipelineState"
        calls=[t for t in window if t["event"]=="call" and t["operation"]==name]
        if len(calls)!=2:return False
        a,b=calls
        if [a["phase"],b["phase"]]!=["begin","end"] or any(
            t["ordinal"]!=p["ordinal"] or t["id"]!=p["id"] or t["root"]!=p["root"] for t in calls
        ) or b["seq"]<=a["seq"]:return False
        failed=b["hr"]>=0x80000000
        if p["operation"]=="compute":
            psos=[t for t in window if t["event"]=="pso"]
            reused=row["argv"][3]=="reuse" and (p["root"],p["sha256"]) in seen
            if len(psos)!=1 or any(psos[0][key]!=p[key] for key in ("ordinal","id","root")) or psos[0]["hr"]!=b["hr"] or psos[0]["reused"]!=int(reused) or psos[0]["retained_before"]!=retained:return False
            if not failed:
                seen.add((p["root"],p["sha256"]))
                if row["argv"][3]!="release":retained+=1
        if failed:
            return i==len(actual)-1 and exit_code==(41 if p["operation"]=="root" else 42) and not any(t["event"]=="completed" for t in trace)
    if len(actual)!=len(want):return False
    dispatches=[op for op in ops if op[0]=="D"]
    expected_dispatch=[]
    for op in dispatches:
        raw=b"" if op[3]=="-" else (root/op[3]).read_bytes()
        expected_dispatch.append(dict(event="dispatch_input",ordinal=want[-1]["ordinal"],operation=op[1],count=int(op[2]),bytes=len(raw),sha256=digest(raw)))
    actual_dispatch=[t for t in trace if t["event"]=="dispatch_input"]
    if actual_dispatch!=expected_dispatch:return False
    if exit_code==0:
        return sum(t["event"]=="completed" for t in trace)==1 and sum(t["event"]=="dispatch_retired" for t in trace)==len(dispatches)
    # A post-PSO dispatch failure is only an observed failure if there is an
    # actual failing native call, not merely an exit from the harness.
    return exit_code==43 and any(op[0]=="D" for op in ops) and any(t["event"]=="call" and t["phase"]=="end" and t["hr"]>=0x80000000 for t in trace)
