// NW-20 isolated, read-only inspection for developers and portable CI; no player dependency.
// Serialization evidence: pinned altona/main/wz4lib/doc.cpp
// (wDocument::Serialize_, wOp::Serialize_, wDocOptions::Serialize_, ConnectStack)
// and build.cpp (wBuilder::ParseR). The pinned declaration catalogue is used
// to interpret static ports. This is intentionally NOT a full WZ4 evaluator.
// The input reader and mathematical witnesses were independently implemented
// against the original source/data, not imported from the NW-19 branch.
import { readFileSync } from "node:fs";
import { createHash } from "node:crypto";
import { pathToFileURL } from "node:url";
import { resolve, join } from "node:path";
export const identity = {
  "referenceRevision": "8c8f82c2ae01133370e649bbc05916e7aceecadd",
  "baseline": "80db0278eb7389176d3695ad56f654f54fd3206d",
  "catalogGitBlob": "6bf22a368da6ff70137edf4132001ac3f9a2311b",
  "inputs": [
    {
      "name": "fr-062_party.wz4",
      "gitBlob": "4c0cbb4dc02a0726c52fe56b4b78afda4da24d66",
      "bytes": 222280
    },
    {
      "name": "fr-062_texts_kb.wz4",
      "gitBlob": "3051fd24eb56fd20d7f8ca0fffe91ea24084c6e1",
      "bytes": 8464
    }
  ]
};
export function readWz4(data) {
  const view = new DataView(data.buffer, data.byteOffset, data.byteLength);
  let p = 0;
  const fail = msg => { throw new Error(`offset 0x${p.toString(16)}: ${msg}`); };
  function reserve(n) {
    if (!Number.isSafeInteger(n) || n < 0 || p + n > data.length) fail("truncated or invalid field");
    const start = p; p += n; return start;
  }
  function u32() { return view.getUint32(reserve(4), true); }
  function i32() { return view.getInt32(reserve(4), true); }
  function count(max) { const n = u32(); if (n > max) fail(`count ${n} exceeds ${max}`); return n; }
  function words(n) { return Array.from({length:n}, u32); }
  function string() {
    const n = count(Math.floor((data.length - p)/2));
    const at = reserve(n*2);
    let s = "";
    for(let i=0;i<n;i++) s += String.fromCharCode(view.getUint16(at+2*i,true));
    reserve((4-(p%4))%4);
    return s;
  }
  function header(id, version) {
    if (u32()!==0x3c3c3c3c || u32()!==id || u32()!==version) fail("unsupported serialization header");
  }
  function footer(){if(u32()!==0x3e3e3e3e) fail("invalid record footer");}
  function operator(id, depth=0) {
    if(depth>32) fail("embedded input nesting exceeds inspection scope");
    const offset=p;
    header(0x40008,12);
    const store=string(), name=string(), type=string();
    if(u32()!==0) fail("unsupported operator extension");
    const parameters=words(count(4096));
    const strings=Array.from({length:count(256)},string);
    const inputs=[];
    for(let i=0,n=count(256);i<n;i++){
      const label=string(),selector=u32(),embedded=u32();
      if(embedded!==0&&embedded!==1) fail("invalid default flag");
      inputs.push({slot:i,label,selector,default:embedded?operator(`${id}/default-${i}`,depth+1):null});
    }
    const width=count(4096),rows=count(65536);
    if(width*rows>Math.floor((data.length-p)/4)) fail("truncated array");
    const array=Array.from({length:rows},()=>words(width));
    const scriptShown=u32(),script=string();
    const scriptValues=Array.from({length:count(4096)},()=>({words:words(4)}));
    for(const entry of scriptValues) entry.text=string();
    footer();
    return {id,offset,store,name,type,parameters,strings,inputs,array,scriptShown,script,scriptValues};
  }
  header(0x40007,11);
  const declarations=Array.from({length:count(256)},()=>({stacks:count(4096),trees:count(4096),level:i32(),flags:u32(),locked:u32()}));
  if(u32()!==0) fail("obsolete imports not supported");
  header(0x2001f,10);
  const options={path:string(),title:string(),textureQuality:u32(),detail:u32(),beatFrequencyQ16:u32(),music:string(),beatStart:u32(),beats:u32(),width:u32(),height:u32(),page:string(),packs:string()};
  footer();
  const pages=declarations.map((d,i)=>{
    const id=`p${String(i).padStart(2,"0")}`;
    const name=string(),tree=u32(),scroll=[i32(),i32()];
    if((tree!==0&&tree!==1)||(tree&&d.stacks)||(!tree&&d.trees))fail("page layout inconsistent");
    const nodes=[];
    for(let j=0;j<d.stacks;j++){
      const [x,y,w,h,bypass,hidden]=Array.from({length:6},i32);
      if(w<=0||h<=0)fail("invalid stack dimensions");
      nodes.push({...operator(`${id}/s${String(j).padStart(3,"0")}`),layout:{x,y,w,h,bypass:!!bypass,hidden:!!hidden}});
    }
    for(let j=0;j<d.trees;j++){
      const level=i32(),flags=u32();
      nodes.push({...operator(`${id}/t${String(j).padStart(3,"0")}`),tree:{level,flags}});
    }
    return {id,name,tree:!!tree,scroll,nodes};
  });
  const includes=Array.from({length:count(256)},string);
  const pageOrder=Array.from({length:count(256)},string);
  if(p!==data.length)fail("unconsumed document bytes");
  return {version:11,byteLength:data.length,options,pages,includes,pageOrder};
}

