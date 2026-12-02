// Source-specific authoring for the two remaining simple regular-grid shots.
// No WZ4 script execution at runtime; only the checked expressions below.
import { readPinned, bindStatic } from "./inspect_reference.mjs";
import { readFileSync, writeFileSync } from "node:fs";
import { resolve, join } from "node:path";
import { pathToFileURL } from "node:url";

export function generateRegularGrid(g,clock,timeline,templates) {
  const expect=(condition,message)=>{if(!condition)throw Error("regular grid source: "+message)};
  const word=x=>{const b=new ArrayBuffer(4),v=new DataView(b);v.setUint32(0,x,true);return v.getFloat32(0,true)};
  const f=(a,i)=>word(a[i]),vec=(a,i,n)=>a.slice(i,i+n).map(word);
  const eq=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
  const copy=x=>JSON.parse(JSON.stringify(x));
  const active=s=>s.split(/\r?\n/).map(x=>x.split("#")[0].split("//")[0].trim()).filter(Boolean).join("").replace(/\s/g,"").toLowerCase();
  const get=(id,type,count)=>{const n=g.byId.get(id);expect(n&&`${n.type}.${n.name}`===type&&n.parameters.length===count,id);return n};
  const edges=(id,sources)=>expect(eq(g.edges.get(id).map(e=>e.source),sources),"edges "+id);
  const rgb=(w,amp=1)=>[16,8,0].map(shift=>((w>>>shift)&255)/255*amp);
  expect(clock===152917,"clock");
  // These shared definitions are the actual placed geometry, not an operator-name guess.
  const grid=get("p06/s019","Wz4Mesh.Grid",4).parameters,mul=get("p06/s022","Wz4Mesh.Multiply",11).parameters;
  const outer=get("p06/s032","Wz4Mesh.Cube",6).parameters,sky=get("p06/s028","Wz4Mesh.Cube",6).parameters;
  expect(eq(grid.slice(0,3),[1,1,2]),"double-sided grid");
  expect(eq(vec(mul,0,9),[1,1,1,0,0,0,0,1,0])&&mul[9]===32&&mul[10]===1,"centered repeat");
  expect(eq(vec(get("p06/s024","Wz4Mesh.Transform",10).parameters,0,9),[1,1,1,.25,0,0,0,0,0]),"X turn");
  expect(eq(vec(get("p06/s020","Wz4Mesh.Transform",10).parameters,0,9),[1,1,1,0,0,.25,0,0,0]),"Z turn");
  edges("p06/s018",["p06/s021"]);edges("p06/s021",["p06/s023","p06/s024","p06/s020","p06/s032"]);
  for(const id of ["p06/s023","p06/s024","p06/s020"])edges(id,["p06/s022"]);
  edges("p06/s022",["p06/s019"]);
  expect(eq(outer.slice(0,3),[1,1,1])&&eq(sky.slice(0,3),[1,1,1]),"cube tessellation");
  expect(get("p06/s029","Wz4Mesh.Invert",1).parameters[0]===0,"sky inward");
  expect(get("p06/s026","ModShader.Flat",1).parameters[0]===0,"black sky");
  edges("p06/s031",["p06/s030"]);edges("p06/s030",["p06/s029","p06/s027"]);edges("p06/s029",["p06/s028"]);edges("p06/s027",["p06/s026"]);
  const spec=[
    {name:"c_intro",clip:"p08/s052",camera:"p08/s010",slice:"p08/s012",slicer:"p08/s046",material:"p08/s049",lambert:"p08/s051",environment:"p08/s017",lights:"p08/s053",bloom:"p08/s016",render:"p08/s048",transform:"p08/s045",assign:"p08/s050",load:"p08/s011",sky:"p08/s015",spline:"p08/s008",count:29},
    {name:"c_pre_aa",clip:"p09/s048",camera:"p09/s056",slice:"p09/s000",slicer:"p09/s050",material:"p09/s053",lambert:"p09/s055",environment:"p09/s058",lights:"p09/s062",bloom:"p09/s064",ao:"p09/s057",render:"p09/s052",transform:"p09/s061",assign:"p09/s054",load:"p09/s059",count:22}
  ];
  const expEase=x=>x<1?x-(1-Math.exp(-x)):Math.fround(.3678794)+(1-Math.exp(-(x-1)))*(1-Math.fround(.3678794));
  const ease=t=>t<=0?0:t>=1?1:expEase(3*t)/expEase(3);
  const output={},reports=[];
  for(const s of spec){
    const intro=s.name==="c_intro",clip=get(s.clip,"Wz4Render.Clip",8).parameters;
    const c=get(s.camera,"Wz4Render.Camera",19),m=get(s.slice,"Wz4Render.ModSlice",26),slice=get(s.slicer,"ModShader.SphereSlicer",25);
    const l=get(s.lights,"Wz4Render.ModLight",227).parameters,a=s.ao?get(s.ao,"Wz4Render.SSAO",8).parameters:null,b=get(s.bloom,"Wz4Render.Bloom",27).parameters;
    expect(clip[3]===1&&clip[7]===1&&clip[5]===0,"normalized active clip");
    expect(c.parameters[13]===2&&c.parameters[17]===3&&c.parameters[6]===0&&c.parameters[16]===0,"orbit camera without roll");
    expect(slice.parameters[17]===(intro?6:14)&&m.parameters[0]===0&&m.parameters[1]===0&&m.parameters.slice(2,5).every(x=>x===0)&&m.parameters.slice(6,18).every(x=>x===0),"single environment center");
    expect(get(s.lambert,"ModShader.Lambert",1).parameters[0]===7,"three diffuse lobes");
    expect(eq(get(s.material,"ModMtrl.ModMaterial",10).parameters,[19,0,7,0,0,0,4294967295,4294967295,1,0]),"opaque material");
    expect(get(s.environment,"Wz4Render.ModLightEnv",36).parameters[2]===0,"no fog");
    const tr=get(s.transform,"Wz4Render.Transform",10);
    expect(eq(vec(tr.parameters,0,9),[1,1,1,0,0,0,0,0,0])&&active(tr.strings[0])==="","identity transform");
    if(intro){
      expect(active(c.strings[0])==="tease:float;tease=expease(time,3);distance=(1-tease)*70+5;rot.y=-tease+rot.y;rot.x=-(-(1-tease)*0.2+0.05);","intro camera script");
      expect(active(m.strings[0])==="tease:float;tease=expease(time,3);clipphase=-0.32-0.06*sin(clamp((tease-0.5)*2,0,1)*pi);colphase=clipphase+clipsize-colsize;","intro phase script");
      expect(eq(get(s.spline,"Wz4Render.Spline",5).strings,["cs"]),"spline binding");
      edges(s.clip,[s.spline]);edges(s.spline,[s.camera]);edges(s.sky,["p06/s031"]);
    }else{
      expect(active(c.strings[0])==="distance=40-time*10;rot.x=rot.x-time*0.1;rot.y=rot.y+time*0.25;","pre_aa camera script");
      expect(active(m.strings[0])==="colphase=clipphase+clipsize-colsize;bias=time*1.9;","pre_aa bias script");
      edges(s.clip,[s.camera]);edges(s.ao,[s.render]);
    }
    edges(s.camera,[s.bloom]);edges(s.bloom,[s.ao||s.render]);
    edges(s.render,[s.slice,s.environment,s.lights,s.transform,...(s.sky?[s.sky]:[])]);
    edges(s.transform,[s.assign]);edges(s.assign,[s.load,s.material]);edges(s.load,["p06/s018"]);edges(s.material,[s.lambert,s.slicer]);
    const closure=g.closure(s.clip);expect(closure.length===s.count&&closure.every(id=>!g.issues.has(id)),"closure");
    const tm=timeline.primary.find(q=>q.id===s.clip);
    const start=tm.startTick,end=tm.endTick,duration=end-start;
    const sourceTime=t=>Math.max(0,Math.min(1,((start+t)*clock/(65536*48000)-f(clip,0))/f(clip,1)))*f(clip,6);
    function pose(t){
      const u=sourceTime(t),tease=ease(u),pitch=intro?.2*(1-tease)-.05:f(c.parameters,14)-.1*u,yaw=intro?f(c.parameters,15)-tease:f(c.parameters,15)+.25*u;
      const d=intro?75-70*tease:40-10*u;
      const x=2*Math.PI*pitch,y=2*Math.PI*yaw;
      const forward=[-Math.cos(x)*Math.sin(y),-Math.sin(x),Math.cos(x)*Math.cos(y)];
      return {position:forward.map(k=>-d*k),distance:d,forward};
    }
    const keys=[];
    for(let t=0;;t=Math.min(t+400,duration)){
      keys.push({tick:t,value:pose(t).position,interpolation:"linear"});if(t===duration)break;
    }
    let cameraError=0,k=1;
    for(let t=0;t<=duration;t++){
      while(t>keys[k].tick)k++;
      const a=keys[k-1],b=keys[k],alpha=(t-a.tick)/(b.tick-a.tick);
      cameraError=Math.max(cameraError,Math.hypot(...a.value.map((x,j)=>Math.fround(x+(b.value[j]-x)*alpha)-pose(t).position[j])));
    }
    expect(cameraError<.001,"camera interpolation error");
    const shift=t=>-.06*Math.sin(Math.max(0,Math.min(1,(ease(sourceTime(t))-.5)*2))*Math.PI);
    const phase=[];
    let phaseError=0;
    if(intro){
      // Adaptive piecewise linear controls. Verify the actual 48 kHz sample
      // lattice, including the clamp kink; no historical script at runtime.
      phase.push({tick:0,offset:shift(0)});
      function split(a,b){
        const va=shift(a),vb=shift(b);
        let max=0,where=a;
        for(let t=a+1;t<b;t++){
          const err=Math.abs(shift(t)-(va+(vb-va)*(t-a)/(b-a)));
          if(err>max){max=err;where=t;}
        }
        if(max>1e-6&&where>a&&where<b){split(a,where);split(where,b);}
        else {phaseError=Math.max(phaseError,max);phase.push({tick:b,offset:vb});}
      }
      split(0,duration);
      expect(phaseError<=1e-6&&phase.length>2,"animated band error");
    }
    const p=m.parameters,clipStart=intro?-.32:f(p,19),clipWidth=f(p,20),clipEnd=clipStart+clipWidth;
    const field={center:[0,0,0],amplitude:intro?f(p,5)*f(p,18):f(p,18)/f(p,5),bias:intro?[f(p,24),f(p,24)]:[sourceTime(0)*1.9,sourceTime(duration)*1.9],visible:[clipStart,clipEnd],tint_interval:[clipEnd-f(p,22),clipEnd],tint:rgb(p[23]),...(intro?{phase_track:phase}:{radial_mode:"distance"})};
    const lights=[];
    for(let i=0;i<8;i++){
      const at=3+i*28,mode=l[at];if((mode&15)===0)continue;
      expect(mode===1||mode===2,"unshadowed directional/point only");
      const lobes={front:rgb(l[at+1],f(l,at+2)),middle:rgb(l[at+3],f(l,at+4)),back:rgb(l[at+5],f(l,at+6))};
      if(mode===2){const [x,y,z]=vec(l,at+7,3);lights.push({kind:"point",position:[-x,y,z],range:f(l,at+13),...lobes});}
      else {const [x,y,z]=vec(l,at+10,3);lights.push({kind:"directional",toward:[x,-y,-z],...lobes});}
    }
    expect(lights.length===2,"lights");
    expect(b[0]===1&&b[5]===0&&b[8]===0&&b[11]===0&&b[25]===1&&b[26]===0,"half-resolution screen bloom");
    const bloom={highlight:rgb(b[1]),mask:rgb(b[2]),mask_amplitude:f(b,3),mask_bias:f(b,4),blur_radius:f(b,19),blur_amplitude:f(b,20),color:rgb(b[21]),amplitude:f(b,22),screen:rgb(b[23],f(b,24))};
    const ssao=a?{minimum:f(a,1),maximum:f(a,2),radius:f(a,3),normal_threshold:f(a,4),samples:8,intensity:1,color:rgb(a[6])}:null;
    if(a)expect(a[0]===0&&a[5]===0&&a[7]===1,"SSAO quality/mode");
    const ids=["grid-y","grid-z","grid-x","outer-shell",...(intro?["sky-shell"]:[])],gHalf=f(grid,3)/2,stackHalf=(mul[9]-1)*f(mul,7)/2;
    const halves=[[gHalf,stackHalf,gHalf],[gHalf,gHalf,stackHalf],[stackHalf,gHalf,gHalf],vec(outer,3,3).map(x=>x/2),vec(sky,3,3).map(x=>x/2)];
    const nodes=ids.map((id,j)=>({id:id+"-bound",operator:"nw.geom.box",version:"1.0.0",parameters:{half_extents:halves[j]}}));
    function library(ns){if(ns.length===1)return ns[0];const k=Math.floor(ns.length/2);return {id:"bounds-"+ns[0].id+"-"+ns.at(-1).id,operator:"nw.geom.union",version:"1.0.0",children:[library(ns.slice(0,k)),library(ns.slice(k))]};}
    const geometry={format:"nw13.geometry",schema_version:1,root:library(nodes)};
    const surfaceObjects={};
    ids.forEach((id,j)=>surfaceObjects[id]=j<3?{kind:"stack",axis:[1,2,0][j],count:mul[9],spacing:f(mul,7),masked:true,flat:false}:{kind:"shell",facing:j===3?"outward":"inward",masked:j===3,flat:j===4});
    const scene=copy(templates.scene);
    scene.duration_ticks=duration;scene.objects=scene.objects.filter(o=>ids.includes(o.id));
    if(!intro)scene.materials=scene.materials.filter(m=>m.id!=="black");
    scene.cameras=[{id:"pilot",shots:[{id:s.name,start_tick:0,end_tick:duration,position:keys[0].value,target:[0,0,0],up:[0,1,0],projection:{fov_degrees:2*Math.atan(1/f(c.parameters,7))*180/Math.PI,near:f(c.parameters,8),far:f(c.parameters,9),aspect:16/9},position_track:{channel:"transform.position",value_type:"vec3",keys},transition:"cut",transition_ticks:0}]}];
    scene.provenance={reference:"Farbrausch fr-062: the cube, "+s.name+", CC BY-SA 3.0",source_revision:"8c8f82c2ae01133370e649bbc05916e7aceecadd",geometry_note:"Box graph nodes are conservative envelopes only. The analytic surface declarations determine all visible intersections."};
    const production=copy(templates.production),path="productions/nw20/"+s.name;
    production.id="nw20."+s.name;production.title="the cube - "+s.name+(intro?" (background, text pending)":" (visual shot)");
    for(const kind of ["geometry","scene","song"])production[kind]=path+"."+kind+".json";production.graph=path+".nwgraph";
    production.analytic_surfaces={objects:surfaceObjects,field,ambient:rgb(l[2]),lights,screen:{ssao,bloom}};
    production.fixed_ticks=[0,Math.floor(duration/4),Math.floor(duration/2),Math.floor(duration*3/4),duration-1];
    production.provenance={reference:scene.provenance.reference,scope:"Source-derived isolated visual shot; original-player comparison pending. Silent procedural clock, not the original music."+(intro?" Opening text overlays are intentionally pending. Original graph has no SSAO.":"")};
    const song=copy(templates.song);song.duration_ticks=duration;song.tracks[0].notes[0].duration=duration;
    for(const [suffix,doc] of Object.entries({geometry,scene,production,song}))output[path+"."+suffix+".json"]=doc;
    const testSamples=[0,Math.floor(duration/4),Math.floor(duration/2),Math.floor(duration*3/4),duration-1].map(t=>({tick:t,sourceTime:sourceTime(t),cameraDistance:pose(t).distance,intervalShift:intro?shift(t):0,bias:intro?field.bias[0]:sourceTime(t)*1.9}));
    const firstLayer=Array.from({length:16},(_,i)=>i+.5).find(r=>{const q=(intro?field.amplitude/r:field.amplitude*r)+field.bias[0];const z=q-Math.floor(q);return z>=clipStart&&z<=clipEnd});
    expect(firstLayer===(intro?13.5:1.5),"first visible layer");
    reports.push({name:s.name,sourceClip:s.clip,sourceStartTick:start,duration,sourceTimeEnd:f(clip,6),staticRecords:closure.map(id=>({id,operator:g.byId.get(id).type+"."+g.byId.get(id).name,offset:g.byId.get(id).offset})),fieldMode:intro?"reciprocal radius":"radius",sourceFlags:slice.parameters[17],firstVisiblePositiveXAtStart:firstLayer,geometryRectangles:intro?108:102,cameraKeys:keys.length,cameraMaxSampleError:cameraError,phaseKeys:phase.length,phaseMaxSampleError:phaseError,samples:testSamples,ssao:!!a,overlayStatus:intro?"pending":"none"});
  }
  const pilot=new Set(g.closure("p09/s015"));
  const families=timeline.primary.map(q=>{const ids=g.closure(q.id);return {clip:q.id,store:q.store,records:ids.length,sharedWithPilot:ids.filter(x=>pilot.has(x)).length,namedLoads:ids.map(x=>g.byId.get(x)).filter(x=>x.name==="Load").map(x=>x.inputs[0]?.label),operatorTypes:[...new Set(ids.map(id=>{const n=g.byId.get(id);return n.type+"."+n.name}))].sort()};});
  output["docs/nw20/regular-grid-semantics.json"]={scope:"Static dependency inventory for all primary clips and source-derived authoring checks for two regular-grid shots. Not a complete runtime interpreter or original-player comparison.",sourceRevision:"8c8f82c2ae01133370e649bbc05916e7aceecadd",shots:reports,sceneFamilies:families};
  return output;
}

