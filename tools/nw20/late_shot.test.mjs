import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { lateShot } from "./late_shot.mjs";

const read=path=>JSON.parse(readFileSync(path,"utf8"));
// Transcendental functions used in spline/orbit sampling may differ by a few
// ulps between JS runtimes. Keep integers and serialized texture bytes exact.
function compare(actual,expected,path){
  if(typeof actual==="number" && typeof expected==="number"){
    assert.ok(Math.abs(actual-expected)<=1e-12*Math.max(1,Math.abs(expected)),path);
  }else if(actual!==null && typeof actual==="object"){
    assert.deepEqual(Object.keys(actual),Object.keys(expected),path);
    for(const key of Object.keys(actual))compare(actual[key],expected[key],path+"."+key);
  }else assert.equal(actual,expected,path);
}
for(const name of ["c_pre_e","c_break","c_post_aa","c_post_ab","c_post_c","c_post_d","c_post_e","c_outro"]){
  test(name+" reproduces its tracked inputs from the pinned source graph",()=>{
    const result=lateShot(name);
    for(const [kind,value] of Object.entries(result)){
      compare(value,read("productions/nw20/"+name+"."+kind+".json"),name+"."+kind);
    }
    const source=read("docs/nw20/timeline.json").primary.find(q=>q.store===(name==="c_outro"?"; outro":name));
    assert.equal(result.scene.duration_ticks,source.endTick-source.startTick);
  });
}
