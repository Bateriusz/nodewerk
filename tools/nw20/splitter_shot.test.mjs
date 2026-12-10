import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { splitterShot } from "./splitter_shot.mjs";
const root=process.cwd();
const refs=process.env.NODEWERK_REFERENCE_ROOT||root;
test("regenerate the isolated c_pre_d shot from every pinned source branch",()=>{
  const output=splitterShot(root,refs);
  for(const [suffix,doc] of Object.entries(output)){
    assert.equal(JSON.stringify(doc,null,2)+"\n",readFileSync(join(root,"productions/nw20/c_pre_d."+suffix+".json"),"utf8"));
  }
  assert.equal(output.scene.duration_ticks,658287);
  assert.equal(JSON.parse(readFileSync(join(root,output.production.song),"utf8")).duration_ticks,658287);
  const c=output.scene.cameras[0].shots[0],s=output.production.analytic_surfaces;
  assert.equal(c.position_track.keys.length,257);
  assert.equal(c.target_track.keys.length,257);
  assert.equal(s.camera_reference,"right");
  assert.deepEqual(s.screen.order,["bloom","ao","dof"]);
  assert.equal(s.screen.bloom.composition,"add");
  assert.deepEqual(s.field.centers[2].linear,{axis:0,rate:-4});
  assert.equal(s.partition.plane_count,2990);
  assert.equal(s.partition.reflection,"x");
});
