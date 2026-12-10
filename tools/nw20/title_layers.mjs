import assert from "node:assert/strict";
import { readFileSync, writeFileSync } from "node:fs";
import { basename } from "node:path";
import { deflateSync } from "node:zlib";
import { bindStatic, readPinned, floatWord } from "./inspect_reference.mjs";
import { timeline } from "./timeline.mjs";

const {docs,catalog}=readPinned(".");
const graph=bindStatic(docs[0],catalog);
const clips=timeline(graph,docs[0].options).overlays;
const directory="references/farbrausch/fr_public/altona_wz4/demos/the_cube/";
const layers=clips.map(clip=>{
  const nodes=graph.closure(clip.id).map(id=>graph.byId.get(id));
  const layer=nodes.find(node=>node.name==="Layer2D"),p=layer.parameters;
  const filename=basename(nodes.find(node=>node.name==="Import").strings[0]);
  assert.equal(layer.strings[0],"color_=fadeinout(time,0.05,0.95,0.05);");
  assert.deepEqual(p.slice(10,13),[2,8,4]); // image aspect, screen blend, left/center alignment
  const image=readFileSync(directory+filename);
  const words=Array.from({length:16},(_,i)=>image.readUInt32LE(4*i));
  assert.deepEqual(words.slice(0,7),[0x3c3c3c3c,0x5002d,1,0x3c3c3c3c,0x10004,3,0x100c]);
  const [width,height]=words.slice(7,9);
  assert.equal(words[9],1);assert.equal(words[11],0);assert.equal(words[15],0);
  const mask=image.subarray(64,64+width*height);
  assert.equal(mask.length,width*height);
  return {id:clip.store,source:filename,start:clip.startTick,end:clip.endTick,
    center:p.slice(1,3).map(floatWord),size:p.slice(3,5).map(floatWord),
    fade:[0,.1,.9,1],extent:[width,height],mask:deflateSync(mask,{level:9}).toString("base64")};
});
writeFileSync("productions/nw20/title-layers.json",JSON.stringify({
  attribution:"Farbrausch, fr-062: the cube, CC BY-SA 3.0",layers},null,2)+"\n");
