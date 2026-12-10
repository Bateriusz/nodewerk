"""Generate packed 15-bit rectangle, blur, affine and merge image producers.

The finite scalar arithmetic follows werkkzeug3/genbitmap.cpp at
8c8f82c2ae01133370e649bbc05916e7aceecadd (GlowRect bug=0, Blur flags=18,
BilinearFilter). Work pixels have four 15-bit lanes in two uint32 words.
"""
import math
from nw06_multipart_layout import IMAGE_SLOT, Producer
from nw06_raster import mip_layout
from nw06_raster_shaders import f, v

THREAD = "[numthreads(64,1,1)]\n"
PACK = """
uint4 Decode15(uint2 p){return uint4(p.x&65535u,p.x>>16,p.y&65535u,p.y>>16);}
uint2 Pack15(uint4 c){return uint2(c.x|(c.y<<16),c.z|(c.w<<16));}
uint4 Decode8(uint p){return (p >> uint4(0,8,16,24)) & 255;}
uint Pack8(uint4 c){return c.x|(c.y<<8)|(c.z<<16)|(c.w<<24);}
"""
# Negative lane products use signed high multiplication and double afterwards.
LERP15 = """
int4 Interpolate15(int4 a,int4 b,int q){return a+2*(((b-a)*(q>>1))>>16);}
"""
GLOW = """
int GammaCode(float x,float power,float alpha){
    return 2*clamp((int)((1.0-pow(x,0.5/max(power,1.0/65536.0)))*alpha*32768.0),0,32767);
}
uint4 Glow(uint4 before,float2 pixel,float2 extent,float2 center,float2 radius,
           float2 halfSize,float alpha,float power){
    precise float2 d=max(abs(pixel-center*extent)-halfSize*extent,0.0);
    precise float2 r=max(radius*extent,1.0/65536.0);
    precise float2 sq=d*d/(r*r);
    precise float distance=sq.x+sq.y;
    if(distance>=1.0-1.0/32768.0)return before;
    int index=(int)(distance*32768.0), fade;
    if(index<32)fade=GammaCode((float)index/32768.0,power,alpha);
    else {
        int a=GammaCode((float)(index>>5)/1024.0,power,alpha);
        int b=GammaCode((float)((index>>5)+1)/1024.0,power,alpha);
        fade=a+(((b-a)*(index&31))>>5);
    }
    uint t=(uint)fade>>1, inverse=min(32768u-t,32767u);
    return 2u*((before*inverse>>16)+(32767u*t>>16));
}
"""


def declaration(slot,name):
    return f"RWBuffer<uint> {name}:register(u{slot});\n"


def make_stage(entry, slots, count, source):
    return Producer(entry, tuple(slots), count, source)


def shader(entry, size, body, helpers=""):
    w,h=size
    return helpers+THREAD+f"""void {entry}(uint3 thread:SV_DispatchThreadID){{
    uint i=thread.x;if(i>={w*h}u)return;
    int2 pixel=int2(i%{w}u,i/{w}u);
    {body}
}}
"""


