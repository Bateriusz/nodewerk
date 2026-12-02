import test from "node:test";
import { readFileSync } from "node:fs";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import assert from "node:assert/strict";
import { readPinned, readWz4, bindStatic, report, verify, pilotSample } from "./inspect_reference.mjs";

const {raw,docs,catalog}=readPinned(process.cwd());
const value=report(docs[0],docs[1],catalog);
test("pinned files decode to EOF and recover explicit dependencies",()=>verify(value));
test("invalid header and truncation fail closed",()=>{
  for(const bytes of raw){
    const bad=Buffer.from(bytes);bad[0]^=1;
    assert.throws(()=>readWz4(bad));
    assert.throws(()=>readWz4(bytes.subarray(0,bytes.length-1)));
    assert.throws(()=>readWz4(Buffer.concat([bytes,Buffer.from([0])])));
  }
});
test("pilot controls differ within the same cut",()=>{
  const params=value.pilot.parameters;
  const a=pilotSample(params,48,[5,0,0]), b=pilotSample(params,60,[5,0,0]);
  assert.equal(a.field.visible,false);
  assert.equal(b.field.visible,true);
  assert.notEqual(a.camera.distance,b.camera.distance);
  assert.equal(pilotSample(params,64,[5,0,0]).active,false);
  assert.equal(pilotSample(params,48,[0,0,0]).field.status,"singular");
});
test("checked-in evidence can be regenerated",()=>{
  const expected=JSON.parse(readFileSync(new URL("../../docs/nw20/reference-inspection.json",import.meta.url),"utf8"));
  // Compare the published JSON contract, including provenance. JSON encodes
  // the source expression -2*u as 0 (not JavaScript's -0) at the first beat.
  const cli=fileURLToPath(new URL("./inspect_reference.mjs",import.meta.url));
  assert.deepEqual(JSON.parse(execFileSync(process.execPath,[cli],{encoding:"utf8"})),expected);
});

test("current link declarations supersede old serialized selectors",()=>{
  const graph=bindStatic(docs[0],catalog);
  assert.deepEqual(graph.bindings.get("p09/s022"),[
    {slot:0,type:"Rendertarget2D",method:"link",storedSelector:0,effectiveSelector:1,source:null},
    {slot:1,type:"Wz4Render",method:"stack",storedSelector:null,effectiveSelector:0,source:"p09/s065"}
  ]);
  assert.deepEqual(graph.edges.get("p09/s022"),[{slot:1,source:"p09/s065",mode:"stack"}]);
  assert.equal(graph.closure("p05/s018").length,395);
  assert.equal(graph.closure("p09/s015").length,29);
});
