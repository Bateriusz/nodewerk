// Lower the original c_pre_c records into ordinary production-v1 inputs.
import assert from "node:assert/strict";
import { readFileSync, writeFileSync } from "node:fs";
import { resolve, join } from "node:path";
import { pathToFileURL } from "node:url";
import { readPinned, bindStatic, floatWord as f } from "./inspect_reference.mjs";
import { loadMorphGrid } from "./morph_grid.mjs";
import { timeline } from "./timeline.mjs";

export function morphShot(root,name="c_pre_c") {
  assert.ok(["c_pre_c","c_pre_f"].includes(name));
  const later=name==="c_pre_f";
  const idsFor=later ? {sky:"056",slice:"042",slicer:"050",lights:"064",fog:"054",ao:"060",bloom:"065",camera:"037",tex:"061"}
                      : {sky:"024",slice:"009",slicer:"018",lights:"017",fog:"022",ao:"028",bloom:"063",camera:"004",tex:"031"};
  const {docs,catalog}=readPinned(root), graph=bindStatic(docs[0],catalog);
  const rec=id=>graph.byId.get("p10/s"+id);
  const clip=timeline(graph,docs[0].options).primary.find(shot=>shot.store===name);
  assert.deepEqual([clip.startBeat,clip.endBeat],later?[192,224]:[96,128]);
  const duration=clip.endTick-clip.startTick;
  const sourceTime=t=>((clip.startTick+t)*docs[0].options.beatFrequencyQ16/(65536*48000)-clip.startBeat)/32;
  // ceil of the cut boundary can put the non-presented endpoint one
  // sample beyond u=1. Preserve the actual last in-clip time and the
  // linear trajectory at the endpoint in a finite domain.
  const time=t=>later?Math.min(1,Math.max(0,sourceTime(t))):sourceTime(t);
  const read=s=>JSON.parse(readFileSync(join(root,"productions/nw20/c_pre_ab."+s+".json"),"utf8"));
  const production=read("production"),scene=read("scene"),song=read("song");
  const prefix="productions/nw20/"+name;
  production.id="nw20."+name;production.title="the cube - "+name;
  for(const s of ["geometry","scene","song"])production[s]=prefix+"."+s+".json";
  production.graph=prefix+".nwgraph";
  const {pixels,maskPixels,size,uvScale}=loadMorphGrid(root,name);
  const heights=Buffer.alloc(pixels.length*2);
  pixels.forEach((v,i)=>heights.writeUInt16LE(Math.round(v*32767),2*i));
  const map=(format,data)=>({format,size:[256,256],data:data.toString("base64")});
  const config=production.analytic_surfaces;
  config.deformation={size,cells:64,map:map("u15le",heights),time_range:[time(0),time(duration)],
    gain:24,uv_scale:uvScale,rotation_turns:[.125,.25]};
  if(later)config.deformation.gain_falloff="falling-square";
  delete config.objects["outer-shell"];
  if(later)delete config.objects["grid-x"];
  const ids=Object.keys(config.objects);
  const sky=rec(idsFor.sky).parameters.slice(3).map(w=>f(w)/2);
  const boxes=ids.map(id=>{
    const spec=config.objects[id];
    let half=sky;
    if(spec.kind==="stack"){
      spec.kind="height_stack";half=Array(3).fill(size/2);
      half[spec.axis]=Math.ceil(15.5+12*(later?1-time(0)**2:time(duration)**2));
    }
    return {id:id+"-bound",operator:"nw.geom.box",version:"1.0.0",parameters:{half_extents:half}};
  });
  const union=(a,b)=>({id:a.id+"-"+b.id,operator:"nw.geom.union",version:"1.0.0",children:[a,b]});
  const geometry={format:"nw13.geometry",schema_version:1,root:union(union(boxes[0],boxes[1]),later?boxes[2]:union(boxes[2],boxes[3]))};
  const vec=(p,i)=>p.slice(i,i+3).map(f);
  const rgb=(w,amp=1)=>[16,8,0].map(s=>((w>>>s)&255)/255*amp);
  const reflect=p=>[-p[0],p[1],p[2]];
  const m=rec(idsFor.slice).parameters,s=rec(idsFor.slicer).parameters,l=rec(idsFor.lights).parameters;
  assert.equal(s[17],14);
  const script=id=>rec(id).strings[0].split(/\r?\n/).map(x=>x.split("#")[0]).join("").toLowerCase().replace(/\s/g,"");
  assert.equal(script(idsFor.slice),later
    ?"pos2.x=sin(time*pi*1.9)*10;texamp=-0.5*(1-time);pos0=pos0*(1-time);pos1=pos1*(1-time);pos2=pos2*(1-time);pos3=pos3*(1-time);clipsize=0.4-(1-time)*0.1;colphase=clipphase+clipsize-colsize;"
    :"colphase=clipphase+clipsize-colsize;pos2.x=sin(time*pi*1.9)*10;texamp=-0.5*time;");
  const centers=[0,1,2,3].map(i=>({position:reflect(vec(m,2+i*4)),strength:f(m[5+i*4]),motion:[]}));
  centers[2].position[0]=0;
  centers[2].motion=[{axis:0,amplitude:-10,cycles:.95,phase_turns:0}];
  const texScale=f(rec(idsFor.tex).parameters[4]);
  const upper=t=>f(m[19])+.4-(1-time(t))*.1;
  const edge=later?upper(0):f(m[19])+f(m[20]);
  const textureAmp=t=>later?-.5*(1-time(t)):-.5*time(t);
  config.field={centers,time_range:[time(0),time(duration)],reciprocal_sum:true,waveform:"fractional",
    amplitude:f(m[18]),bias:[f(m[24]),f(m[24])],visible:[f(m[19]),edge],
    tint_interval:[edge-f(m[22]),edge],tint:rgb(m[23]),
    texture:{map:map("u8",Buffer.from(maskPixels)),uv_scale:[-texScale,texScale],
      amplitude:[textureAmp(0),textureAmp(duration)]}};
  if(later) {
    config.field.center_scale=[1-time(0),1-time(duration)];
    config.field.upper_end=upper(duration);
  }
  config.ambient=rgb(l[2]);config.lights=[];
  for(let n=0;n<8;n++){
    const i=3+n*28,mode=l[i];if(!mode)continue;
    assert.ok(mode===1||mode===2);
    const lobes={front:rgb(l[i+1],f(l[i+2])),middle:rgb(l[i+3],f(l[i+4])),back:rgb(l[i+5],f(l[i+6]))};
    const [x,y,z]=vec(l,i+10);
    config.lights.push(mode===1?{kind:"directional",toward:[x,-y,-z],...lobes}:
      {kind:"point",position:reflect(vec(l,i+7)),range:f(l[i+13]),...lobes});
  }
  const env=rec(idsFor.fog).parameters,a=rec(idsFor.ao).parameters,b=rec(idsFor.bloom).parameters;
  assert.deepEqual([env[2],a[7],b[0],b[5],b[8],b[11],b[25],b[26]],[1,1,1,0,0,0,1,0]);
  config.fog={near:f(env[3]),range:f(env[4]),density:f(env[5]),color:rgb(env[6])};
  config.screen={ssao:{minimum:f(a[1]),maximum:f(a[2]),radius:f(a[3]),normal_threshold:f(a[4]),samples:8,intensity:1,color:rgb(a[6])},
    bloom:{highlight:rgb(b[1]),mask:rgb(b[2]),mask_amplitude:f(b[3]),mask_bias:f(b[4]),blur_radius:f(b[19]),
      blur_amplitude:f(b[20]),color:rgb(b[21]),amplitude:f(b[22]),screen:rgb(b[23],f(b[24])),composition:"screen"}};
  const c=rec(idsFor.camera).parameters;
  assert.equal(script(idsFor.camera),later?"rot.y=0.5-time;distance=6-time*1;":"rot.y=0.5-time;distance=3.5+time;");
  assert.deepEqual([c[13],c[17],...vec(c,0)],[2,3,0,0,0]);
  const pitch=f(c[14])*2*Math.PI;
  const position=t=>{
    const u=time(t),yaw=(.5-u)*2*Math.PI,r=later?6-u:3.5+u;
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
  Object.assign(shot,{id:name,end_tick:duration,position:position(0),target:[0,0,0],
    projection:{fov_degrees:2*Math.atan(1/f(c[7]))*180/Math.PI,near:f(c[8]),far:f(c[9]),aspect:16/9},
    position_track:{channel:"transform.position",value_type:"vec3",keys}});
  scene.provenance={reference:"Farbrausch fr-062: the cube, "+name+", CC BY-SA 3.0",source_revision:"8c8f82c2ae01133370e649bbc05916e7aceecadd"};
  production.provenance={reference:scene.provenance.reference,scope:"Isolated visual shot with silent clock. Original-player comparison pending."};
  production.fixed_ticks=[0,Math.floor(duration/4),Math.floor(duration/2),Math.floor(duration*3/4),duration-1];
  song.duration_ticks=duration;song.tracks[0].notes[0].duration=duration;
  return {geometry,scene,production,song};
}
if(process.argv[1]&&pathToFileURL(resolve(process.argv[1])).href===import.meta.url){
  const root=resolve(process.argv[2]||".");
  const name=process.argv[3]||"c_pre_c";
  for(const [suffix,doc] of Object.entries(morphShot(root,name)))
    writeFileSync(join(root,"productions/nw20/"+name+"."+suffix+".json"),JSON.stringify(doc,null,2)+"\n");
}