// Link methods independently verified for the five link-bearing declarations
// encountered in these original documents. The pinned catalogue omits the
// method/explicit offset; use source declarations (basic_ops.ops:203,
// wz4_demo2_ops.ops:217,1049, wz4_mesh_ops.ops:757, wz4_mtrl2_ops.ops:143).
// doc.cpp:1189,1888 and wz4ops/parse.cpp:610,684,861 define load behavior.
const LINK_METHODS = {
  "AnyType.Load": {
    "0": "link"
  },
  "Wz4Render.Camera": {
    "0": "link"
  },
  "Wz4Render.Layer2D": {
    "1": "both"
  },
  "Wz4Mesh.SetMaterial": {
    "1": "both"
  },
  "SimpleMtrl.SimpleMaterial": {
    "2": "link"
  }
};

export function bindStatic(doc,catalog) {
  if(doc.includes.length||doc.pages.some(p=>p.tree&&p.nodes.length))throw new Error("external includes/tree layouts require a separate resolver");
  const declarations=new Map(catalog.operators.map(d=>[`${d.output_type}.${d.name}`,d])),byId=new Map(),stores=new Map(),layout=new Map(),edges=new Map(),issues=new Map(),bindings=new Map();
  function add(n){
    if(byId.has(n.id))throw Error(`duplicate record ${n.id}`);byId.set(n.id,n);
    const key=`${n.type}.${n.name}`,d=declarations.get(key);
    if(!d)throw Error(`unknown declaration ${n.id}: ${key}`);
    const namedFields=d.parameters.fields.filter(f=>f.type==="link");
    if(namedFields.length!==Object.keys(LINK_METHODS[key]||{}).length)throw Error(`unreviewed declaration link methods: ${key}`);
    if(n.store&&/^[a-zA-Z_-][a-zA-Z0-9_.:-]*$/.test(n.store)&&!d.declared_flags.includes("comment")){if(stores.has(n.store))throw Error(`duplicate store ${n.store}`);stores.set(n.store,n.id);}
    for(const l of n.inputs)if(l.default)add(l.default);
  }
  for(const page of doc.pages)for(const n of page.nodes)add(n);
  for(const page of doc.pages){
    const active=page.nodes.filter(n=>!declarations.get(`${n.type}.${n.name}`).declared_flags.includes("comment"));
    for(const dst of active){const t=dst.layout;layout.set(dst.id,active.filter(src=>{const s=src.layout;return !s.hidden&&s.y+s.h===t.y&&s.x<t.x+t.w&&t.x<s.x+s.w;}).sort((a,b)=>a.layout.x-b.layout.x||a.id.localeCompare(b.id)).map(s=>s.id));}
  }
  function unbypass(id,seen=new Set()){if(!id)return null;if(seen.has(id))throw Error(`bypass cycle ${id}`);const n=byId.get(id);if(!n.layout?.bypass)return id;seen.add(id);return unbypass(layout.get(id)?.[0],seen);}
  for(const n of byId.values()){
    const key=`${n.type}.${n.name}`,d=declarations.get(key),es=[],errs=[],slots=[];
    const position=(layout.get(n.id)||[]).map(id=>unbypass(id)).filter(Boolean);
    let cursor=0;
    for(let slot=0;slot<d.inputs.length;slot++){
      const port=d.inputs[slot],l=n.inputs[slot],method=LINK_METHODS[key]?.[slot]||"stack";
      // wOp::Init initializes current declaration slots, including those absent
      // from older serialized records. Only BOTH/CHOOSE preserve saved Select.
      const selector=method==="link"||method==="anim"?1:method==="both"||method==="choose"?(l?.selector??(method==="choose"?2:0)):0;
      let src=null,mode="none";
      if(selector===0){src=cursor<position.length?position[cursor++]:null;mode="stack";}
      else if(selector===1){src=unbypass(stores.get(l?.label));mode="named";if(l?.label&&!src)errs.push(`slot ${slot}: missing named source ${l.label}`);}
      else if(selector>=3){src=position[selector-3]||null;mode="selected-stack";if(!src)errs.push(`slot ${slot}: selected stack absent`);}
      if(!src&&l?.default){src=l.default.id;mode="default";}
      else if(!src&&port.default_operator&&!l?.default){errs.push(`slot ${slot}: implicit declaration default not decoded`);}
      slots.push({slot,type:port.type,method,storedSelector:l?.selector??null,effectiveSelector:selector,source:src});
      if(src)es.push({slot,source:src,mode});
      else if(port.connection==="required")errs.push(`slot ${slot}: required input absent`);
    }
    if(d.inputs.some(port=>port.variadic)){for(let extra=0;cursor<position.length;cursor++,extra++)es.push({slot:d.inputs.length+extra,source:position[cursor],mode:"variadic"});}
    else if(cursor<position.length&&!slots.some(l=>l.effectiveSelector>=3))errs.push(`unconsumed stack input(s): ${position.length-cursor}`);
    edges.set(n.id,es);bindings.set(n.id,slots);if(errs.length)issues.set(n.id,errs);
  }
  function closure(root){if(!byId.has(root))throw Error(`missing root ${root}`);const seen=new Set(),pending=[root];while(pending.length){const id=pending.pop();if(seen.has(id))continue;seen.add(id);for(const e of edges.get(id)||[])pending.push(e.source);}return [...seen].sort();}
  return {byId,stores,layout,edges,issues,bindings,closure};
}

