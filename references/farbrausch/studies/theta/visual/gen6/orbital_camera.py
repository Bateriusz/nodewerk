"""Rebuild/apply the direct Generation 6 viewport pose; never generate scene art."""
from hashlib import sha256
import argparse
import json
from pathlib import Path
import struct
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import source_pose

ASSET=HERE/"orbital-camera.json"
PROJECT="abe5e5e1cfb4a92635a1ba7a6e607c2b187f582ab87cf909d5d18b36d30c2f48"
PRIOR="a3d35d0ef045bd800cbd2f3d1c00cca4eac4f7fb1b86f463f5953aea4d49806c"
SPANS=((253296,253492,"campos6",3),(253124,253296,"camrot6",2))
WINDOW=(160,48)
START=(160*480000+22)//23
DURATION=(208*480000+22)//23-START

def need(ok,message):
    if not ok: raise ValueError("Generation 6: "+message)

def controls(raw):
    need(sha256(raw).hexdigest()==PROJECT,"different original project")
    # Store 828 executes the immediately preceding viewport, in the same column.
    need(struct.unpack_from('<8I',raw,238808)[:6]==(828,160<<16,208<<16,0,0x3f800000,0),"event 3 window")
    for pos,code,y in [(105228,0xc1,21),(105284,0xf0,22),(105628,6,23)]:
        header=struct.unpack_from('<13I',raw,pos)
        need((header[0],header[2],header[3],header[5])==(code,14,y,10),"wrong connected direct viewport")
    need(raw[105684:105695]==b'generation6',"wrong named event gate")
    prog=struct.unpack_from('<18I',raw,105284+56)
    need(prog[0:2]==(3,3) and prog[11:15]==(0,0,0x3f800000,0x3f800000),"changing lens")
    p=105284+56+18*4;ops=[]
    for _ in range(6):
        x,y,w,code,arg,kind,auto,res=struct.unpack_from('<8I',raw,p);p+=32
        need(w==3 and auto==res==0 and kind in (0,4,5),"unknown VM operation")
        operand=None
        if kind==4:
            n,=struct.unpack_from('<I',raw,p);p+=4
            operand=raw[p:p+n].decode('ascii');p+=(n+3)&~3
        ops.append((x,y,code,arg,kind,operand))
    need(p==105628 and ops==[(1,1,2,0,0,None),(7,1,2,0,0,None),
        (1,2,0x19,0,4,'camrot6'),(7,2,0x19,0,4,'campos6'),
        (1,3,0x97,3,5,None),(7,3,0x97,6,5,None)],"not two event-local XYZ pose stores")
    return source_pose.load(raw,SPANS)

def author(raw):
    axes=controls(raw)
    eye,target=source_pose.tracks(axes,{0,DURATION},START,DURATION,lambda _:0,window=WINDOW)
    return dict(position=eye["keys"][0]["value"],target=target["keys"][0]["value"],
                position_track=eye,target_track=target)

def apply(peer_text):
    need(sha256(peer_text.encode()).hexdigest()==PRIOR,"reconcile prior staged peer before replacing pose")
    row,=[r for r in peer_text.splitlines() if r.startswith("  param scene ")]
    scene=json.loads(json.loads(row[len("  param scene "):]))
    shot,=scene["cameras"][0]["shots"]
    need((shot["id"],shot["start_tick"],shot["end_tick"],shot["up"])==("orbital_transit",0,DURATION,[0,1,0]),"unexpected shot")
    before=shot["projection"]
    need(abs(before["fov_degrees"]-58.71550708558255)<1e-10,"wrong inherited direct lens")
    asset=ASSET.read_text(encoding="utf-8")
    need(sha256(asset.encode()).hexdigest()=="1607ea1e8f68449713cd3c9ded1528441603c394c55c7534f615d61abbcf4918","incorrect derived editable pose")
    fields=json.loads(asset)
    need(set(fields)=={"position","target","position_track","target_track"},"not an isolated camera pose")
    shot.update(fields)
    replacement="  param scene "+json.dumps(json.dumps(scene,sort_keys=True,separators=(",",":"),allow_nan=False))
    return peer_text.replace(row+"\n",replacement+"\n",1)

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('source',type=Path)
    p.add_argument('--write',type=Path);args=p.parse_args()
    fields=author(args.source.read_bytes())
    if args.write:
        with args.write.open('x',encoding='utf-8',newline='\n') as f:
            json.dump(fields,f,separators=(',',':'),sort_keys=True,allow_nan=False);f.write('\n')
    else:need(json.loads(ASSET.read_text(encoding='utf-8'))==fields,"checked-in pose differs")
