// NW-20 c_pre_ab: independent mathematical reference probes and native
// camera authoring input. No alternative production renderer or new engine API.
// Sources and limits: docs/nw20/pilot-semantics.md. Only admitted pinned inputs.
import { readPinned, bindStatic } from "./inspect_reference.mjs";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";

export function pilotModel(records,clock) {
  function node(id,type,n) {
    const r=records.get(id);
    if(!r||`${r.type}.${r.name}`!==type||r.parameters.length!==n)throw Error(`unexpected source record ${id}`);
    return r;
  }
  const word=x=>{const b=new ArrayBuffer(4),v=new DataView(b);v.setUint32(0,x,true);return v.getFloat32(0,true);};
  const get=(id,type,n)=>node(id,type,n).parameters;
  const f=(a,i)=>word(a[i]),v=(a,i,n)=>a.slice(i,i+n).map(word);
  const rgb=w=>`#${(w&0xffffff).toString(16).padStart(6,"0")}`;
  const argb=w=>`0x${w.toString(16).padStart(8,"0")}`;
  const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
  const require=(condition,msg)=>{if(!condition)throw Error(`pilot premise: ${msg}`);};
  const active=s=>s.split(/\r?\n/).map(x=>x.split("#")[0].trim()).filter(Boolean).join("").replace(/\s/g,"").toLowerCase();
  const clip=get("p09/s015","Wz4Render.Clip",8),grid=get("p06/s019","Wz4Mesh.Grid",4),mul=get("p06/s022","Wz4Mesh.Multiply",11);
  const tx=get("p06/s024","Wz4Mesh.Transform",10),tz=get("p06/s020","Wz4Mesh.Transform",10),outer=get("p06/s032","Wz4Mesh.Cube",6),sky=get("p06/s028","Wz4Mesh.Cube",6);
  const transform=node("p09/s017","Wz4Render.Transform",10);
  const slice=get("p09/s028","ModShader.SphereSlicer",25),mod=node("p09/s018","Wz4Render.ModSlice",26),m=mod.parameters,cam=node("p09/s022","Wz4Render.Camera",19),c=cam.parameters;
  const mat=get("p09/s025","ModMtrl.ModMaterial",10),skyMat=get("p06/s027","ModMtrl.ModMaterial",10),flat=get("p06/s026","ModShader.Flat",1),phong=get("p09/s023","ModShader.Phong",3);
  const env=get("p09/s020","Wz4Render.ModLightEnv",36),light=get("p09/s063","Wz4Render.ModLight",227),ao=get("p09/s021","Wz4Render.SSAO",8),bloom=get("p09/s065","Wz4Render.Bloom",27);
  require(clock===152917,"clock");
  require(clip[3]===1&&clip[7]===1&&f(clip,5)===0&&f(clip,6)===1,"normalized active clip");
  require(same(grid.slice(0,3),[1,1,2]),"double-sided one-quad grid");
  require(same(v(mul,0,9),[1,1,1,0,0,0,0,1,0])&&mul[9]===32&&mul[10]===1,"centered repeat");
  require(same(v(tx,0,9),[1,1,1,.25,0,0,0,0,0])&&tx[9]===0,"X rotation");
  require(same(v(tz,0,9),[1,1,1,0,0,.25,0,0,0])&&tz[9]===0,"Z rotation");
  require(same(v(transform.parameters,0,9),[1,1,1,0,0,0,0,0,0])&&active(transform.strings[0])==="","render transform identity");
  require(outer.slice(0,3).every(x=>x===1)&&sky.slice(0,3).every(x=>x===1),"cube tessellation");
  require(get("p06/s029","Wz4Mesh.Invert",1)[0]===0,"sky invert all");
  require(get("p06/s030","Wz4Mesh.SetMaterial",2).every(x=>x===0)&&get("p09/s024","Wz4Mesh.SetMaterial",2).every(x=>x===0),"material assignment all");
  require(slice[17]===6&&m[0]===0&&m[1]===0&&same(v(m,2,16),[0,0,0,1,0,0,0,0,0,0,0,0,0,0,0,0]),"field mode and environment");
  require(active(mod.strings[0])==="colphase=clipphase+clipsize-colsize;bias=-time*0.5+0.5;","field script");
  require(c[13]===2&&f(c,6)===0&&f(c,16)===0&&c[17]===3,"orbit perspective/no roll");
  require(active(cam.strings[0])==="distance=30-(1/(2-time))*25;target.x=-time*2;rot.x=rot.x-(1-time)*0.10;rot.y=rot.y+time*0.25;","camera script");
  require(mat[0]===19&&skyMat[0]===19&&mat[1]===0&&skyMat[1]===0&&mat[2]===7&&skyMat[2]===7,"single-sided opaque material and alpha-test disabled");
  const lights=[];
  // Original declarations have 28 stored words per light, starting at word 3.
  for(let i=0;i<8;i++){
    const a=3+28*i,mode=light[a];
    if((mode&15)===0)continue;
    lights.push({index:i,mode,kind:["off","directional","point","spot"][mode&15],shadows:!!(mode&16),front:{color:rgb(light[a+1]),amplitude:f(light,a+2)},middle:{color:rgb(light[a+3]),amplitude:f(light,a+4)},back:{color:rgb(light[a+5]),amplitude:f(light,a+6)},position:v(light,a+7,3),directionOfEmission:v(light,a+10,3),range:f(light,a+13)});
  }
  require(lights.length===2&&lights[0].kind==="point"&&lights[1].kind==="directional","active lights");
  return {clock,clip:{startBeat:f(clip,0),lengthBeats:f(clip,1),time0:f(clip,5),time1:f(clip,6)},
    geometry:{size:f(grid,3),count:mul[9],spacing:f(mul,7),outer:v(outer,3,3),sky:v(sky,3,3),groups:[{source:"p06/s023",axis:1,sign:1},{source:"p06/s024",axis:2,sign:1},{source:"p06/s020",axis:0,sign:-1}]},
    field:{strength:f(m,5),center:v(m,2,3),amplitude:f(m,18),clipStart:f(m,19),clipWidth:f(m,20),colorWidth:f(m,22),storedColorStart:f(m,21),storedBias:f(m,24),color:rgb(m[23]),textureAmplitude:f(m,25)},
    camera:{target:v(c,0,3),baseRotationTurns:v(c,14,3),zoom:f(c,7),near:f(c,8),far:f(c,9),clearColor:argb(c[11])},
    material:{gridFlags:mat[0],gridFeatureFlags:mat[9],skyFlags:skyMat[0],flatColor:rgb(flat[0]),phong:{flags:phong[1],specularExponent:f(phong,0),specularEnabled:!!(phong[1]&8),transparency:1,transparencyOrigin:"absent serialized word; declaration default"},environment:{index:env[0],features:env[2]},ambient:rgb(light[2]),lights},
    effects:{order:["scene","SSAO","Bloom"],ssao:{minOcclude:f(ao,1),maxOcclude:f(ao,2),sampleRadius:f(ao,3),normalThreshold:f(ao,4),output:ao[5],color:rgb(ao[6]),quality:ao[7],intensity:1,intensityOrigin:"absent serialized word; declaration default",fog:0},bloom:{maskFlags:bloom[0],highlightColor:argb(bloom[1]),maskColor:argb(bloom[2]),maskAmplitude:f(bloom,3),maskBias:f(bloom,4),useAlpha:!!bloom[5],useDepth:!!bloom[8],multiplyScreenColor:!!bloom[11],grayMaskColor:argb(bloom[16]),grayMaskAmplitude:f(bloom,17),grayMaskBias:f(bloom,18),blurRadius:f(bloom,19),blurAmplitude:f(bloom,20),bloomColor:argb(bloom[21]),bloomAmplitude:f(bloom,22),screenColor:argb(bloom[23]),screenAmplitude:f(bloom,24),composition:bloom[25],debug:bloom[26],preBlurMode:0,preBlurOrigin:"absent serialized word; declaration default"}}};
}

