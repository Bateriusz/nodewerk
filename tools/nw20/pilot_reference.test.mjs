import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { loadPilot, sourceSurfaces, sourcePose, coverage, rayWitness, makeCameraShot, makePilotReport } from "./pilot_reference.mjs";

const model=loadPilot(), surfaces=sourceSurfaces(model);
test("exact centered zero-thickness surfaces, not arbitrary solid thickness",()=>{
  assert.equal(surfaces.length,108);
  for(let axis=0;axis<3;axis++){
    const layers=surfaces.filter(s=>s.axis===axis&&!s.normalSign);
    assert.deepEqual(layers.map(s=>s.coordinate).sort((a,b)=>a-b),Array.from({length:32},(_,i)=>i-15.5));
    assert.ok(layers.every(s=>s.half===16.4375));
  }
  assert.equal(surfaces.filter(s=>s.material==="sky").length,6);
});
test("discarded layers cannot occlude a later visible surface",()=>{
  const ray=rayWitness(model,surfaces,0,[0,0,0],[1,0,0]);
  assert.equal(ray.candidates[0].t,.5);
  assert.equal(ray.candidates[0].visible,false);
  assert.equal(ray.firstVisible.t,9.5);
  assert.equal(ray.unresolved,false);
  const noGrid=rayWitness(model,surfaces.filter(x=>x.material==="sky"),0,[0,0,0],[1,0,0]);
  assert.equal(noGrid.firstVisible.t,512);
});
test("clip controls independent coverage and tint",()=>{
  assert.equal(coverage(model,0,[0,0,0]).status,"singular");
  assert.equal(coverage(model,0,[5,0,0]).visible,false);
  assert.equal(coverage(model,.65,[5,0,0]).tinted,true);
  assert.equal(coverage(model,.75,[5,0,0]).visible,true);
  assert.equal(coverage(model,.75,[5,0,0]).tinted,false);
  assert.equal(sourcePose(model,0).distance,17.5);
  assert.equal(sourcePose(model,1).distance,5);
});
test("Nodewerk-compatible camera track has a checked per-sample error",()=>{
  const {shot,comparison}=makeCameraShot(model);
  assert.ok(comparison.maxPositionError<.0001);
  assert.ok(comparison.maxBasisError<.0001);
  assert.ok(comparison.maxEncodedPositionError<.0001);
  assert.ok(comparison.maxEncodedBasisError<.0001);
  assert.equal(shot.position_track.keys[0].tick,shot.start_tick);
  assert.equal(shot.position_track.keys.at(-1).tick,shot.end_tick);
  assert.equal(shot.target_track.keys.length,shot.position_track.keys.length);
});
test("regenerate checked-in report",()=>{
  const committed=JSON.parse(readFileSync(new URL("../../docs/nw20/pilot-semantics.json",import.meta.url),"utf8"));
  const actual=makePilotReport(model);
  // V8 versions may vary by a final bit in transcendental values. Exact
  // source/geometry/material words and discrete ray decisions remain exact.
  assert.deepEqual(actual.model,committed.model);
  assert.deepEqual(actual.surfaces,committed.surfaces);
  assert.deepEqual(actual.ray,committed.ray);
  assert.equal(actual.camera.keys,committed.camera.keys);
  assert.equal(actual.camera.ticks,committed.camera.ticks);
  for(const k of ["maxPositionError","maxTargetError","maxBasisError","maxEncodedPositionError","maxEncodedTargetError","maxEncodedBasisError"])
    assert.ok(Math.abs(actual.camera[k]-committed.camera[k])<1e-10,k);
});

test("checked-in native camera input regenerates",()=>{
  const actual=makeCameraShot(model).shot;
  const committed=JSON.parse(readFileSync(new URL("../../docs/nw20/pilot-camera.json",import.meta.url),"utf8"));
  function compare(a,b,path){
    if(typeof a==="number"){assert.ok(typeof b==="number"&&Math.abs(a-b)<1e-10,path);return;}
    if(a&&typeof a==="object"){
      assert.deepEqual(Object.keys(a),Object.keys(b),path);
      for(const k of Object.keys(a))compare(a[k],b[k],path+"."+k);
    }else assert.equal(a,b,path);
  }
  compare(actual,committed,"camera");
});
