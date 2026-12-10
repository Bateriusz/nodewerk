/** Independent source-space construction for the shared NW-20 splitter. */
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";
import { bindStatic, floatWord, readPinned } from "./inspect_reference.mjs";

const f = Math.fround;
const dot = (a,b) => a[0]*b[0]+a[1]*b[1]+a[2]*b[2];
const dot32 = (a,b) => f(f(f(a[0]*b[0])+f(a[1]*b[1]))+f(a[2]*b[2]));
const sub = (a,b) => a.map((v,i)=>v-b[i]);
const cross = (a,b) => [a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
const clamp = (x,lo,hi) => Math.min(hi,Math.max(lo,x));
const equal3 = (a,b) => a.every((v,i)=>Math.abs(v-b[i])<=2e-13);
const scaled = (a,n) => a.map(v=>v*n);

// This is the pinned sRandomMT word stream, which is not the standard
// Mersenne Twister seed recurrence or twist. The low 32 bits are explicit.
export function pinnedWords(seed) {
  assert.ok(Number.isInteger(seed) && seed>=0 && seed<=0xffffffff);
  const state=new Uint32Array(624);
  let u=seed;
  for(let i=0;i<state.length;i++){
    state[i]=u;
    u=Math.imul(1812433253,u^((u>>>30)+i))>>>0;
  }
  let at=state.length;
  return ()=>{
    if(at===state.length){
      for(let i=0;i<state.length;i++){
        const next=state[(i+1)%624], high=state[i]>=2**31?2**31:0;
        const sign=next%2 ? 0x9908b0df : 0;
        state[i]=state[(i+397)%624] ^ (high+next%2**31) ^ sign;
      }
      at=0;
    }
    let v=state[at++];
    for(const [shift,mask] of [[-11,0xffffffff],[7,0x9d2c5680],[15,0xefc60000],[-18,0xffffffff]])
      v^=mask & (shift<0?v>>>-shift:v<<shift);
    return v>>>0;
  };
}

function normalized(v) {
  const d=dot32(v,v);
  return d>f(1e-12) ? v.map(x=>f(x*f(1/f(Math.sqrt(d))))) : [1,0,0];
}

function randomPlane(faces, next) {
  const lo=[Infinity,Infinity,Infinity], hi=[-Infinity,-Infinity,-Infinity];
  for(const face of faces)for(const p of face)for(let k=0;k<3;k++){
    lo[k]=Math.min(lo[k],p[k]); hi[k]=Math.max(hi[k],p[k]);
  }
  const span=lo.map((v,k)=>f((f(hi[k])-f(v))*.5));
  const middle=lo.map((v,k)=>f(f(f(v)+f(hi[k]))*.5));
  const fraction = m=>f(f(f(next())*m)*2**-32);
  let direction;
  do {
    direction=Array.from({length:3},()=>f(fraction(2)-1));
  } while(dot32(direction,direction)>1 || !dot32(direction,direction));
  const n=normalized(direction);
  const r=dot32(span,n.map(Math.abs));
  const planeOffset=f(f(r*f(fraction(2)-1))-dot32(middle,n));
  return [...n,planeOffset];
}

function squareBox(half) {
  const faces=[];
  for(let k=0;k<3;k++)for(const side of [-1,1]){
    const a=(k+1)%3,b=(k+2)%3;
    const points=[[-1,-1],[1,-1],[1,1],[-1,1]].map(([u,v])=>{
      const p=[0,0,0];
      p[k]=half[k]*side;p[a]=half[a]*u;p[b]=half[b]*v*side;
      return p;
    });
    faces.push(points);
  }
  return faces;
}

export function volume(faces) {
  let total=0;
  for(const face of faces){
    const first=face[0];
    for(let i=1;i<face.length-1;i++)total+=dot(first,cross(face[i],face[i+1]));
  }
  return total/6;
}

function dedupe(points) {
  const out=[];
  for(const p of points)if(!out.some(q=>equal3(p,q)))out.push(p);
  return out;
}

function capPolygon(points,n) {
  const unique=dedupe(points);
  if(unique.length<3)throw new Error("split cap has fewer than three unique vertices");
  const middle=[0,1,2].map(k=>unique.reduce((s,p)=>s+p[k],0)/unique.length);
  const basis = Math.abs(n[0])<.9 ? [1,0,0] : [0,1,0];
  const u=cross(n,basis),v=cross(n,u);
  return unique.map(p=>({p,angle:Math.atan2(dot(sub(p,middle),v),dot(sub(p,middle),u))}))
    .sort((a,b)=>a.angle-b.angle).map(q=>q.p);
}

// Clip each already oriented face against both halfspaces. The cap comes
// from shared edge intersections, not from an unbounded generated plane.
export function splitSolid(faces,plane,epsilon) {
  const n=plane.slice(0,3), off=plane[3];
  const signed=p=>dot(p,n)+off;
  const values=faces.flatMap(face=>face.map(signed));
  if(values.every(x=>x>=-epsilon))return [null,faces];
  if(values.every(x=>x<=epsilon))return [faces,null];
  const groups=[[],[]], edge=[];
  for(const face of faces){
    const portions=[[],[]];
    let a=face.at(-1), da=signed(a);
    for(const b of face){
      const db=signed(b);
      if(da*db<0){
        const t=da/(da-db);
        const point=a.map((x,k)=>x+(b[k]-x)*t);
        portions[0].push(point);portions[1].push(point);edge.push(point);
      }
      if(db<=0)portions[0].push(b);
      if(db>=0)portions[1].push(b);
      if(!db)edge.push(b);
      a=b;da=db;
    }
    for(let i=0;i<2;i++){
      const polygon=dedupe(portions[i]);
      if(polygon.length>=3)groups[i].push(polygon);
    }
  }
  const cap=capPolygon(edge,n);
  groups[0].push(cap);groups[1].push(cap.slice().reverse());
  return groups;
}

export function readSplitter(root=process.cwd()){
  const {docs,catalog}=readPinned(root),g=bindStatic(docs[0],catalog),who="splittercube";
  assert.equal(g.stores.get(who),"p06/s017");
  const ids=g.closure(g.stores.get(who));
  assert.deepEqual(ids,["p06/s009","p06/s010","p06/s011","p06/s012","p06/s013","p06/s014","p06/s015","p06/s016","p06/s017"]);
  const n=id=>g.byId.get("p06/s"+id);
  const edges=(id,sources)=>assert.deepEqual(g.edges.get("p06/s"+id).map(x=>x.source),sources.map(x=>"p06/s"+x));
  for(const [id,type,inputs] of [
    ["009","BSPToMesh",["012"]],["010","Transform",["016"]],["011","Cube",[]],
    ["012","SliceAndDice",["013"]],["013","FromMesh",["011"]],
    ["014","Multiply",["009"]],["015","Multiply",["014"]],["016","Multiply",["015"]],["017","Store",["010"]],
  ]){
    assert.equal(n(id).name,type);edges(id,inputs);
  }
  const cube=n("011").parameters, cut=n("012").parameters, pose=n("010").parameters.map(floatWord);
  assert.deepEqual(cube.slice(0,3),[1,1,1]);
  assert.deepEqual(n("009").parameters,[0]); // no exploding fragment vertices
  assert.deepEqual(n("013").parameters,[3]); // 2e-5 halfspace classification
  assert.equal(cut.length,5);
  for(const [id,delta] of [["014",[0,1,0]],["015",[1,0,0]],["016",[0,0,1]]]){
    const m=n(id).parameters;
    assert.deepEqual(m.slice(0,9).map(floatWord),[1,1,1,0,0,0,...delta]);
    assert.deepEqual(m.slice(9),[2,1]);
  }
  assert.deepEqual(pose.slice(3),[0,0,0,0,0,0,0]);
  assert.ok(pose[0]===pose[1] && pose[1]===pose[2]);
  return {sourceRecords:ids,seed:cut[3],sourceSplitBudget:cut[4],edges:cut.slice(0,2).map(floatWord),
    probability:floatWord(cut[2]),cube:cube.slice(3).map(floatWord),scale:pose[0],epsilon:f(2e-5)};
}

export function construct(spec){
  const next=pinnedWords(spec.seed), model=squareBox(scaled(spec.cube,.5)), planes=[], leaves=[];
  const volumes=spec.edges.map(x=>f(f(x*x)*x));
  const threshold=f(clamp(spec.probability*.5,0,.45));
  let attempts=0,oneSide=0,maxDepth=0;
  function walk(faces,depth) {
    maxDepth=Math.max(maxDepth,depth);
    for(;;){
      // Geometry sums and polygon clipping are independent, modern
      // evaluation. Source stochastic probability decisions use f32.
      const size=f(volume(faces));
      if(!(size>0) || !Number.isFinite(size))throw new Error("invalid fragment volume");
      const factor=f(clamp(f(f(size-volumes[0])/f(volumes[1]-volumes[0])),0,1));
      const chance=f(threshold+f(f(1-threshold)*f(Math.pow(factor,f(1/3)))));
      const cut=size>=volumes[1] || f(f(next())*2**-32)<chance;
      if(!cut){leaves.push(faces);return -1;}
      // Fail closed rather than imply that a capped diagnostic is the
      // complete pinned model. The observed reference stays far below this.
      if(++attempts>spec.sourceSplitBudget || depth>=256)
        throw new Error("seeded source model did not fit its validation bound");
      const plane=randomPlane(faces,next),[back,front]=splitSolid(faces,plane,spec.epsilon);
      if(!back || !front){oneSide++;continue;}
      const index=planes.length;
      planes.push(null);
      const a=walk(back,depth+1), b=walk(front,depth+1);
      planes[index]={plane,negative:a,positive:b};
      return index;
    }
  }
  assert.equal(walk(model,0),0);
  const sum=leaves.reduce((a,x)=>a+volume(x),0);
  if(Math.abs(sum-volume(model))>2e-10)throw new Error("fragment volume is not conserved");
  return {planes,leaves,attempts,oneSide,maxDepth,volume:sum};
}

export function replicaCenters(spec) {
  const size=spec.cube;
  const copies=[];
  for(const z of [-1,1]) for(const x of [-1,1]) for(const y of [-1,1])
    copies.push([x*size[0]/2,y*size[1]/2,z*size[2]/2]);
  return copies;
}

// Independent compact ray proof. All comparisons use absolute ray t;
// the cube envelope and ancestor halfspaces are closed, the caller's
// far plane is exclusive, and only the outward cube ENTRY may shade.
export function previewTrace(spec,model,origin,ray,begin,end,accepts=()=>true){
  let best=null,visited=0;
  let copy=-1;
  for(const offset of replicaCenters(spec)){
    copy++;
    const o=origin.map((v,k)=>v/spec.scale-offset[k]);
    const d=scaled(ray,1/spec.scale);
    let enter=-Infinity, leave=Infinity, side=-1, sign=0;
    for(let k=0;k<3;k++){
      const box=spec.cube[k]/2;
      if(!d[k]){
        if(Math.abs(o[k])>box) {enter=Infinity;break;}
        continue;
      }
      const a=(-box-o[k])/d[k],b=(box-o[k])/d[k];
      const first=Math.min(a,b),last=Math.max(a,b);
      if(first>enter){enter=first;side=k;sign=-Math.sign(d[k]);}
      leave=Math.min(leave,last);
    }
    const a=Math.max(enter,begin),b=Math.min(leave,end);
    if(!(a<=b) || (best && a>best.distance))continue;
    const commit=(t,n,id)=>{
      if(!(t>=begin && t<end) ||
         (best && (t>best.distance || (t===best.distance && (copy>best.copy || (copy===best.copy && id>=best.id))))))return;
      const p=origin.map((v,k)=>v+t*ray[k]);
      if(accepts(p,t,n))best={distance:t,point:p,normal:n,copy,id};
    };
    if(enter>=begin && side>=0){
      const n=[0,0,0];n[side]=sign;commit(enter,n,0);
    }
    const pending=[[0,a,b]];
    while(pending.length){
      const [code,lo,hi]=pending.pop();
      if(code<0 || lo>hi || (best && lo>best.distance))continue;
      visited++;
      const {plane,negative,positive}=model.planes[code];
      const direction=dot(plane,d),offset=dot(plane,o)+plane[3];
      if(!direction){
        if(offset>=0)pending.push([positive,lo,hi]);
        if(offset<=0)pending.push([negative,lo,hi]);
        continue;
      }
      const cut=-offset/direction;
      const before=direction>0?negative:positive,after=direction>0?positive:negative;
      if(cut>hi){pending.push([before,lo,hi]);continue;}
      if(cut<lo){pending.push([after,lo,hi]);continue;}
      commit(cut,scaled(plane.slice(0,3),-Math.sign(direction)),code+1);
      // The seam belongs to both children. Keep equal-t alternatives;
      // geometrically nearer accepted material cannot hide a prior cut.
      pending.push([after,cut,hi],[before,lo,cut]);
    }
  }
  return {hit:best,visited};
}

export function planeStream(model){
  const x=model;
  const data=Buffer.alloc(x.planes.length*24);
  for(const [i,p] of x.planes.entries()){
    p.plane.forEach((v,k)=>data.writeFloatLE(v,24*i+4*k));
    data.writeInt32LE(p.negative,24*i+16);data.writeInt32LE(p.positive,24*i+20);
  }
  return data;
}

export function manifest(root=process.cwd()){
  const spec=readSplitter(root), x=construct(spec),data=planeStream(x);
  const random=pinnedWords(spec.seed);
  return {format:"nw20.splitter-source-witnesses.v1",revision:"8c8f82c2ae01133370e649bbc05916e7aceecadd",
    model:"independent convex clipping of pinned cube/seed/probability; not an original runtime mesh dump",spec,
    firstRandomWords:Array.from({length:8},random),
    cuts:x.planes.length,leaves:x.leaves.length,attempts:x.attempts,oneSidedAttempts:x.oneSide,
    maxDepth:x.maxDepth,volume:x.volume,firstPlanes:x.planes.slice(0,3),
    orderedSplitEncodingSha256:createHash("sha256").update(data).digest("hex")};
}

if(process.argv[1]&&pathToFileURL(resolve(process.argv[1])).href===import.meta.url)
  process.stdout.write(JSON.stringify(manifest(),null,2)+"\n");