export function sourcePose(model,u){
  if(!Number.isFinite(u)||u<0||u>1)throw Error("local clip time must be in [0,1]");
  const c=model.camera,rx=2*Math.PI*(c.baseRotationTurns[0]-.1*(1-u)),ry=2*Math.PI*(c.baseRotationTurns[1]+.25*u);
  // Compose geometric X then Y rotations; this shot's Z rotation/tilt are zero.
  const forward=[Math.cos(rx)*Math.sin(ry),-Math.sin(rx),Math.cos(rx)*Math.cos(ry)];
  const up=[Math.sin(rx)*Math.sin(ry),Math.cos(rx),Math.sin(rx)*Math.cos(ry)];
  const right=[Math.cos(ry),0,-Math.sin(ry)];
  const target=[-2*u,c.target[1],c.target[2]],distance=30-25/(2-u);
  return {position:target.map((x,i)=>x-distance*forward[i]),target,forward,up,right,distance,zoom:c.zoom,near:c.near,far:c.far};
}

export function sourceSurfaces(model){
  const g=model.geometry,rows=[];
  for(const group of g.groups){
    for(let i=0;i<g.count;i++)rows.push({id:`${group.source}/repeat-${i}`,axis:group.axis,coordinate:group.sign*(i-(g.count-1)/2)*g.spacing,half:g.size/2,normalSign:0,material:"sliced"});
  }
  for(const [name,extent,inward,material] of [["p06/s032",g.outer,false,"sliced"],["p06/s028",g.sky,true,"sky"]]){
    if(extent.some(x=>x!==extent[0]))throw Error("non-cubic source not admitted by pilot oracle");
    for(let axis=0;axis<3;axis++)for(const side of [-1,1])rows.push({id:`${name}/${axis}/${side}`,axis,coordinate:side*extent[axis]/2,half:extent[axis]/2,normalSign:inward?-side:side,material});
  }
  return rows;
}