export function floatWord(x) {
  const b=new ArrayBuffer(4),v=new DataView(b);v.setUint32(0,x,true);return v.getFloat32(0,true);
}

export function pilotParameters(g) {
  // Field offsets follow the typed declarations in the pinned .ops files.
  // Source-specific analysis of c_pre_ab, not a script interpreter.
  function get(id,type,name,n){
    const r=g.byId.get(id);
    if(!r||r.type!==type||r.name!==name||r.parameters.length!==n)throw new Error(`unexpected pilot record ${id}`);
    return r;
  }
  const clip=get("p09/s015","Wz4Render","Clip",8),grid=get("p06/s019","Wz4Mesh","Grid",4);
  const mul=get("p06/s022","Wz4Mesh","Multiply",11),cube=get("p06/s032","Wz4Mesh","Cube",6);
  const sky=get("p06/s028","Wz4Mesh","Cube",6),m=get("p09/s018","Wz4Render","ModSlice",26);
  const slice=get("p09/s028","ModShader","SphereSlicer",25);
  const camera=get("p09/s022","Wz4Render","Camera",19);
  // Exact pins are checked by the CLI. Keep these premises explicit so the
  // numerical witness cannot silently apply to other scripts/flags.
  if(clip.parameters[3]!==1||clip.parameters[7]!==1||slice.parameters[17]!==6||
     m.parameters[0]!==0||m.parameters[5]!==0x3f800000||
     m.parameters.slice(2,5).some(Boolean)||m.parameters.slice(6,18).some(Boolean)||
     camera.parameters[13]!==2)throw new Error("pilot premises changed");
  const script=m.strings[0]||"",cameraScript=camera.strings[0]||"";
  if(!/ColPhase\s*=\s*Clipphase\+ClipSize-ColSize;/i.test(script)||!/\bBias\s*=\s*-time\*0\.5\+0\.5;/.test(script)||
     !/Distance\s*=\s*30-\(1\/\(2-time\)\)\*25;/.test(cameraScript)||
     !/Target\.x\s*=\s*-time\*2;/.test(cameraScript))throw new Error("pilot script premises changed");
  const f=floatWord;
  return {
    clip:{startBeat:f(clip.parameters[0]),lengthBeats:f(clip.parameters[1]),flags:clip.parameters[3],time0:f(clip.parameters[5]),time1:f(clip.parameters[6])},
    geometry:{grid:{tessellation:grid.parameters.slice(0,2),sides:grid.parameters[2],size:f(grid.parameters[3])},repeat:{count:mul.parameters[9],centered:!!(mul.parameters[10]&1),translation:mul.parameters.slice(6,9).map(f),scale:mul.parameters.slice(0,3).map(f),rotationTurns:mul.parameters.slice(3,6).map(f)},outerCube:cube.parameters.slice(3,6).map(f),skyCube:sky.parameters.slice(3,6).map(f)},
    field:{flags:slice.parameters[17],center:m.parameters.slice(2,5).map(f),strength:f(m.parameters[5]),amplitude:f(m.parameters[18]),clipStart:f(m.parameters[19]),clipWidth:f(m.parameters[20]),colorWidth:f(m.parameters[22]),storedBias:f(m.parameters[24]),textureAmplitude:f(m.parameters[25])},
    camera:{mode:camera.parameters[13],scriptControls:["distance","target X","rotation X/Y deltas"]}
  };
}

