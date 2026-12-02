// The active WZ3 Cell row kernel, for the grayscale outer / invert preset.
import assert from "node:assert/strict";
import { pinnedWords } from "./splitter_reference.mjs";
import { floatWord as f } from "./inspect_reference.mjs";
export function cellMap(words){
  const [size,white0,white1,count,separation,seed,amp,gamma,aspect,mode,black,percent]=words;
  assert.deepEqual([size,white0,white1,count,f(aspect),mode,black,percent],[0xa0a,0xffffffff,0xffffffff,255,0,7,0xff000000,0]);
  const next=pinnedWords(seed),points=[];
  for(let i=0;i<count;i++)points.push([next()%16384,next()%16384,next()%16384]);
  const delta=(x,y)=>((x-y+8192)&16383)-8192;
  for(let i=1;i<points.length;){
    while((next()&255)===255){} // sRandomMT::Int(255) uses rejection.
    const [x,y]=points[i],min=Math.trunc(f(separation)*16384);
    if(points.slice(0,i).some(p=>delta(x,p[0])**2+delta(y,p[1])**2<min*min)){
      const last=points.pop();if(i<points.length)points[i]=last;
    }else i++;
  }
  const sums=new Uint32Array(256*256);
  // Box filter the original 1024-square field to the authored scalar-map mip.
  for(let y=0;y<1024;y++)for(let x=0;x<1024;x++){
    let first=Infinity,second=Infinity;
    for(const [cx,cy] of points){
      const dx=((cx-x*16)&16383)-8192,dy=((cy-y*16)&16383)-8192;
      const d=dx*dx+dy*dy;
      if(d<first){second=first;first=d;}else if(d>first&&d<second)second=d;
    }
    const a=Math.sqrt(first),b=Math.sqrt(second);
    const v=Math.min(32767,Math.floor(((b-a)/(a+b)*f(amp))**f(gamma)*32768));
    sums[(y>>2)*256+(x>>2)]+=Math.min(255,v>>7);
  }
  const bytes=Buffer.from(sums.map(x=>Math.round(x/16)));
  return {format:"u8",size:[256,256],data:bytes.toString("base64")};
}
