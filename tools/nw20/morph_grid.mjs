// Source-space authoring model for the c_pre_c vertex path in fr-062_party.
// The historical mesh has separate front and back vertices with opposite normals.
import assert from "node:assert/strict";
import { bindStatic, floatWord, readPinned } from "./inspect_reference.mjs";

const f32 = Math.fround;

function gradientTable() {
  // Default sRandom seed 0 warms the LCG with four Int32 (two steps each).
  let state = 0;
  function next16() {
    state = (Math.imul(state, 1103515245) + 12345) >>> 0;
    return state & 65535;
  }
  for (let i = 0; i < 8; i++) next16();
  const permutation = Array.from({length: 256}, (_, index) => ({index, key: next16()}))
    .sort((a, b) => a.key - b.key).map(item => item.index);
  const vectors = [];
  while (vectors.length < 256) {
    const x = next16() - 32768, y = next16() - 32768;
    if (x*x + y*y < 32768*32768) vectors.push([x/32768, y/32768]);
  }
  return (x, y, mask, seed) => vectors[permutation[((x & mask) + permutation[(y & mask) ^ seed]) & 255]];
}

// Reproduce the active integer row path of GenBitmap::Perlin. Only the
// grayscale, unit gamma/amplification, mode-zero records of this shot apply.
export function perlinTexture(words, frequencyExpected, octavesExpected) {
  const [size, frequency, octaves, fade, seed, mode, amp, gamma, black, white] = words;
  assert.deepEqual([size, frequency, octaves, mode, floatWord(amp), floatWord(gamma), black, white],
    [0x808, frequencyExpected, octavesExpected, 0, 1, 1, 0xff000000, 0xffffffff]);
  const width = 256, gradient = gradientTable(), pixels = new Float32Array(width*width);
  const ease = t => f32(f32(f32(t*t)*t) * f32(10 + f32(t*f32(6*t-15))));
  const row = new Int32Array(width);
  for (let y = 0; y < width; y++) {
    row.fill(0);
    let strength = 1;
    for (let octave = frequency; octave < frequency + octaves; octave++) {
      const count = 1 << octave, step = width/count, mask = count-1;
      const iy = Math.floor(y/step), ty = y/step-iy, w = ease(ty);
      const w0 = f32(ty*f32(1-w)), w1 = f32((ty-1)*w);
      function column(ix) {
        const a = gradient(ix, iy, mask, seed), b = gradient(ix, iy+1, mask, seed);
        return [f32(a[0]+f32(f32(b[0]-a[0])*w)), f32(f32(a[1]*w0)+f32(b[1]*w1))];
      }
      for (let ix = 0; ix < count; ix++) {
        const [ha, va] = column(ix), [hb, vb] = column(ix+1);
        let a = Math.trunc(va*65536), b = Math.trunc(f32(vb-hb)*65536);
        const da = Math.trunc(ha*65536/step), db = Math.trunc(hb*65536/step);
        for (let k = 0; k < step; k++, a += da, b += db) {
          const weight = Math.trunc(ease(k/step)*16384);
          const noise = a + (Math.imul(b-a, weight) >> 14);
          row[ix*step+k] += Math.floor(noise*Math.trunc(strength*65536)/65536);
        }
      }
      strength = f32(strength*floatWord(fade));
    }
    for (let x = 0; x < width; x++) {
      const level = Math.min(32767, Math.max(0, 16384 + Math.floor(row[x]/4)));
      // GetGamma interpolates 1025 integer entries. The last entry saturates.
      const base = level & ~31, next = Math.min(base+32, 32767);
      const alpha = 2*base + ((2*(next-base)*(level-base)) >> 5);
      const red = Math.min(32767, -2*Math.floor(-32767*(alpha >> 1)/65536));
      pixels[y*width+x] = red/32767;
    }
  }
  return pixels;
}