export function pilotSample(params, beat, point) {
  const {clip,field}=params;
  if(!Number.isFinite(beat)||!Array.isArray(point)||point.length!==3||!point.every(Number.isFinite))throw new Error("invalid sample");
  if(beat<clip.startBeat||beat>=clip.startBeat+clip.lengthBeats)return {active:false};
  const u=clip.time0+(beat-clip.startBeat)/clip.lengthBeats*(clip.time1-clip.time0);
  const bias=0.5-0.5*u;
  const clipMax=field.clipStart+field.clipWidth;
  const colorMin=clipMax-field.colorWidth;
  const camera={distance:30-25/(2-u),targetX:-2*u,rotationXDeltaTurns:-0.10*(1-u),rotationYDeltaTurns:0.25*u};
  const r=Math.hypot(...point.map((x,i)=>x-field.center[i]));
  if(r===0)return {active:true,time:u,camera,field:{status:"singular"}};
  const potential=field.strength/r*field.amplitude+bias;
  if(!Number.isFinite(potential))return {active:true,time:u,camera,field:{status:"nonfinite"}};
  const value=potential-Math.floor(potential);
  return {active:true,time:u,camera,field:{status:"finite",bias,value,visible:value>=field.clipStart&&value<=clipMax,tinted:value>colorMin&&value<clipMax}};
}

