import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { loadRegularGrid } from "./regular_grid_shots.mjs";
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
// Allow only documented libm-sensitive results to vary between Node versions.
// Everything else, including new fields, source words, timing, annotations,
// pose targets and projection near/far/aspect, defaults to exact equality.
const derivedFloat=/^camera\.(?:max(?:Encoded)?(?:Position|Basis|Target)Error|projection\.fov_degrees|poseSamples\.\d+\.(?:position|forward|up|right)\.[012])$/;
function compareReport(actual,expected,path=""){
  if(derivedFloat.test(path)){
    assert.ok(Number.isFinite(actual)&&Number.isFinite(expected)&&Math.abs(actual-expected)<1e-10,path);
  }else if(actual!==null&&typeof actual==="object"){
    assert.ok(expected!==null&&typeof expected==="object",path);
    assert.equal(Array.isArray(actual),Array.isArray(expected),path);
    assert.deepEqual(Object.keys(actual).sort(),Object.keys(expected).sort(),path);
    for(const key of Object.keys(actual))compareReport(actual[key],expected[key],path?path+"."+key:key);
  }else assert.strictEqual(actual,expected,path);
}
const committedReport=JSON.parse(readFileSync(new URL("../../docs/nw20/pilot-semantics.json",import.meta.url),"utf8"));
test("regenerate the entire checked-in pilot report",()=>{
  compareReport(JSON.parse(JSON.stringify(makePilotReport(model))),committedReport);
});
test("reject altered pilot report evidence, including discrete and derived camera fields",()=>{
  for(const change of [
    r=>{r.camera.poseSamples[2].position[0]+=.01;},
    r=>{r.camera.projection.fov_degrees+=1;},
    r=>{r.camera.startTick+=1;},r=>{r.camera.endTick-=1;},
    r=>{r.camera.projection.near+=1e-12;},
    r=>{delete r.camera.poseSamples[0].target;},
    r=>{r.ray.firstVisible.tinted=!r.ray.firstVisible.tinted;},
    r=>{r.scope+="!";},
  ]){
    const changed=structuredClone(committedReport);change(changed);
    assert.throws(()=>compareReport(committedReport,changed),assert.AssertionError);
  }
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


test("reproduce the authored regular-grid shots from pinned original graphs",()=>{
  const actual=loadRegularGrid();
  function compare(a,b,path){
    const derived=/\.scene\.json\.cameras\.\d+\.shots\.\d+\.(?:position\.\d+|position_track\.keys\.\d+\.value\.\d+|projection\.fov_degrees)$/.test(path)||
        /\.production\.json\.analytic_surfaces\.field\.phase_track\.\d+\.offset$/.test(path)||
        /regular-grid-semantics\.json\.shots\.\d+\.(?:cameraMaxSampleError|phaseMaxSampleError|samples\.\d+\.(?:cameraDistance|intervalShift))$/.test(path)||
        /regular-grid-semantics\.json\.shots\.2\.samples\.\d+\.(?:centers\.\d+\.\d+|fieldSamples\.\d+\.value)$/.test(path);
    if(derived){
      assert.ok(Number.isFinite(a)&&Number.isFinite(b)&&Math.abs(a-b)<1e-9,path);
    }else if(a!==null&&typeof a==="object"){
      assert.ok(b!==null&&typeof b==="object",path);
      assert.equal(Array.isArray(a),Array.isArray(b),path);
      assert.deepEqual(Object.keys(a).sort(),Object.keys(b).sort(),path);
      for(const k of Object.keys(a))compare(a[k],b[k],path+"."+k);
    }else assert.strictEqual(a,b,path);
  }
  assert.equal(Object.keys(actual).length,10);
  for(const [path,value] of Object.entries(actual)){
    const expected=JSON.parse(readFileSync(new URL("../../"+path,import.meta.url),"utf8"));
    compare(JSON.parse(JSON.stringify(value)),expected,path);
  }
  const r=actual["docs/nw20/regular-grid-semantics.json"];
  assert.equal(r.sceneFamilies.length,15);
  assert.deepEqual(r.shots.slice(0,2).map(s=>s.firstVisiblePositiveXAtStart),[13.5,1.5]);
  assert.ok(r.shots.slice(0,2).every(s=>s.cameraMaxSampleError<.001&&s.phaseMaxSampleError<=1e-6));
});

test("c_pre_c reproduces the source R32F displacement texture and two-sided morph grid", async () => {
  const { loadMorphGrid } = await import("./morph_grid.mjs");
  const { createHash } = await import("node:crypto");
  const grid = loadMorphGrid();
  // Oracle from the pinned GenBitmap::Perlin integer/SSE2 path and MakeTexture2 R32F conversion.
  const bytes = Buffer.alloc(grid.pixels.length*4);
  grid.pixels.forEach((value,i) => bytes.writeFloatLE(value,i*4));
  assert.equal(createHash("sha256").update(bytes).digest("hex"),
    "66f90a91f21885ae194a1b425516ce7b303452c63340a1f92b86dbef715d506c");
  assert.deepEqual(grid.quad(63,63), [4158,4223,4224,4159]);
  const original = [[-4,-8.5,9.5],[-4,-9.5,-8.5],[8.5,-4,9.5]];
  for (let stack=0; stack<3; stack++) {
    const front = grid.vertex(stack,7,false,24,51,0);
    assert.deepEqual(front.position, original[stack]);
    assert.deepEqual(grid.vertex(stack,7,true,40,51,0).position, original[stack]);
    const moved = grid.vertex(stack,7,false,24,51,.5);
    for(let k=0;k<3;k++) {
      assert.ok(Math.abs(moved.position[k]-original[stack][k]-front.normal[k]*0.054096102373828)<1e-10);
    }
    const back = grid.vertex(stack,7,true,24,51,.5);
    const rest = grid.vertex(stack,7,true,24,51,0);
    for(let k=0;k<3;k++) assert.ok(Math.abs(back.position[k]-rest.position[k]+moved.position[k]-front.position[k])<1e-12);
  }
});

test("regenerate the fifth native shot and check its independent slicer texture", async () => {
  const {morphShot}=await import("./morph_shot.mjs");
  const {createHash}=await import("node:crypto");
  const output=morphShot(process.cwd());
  const mask=Buffer.from(output.production.analytic_surfaces.field.texture.map.data,"base64");
  assert.equal(createHash("sha256").update(mask).digest("hex"),
    "6dc94b50d62cf86e472482974325eb9682edec2bf2120d066c0a9cee1a4d7d48");
  for(const [suffix,actual] of Object.entries(output)){
    const expected=JSON.parse(readFileSync(new URL("../../productions/nw20/c_pre_c."+suffix+".json",import.meta.url),"utf8"));
    // The orbit is evaluated with the platform's trigonometric implementation.
    if(suffix==="scene"){
      const a=actual.cameras[0].shots[0], b=expected.cameras[0].shots[0];
      for(const [index,key] of a.position_track.keys.entries()){
        const reference=b.position_track.keys[index];
        assert.ok(key.value.every((v,k)=>Math.abs(v-reference.value[k])<1e-12));
        key.value=reference.value;
      }
      assert.ok(a.position.every((v,k)=>Math.abs(v-b.position[k])<1e-12));
      a.position=b.position;
    }
    assert.deepEqual(JSON.parse(JSON.stringify(actual)),expected);
  }
});

test("c_pre_f derives two falling tessellated stacks and a widening source aperture",async()=>{
  const {loadMorphGrid}=await import("./morph_grid.mjs");
  const {morphShot}=await import("./morph_shot.mjs");
  const root=process.cwd(), original=loadMorphGrid(root,"c_pre_c"), f=loadMorphGrid(root,"c_pre_f");
  assert.deepEqual(f.pixels,original.pixels);
  assert.deepEqual(f.maskPixels,original.maskPixels);
  assert.equal(f.stackCount,2);assert.equal(f.size,24);
  assert.equal(f.uvScale,1.3299999237060547*.25);
  for(const stack of [0,1]){
    const a=stack===0?1:2;
    const early=f.vertex(stack,7,false,24,51,0), late=f.vertex(stack,7,false,24,51,1);
    const old=f.vertex(stack,7,true,40,51,1), initial=f.vertex(stack,7,true,40,51,0);
    assert.deepEqual(late.position,stack===0?[-3,-8.5,7.125]:[-3,-7.125,-8.5]);
    assert.deepEqual(old.position,late.position);
    assert.ok(Math.abs((early.position[a]-late.position[a]))>0.1);
    assert.ok(Math.abs((initial.position[a]-old.position[a]))>0.1);
  }
  assert.throws(()=>f.vertex(2,7,false,24,51,0));

  const newShot=morphShot(root,"c_pre_f");
  const cfg=newShot.production.analytic_surfaces;
  assert.deepEqual(Object.keys(cfg.objects),["grid-y","grid-z","sky-shell"]);
  assert.equal(newShot.scene.duration_ticks,4608011-3949723);
  assert.deepEqual([cfg.deformation.size,cfg.deformation.cells,cfg.deformation.gain_falloff],[24,64,"falling-square"]);
  assert.ok(cfg.field.visible[0]<0 && cfg.field.visible[1]<.15 && cfg.field.upper_end>.23);
  assert.ok(Math.abs(cfg.screen.bloom.blur_radius-44.62999725341797)<1e-12);
  for(const [suffix,actual] of Object.entries(newShot)){
    const expected=JSON.parse(readFileSync(new URL("../../productions/nw20/c_pre_f."+suffix+".json",import.meta.url),"utf8"));
    if(suffix==="scene"){
      const a=actual.cameras[0].shots[0], b=expected.cameras[0].shots[0];
      for(const [i,key] of a.position_track.keys.entries()){
        const old=b.position_track.keys[i];
        assert.ok(key.value.every((v,k)=>Math.abs(v-old.value[k])<1e-12));
        key.value=old.value;
      }
      assert.ok(a.position.every((v,k)=>Math.abs(v-b.position[k])<1e-12));
      a.position=b.position;
    }
    assert.deepEqual(JSON.parse(JSON.stringify(actual)),expected);
  }
});

test("every registered NW-20 shot carries audible music inside its original cue",()=>{
  const read=path=>JSON.parse(readFileSync(new URL("../../"+path,import.meta.url),"utf8"));
  const catalog=read("ci/production-targets.v1.json");
  const cues=read("docs/nw20/timeline.json").primary;
  for(const [id,target] of Object.entries(catalog.native)){
    if(!id.startsWith("nw20."))continue;
    const cue=cues.find(c=>(c.store==="; outro"?"c_outro":c.store)===id.slice(5));
    assert.ok(cue,id);
    const production=read(target.manifest);
    const song=read(production.song);
    assert.equal(song.duration_ticks,cue.endTick-cue.startTick,id);
    const active=new Set(song.instruments.filter(i=>i.gain>0).map(i=>i.id));
    const notes=song.tracks.flatMap(t=>t.notes);
    assert.ok(notes.some(n=>active.has(n.instrument)&&n.velocity>0),id);
    assert.ok(notes.every(n=>n.tick>=0&&n.duration>0&&n.tick+n.duration<=song.duration_ticks),id);
  }
});