export function generateMovingGrid(g,clock,timeline,templates) {
  const expect=(condition,message)=>{if(!condition)throw Error("moving grid source: "+message)};
  const word=x=>{const b=new ArrayBuffer(4),v=new DataView(b);v.setUint32(0,x,true);return v.getFloat32(0,true)};
  const f=(a,i)=>word(a[i]),vec=(a,i,n)=>a.slice(i,i+n).map(word);
  const eq=(a,b)=>JSON.stringify(a)===JSON.stringify(b),copy=x=>JSON.parse(JSON.stringify(x));
  const active=s=>s.split(/\r?\n/).map(x=>x.split("#")[0].split("//")[0].trim()).filter(Boolean).join("").replace(/\s/g,"").toLowerCase();
  const get=(id,type,count)=>{const n=g.byId.get(id);expect(n&&`${n.type}.${n.name}`===type&&n.parameters.length===count,id);return n};
  const edges=(id,sources)=>expect(eq(g.edges.get(id).map(e=>e.source),sources),"edges "+id);
  const rgb=(w,amp=1)=>[16,8,0].map(shift=>((w>>>shift)&255)/255*amp);
  expect(clock===152917,"clock");
  const clip=get("p09/s030","Wz4Render.Clip",8).parameters,c=get("p09/s038","Wz4Render.Camera",19),m=get("p09/s034","Wz4Render.ModSlice",26),s=get("p09/s044","ModShader.SphereSlicer",25),tr=get("p09/s033","Wz4Render.Transform",10);
  const l=get("p09/s043","Wz4Render.ModLight",227).parameters,env=get("p09/s036","Wz4Render.ModLightEnv",36).parameters,a=get("p09/s037","Wz4Render.SSAO",8).parameters,b=get("p09/s010","Wz4Render.Bloom",27).parameters;
  expect(clip[3]===1&&clip[7]===1&&clip[5]===0&&f(clip,6)===1,"clip");
  expect(c.parameters[13]===0&&c.parameters[17]===3&&c.parameters[6]===0,"look-at camera");
  expect(active(c.strings[0])==="target=target*(1-time);target.y=target.y+0.5;","camera script");
  expect(s.parameters[17]===5&&m.parameters[0]===0&&m.parameters[1]===0,"sine environment field");
  expect(active(m.strings[0])==="colphase=clipphase+clipsize-colsize;pos1.y=sin(time*pi*4)*3;pos0.x=cos(time*pi*4)*0.1+0.2;pos0.y=cos(time*pi*4)*0.1+0.2;pos2.x=cos(time*pi*0.6)*9;","field script");
  expect(active(tr.strings[0])==="rot.x=time;trans.x=time;"&&tr.parameters[4]===0&&tr.parameters[5]===0&&tr.parameters[7]===0&&tr.parameters[8]===0&&tr.parameters[9]===0,"transform script");
  expect(get("p09/s066","ModShader.Lambert",1).parameters[0]===7,"diffuse");
  expect(eq(get("p09/s041","ModMtrl.ModMaterial",10).parameters,[19,0,7,0,0,0,4294967295,4294967295,1,0]),"material");
  expect(env[0]===0&&env[1]===0&&env[2]===1,"distance fog");
  expect(a[0]===0&&a[5]===0&&a[7]===2,"SSAO quality");
  expect(b[0]===1&&b[5]===0&&b[8]===0&&b[11]===0&&b[25]===0&&b[26]===0,"additive bloom");
  edges("p09/s030",["p09/s038"]);edges("p09/s038",["p09/s010"]);edges("p09/s010",["p09/s037"]);edges("p09/s037",["p09/s042"]);
  edges("p09/s042",["p09/s034","p09/s036","p09/s043","p09/s033","p09/s031"]);
  edges("p09/s033",["p09/s040"]);edges("p09/s040",["p09/s035","p09/s041"]);edges("p09/s035",["p06/s018"]);edges("p09/s031",["p06/s031"]);edges("p09/s041",["p09/s066","p09/s044"]);
  const closure=g.closure("p09/s030");expect(closure.length===29&&closure.every(id=>!g.issues.has(id)),"closure");
  const tm=timeline.primary.find(q=>q.id==="p09/s030"),start=tm.startTick,duration=tm.endTick-start;
  // The exclusive ceil-rounded end tick is just outside the original clip.
  // Keep the affine endpoint rather than clamping it, so interpolation at
  // every active sample has the correct source clock.
  const sourceTime=t=>((start+t)*clock/(65536*48000)-f(clip,0))/f(clip,1);
  const reflect=p=>[-p[0],p[1],p[2]],keys=(channel,fn)=>({channel,value_type:"vec3",keys:[0,duration].map(t=>({tick:t,value:fn(sourceTime(t)),interpolation:"linear"}))});
  const p=m.parameters;
  expect(p.slice(14,18).every(x=>x===0),"zero fourth center");
  const motion=(axis,amplitude,cycles,phase_turns)=>({axis,amplitude,cycles,phase_turns});
  const centers=[
    {position:[-.2,.2,f(p,4)],strength:f(p,5),motion:[motion(0,-.1,2,.25),motion(1,.1,2,.25)]},
    {position:[-f(p,6),0,f(p,8)],strength:f(p,9),motion:[motion(1,3,2,0)]},
    {position:[0,f(p,11),f(p,12)],strength:f(p,13),motion:[motion(0,-9,.3,.25)]},
    {position:reflect(vec(p,14,3)),strength:f(p,17),motion:[]}
  ];
  const intervalEnd=f(p,19)+f(p,20);
  const field={centers,time_range:[sourceTime(0),sourceTime(duration)],waveform:"sine",amplitude:f(p,18),bias:[f(p,24),f(p,24)],visible:[f(p,19),intervalEnd],tint_interval:[intervalEnd-f(p,22),intervalEnd],tint:rgb(p[23])};
  const lights=[];
  for(let i=0;i<8;i++){
    const at=3+i*28,mode=l[at];if((mode&15)===0)continue;
    expect(mode===2,"point light without shadows");
    lights.push({kind:"point",position:reflect(vec(l,at+7,3)),range:f(l,at+13),front:rgb(l[at+1],f(l,at+2)),middle:rgb(l[at+3],f(l,at+4)),back:rgb(l[at+5],f(l,at+6))});
  }
  expect(lights.length===2,"lights");
  const ssao={minimum:f(a,1),maximum:f(a,2),radius:f(a,3),normal_threshold:f(a,4),samples:16,intensity:1,color:rgb(a[6])};
  const bloom={highlight:rgb(b[1]),mask:rgb(b[2]),mask_amplitude:f(b,3),mask_bias:f(b,4),blur_radius:f(b,19),blur_amplitude:f(b,20),color:rgb(b[21]),amplitude:f(b,22),screen:rgb(b[23],f(b,24)),composition:"add"};
  const fog={near:f(env,3),range:f(env,4),density:f(env,5),color:rgb(env[6])};
  const scene=copy(templates.scene),geometry=copy(templates.geometry);
  scene.duration_ticks=duration;
  const pos=u=>[-u,f(tr.parameters,7),f(tr.parameters,8)],rot=u=>[360*u,0,0];
  for(const obj of scene.objects)if(obj.id!=="sky-shell"){
    obj.transform={position:pos(sourceTime(0)),rotation:rot(sourceTime(0)),scale:vec(tr.parameters,0,3)};
    obj.tracks=[keys("transform.position",pos),keys("transform.rotation",rot)];
  }
  const target=u=>[-f(c.parameters,0)*(1-u),f(c.parameters,1)*(1-u)+.5,f(c.parameters,2)*(1-u)];
  const cameraPos=reflect(vec(c.parameters,3,3));
  scene.cameras=[{id:"pilot",shots:[{id:"c_pre_b",start_tick:0,end_tick:duration,position:cameraPos,target:target(sourceTime(0)),up:[0,1,0],projection:{fov_degrees:2*Math.atan(1/f(c.parameters,7))*180/Math.PI,near:f(c.parameters,8),far:f(c.parameters,9),aspect:16/9},target_track:keys("transform.position",target),transition:"cut",transition_ticks:0}]}];
  scene.provenance={reference:"Farbrausch fr-062: the cube, c_pre_b, CC BY-SA 3.0",source_revision:"8c8f82c2ae01133370e649bbc05916e7aceecadd",geometry_note:"Box graph nodes are conservative envelopes only. The analytic surface declarations determine all visible intersections."};
  const production=copy(templates.production),path="productions/nw20/c_pre_b";
  production.id="nw20.c_pre_b";production.title="the cube - c_pre_b (visual shot)";
  for(const kind of ["geometry","scene","song"])production[kind]=path+"."+kind+".json";production.graph=path+".nwgraph";
  production.analytic_surfaces={objects:copy(templates.production.analytic_surfaces.objects),field,ambient:rgb(l[2]),lights,fog,screen:{ssao,bloom}};
  production.fixed_ticks=[0,Math.floor(duration/4),Math.floor(duration/2),Math.floor(duration*3/4),duration-1];
  production.provenance={reference:scene.provenance.reference,scope:"Source-derived isolated visual shot; original-player comparison pending. Silent procedural clock, not the original music."};
  const song=copy(templates.song);song.duration_ticks=duration;song.tracks[0].notes[0].duration=duration;
  const outputs={};for(const [suffix,doc] of Object.entries({geometry,scene,production,song}))outputs[path+"."+suffix+".json"]=doc;
  // Independent source expressions at concrete world points, not re-evaluation
  // of the generated harmonic descriptions.
  const samples=production.fixed_ticks.map(t=>{
    const u=sourceTime(t),points=[[.5,0,0],[1,1,1],[3,0,0],[-4,.5,2]];
    const original=[[(.2+.1*Math.cos(u*Math.PI*4)),(.2+.1*Math.cos(u*Math.PI*4)),f(p,4)],[f(p,6),3*Math.sin(u*Math.PI*4),f(p,8)],[9*Math.cos(u*Math.PI*.6),f(p,11),f(p,12)],vec(p,14,3)];
    const values=points.map(point=>{
      const radii=original.map(q=>Math.hypot(...q.map((x,j)=>x-reflect(point)[j])));
      expect(radii.every(r=>r>0),"non-singular witness");
      const potential=radii.reduce((sum,r,i)=>sum+f(p,5+i*4)/r,0);
      const value=Math.sin((potential*f(p,18)+f(p,24))*2*Math.PI);
      return {point,value,visible:value>=field.visible[0]&&value<=field.visible[1],tinted:value>field.tint_interval[0]&&value<field.tint_interval[1]};
    });
    return {tick:t,sourceTime:u,centers:original.map(reflect),cameraTarget:target(u),gridTranslation:pos(u),gridRotationDegrees:rot(u),fieldSamples:values};
  });
  const report={name:"c_pre_b",sourceClip:"p09/s030",sourceStartTick:start,duration,sourceTimeEnd:1,staticRecords:closure.map(id=>({id,operator:g.byId.get(id).type+"."+g.byId.get(id).name,offset:g.byId.get(id).offset})),fieldMode:"moving reciprocal sum, sine",sourceFlags:5,geometryRectangles:108,cameraKeys:2,phaseKeys:0,ssao:true,samples,fog,composition:"add"};
  return {outputs,report};
}