def stages(recipe, target):
    w,h = recipe["width"],recipe["height"]
    size = (w,h)
    count=w*h

    def work(rectangles,offset):
        draws = [f"c=Glow(c,pixel,float2({w},{h}),{v(r[:2])},{v(r[2:4])},{v(r[4:6])},{f(r[6])},{f(r[7])});"
                 for r in rectangles]
        body = "uint4 c=uint4(0,0,0,32767);\n"+"\n".join(draws)+f"""
    uint2 packed=Pack15(c);uint j=2u*(i+{offset}u);Out[j]=packed.x;Out[j+1u]=packed.y;"""
        return make_stage("RasterWorkCS",(6,),count,
                          shader("RasterWorkCS",size,body,declaration(6,"Out")+PACK+GLOW))

    def filtered(slot,offset,body):
        dest=13-slot
        helpers=declaration(slot,"Src")+declaration(dest,"Dst")+PACK+LERP15+f"""
uint4 ReadAt(int x,int y){{
    uint j=2u*({offset}u+(uint(x)&{w-1}u)+(uint(y)&{h-1}u)*{w}u);
    return Decode15(uint2(Src[j],Src[j+1]));
}}
"""
        body+=f"\nuint j=2u*(i+{offset}u);uint2 packed=Pack15(result);Dst[j]=packed.x;Dst[j+1]=packed.y;"
        return make_stage("RasterFilterCS",(slot,dest),count,shader("RasterFilterCS",size,body,helpers))

    def affine(slot,offset,row):
        angle,sx,sy,tx,ty,border=row
        c,s=math.cos(angle*2*math.pi),math.sin(angle*2*math.pi)
        a,b,d,e=(int(x) for x in (c*65536/sx,s*65536*h/(sx*w),-s*65536*w/(sy*h),c*65536/sy))
        x,y=int(tx*w*65536-(w*a+h*d)/2),int(ty*h*65536-(w*b+h*e)/2)
        period=f"int2({w*65536-1},{h*65536-1})"
        adjust=f"clamp(q,0,{period})" if border else f"q&{period}"
        body=f"""int2 q=int2({a},{b})*pixel.x+int2({d},{e})*pixel.y+int2({x},{y});
    q={adjust}; int2 p=q>>16; int2 frac=q&65535;
    int4 top=Interpolate15(ReadAt(p.x,p.y),ReadAt(p.x+1,p.y),frac.x);
    int4 bottom=Interpolate15(ReadAt(p.x,p.y+1),ReadAt(p.x+1,p.y+1),frac.x);
    uint4 result=clamp(Interpolate15(top,bottom,frac.y),0,32767);"""
        return filtered(slot,offset,body)

    for index,(rects,transforms) in enumerate(recipe["branches"]):
        slot=6
        offset=index*count
        yield work(rects,offset)
        for row in transforms:
            yield affine(slot,offset,row)
            slot=13-slot
    if len(recipe["branches"])==2:
        body=f"""uint j2=2u*({count}u+i);
    uint4 result=min(32767u,ReadAt(pixel.x,pixel.y)+Decode15(uint2(Src[j2],Src[j2+1])));"""
        yield filtered(slot,0,body)
        slot=13-slot
    for axis,span in enumerate(recipe["blur"]):
        if not span:continue
        axis_size=(w,h)[axis]
        fixed=int(128*span*axis_size)
        radius=fixed//128
        fringe=(fixed&127)//2
        gain=(65536*64)//((2*radius+1)*64+2*fringe)
        body=f"""uint4 sum=0;
    [loop]for(int k=-{radius+1};k<={radius+1};++k){{
        uint weight=abs(k)=={radius+1}?{fringe}u:64u;
        sum+=ReadAt(pixel.x+{('k','0')[axis]},pixel.y+{('0','k')[axis]})*weight;
    }}
    uint4 accum=sum>>6;
    uint4 result=min(32767u,(accum>>16)*{gain}u+(((accum&65535u)*{gain}u)>>16));"""
        for _ in range(2):
            yield filtered(slot,0,body)
            slot=13-slot
    for row in recipe["transforms"]:
        yield affine(slot,0,row)
        slot=13-slot
    body="uint4 c=Decode15(uint2(Src[2*i],Src[2*i+1]));Out[i]="+("c.x;" if target==5 else "Pack8(c>>7);")
    yield make_stage("RasterStoreCS",(slot,target),count,
                     shader("RasterStoreCS",size,body,declaration(slot,"Src")+declaration(target,"Out")+PACK))
    if target==5:return
    levels=mip_layout(recipe)
    for (prev,pw,ph),(off,mw,mh) in zip(levels,levels[1:]):
        body=f"""uint2 p=uint2(pixel)*2;uint4 sum=0;
    [unroll]for(uint y=0;y<2;++y)[unroll]for(uint x=0;x<2;++x){{
        uint2 q=min(p+uint2(x,y),uint2({pw-1},{ph-1}));
        sum+=Decode8(Image[{prev}u+q.x+q.y*{pw}u]);
    }}
    Image[{off}u+i]=Pack8((sum+2u)/4u);"""
        yield make_stage("RasterMipCS",(target,),mw*mh,shader("RasterMipCS",(mw,mh),body,declaration(target,"Image")+PACK))


def producers(scene):
    yield from stages(scene.height_image,5)
    for i, recipe in enumerate(scene.textures):
        yield from stages(recipe,IMAGE_SLOT+i)
