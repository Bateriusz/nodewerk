// Lower a late cue from the pinned WZ4 graph into ordinary Nodewerk inputs.
import assert from "node:assert/strict";
import { readFileSync, writeFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
import { resolve } from "node:path";
import { readPinned, bindStatic, floatWord as f } from "./inspect_reference.mjs";
import { timeline } from "./timeline.mjs";
import { perlinTexture } from "./morph_grid.mjs";
import { cellMap } from "./cell_texture.mjs";

const read=p=>JSON.parse(readFileSync(p,"utf8"));
const reflect=([x,y,z])=>[-x,y,z];
const vec=(p,i)=>p.slice(i,i+3).map(f);
const rgb=(w,amp=1)=>[16,8,0].map(s=>((w>>>s)&255)*amp/255);
const seq=(n,fn)=>Array.from({length:n},(_,i)=>fn(i/(n-1)));
const tau=2*Math.PI;

function orbit(target,pitch,yaw,roll,distance,zoom){
  const [x,y,z]=[pitch,yaw,roll].map(a=>tau*a);
  const sx=Math.sin(x),cx=Math.cos(x),sy=Math.sin(y),cy=Math.cos(y),sz=Math.sin(z),cz=Math.cos(z);
  const forward=[cx*cz*sy+sx*sz,cx*sz*sy-sx*cz,cx*cy];
  return {eye:reflect(target.map((v,i)=>v-distance*forward[i])),target:reflect(target),zoom,
    up:reflect([sx*cz*sy-cx*sz,sx*sz*sy+cx*cz,sx*cy])};
}

function spline(record,channel,t){
  if((record.parameters[3]&3)===2 && (t<=0||t>=f(record.parameters[2])))return 0;
  const keys=record.array.filter(k=>k[1]===channel).map(k=>[f(k[0]),f(k[2])]).sort((a,b)=>a[0]-b[0]);
  if(!keys.length)return 0;
  if(keys.length===1)return keys[0][1];
  let i=keys.findIndex(k=>k[0]>t)-1;
  if(t>=keys.at(-1)[0])i=keys.length-2;
  i=Math.max(i,0);
  const [a,x]=keys[i],[b,y]=keys[i+1],u=(t-a)/(b-a);
  if(keys.length===2||record.parameters[1]===1||u<0||u>1)return x+(y-x)*u;
  const [p,v]=keys[i-1]??[2*a-b,2*x-y],[q,w]=keys[i+2]??[2*b-a,2*y-x];
  const d0=(b-a)*(x-v)/(a-p),d1=(b-a)*(w-y)/(q-b);
  return x+(y-x)*(3*u*u-2*u**3)+(u**3-2*u*u+u)*(d0+y-x)/2+(u**3-u*u)*(d1+y-x)/2;
}

export function lateShot(name,root="."){
  const {docs,catalog}=readPinned(root),g=bindStatic(docs[0],catalog),clock=docs[0].options;
  const cue=timeline(g,clock).primary.find(q=>q.store===(name==="c_outro"?"; outro":name));
  const closure=g.closure(cue.id),nodes=closure.map(id=>g.byId.get(id));
  assert.ok(closure.every(id=>!g.issues.has(id)));
  const by=n=>nodes.find(r=>r.name===n), params=n=>by(n)?.parameters;
  const rec=id=>g.byId.get(id);
  const clip=rec(cue.id).parameters,duration=cue.endTick-cue.startTick;
  const time=u=>f(clip[5])+(f(clip[6])-f(clip[5]))*Math.max(0,Math.min(1,((cue.startTick+duration*u)*clock.beatFrequencyQ16/(65536*48000)-cue.startBeat)/(cue.endBeat-cue.startBeat)));
  const track=(channel,sample,count=129)=>({channel,value_type:"vec3",keys:seq(count,u=>{
    const tick=Math.round(u*duration);return {tick,value:sample(time(tick/duration)),interpolation:"linear"};
  })});
  const template=by("SliceAndDice")?"c_pre_d":by("Displace")?"c_pre_c":"c_pre_ab";
  const get=kind=>read(root+"/productions/nw20/"+template+"."+kind+".json");
  const geometry=get("geometry"),scene=get("scene"),production=get("production"),cfg=production.analytic_surfaces;
  const m=params("ModSlice"),flags=params("SphereSlicer")[17],c=params("Camera");
  const centers=[0,1,2,3].map(i=>({position:reflect(vec(m,2+i*4)),strength:f(m[5+i*4]),motion:[]}));
  const lo=f(m[19]),hi=lo+f(m[20]),field={centers,time_range:[time(0),time(1)],reciprocal_sum:!!(flags&8),
    waveform:(flags&1)?"sine":"fractional",amplitude:f(m[18]),bias:[f(m[24]),f(m[24])],
    visible:[lo,hi],tint_interval:[lo,lo],tint:rgb(m[23]),controls:{lower:[lo],upper:[hi],tint_low:[f(m[21])],tint_high:[f(m[21])+f(m[22])]},
    invert_wave:!!(flags&32),invert_tint:!!(flags&16)};
  cfg.field=field;delete cfg.camera_reference;
  const l=params("ModLight");cfg.ambient=rgb(l[2]);cfg.lights=[];
  for(let i=3;i<l.length;i+=28){
    if(!l[i])continue;
    const lobes={front:rgb(l[i+1],f(l[i+2])),middle:rgb(l[i+3],f(l[i+4])),back:rgb(l[i+5],f(l[i+6]))};
    const [x,y,z]=vec(l,i+10);
    cfg.lights.push(l[i]===1?{kind:"directional",toward:[x,-y,-z],...lobes}:
      {kind:"point",position:reflect(vec(l,i+7)),range:f(l[i+13]),...lobes});
  }
  const env=params("ModLightEnv");delete cfg.fog;
  if(env[2]&1)cfg.fog={near:f(env[3]),range:f(env[4]),density:f(env[5]),color:rgb(env[6])};
  const a=params("SSAO"),b=params("Bloom"),d=params("DepthOfField2");
  if(a||b){
    const ssao=a?{minimum:f(a[1]),maximum:f(a[2]),radius:f(a[3]),normal_threshold:f(a[4]),samples:4<<a[7],intensity:1,color:rgb(a[6])}:null;
    const bloom=b?{highlight:rgb(b[1]),mask:rgb(b[2]),mask_amplitude:f(b[3]),mask_bias:f(b[4]),blur_radius:f(b[19]),blur_amplitude:f(b[20]),color:rgb(b[21]),amplitude:f(b[22]),screen:rgb(b[23],f(b[24])),composition:b[25]?"screen":"add"}:
      {highlight:[0,0,0],mask:[0,0,0],mask_amplitude:0,mask_bias:0,blur_radius:1,blur_amplitude:0,color:[0,0,0],amplitude:0,screen:[1,1,1],composition:"add"};
    cfg.screen={ssao,bloom};
    if(d){
      const order=[];let n=by("Camera");
      while(n&&n.name!=="Render"){if(["Bloom","SSAO","DepthOfField2"].includes(n.name))order.unshift(({Bloom:"bloom",SSAO:"ao",DepthOfField2:"dof"})[n.name]);n=rec(g.edges.get(n.id)[0]?.source);}
      Object.assign(cfg.screen,{order,depth_of_field:{focal_depth:f(d[1]),focus_range:f(d[2]),unfocus_range:f(d[3]),medium_radius:f(d[4]),large_radius:f(d[5])}});
    }
  }else delete cfg.screen;
  const tr=nodes.find(r=>r.type==="Wz4Render"&&r.name==="Transform"&&g.closure(r.id).some(id=>rec(id).name==="SphereSlicer")).parameters;
  let rotation=t=>vec(tr,3), camera;
  if(name==="c_pre_e"){
    assert.equal(flags,53);
    field.controls.upper=seq(2,u=>.7-.5*time(u));field.controls.tint_low=[0];field.controls.tint_high=field.controls.upper.map(x=>x-.08);
    // In the source the 9.34 mesh scale precedes material assignment.
    const texture=params("Perlin"),red=perlinTexture(texture,1,2),data=Buffer.alloc(red.length*2);
    red.forEach((v,i)=>data.writeUInt16LE(Math.round(v*32767),i*2));
    const scale=f(params("Tex2D")[4])*scene.objects[0].transform.scale[0];
    field.texture={coordinates:"model_xy",map:{format:"u15le",size:[256,256],data:data.toString("base64")},
      uv_scale:[-scale,scale],amplitude:[f(m[25]),f(m[25])]};
    rotation=t=>[t,t,0];
    const cs=by("Spline");assert.equal(cs.strings[0],by("Camera").strings[1]);
    camera=t=>({eye:reflect([0,1,2].map(i=>spline(cs,i,t))),target:reflect([3,4,5].map(i=>spline(cs,i,t))),zoom:spline(cs,6,t)});
    // Explicit, shot-local budget for four field terms plus filtered texture at finite cuts.
    production.rendering.resource_budget={max_pixel_iterations:10000000};
  }else if(name==="c_break"){
    const fx=nodes.find(r=>r.name==="Spline"&&r.strings[0]==="fx"),cs=nodes.find(r=>r.name==="Spline"&&r.strings[0]==="sc");
    assert.equal(flags,30);
    const height=perlinTexture(params("Perlin"),3,3),data=Buffer.alloc(height.length*2);
    height.forEach((v,i)=>data.writeUInt16LE(Math.round(v*32767),i*2));
    const gain=seq(257,u=>5*spline(fx,1,time(u)));
    Object.assign(cfg.deformation,{map:{format:"u15le",size:[256,256],data:data.toString("base64")},gain:Math.ceil(Math.max(...gain.map(Math.abs))),gain_curve:gain,uv_drift:.25,uv_scale:f(params("ModMisc")[42])});
    for(let i=0;i<4;i++)field.controls["strength"+i]=seq(513,u=>1+.3*Math.sin(tau*(time(u)*8+i/4)));
    field.controls.tint_low=[0];field.controls.tint_high=[hi-.01];
    field.controls.texture_gain=seq(257,u=>spline(fx,0,time(u)));
    const sampler=params("Tex2DSurround");
    field.texture={coordinates:"model_triplanar",map:cellMap(params("Cell")),uv_scale:[-f(sampler[3]),f(sampler[4])],amplitude:[1,1],
      rotation:vec(sampler,6)};
    rotation=t=>[t,0,0];
    camera=t=>({eye:reflect([0,1,2].map(i=>spline(cs,i,t))),target:reflect([3,4,5].map(i=>spline(cs,i,t))),zoom:spline(cs,6,t)});
    production.rendering.resource_budget={max_pixel_iterations:18000000};
  }else if(["c_post_aa","c_post_ab"].includes(name)){
    const first=name==="c_post_aa";
    assert.equal(flags,14);assert.equal(c[13],first?2:0);
    field.controls.tint_low=[hi-f(m[22])];field.controls.tint_high=[hi];
    if(first){
      centers[2].position[0]=0;
      centers[2].motion=[{axis:0,amplitude:-10,cycles:4/tau,phase_turns:.25}];
    }else field.bias=[2*time(0)+.2,2*time(1)+.2];
    const scale=f(params("Tex2DSurround")[2])*scene.objects[0].transform.scale[0];
    const rotate=params("Rotate");
    assert.deepEqual(rotate.slice(1,8).map(f),[.5,.5,0,1,1,.5,.5]);
    field.texture={coordinates:"model_triplanar",map:cellMap(params("Cell")),uv_scale:[-scale,scale],amplitude:[f(m[25]),f(m[25])]};
    camera=first?t=>orbit(vec(c,0),0,.02*t+.35,0,f(c[10]),f(c[7])):
      ()=>({eye:reflect(vec(c,3)),target:reflect(vec(c,0)),zoom:f(c[7])});
    production.rendering.resource_budget={max_pixel_iterations:14000000};
  }else if(["c_post_c","c_post_d"].includes(name)){
    assert.equal(params("Phong")[1],7); // diffuse front/middle/back, no specular lobe
    assert.deepEqual(params("ModMaterial").slice(0,2),[17,6]);
    cfg.layer_blend="addsmooth";delete cfg.objects["sky-shell"];scene.objects=scene.objects.filter(o=>o.id!=="sky-shell");
    field.controls.tint_low=[hi-f(m[22])];field.controls.tint_high=[hi];
    if(name==="c_post_c"){
      centers[2].position[0]=0;centers[2].motion=[{axis:0,amplitude:-10,cycles:1,phase_turns:0}];
    }else{
      for(const spec of Object.values(cfg.objects))if(spec.kind==="stack")Object.assign(spec,{count:16,spacing:2});
      field.bias=[32*time(0)+.7,32*time(1)+.7];
    }
    field.controls.texture_gain=seq(129,u=>.25*u*u*(3-2*u));
    const scale=f(params("Tex2DSurround")[2]);
    field.texture={coordinates:"model_triplanar",map:cellMap(params("Cell")),uv_scale:[-scale,scale],amplitude:[0,.25]};
    cfg.lights[0].position[0]=0;cfg.lights[0].motion_x=[-10,1,0];
    rotation=t=>[t*.5,0,0];camera=t=>orbit(vec(c,0),0,t*.5,f(c[16]),18-15*t,f(c[7]));
    if(name==="c_post_d")camera=t=>orbit(vec(c,0),2.2*t+.2,2.5*t,f(c[16]),20,f(c[7]));
  }else if(name==="c_post_e"){
    assert.equal(flags,13);
    delete cfg.objects["sky-shell"];scene.objects=scene.objects.filter(o=>o.id!=="sky-shell");
    field.controls.tint_low=[hi-f(m[22])];field.controls.tint_high=[hi];
    field.controls.bias=seq(41,u=>Math.min(time(u),.975)*8+.5);
    field.controls.upper=seq(2,u=>lo+time(u)*2.1);
    const scale=.25*f(params("Tex2DSurround")[2]);
    field.texture={coordinates:"model_triplanar",map:cellMap(params("Cell")),uv_scale:[-scale,scale],amplitude:[f(m[25]),f(m[25])]};
    cfg.screen.ssao.minimum_fade_ticks=[Math.round(.9*duration),duration];
    rotation=t=>[t,0,0];camera=t=>orbit(vec(c,0),...vec(c,14),(25+10*t)*.5,f(c[7]));
  }else if(name==="c_outro"){
    assert.equal(flags,39);assert.deepEqual(params("ModMaterial").slice(0,2),[16,1]);
    delete cfg.objects["sky-shell"];scene.objects=scene.objects.filter(o=>o.id!=="sky-shell");
    field.waveform="half_sine";
    const axes=[[0,1,-1],[0,1,1],[0,-1,-1],[1,1,-1]];
    centers.forEach((center,i)=>{
      center.motion=reflect(axes[i]).flatMap((a,axis)=>a?[{axis,amplitude:1.5*a,cycles:4,phase_turns:(i+1)/4}]:[]);
    });
    const sf=by("Spline"),misc=params("ModMisc");
    const envelope=u=>spline(sf,0,16*time(u));
    cfg.layer_blend={mode:"premultiplied",order:["grid-y","grid-z","grid-x","outer-shell"],
      alpha:seq(1025,u=>1-envelope(u)),diffuse:seq(1025,u=>1+(rgb(misc[8])[0]-1)*envelope(u)),
      gain:seq(257,u=>{const x=Math.max(0,Math.min(1,2*time(u)-1));return 1-x*x*(3-2*x);})};
    camera=()=>orbit(vec(c,0),...vec(c,14),f(c[10]),f(c[7]));rotation=t=>[t,.2*t,0];
  }else throw Error("unmapped original cue "+name);
  for(const obj of scene.objects){
    if(obj.id.includes("sky"))continue;
    if(template==="c_pre_ab")obj.transform.scale=vec(tr,0).map(v=>["c_post_e","c_outro"].includes(name)?v*.25:v);
    obj.transform.position=reflect(vec(tr,6));const degrees=t=>rotation(t).map((x,i)=>x*360*(i===0?1:-1));
    obj.transform.rotation=degrees(time(0));obj.tracks=[track("transform.rotation",degrees,2)];
  }
  const pose=camera(time(0)),shot=scene.cameras[0].shots[0];
  Object.assign(shot,{id:name,end_tick:duration,position:pose.eye,target:pose.target,up:pose.up??[0,1,0],
    projection:{fov_degrees:2*Math.atan(1/pose.zoom)*180/Math.PI,near:f(c[8]),far:f(c[9]),aspect:16/9},
    position_track:track("transform.position",t=>camera(t).eye),target_track:track("transform.position",t=>camera(t).target)});
  // An ordinary shot has a fixed up vector. Use short arcs through both
  // poles, preserving the original Euler frame and continuous eye position.
  if(name==="c_post_d"){
    scene.cameras[0].shots=Array.from({length:512},(_,i)=>{
      const start=Math.round(duration*i/512),end=Math.round(duration*(i+1)/512);
      const keys=[start,end].map(tick=>({tick,value:camera(time(tick/duration)).eye,interpolation:"linear"}));
      const {target_track,...arc}=shot;
      return {...arc,id:name+"-"+i,start_tick:start,end_tick:end,position:keys[0].value,
        up:camera(time((start+end)/(2*duration))).up,position_track:{...shot.position_track,keys}};
    });
  }
  scene.duration_ticks=duration;
  const prefix="productions/nw20/"+name;production.id="nw20."+name;production.title="the cube - "+name;
  for(const k of ["geometry","song","scene"])production[k]=prefix+"."+k+".json";
  production.graph=prefix+".nwgraph";production.fixed_ticks=seq(5,u=>Math.floor((duration-1)*u));
  scene.provenance={reference:"Farbrausch fr-062: the cube, "+cue.id+" ("+name+"), CC BY-SA 3.0",source_revision:"8c8f82c2ae01133370e649bbc05916e7aceecadd"};
  production.provenance={reference:scene.provenance.reference,scope:"Source-derived isolated shot and procedural score excerpt."};
  return {production,scene,geometry};
}
if(process.argv[1]&&pathToFileURL(resolve(process.argv[1])).href===import.meta.url){
  const name=process.argv[2];for(const [kind,value] of Object.entries(lateShot(name)))
    writeFileSync("productions/nw20/"+name+"."+kind+".json",JSON.stringify(value,null,2)+"\n");
}