export function coverage(model,u,p){
  const r=Math.hypot(...p.map((x,i)=>x-model.field.center[i])),f=model.field;
  if(r===0)return {status:"singular"};
  const q=f.amplitude*f.strength/r+.5-.5*u;
  if(!Number.isFinite(q))return {status:"nonfinite"};
  const value=q-Math.floor(q),max=f.clipStart+f.clipWidth;
  return {status:"finite",value,visible:value>=f.clipStart&&value<=max,tinted:value>max-f.colorWidth&&value<max};
}

export function rayWitness(model,rectangles,u,origin,direction,near=0,far=1024){
  if(!Number.isFinite(u)||u<0||u>1||origin.length!==3||direction.length!==3||![...origin,...direction,near,far].every(Number.isFinite)||near<0||far<near)throw Error("invalid ray");
  const len=Math.hypot(...direction);if(len===0)throw Error("zero ray");
  const d=direction.map(x=>x/len),hits=[];
  for(const s of rectangles){
    const component=d[s.axis];if(component===0)continue; // coplanar/parallel rays have no unique transverse crossing
    if(s.normalSign&&s.normalSign*component>=0)continue; // original material culls backfaces
    const t=(s.coordinate-origin[s.axis])/component;
    if(t<near||t>far)continue;
    const point=origin.map((x,i)=>x+t*d[i]);
    if(point.some((x,i)=>i!==s.axis&&Math.abs(x)>s.half))continue;
    const result=s.material==="sky"?{status:"finite",visible:true,tinted:false}:coverage(model,u,point);
    hits.push({surface:s.id,t,point,normalSign:s.normalSign||-Math.sign(component),...result});
  }
  hits.sort((a,b)=>a.t-b.t||a.surface.localeCompare(b.surface));
  const nearest=hits.find(x=>x.visible||x.status!=="finite");
  return {candidates:hits,firstVisible:nearest?.status==="finite"?nearest:null,unresolved:!!nearest&&nearest.status!=="finite",ties:nearest?hits.filter(x=>x.t===nearest.t&&(x.visible||x.status!=="finite")).map(x=>x.surface):[]};
}