export function loadMorphGrid(root = process.cwd(), shot = 'c_pre_c') {
  assert.ok(['c_pre_c','c_pre_f'].includes(shot));
  const falling=shot==='c_pre_f';
  const {docs, catalog} = readPinned(root);
  const graph = bindStatic(docs[0], catalog);
  const node = id => graph.byId.get(id);
  const inputs = id => graph.edges.get(id).map(edge => edge.source);
  assert.equal(graph.stores.get("c_pre_c"), "p10/s029");
  assert.deepEqual(inputs("p06/s004"), ["p06/s006", "p06/s007", "p06/s003"]);
  assert.deepEqual(inputs("p06/s005"), ["p06/s033"]);
  assert.deepEqual(inputs("p10/s015"), ["p10/s013", "p10/s018", "p10/s001"]);
  assert.deepEqual(inputs("p10/s001"), ["p10/s003"]);
  assert.deepEqual(inputs("p10/s003"), ["p10/s002"]);
  assert.deepEqual(inputs("p10/s002"), ["p10/s000"]);
  assert.deepEqual(node("p10/s001").parameters, [0x810, 0x3f800000]);
  assert.deepEqual(node("p10/s002").parameters, [9]); // R32F
  assert.deepEqual(node("p10/s003").parameters.slice(0, 4), [3,0,3,0]);
  const grid = node("p06/s033").parameters, multiply = node("p06/s005").parameters;
  assert.deepEqual([...grid.slice(0,3),floatWord(grid[3])], [64,64,2,32]);
  assert.deepEqual([...multiply.slice(0,9).map(floatWord), ...multiply.slice(9)], [1,1,1,0,0,0,0,1,0,32,1]);
  const misc = node("p10/s030");
  assert.deepEqual(misc.parameters.slice(42,51).map(floatWord), [.25,.25,.25,0,0,0,0,0,0]);
  const script = misc.strings[0].split(/\r?\n/).map(line => line.split("#")[0]).join("").replace(/\s/g,"").toLowerCase();
  assert.equal(script, "rot0.z=time/4;rot0.y=time/8;vector7=time*time*24;");
  assert.deepEqual(inputs("p06/s008"), ["p06/s004"]);
  for (const id of ["p06/s006","p06/s007","p06/s003"]) assert.deepEqual(inputs(id), ["p06/s005"]);
  for (const [id,rotation] of [["p06/s007",[.25,0,0]], ["p06/s003",[0,0,.25]]]) {
    assert.deepEqual(node(id).parameters.slice(0,9).map(floatWord), [1,1,1,...rotation,0,0,0]);
  }
  assert.deepEqual(inputs("p10/s018"), ["p10/s031"]);
  assert.deepEqual(inputs("p10/s031"), ["p10/s011"]);
  assert.equal(docs[0].options.textureQuality, 0);
  assert.deepEqual(node("p10/s031").parameters.slice(0,4), [3,2,1,0]);
  let size=32, scale=1, stackCount=3;
  if(falling) {
    // The second shot reuses texture generation only after proving both
    // independent serialized chains and their parameters match.
    assert.equal(graph.stores.get("c_pre_f"),"p10/s032");
    assert.deepEqual(inputs("p10/s047"),["p10/s045","p10/s050","p10/s034"]);
    for(const [a,b] of [["034","001"],["035","002"],["036","003"],["033","000"],["061","031"],["044","011"]])
      assert.deepEqual(node("p10/s"+a).parameters,node("p10/s"+b).parameters);
    for(const [a,b] of [["034","036"],["036","035"],["035","033"],["050","061"],["061","044"]])
      assert.deepEqual(inputs("p10/s"+a),["p10/s"+b]);
    assert.deepEqual(inputs("p06/s047"),["p06/s043"]);
    assert.deepEqual(inputs("p06/s043"),["p06/s045","p06/s046"]);
    assert.deepEqual(inputs("p06/s045"),["p06/s044"]);
    assert.deepEqual(inputs("p06/s046"),["p06/s044"]);
    assert.deepEqual(node("p06/s046").parameters.slice(0,9).map(floatWord),[1,1,1,.25,0,0,0,0,0]);
    assert.deepEqual(node("p06/s044").parameters,multiply);
    assert.deepEqual(inputs("p06/s044"),["p06/s049"]);
    assert.deepEqual(inputs("p06/s049"),["p06/s048"]);
    const gz=node("p06/s048").parameters,uv=node("p06/s049").parameters;
    size=floatWord(gz[3]);stackCount=2;scale=floatWord(uv[0]);
    assert.deepEqual([...gz.slice(0,3),size],[64,64,2,24]);
    // TransformEx low/high nibbles select UV0 as both source and target.
    assert.deepEqual([uv[9],...uv.slice(0,9).map(floatWord)],[51,scale,scale,scale,0,0,0,0,0,0]);
    assert.equal(scale,1.3299999237060547);
    const miscF=node("p10/s062");
    assert.deepEqual(miscF.parameters.slice(42,51).map(floatWord),[.25,.25,.25,0,0,0,0,0,0]);
    assert.equal(miscF.strings[0].split(/\r?\n/).map(x=>x.split("#")[0]).join("").replace(/\s/g,"").toLowerCase(),
      "rot0.z=time/4;rot0.y=time/8;vector7=(1-time*time)*24;");
  }
  const pixels = perlinTexture(node("p10/s"+(falling?"033":"000")).parameters, 3, 3);
  const maskPixels = Uint8Array.from(perlinTexture(node("p10/s"+(falling?"044":"011")).parameters, 1, 2),
    red => Math.round(red*32767) >> 7);
  function texel(x,y) { return pixels[(y & 255)*256+(x & 255)]; }
  function sample(u,v) {
    const x = u*256-0.5, y = v*256-0.5, i = Math.floor(x), j = Math.floor(y);
    const fx = x-i, fy = y-j;
    return (1-fy)*((1-fx)*texel(i,j)+fx*texel(i+1,j)) + fy*((1-fx)*texel(i,j+1)+fx*texel(i+1,j+1));
  }
  // Coordinates use original WZ4 axes. Apply the source-to-native reflection
  // only when lowering the geometry, together with the winding change.
  function vertex(stack, layer, back, i, j, time) {
    assert.ok([stack,layer,i,j].every(Number.isInteger) && stack>=0 && stack<stackCount &&
      layer>=0 && layer<32 && i>=0 && i<=64 && j>=0 && j<=64 && typeof back==="boolean" && time>=0 && time<=1);
    const u=i/64, v=1-j/64, sign=back?-1:1;
    const x=sign*(size*u-size/2), y=layer-15.5, z=size/2-size*v;
    const position=[[x,y,z],[x,-z,y],[-y,x,z]][stack];
    const normal=[[0,sign,0],[0,0,sign],[-sign,0,0]][stack];
    // ModMisc Matrix0 rotates the UV lookup, not the mesh. Scale0 is 1/4.
    const ry=time*Math.PI/4, rz=time*Math.PI/2;
    const rx=Math.cos(ry)*u, rotatedU=(Math.cos(rz)*rx-Math.sin(rz)*v)/4;
    const rotatedV=(Math.sin(rz)*rx+Math.cos(rz)*v)/4;
    const red=sample(rotatedU*scale,rotatedV*scale)-0.5;
    const offset=falling ? red*24*(1-time*time) : red*24*time*time;
    return {position:position.map((a,k)=>a+normal[k]*offset), normal, uv:[u,v]};
  }
  // MakeGrid face order, indexed within one oriented side (65 x 65 vertices).
  function quad(i,j) {
    assert.ok([i,j].every(n => Number.isInteger(n) && n>=0 && n<64));
    const a=j*65+i;
    return [a,a+65,a+66,a+1];
  }
  return {pixels, maskPixels, vertex, quad, size, stackCount, uvScale:scale/4};
}
