// The active WZ3 Cell row kernel, for the grayscale outer / invert preset.
import assert from "node:assert/strict";
import { pinnedWords } from "./splitter_reference.mjs";
import { floatWord as f } from "./inspect_reference.mjs";
export function cellMap(words){
  const [size,white0,white1,count,separation,seed,amp,gamma,aspect,mode,black,percent]=words;
  assert.ok(size===0xa0a || size===0x808);
  const width=2**(size&255),factor=width/256,step=16384/width;
  assert.deepEqual([white0,white1,count,f(aspect),mode,black,percent],[0xffffffff,0xffffffff,255,0,7,0xff000000,0]);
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
  // Box filter the source field to the authored scalar-map mip.
  for(let y=0;y<width;y++)for(let x=0;x<width;x++){
    let first=Infinity,second=Infinity;
    for(const [cx,cy] of points){
      const dx=((cx-x*step)&16383)-8192,dy=((cy-y*step)&16383)-8192;
      const d=dx*dx+dy*dy;
      if(d<first){second=first;first=d;}else if(d>first&&d<second)second=d;
    }
    const a=Math.sqrt(first),b=Math.sqrt(second);
    const v=Math.min(32767,Math.floor(((b-a)/(a+b)*f(amp))**f(gamma)*32768));
    sums[Math.floor(y/factor)*256+Math.floor(x/factor)]+=Math.min(255,v>>7);
  }
  const bytes=Buffer.from(sums.map(x=>Math.round(x/(factor*factor))));
  return {format:"u8",size:[256,256],data:bytes.toString("base64")};
}
