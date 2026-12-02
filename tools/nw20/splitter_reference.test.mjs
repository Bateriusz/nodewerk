import test from "node:test";
import assert from "node:assert/strict";
import {construct,manifest,pinnedWords,previewTrace,readSplitter,replicaCenters,volume} from "./splitter_reference.mjs";

const spec=readSplitter(),model=construct(spec);
const cross=(a,b)=>[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
const sub=(a,b)=>a.map((v,i)=>v-b[i]);
const dot=(a,b)=>a.reduce((s,v,i)=>s+v*b[i],0);
const magnitude=v=>Math.hypot(...v);

test("trace the pinned seed, connected cube, and conserved eight-copy fragment model",()=>{
  assert.deepEqual(Array.from({length:8},pinnedWords(spec.seed)),
    [1658994839,856641406,1207918216,3907677145,2506888157,4147228152,967666911,3614860873]);
  assert.deepEqual(spec.cube,[1,1,1]);
  assert.deepEqual(spec.edges,[Math.fround(.01),Math.fround(.15)]);
  assert.deepEqual([spec.sourceSplitBudget,spec.seed,spec.scale],[50000,1,Math.fround(9.34)]);
  assert.equal(replicaCenters(spec).length,8);
  assert.equal(model.leaves.length,model.planes.length+1);
  assert.ok(Math.abs(model.volume-1)<2e-10);
  for(const leaf of model.leaves) {
    assert.ok(volume(leaf)>0);
    assert.ok(leaf.flat().every(p=>p.every(x=>Number.isFinite(x) && Math.abs(x)<=.5000000001)));
  }
  const r=manifest(),next=manifest();
  assert.equal(r.cuts,2990);assert.equal(r.maxDepth,42);
  assert.equal(r.attempts-r.oneSidedAttempts,r.cuts);
  assert.deepEqual(r,next);
  assert.equal(r.orderedSplitEncodingSha256,"dff2a14e370a55c725505f2b729656bb02a35950cfa556c21299279de13384fa");
});

function closedPolygonHit(polygon,o,d){
  // Independent convex-face test (not a replay of the tree walker).
  const a=polygon[0];
  let axis=null,length=0;
  for(let i=1;i<polygon.length-1;i++){
    const n=cross(sub(polygon[i],a),sub(polygon[i+1],a)), l=magnitude(n);
    if(l>length){axis=n;length=l;}
  }
  if(!(length>1e-25))return null;
  const normal=axis.map(v=>v/length);
  const den=dot(normal,d);
  if(!(den< -1e-15))return null;
  const t=dot(normal,sub(a,o))/den;
  const p=o.map((v,k)=>v+d[k]*t);
  if(p.some((v,i)=>v<Math.min(...polygon.map(q=>q[i]))-1e-11 || v>Math.max(...polygon.map(q=>q[i]))+1e-11))
    return null;
  if(polygon.some((corner,i)=>{
    const edge=sub(polygon[(i+1)%polygon.length],corner);
    return dot(normal,cross(edge,sub(p,corner))) < -1e-11*magnitude(edge);
  }))return null;
  return {t,p,n:normal};
}

function brute(o,d,near,far,accepts){
  let best=null;
  for(const place of replicaCenters(spec)){
    const u=o.map((v,k)=>v/spec.scale-place[k]),v=d.map(x=>x/spec.scale);
    for(const leaf of model.leaves) for(const face of leaf){
      const h=closedPolygonHit(face,u,v);
      if(!h || !(near<=h.t && h.t<far) || (best && best.t<=h.t))continue;
      if(accepts(o.map((v,k)=>v+h.t*d[k]),h.t,h.n))best=h;
    }
  }
  return best;
}

test("finite directed split contacts match independent clipped polygons, not AABB faces",()=>{
  // Different standpoints: outside, within the fractured volume, almost
  // grazing a guide cut, and a view whose first geometric surface rejects.
  const tests=[
    [[-.3,.5,15],[.07,-.04,-1],.1,50,()=>true],
    [[.5,-1.7,-.3],[-.2,.06,1],.05,30,()=>true],
    [[8.9,.05,-12],[-.000035,.003,1],.001,30,()=>true],
    [[.85,3,14],[-.012,-.2,-1],1.,45,(_p,t)=>t>13.7 && t<22.],
    [[9.45,0,0],[0,0,1],0,28,()=>true],
  ];
  for(const [o,d,near,far,accepts] of tests){
    const modelHit=previewTrace(spec,model,o,d,near,far,accepts),meshHit=brute(o,d,near,far,accepts);
    assert.ok(modelHit.visited<=8*model.planes.length);
    assert.equal(Boolean(modelHit.hit),Boolean(meshHit));
    if(meshHit) {
      assert.ok(Math.abs(modelHit.hit.distance-meshHit.t)<2e-9, JSON.stringify({o,d,modelHit,meshHit}));
      assert.ok(dot(modelHit.hit.normal,meshHit.n)>1-5e-7);
    }
  }
});
