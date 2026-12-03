import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {loadTimeline} from "./timeline.mjs";

test("reproduce original full timeline and pilot boundaries",()=>{
  const result=loadTimeline();
  assert.deepEqual(result,JSON.parse(readFileSync(new URL("../../docs/nw20/timeline.json",import.meta.url),"utf8")));
  assert.equal(result.primary.length,15);
  assert.equal(result.overlays.length,8);
  assert.equal(result.primary[2].startTick,987431);
  assert.equal(result.primary[2].endTick,1316575);
  assert.ok(result.primary.every((c,i)=>i===0||c.startTick===result.primary[i-1].endTick));
});