export function makeCameraShot(model,step=400) {
  if(!Number.isSafeInteger(step)||step<=0)throw Error("invalid key spacing");
  const hz=48000,den=65536*hz;
  const start=Math.ceil(model.clip.startBeat*den/model.clock),end=Math.ceil((model.clip.startBeat+model.clip.lengthBeats)*den/model.clock);
  const time=t=>Math.max(0,Math.min(1,(t*model.clock/den-model.clip.startBeat)/model.clip.lengthBeats));
  const reflect=p=>[-p[0],p[1],p[2]];
  const keys=[],targets=[];
  for(let t=start;;t=Math.min(t+step,end)){
    const pose=sourcePose(model,time(t));
    keys.push({tick:t,value:reflect(pose.position),interpolation:"linear"});
    targets.push({tick:t,value:reflect(pose.target),interpolation:"linear"});
    if(t===end)break;
  }
  const track=keys=>({channel:"transform.position",value_type:"vec3",keys});
  const shot={id:"c_pre_ab",start_tick:start,end_tick:end,position:keys[0].value,target:targets[0].value,up:[0,1,0],projection:{fov_degrees:2*Math.atan(1/model.camera.zoom)*180/Math.PI,near:model.camera.near,far:model.camera.far,aspect:16/9},position_track:track(keys),target_track:track(targets),transition:"cut",transition_ticks:0};
  // Check every integer presentation sample, not just authoring keys.
  const unit=v=>{const l=Math.hypot(...v);return v.map(x=>x/l);},cross=(a,b)=>[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]],distance=(a,b)=>Math.hypot(...a.map((x,i)=>x-b[i]));
  let maxPositionError=0,maxTargetError=0,maxBasisError=0,maxEncodedPositionError=0,maxEncodedTargetError=0,maxEncodedBasisError=0,k=1;
  for(let t=start;t<end;t++){
    while(t>keys[k].tick)k++;
    const alpha=(t-keys[k-1].tick)/(keys[k].tick-keys[k-1].tick);
    const lerp=(a,b,encoded=false)=>a.map((x,i)=>{const y=b[i];return encoded?Math.fround(Math.fround(x)+(Math.fround(y)-Math.fround(x))*Math.fround(alpha)):x+(y-x)*alpha;});
    const p=lerp(keys[k-1].value,keys[k].value),target=lerp(targets[k-1].value,targets[k].value),ref=sourcePose(model,time(t));
    const basisError=(p,target)=>{const forward=unit(target.map((x,i)=>x-p[i])),right=unit(cross(forward,shot.up)),up=unit(cross(right,forward));return Math.max(distance(forward,reflect(ref.forward)),distance(right,reflect(ref.right)),distance(up,reflect(ref.up)));};
    maxPositionError=Math.max(maxPositionError,distance(p,reflect(ref.position)));
    maxTargetError=Math.max(maxTargetError,distance(target,reflect(ref.target)));
    maxBasisError=Math.max(maxBasisError,basisError(p,target));
    const pe=lerp(keys[k-1].value,keys[k].value,true),te=lerp(targets[k-1].value,targets[k].value,true);
    maxEncodedPositionError=Math.max(maxEncodedPositionError,distance(pe,reflect(ref.position)));
    maxEncodedTargetError=Math.max(maxEncodedTargetError,distance(te,reflect(ref.target)));
    maxEncodedBasisError=Math.max(maxEncodedBasisError,basisError(pe,te));
  }
  return {shot,comparison:{ticks:end-start,keys:keys.length,keySpacing:step,worldConversion:"reflect X for source left-handed camera to Nodewerk forward-cross-up right basis",maxPositionError,maxTargetError,maxBasisError,maxEncodedPositionError,maxEncodedTargetError,maxEncodedBasisError,encodedNote:"float32 key/end value and interpolation sensitivity estimate; not actual shader execution"}};
}