export function report(party,textDoc,catalog) {
  const g=bindStatic(party,catalog),t=bindStatic(textDoc,catalog);
  const root=g.stores.get("root"), pilot=g.stores.get("c_pre_ab");
  const all=g.closure(root),ids=g.closure(pilot),params=pilotParameters(g);
  function stats(d,b){
    return {bytes:d.byteLength,pages:d.pages.length,placed:d.pages.reduce((s,p)=>s+p.nodes.length,0),includingEmbeddedDefaults:b.byId.size,includes:d.includes.length};
  }
  const unresolved=all.filter(id=>g.issues.has(id)).map(id=>({id,issues:g.issues.get(id)}));
  return {scope:"static serialized records and source-derived pilot controls; no WZ4 script execution, type-conversion synthesis, render or target equivalence claim",party:{...stats(party,g),root,staticReachable:all.length,beats:party.options.beats,beatFrequencyQ16:party.options.beatFrequencyQ16,unresolvedExplicitBindings:unresolved},textProject:{...stats(textDoc,t),playbackRoot:t.stores.get("root")||null},pilot:{root:pilot,reachable:ids.length,parameters:params,nodes:ids.map(id=>{const n=g.byId.get(id);return {id,offset:n.offset,operator:`${n.type}.${n.name}`,store:n.store,edges:g.edges.get(id),parameterWords:n.parameters.length};}),samples:[48,52,56,58.4,60,63.999,64].map(beat=>({beat,point:[5,0,0],...pilotSample(params,beat,[5,0,0])}))}};
}

export function verify(r) {
  const eq=(actual,expected,msg)=>{if(actual!==expected)throw new Error(`${msg}: expected ${expected}, got ${actual}`);};
  eq(r.party.bytes,222280,"party bytes");eq(r.party.pages,16,"pages");eq(r.party.placed,883,"placed");eq(r.party.includingEmbeddedDefaults,899,"defaults");
  eq(r.party.root,"p05/s018","root");eq(r.party.staticReachable,395,"closure");eq(r.party.unresolvedExplicitBindings.length,0,"explicit bindings");
  eq(r.party.beats,504,"beat count");eq(r.party.beatFrequencyQ16,152917,"clock");
  eq(r.textProject.placed,37,"text placed");eq(r.textProject.includingEmbeddedDefaults,46,"text defaults");
  eq(r.pilot.root,"p09/s015","pilot root");eq(r.pilot.reachable,29,"pilot closure");
  eq(r.pilot.parameters.geometry.repeat.count,32,"repeat count");eq(r.pilot.parameters.geometry.grid.sides,2,"double sided");
  eq(r.pilot.parameters.geometry.grid.size,32.875,"grid size");
  eq(r.pilot.samples[0].field.visible,false,"start mask");
  eq(r.pilot.samples[4].field.visible,true,"later mask");
  eq(r.pilot.samples[3].field.tinted,true,"color band");
  eq(r.pilot.samples[6].active,false,"exclusive cut");
  eq(r.pilot.samples[2].camera.distance,30-25/1.5,"camera curve");
  eq(pilotSample(r.pilot.parameters,48,[0,0,0]).field.status,"singular","no arbitrary singularity clamp");
  const grid=r.pilot.nodes.find(n=>n.id==="p06/s021");
  eq(grid.edges.map(e=>e.source).join(","),"p06/s023,p06/s024,p06/s020,p06/s032","ordered Add");
}

export function readPinned(root) {
  function load(path, expected) {
    const b=readFileSync(path);
    const digest=createHash("sha1").update("blob "+b.length+"\0").update(b).digest("hex");
    if(digest!==expected)throw new Error("reference identity mismatch: "+path);
    return b;
  }
  const c=JSON.parse(load(join(root,"references/operator_catalog/werkkzeug4.json"),identity.catalogGitBlob).toString("utf8"));
  if(c.source_revision!==identity.referenceRevision)throw new Error("catalogue pin mismatch");
  const dir=join(root,"references/farbrausch/fr_public/altona_wz4/demos/the_cube");
  const raw=identity.inputs.map(i=>load(join(dir,i.name),i.gitBlob));
  return {raw,catalog:c,docs:raw.map(readWz4)};
}

if(process.argv[1] && import.meta.url===pathToFileURL(resolve(process.argv[1])).href) {
  const {docs,catalog}=readPinned(resolve(process.argv[2]||"."));
  const value=report(docs[0],docs[1],catalog);
  verify(value);
  process.stdout.write(JSON.stringify({identity,...value},null,2)+"\n");
}
