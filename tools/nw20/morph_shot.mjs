// Lower the original c_pre_c records into ordinary production-v1 inputs.
import assert from "node:assert/strict";
import { readFileSync, writeFileSync } from "node:fs";
import { resolve, join } from "node:path";
import { pathToFileURL } from "node:url";
import { readPinned, bindStatic, floatWord as f } from "./inspect_reference.mjs";
import { loadMorphGrid } from "./morph_grid.mjs";
import { timeline } from "./timeline.mjs";

export function morphShot(root) {
  const {docs,catalog}=readPinned(root), graph=bindStatic(docs[0],catalog);
  const rec=id=>graph.byId.get("p10/s"+id);
  const clip=timeline(graph,docs[0].options).primary.find(shot=>shot.store==="c_pre_c");
  assert.deepEqual([clip.startBeat,clip.endBeat],[96,128]);
  const duration=clip.endTick-clip.startTick;
  const time=t=>((clip.startTick+t)*docs[0].options.beatFrequencyQ16/(65536*48000)-96)/32;
  const read=s=>JSON.parse(readFileSync(join(root,"productions/nw20/c_pre_ab."+s+".json"),"utf8"));
  const production=read("production"),scene=read("scene"),song=read("song");
  const prefix="productions/nw20/c_pre_c";
  production.id="nw20.c_pre_c";production.title="the cube - c_pre_c";
  for(const s of ["geometry","scene","song"])production[s]=prefix+"."+s+".json";
  production.graph=prefix+".nwgraph";
  const {pixels,maskPixels}=loadMorphGrid(root);
  const heights=Buffer.alloc(pixels.length*2);
  pixels.forEach((v,i)=>heights.writeUInt16LE(Math.round(v*32767),2*i));
  const map=(format,data)=>({format,size:[256,256],data:data.toString("base64")});
  const config=production.analytic_surfaces;
  config.deformation={size:32,cells:64,map:map("u15le",heights),time_range:[time(0),time(duration)],
    gain:24,uv_scale:.25,rotation_turns:[.125,.25]};
  delete config.objects["outer-shell"];
  const ids=Object.keys(config.objects);
  const sky=rec("024").parameters.slice(3).map(w=>f(w)/2);
  const boxes=ids.map(id=>{
    const spec=config.objects[id];
    let half=sky;
    if(spec.kind==="stack"){
      spec.kind="height_stack";half=[16,16,16];
      half[spec.axis]=Math.ceil(15.5+12*time(duration)**2);
    }
    return {id:id+"-bound",operator:"nw.geom.box",version:"1.0.0",parameters:{half_extents:half}};
  });
  const union=(a,b)=>({id:a.id+"-"+b.id,operator:"nw.geom.union",version:"1.0.0",children:[a,b]});
  const geometry={format:"nw13.geometry",schema_version:1,root:union(union(boxes[0],boxes[1]),union(boxes[2],boxes[3]))};
  const vec=(p,i)=>p.slice(i,i+3).map(f);
  const rgb=(w,amp=1)=>[16,8,0].map(s=>((w>>>s)&255)/255*amp);
  const reflect=p=>[-p[0],p[1],p[2]];
  const m=rec("009").parameters,s=rec("018").parameters,l=rec("017").parameters;
  assert.equal(s[17],14);
  const script=id=>rec(id).strings[0].split(/\r?\n/).map(x=>x.split("#")[0]).join("").toLowerCase().replace(/\s/g,"");
  assert.equal(script("009"),"colphase=clipphase+clipsize-colsize;pos2.x=sin(time*pi*1.9)*10;texamp=-0.5*time;");
  const centers=[0,1,2,3].map(i=>({position:reflect(vec(m,2+i*4)),strength:f(m[5+i*4]),motion:[]}));
  centers[2].position[0]=0;
  centers[2].motion=[{axis:0,amplitude:-10,cycles:.95,phase_turns:0}];
  const texScale=f(rec("031").parameters[4]);
  const edge=f(m[19])+f(m[20]);
  config.field={centers,time_range:[time(0),time(duration)],reciprocal_sum:true,waveform:"fractional",
    amplitude:f(m[18]),bias:[f(m[24]),f(m[24])],visible:[f(m[19]),edge],
    tint_interval:[edge-f(m[22]),edge],tint:rgb(m[23]),
    texture:{map:map("u8",Buffer.from(maskPixels)),uv_scale:[-texScale,texScale],
      amplitude:[-.5*time(0),-.5*time(duration)]}};
  config.ambient=rgb(l[2]);config.lights=[];
  for(let n=0;n<8;n++){
    const i=3+n*28,mode=l[i];if(!mode)continue;
    assert.ok(mode===1||mode===2);
    const lobes={front:rgb(l[i+1],f(l[i+2])),middle:rgb(l[i+3],f(l[i+4])),back:rgb(l[i+5],f(l[i+6]))};
    const [x,y,z]=vec(l,i+10);
    config.lights.push(mode===1?{kind:"directional",toward:[x,-y,-z],...lobes}:
      {kind:"point",position:reflect(vec(l,i+7)),range:f(l[i+13]),...lobes});
  }
  const env=rec("022").parameters,a=rec("028").parameters,b=rec("063").parameters;
  assert.deepEqual([env[2],a[7],b[0],b[5],b[8],b[11],b[25],b[26]],[1,1,1,0,0,0,1,0]);
  config.fog={near:f(env[3]),range:f(env[4]),density:f(env[5]),color:rgb(env[6])};
  config.screen={ssao:{minimum:f(a[1]),maximum:f(a[2]),radius:f(a[3]),normal_threshold:f(a[4]),samples:8,intensity:1,color:rgb(a[6])},
    bloom:{highlight:rgb(b[1]),mask:rgb(b[2]),mask_amplitude:f(b[3]),mask_bias:f(b[4]),blur_radius:f(b[19]),
      blur_amplitude:f(b[20]),color:rgb(b[21]),amplitude:f(b[22]),screen:rgb(b[23],f(b[24])),composition:"screen"}};
  const c=rec("004").parameters;
  assert.equal(script("004"),"rot.y=0.5-time;distance=3.5+time;");
  assert.deepEqual([c[13],c[17],...vec(c,0)],[2,3,0,0,0]);
  const pitch=f(c[14])*2*Math.PI;
  const position=t=>{
    const u=time(t),yaw=(.5-u)*2*Math.PI,r=3.5+u;
    return [r*Math.cos(pitch)*Math.sin(yaw),r*Math.sin(pitch),-r*Math.cos(pitch)*Math.cos(yaw)];
  };
  const keys=[];
  for(let t=0;;t=Math.min(t+1024,duration)){
    keys.push({tick:t,value:position(t),interpolation:"linear"});if(t===duration)break;
  }
  scene.duration_ticks=duration;
  scene.objects=scene.objects.filter(o=>ids.includes(o.id));
  const shot=scene.cameras[0].shots[0];
  delete shot.target_track;
  Object.assign(shot,{id:"c_pre_c",end_tick:duration,position:position(0),target:[0,0,0],
    projection:{fov_degrees:2*Math.atan(1/f(c[7]))*180/Math.PI,near:f(c[8]),far:f(c[9]),aspect:16/9},
    position_track:{channel:"transform.position",value_type:"vec3",keys}});
  scene.provenance={reference:"Farbrausch fr-062: the cube, c_pre_c, CC BY-SA 3.0",source_revision:"8c8f82c2ae01133370e649bbc05916e7aceecadd"};
  production.provenance={reference:scene.provenance.reference,scope:"Isolated visual shot with silent clock. Original-player comparison pending."};
  production.fixed_ticks=[0,Math.floor(duration/4),Math.floor(duration/2),Math.floor(duration*3/4),duration-1];
  song.duration_ticks=duration;song.tracks[0].notes[0].duration=duration;
  return {geometry,scene,production,song};
}
if(process.argv[1]&&pathToFileURL(resolve(process.argv[1])).href===import.meta.url){
  const root=resolve(process.argv[2]||".");
  for(const [suffix,doc] of Object.entries(morphShot(root)))
    writeFileSync(join(root,"productions/nw20/c_pre_c."+suffix+".json"),JSON.stringify(doc,null,2)+"\n");
}
