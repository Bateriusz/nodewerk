// Original Clip timing extraction. No WZ4 player or script execution.
import { bindStatic, readPinned, floatWord } from "./inspect_reference.mjs";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";

export function timeline(graph, options) {
  const hz=48000,clock=options.beatFrequencyQ16,beats=options.beats;
  if(clock!==152917||beats!==504)throw Error("unexpected source clock");
  const tick=b=>Math.ceil(b*65536*hz/clock);
  const clips=[];
  for(const id of graph.closure(graph.stores.get("root"))){
    const n=graph.byId.get(id);
    if(n.type!=="Wz4Render"||n.name!=="Clip")continue;
    const p=n.parameters;
    if(p.length!==8||p[3]!==1||p[7]!==1)throw Error("unreviewed clip "+id);
    const start=floatWord(p[0]),length=floatWord(p[1]),line=p[2];
    if(!Number.isInteger(start)||!Number.isInteger(length)||length<=0||start<0||start+length>beats||line<5||line>11)throw Error("unreviewed interval "+id);
    clips.push({id,store:n.store,line,startBeat:start,endBeat:start+length,startTick:tick(start),endTick:tick(start+length)});
  }
  clips.sort((a,b)=>a.startBeat-b.startBeat||a.line-b.line||a.id.localeCompare(b.id));
  const primary=clips.filter(c=>c.line===5),overlays=clips.filter(c=>c.line!==5);
  if(primary.length!==15||overlays.length!==8||primary[0].startBeat!==0||primary.at(-1).endBeat!==beats||primary.some((c,i)=>i&&c.startBeat!==primary[i-1].endBeat))throw Error("unexpected timeline coverage");
  return {scope:"Serialized reachable Clip intervals; 48 kHz authoring boundaries use ceil of the ideal Q16 beat-to-sample conversion. Original playback clock quantization and text content not validated.",sampleRate:hz,beatFrequencyQ16:clock,beats,durationTicks:tick(beats),primary,overlays};
}

export function loadTimeline(root=process.cwd()) {
  const {docs,catalog}=readPinned(root);
  return timeline(bindStatic(docs[0],catalog),docs[0].options);
}

if(process.argv[1]&&import.meta.url===pathToFileURL(resolve(process.argv[1])).href){
  process.stdout.write(JSON.stringify(loadTimeline(),null,2)+"\n");
}
