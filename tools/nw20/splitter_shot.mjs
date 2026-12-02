// Map pinned source records, not a screenshot, into an ordinary editable shot.
import assert from "node:assert/strict";
import { readFileSync, writeFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";
import { createHash } from "node:crypto";
import { readPinned, bindStatic, floatWord as f } from "./inspect_reference.mjs";
import { readSplitter, construct, planeStream } from "./splitter_reference.mjs";
import { timeline } from "./timeline.mjs";

const NAME="c_pre_d";
const PREFIX="productions/nw20/"+NAME;
const rev="8c8f82c2ae01133370e649bbc05916e7aceecadd";
const rgb=(w,amp=1)=>[16,8,0].map(s=>((w>>>s)&255)/255*amp);
const vec=(p,i)=>p.slice(i,i+3).map(f);
const reflect=([x,y,z])=>[-x,y,z];

export function splitterShot(root,referenceRoot=root){
  const {docs,catalog}=readPinned(referenceRoot), options=docs[0].options, g=bindStatic(docs[0],catalog);
  const clip=timeline(g,options).primary.find(s=>s.store===NAME);
  assert.deepEqual([clip.id,clip.line,clip.startBeat,clip.endBeat],["p11/s014",5,128,160]);
  const rec=id=>g.byId.get("p11/s"+id);
  const script=id=>rec(id).strings[0].split(/\r?\n/).map(x=>x.split("#")[0].split("//")[0]).join("").toLowerCase().replace(/\s/g,"");
  const edge=(id,...sources)=>assert.deepEqual(g.edges.get("p11/s"+id).map(e=>e.source),sources);
  edge("014","p11/s013");edge("013","p11/s052");edge("052","p11/s005");
  edge("005","p11/s011");edge("011","p11/s006");
  edge("006","p11/s000","p11/s054","p11/s007","p11/s009","p11/s010");
  edge("009","p11/s002");edge("002","p11/s053","p11/s004");edge("053","p06/s017");edge("010","p06/s031");
  assert.equal(script("000"),"colphase=clipphase+clipsize-colsize;bias=time*2+0.3;pos2.x=5+time*4;");
  assert.equal(script("009"),"trans.x=time*2;");
  assert.equal(script("013"),"rot.x=time;target.x=time*7;distance=5-time*2;");
  const duration=clip.endTick-clip.startTick;
  const u=t=>Math.max(0,Math.min(1,((clip.startTick+t)*options.beatFrequencyQ16/(65536*48000)-128)/32));
  const read=s=>JSON.parse(readFileSync(join(root,"productions/nw20/c_pre_ab."+s+".json"),"utf8"));
  const production=read("production"),scene=read("scene"),song=read("song");
  const spec=readSplitter(referenceRoot),model=construct(spec),stream=planeStream(model);
  const planeDigest=createHash("sha256").update(stream).digest("hex");
  assert.equal(model.planes.length,2990);
  assert.equal(planeDigest,"dff2a14e370a55c725505f2b729656bb02a35950cfa556c21299279de13384fa");
  const half=spec.cube.map(x=>x/2), replicas=[2,2,2];
  const sky=g.byId.get("p06/s028").parameters.slice(3).map(w=>f(w)/2);
  assert.deepEqual(sky,[512,512,512]);
  const box=(id,half_extents)=>({id,operator:"nw.geom.box",version:"1.0.0",parameters:{half_extents}});
  const geometry={format:"nw13.geometry",schema_version:1,root:{id:"splitter-and-sky",
    operator:"nw.geom.union",version:"1.0.0",children:[box("splitter-bound",half.map((x,i)=>x*replicas[i])),box("sky-bound",sky)]}};
  const m=rec("000").parameters,c=rec("013").parameters,dof=rec("052").parameters,l=rec("007").parameters,
        env=rec("054").parameters,a=rec("005").parameters,b=rec("011").parameters,moved=rec("009").parameters;
  assert.equal(rec("008").parameters[17],14);
  assert.deepEqual([c[13],c[17],...vec(c,0).slice(1),f(c[6]),f(c[14]),f(c[16])],[2,3,0,0,0,0,0]); // Target.x is overwritten by the verified script.
  assert.deepEqual([dof[0],dof[6],env[2],a[7],b[0],b[5],b[8],b[11],b[25],b[26]],[0,0,1,1,1,0,0,0,0,0]);
  const centers=[0,1,2,3].map(i=>({position:reflect(vec(m,2+i*4)),strength:f(m[5+i*4]),motion:[]}));
  // Source's fourth term is zero and exactly duplicates the unshifted
  // origin of term 0. Its singular set is already excluded by term 0.
  assert.equal(centers[3].strength,0);assert.deepEqual(centers[3].position,centers[0].position);centers.pop();
  centers[2].position[0]=-5;centers[2].linear={axis:0,rate:-4};
  const upper=f(m[19])+f(m[20]),lights=[];
  for(let n=0;n<8;n++){
    const i=3+n*28, mode=l[i];if(!mode)continue;
    assert.equal(mode,2);
    const lobes={front:rgb(l[i+1],f(l[i+2])),middle:rgb(l[i+3],f(l[i+4])),back:rgb(l[i+5],f(l[i+6]))};
    lights.push({kind:"point",position:reflect(vec(l,i+7)),range:f(l[i+13]),...lobes});
  }
  production.id="nw20."+NAME;production.title="the cube - "+NAME;
  for(const key of ["geometry","scene","song"])production[key]=PREFIX+"."+key+".json";
  production.graph=PREFIX+".nwgraph";
  production.analytic_surfaces={
    objects:{splitter:{kind:"partition",masked:true,flat:false},sky:{kind:"shell",facing:"inward",masked:false,flat:true}},
    partition:{half,replicas,plane_count:model.planes.length,planes_le:stream.toString("base64"),reflection:"x"},
    camera_reference:"right",
    field:{centers,time_range:[u(0),u(duration)],reciprocal_sum:true,waveform:"fractional",
           amplitude:f(m[18]),bias:[.3+2*u(0),.3+2*u(duration)],visible:[f(m[19]),upper],
           tint_interval:[upper-f(m[22]),upper],tint:rgb(m[23])},
    ambient:rgb(l[2]),lights,fog:{near:f(env[3]),range:f(env[4]),density:f(env[5]),color:rgb(env[6])},
    screen:{order:["bloom","ao","dof"],
      ssao:{minimum:f(a[1]),maximum:f(a[2]),radius:f(a[3]),normal_threshold:f(a[4]),samples:8,intensity:1,color:rgb(a[6])},
      bloom:{highlight:rgb(b[1]),mask:rgb(b[2]),mask_amplitude:f(b[3]),mask_bias:f(b[4]),blur_radius:f(b[19]),
             blur_amplitude:f(b[20]),color:rgb(b[21]),amplitude:f(b[22]),screen:rgb(b[23],f(b[24])),composition:"add"},
      depth_of_field:{focal_depth:f(dof[1]),focus_range:f(dof[2]),unfocus_range:f(dof[3]),
                      medium_radius:f(dof[4]),large_radius:f(dof[5])}},
  };
  const transform={position:[-2*u(0),0,0],rotation:vec(moved,3).map(turn=>360*turn),scale:[spec.scale,spec.scale,spec.scale]};
  assert.deepEqual(moved.slice(0,3).map(f),[1,1,1]);
  const makeTrack=(ticks,pose)=>({channel:"transform.position",value_type:"vec3",keys:ticks.map(tick=>
    ({tick,value:pose(tick),interpolation:"linear"}))});
  const position=t=>[-2*u(t),0,0];
  scene.objects=[
    {id:"splitter",geometry:"splitter-bound",material:"sliced",transform,
     tracks:[makeTrack([0,duration],position)]},
    {id:"sky",geometry:"sky-bound",material:"black",transform:{position:[0,0,0],rotation:[0,0,0],scale:[1,1,1]}},
  ];
  const yaw=f(c[15])*2*Math.PI, sy=Math.sin(yaw),cy=Math.cos(yaw);
  const target=t=>[-7*u(t),0,0];
  const eye=t=>{
    const v=u(t), theta=2*Math.PI*v, x=Math.cos(theta), y=Math.sin(theta),distance=5-2*v;
    const k=[-x*sy,-y,x*cy];
    return target(t).map((a,i)=>a-distance*k[i]);
  };
  const cameraTicks=Array.from({length:257},(_,i)=>Math.floor(duration*i/256));
  scene.duration_ticks=duration;
  const shot=scene.cameras[0].shots[0];
  Object.assign(shot,{id:NAME,end_tick:duration,position:eye(0),target:target(0),up:[-cy,0,-sy],
    projection:{fov_degrees:2*Math.atan(1/f(c[7]))*180/Math.PI,near:f(c[8]),far:f(c[9]),aspect:16/9},
    position_track:makeTrack(cameraTicks,eye),target_track:makeTrack(cameraTicks,target)});
  scene.provenance={reference:"Farbrausch fr-062: the cube, "+NAME+", CC BY-SA 3.0",source_revision:rev};
  production.provenance={reference:scene.provenance.reference,scope:"Isolated source-derived visual shot with silent clock; original-player comparison pending."};
  production.fixed_ticks=[0,Math.floor(duration/4),Math.floor(duration/2),Math.floor(duration*3/4),duration-1];
  song.duration_ticks=duration;song.tracks[0].notes[0].duration=duration;
  return {geometry,scene,production,song};
}

if(process.argv[1]&&pathToFileURL(resolve(process.argv[1])).href===import.meta.url){
  const [work,ref]=process.argv.slice(2).filter(x=>x!=="--check");
  const root=resolve(work||".");
  const reference=resolve(ref||root);
  for(const [suffix,doc] of Object.entries(splitterShot(root,reference))){
    const path=join(root,PREFIX+"."+suffix+".json"), data=JSON.stringify(doc,null,2)+"\n";
    if(process.argv.includes("--check"))assert.equal(readFileSync(path,"utf8"),data,path);
    else writeFileSync(path,data);
  }
}