export function loadRegularGrid(root=process.cwd()){
  const {docs,catalog}=readPinned(root),g=bindStatic(docs[0],catalog);
  const read=p=>JSON.parse(readFileSync(join(root,p),"utf8"));
  const pilot="productions/nw20/c_pre_ab";
  const templates={production:read(pilot+".production.json"),geometry:read(pilot+".geometry.json"),
    scene:read(pilot+".scene.json"),song:read(pilot+".song.json")};
  const timeline=read("docs/nw20/timeline.json"),clock=docs[0].options.beatFrequencyQ16;
  const output=generateRegularGrid(g,clock,timeline,templates);
  const moving=generateMovingGrid(g,clock,timeline,templates);
  Object.assign(output,moving.outputs);
  output["docs/nw20/regular-grid-semantics.json"].shots.push(moving.report);
  output["docs/nw20/regular-grid-semantics.json"].scope="Static dependency inventory for all primary clips and source-derived authoring checks for three regular-grid shots. Not a complete runtime interpreter or original-player comparison.";
  return output;
}
if(process.argv[1]&&import.meta.url===pathToFileURL(resolve(process.argv[1])).href){
  const outputs=loadRegularGrid();
  if(process.argv[2]==="--write"){
    for(const [path,value] of Object.entries(outputs))writeFileSync(path,JSON.stringify(value,null,2)+"\n");
  }else if(process.argv.length===2)process.stdout.write(JSON.stringify(outputs,null,2)+"\n");
  else throw Error("usage: regular_grid_shots.mjs [--write]");
}