export function verifyPilot(model,surfaces,camera,witness) {
  function require(x,msg){if(!x)throw Error(`pilot check: ${msg}`);}
  require(surfaces.length===108,"96 grid rectangles and 12 cube faces");
  for(let axis=0;axis<3;axis++){
    const grid=surfaces.filter(s=>s.axis===axis&&s.normalSign===0);
    require(grid.length===32,"32 layers per axis");
    require(grid.map(s=>s.coordinate).sort((a,b)=>a-b).every((x,i)=>x===i-15.5),"centered layer locations");
    require(grid.every(s=>s.half===16.4375),"exact square extent");
  }
  require(model.material.phong.specularEnabled===false,"specular flag off");
  require(model.material.environment.features===0,"inactive fog controls");
  require(camera.comparison.maxPositionError<.0001&&camera.comparison.maxBasisError<.0001,"camera interpolation error");
  require(camera.comparison.maxEncodedPositionError<.0001&&camera.comparison.maxEncodedBasisError<.0001,"float32 encoding sensitivity");
  require(witness.candidates.length>1&&!witness.candidates[0].visible&&witness.firstVisible&&witness.firstVisible.t>witness.candidates[0].t,"rejected front surface does not hide later visible surface");
  require(witness.firstVisible.t===9.5,"independently derived first visible layer at start");
  require(coverage(model,0,[0,0,0]).status==="singular","no arbitrary singularity clamp");
  require(!coverage(model,0,[5,0,0]).visible&&coverage(model,.65,[5,0,0]).tinted&&coverage(model,.75,[5,0,0]).visible,"time-dependent independent tint/coverage");
  const p=sourcePose(model,0),q=sourcePose(model,1);
  require(p.distance===17.5&&q.distance===5&&q.target[0]===-2,"camera start and end limits");
}

export function makePilotReport(model) {
  const surfaces=sourceSurfaces(model),camera=makeCameraShot(model),witness=rayWitness(model,surfaces,0,[0,0,0],[1,0,0]);
  verifyPilot(model,surfaces,camera,witness);
  return {scope:"Source-derived geometric/ray and camera witnesses, not original player output or runtime/lighting equivalence. WZ4 float32 serialization decoded; math is continuous double precision.",model,surfaces:{count:surfaces.length,gridRectangles:surfaces.filter(s=>!s.normalSign).length,orientedGridFaces:surfaces.filter(s=>!s.normalSign).length*2,outerFaces:6,skyFaces:6,first:surfaces[0],last:surfaces[surfaces.length-1]},camera:{...camera.comparison,startTick:camera.shot.start_tick,endTick:camera.shot.end_tick,projection:camera.shot.projection,poseSamples:[0,.25,.5,.75,1].map(u=>({u,...sourcePose(model,u)}))},ray:{origin:[0,0,0],direction:[1,0,0],u:0,candidateCount:witness.candidates.length,firstCandidate:witness.candidates[0],firstVisible:witness.firstVisible,rejectedBeforeFirst:witness.candidates.filter(x=>x.t<witness.firstVisible.t).length,ties:witness.ties}};
}

export function loadPilot(root=process.cwd()){
  const {docs,catalog}=readPinned(root),g=bindStatic(docs[0],catalog);
  return pilotModel(g.byId,docs[0].options.beatFrequencyQ16);
}

if(process.argv[1]&&import.meta.url===pathToFileURL(resolve(process.argv[1])).href){
  const model=loadPilot();
  const kind=process.argv[2]||"--report";
  if(!["--report","--camera","--surfaces"].includes(kind))throw Error("usage: pilot_reference.mjs [--report|--camera|--surfaces]");
  const value=kind==="--camera"?makeCameraShot(model).shot:kind==="--surfaces"?sourceSurfaces(model):makePilotReport(model);
  process.stdout.write(JSON.stringify(value,null,2)+"\n");
}
