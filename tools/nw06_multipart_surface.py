"""Tracked unlit surface and ordered LDR output specializations."""
from nw06_raster import mip_layout
from nw06_raster_shaders import array, f, u, v

TIME = "cbuffer RasterTime:register(b0){uint Tick;};\n"
VARY = "struct Vary{float4 pos:SV_Position;float2 uv:TEXCOORD0;};\n"


def clock(scene):
    c=scene.clock
    return TIME+f"""uint SampleTick(){{return {c['origin']}u+min(Tick,{scene.duration}u);}}
float Beat(uint tick){{
    uint quotient=tick/{c['denominator']}u, remainder=tick%{c['denominator']}u;
    return float(quotient)*{f(c['numerator'])}+float(remainder*{c['numerator']}u)/{f(c['denominator'])};
}}
"""


def event(name,keys):
    body=[]
    for (a,x),(b,y) in zip(keys,keys[1:]):
        body.append(f"if(t<{b}u)return {f(x)}+float(t-{a}u)/{f(b-a)}*{f(y-x)};")
    return f"float {name}(uint t){{if(t<={keys[0][0]}u)return {f(keys[0][1])};"+''.join(body)+f"return {f(keys[-1][1])};}}\n"


def spline(name,keys,cubic):
    body=[]
    for i,((a,x),(b,y)) in enumerate(zip(keys,keys[1:])):
        dt=b-a
        delta=y-x
        m0=delta if i==0 else dt*(y-keys[i-1][1])/(b-keys[i-1][0])
        m1=delta if i==len(keys)-2 else dt*(keys[i+2][1]-x)/(keys[i+2][0]-a)
        expr=(f"(({f(m0+m1-2*delta)}*q+{f(3*delta-2*m0-m1)})*q+{f(m0)})*q+{f(x)}"
              if cubic else f"{f(x)}+q*{f(delta)}")
        body.append(f"if(t<{f(b)}){{precise float q=(t-{f(a)})/{f(dt)};return {expr};}}")
    return f"float {name}(float t){{if(t<={f(keys[0][0])})return {f(keys[0][1])};"+''.join(body)+f"return {f(keys[-1][1])};}}\n"


def vertex(scene,i):
    c,s=scene.camera,scene.instances
    curves=event("WormPhase",s["phase"])+event("CameraPhase",c["phase"])+spline("ScaleRoot",s["scale_keys"],True)
    for k in range(3):
        curves+=spline(f"Position{k}",c["position"][k],True)+spline(f"Turns{k}",c["turns"][k],False)
    near,far=c["near"],c["far"]
    return clock(scene)+VARY+curves+"""Buffer<uint> Instance:register(t1);
struct VertexIn{float3 position:POSITION;float3 normal:NORMAL;float2 uv:TEXCOORD0;uint id:SV_InstanceID;};
float4 Row(uint k){return asfloat(uint4(Instance[k],Instance[k+1],Instance[k+2],Instance[k+3]));}
"""+f"""Vary RasterVS(VertexIn input){{
    uint tick=SampleTick();float beat=Beat(tick),phase=CameraPhase(tick);
    uint k=input.id*20;
    precise float3 world=mul(float4(input.position,1),float4x4(Row(k),Row(k+4),Row(k+8),Row(k+12))).xyz;
    precise float scale=ScaleRoot(WormPhase(tick)),roll=scale+{f(s['root_roll'])}*beat;
    float sn,cs;sincos(roll*6.28318530718,sn,cs);
    world*=scale;world.xy=float2(cs*world.x-sn*world.y,sn*world.x+cs*world.y);world.z+={f(s['root_z'])};
    precise float3 delta=world-float3(Position0(phase),Position1(phase),Position2(phase));
    float3 angles=float3(Turns0(phase),Turns1(phase),Turns2(phase))*6.28318530718;
    float3 a,b;sincos(angles,a,b);
    float3 right=float3(b.y*b.z,b.y*a.z,-a.y);
    float3 up=float3(-b.x*a.z+a.x*a.y*b.z,b.x*b.z+a.x*a.y*a.z,a.x*b.y);
    float3 look=float3(a.x*a.z+b.x*a.y*b.z,-a.x*b.z+b.x*a.y*a.z,b.x*b.y);
    float3 view=float3(dot(delta,right),dot(delta,up),dot(delta,look));
    Vary outv;
    outv.pos=float4(view.xy*{v((c['zoom'],c['zoom']*scene.aspect[0]/scene.aspect[1]))},view.z*{f(far/(far-near))}-{f(near*far/(far-near))},view.z);
    outv.uv=input.uv+float2(beat*{f(scene.parts[i]['beat_u'])},0);
    return outv;
}}
"""


def sampler(name,tex,slot,wrap):
    levels=mip_layout(tex)
    lim=len(levels)-1
    adjust="uint2 a=uint2(p)&(shape.yz-1),b=uint2(p+1)&(shape.yz-1);" if wrap else "uint2 a=clamp(p,0,int2(shape.yz)-1),b=clamp(p+1,0,int2(shape.yz)-1);"
    return f"Buffer<uint> {name}:register(t{slot});\n"+array("uint3",name+"Levels",(u(level) for level in levels))+f"""
float3 {name}At(uint i){{uint c={name}[i];return float3(uint3(c,c>>8,c>>16)&255u)/255.0;}}
float3 {name}Level(float2 uv,uint level){{
    uint3 shape={name}Levels[level];float2 pos=uv*float2(shape.yz)-0.5;
    int2 p=int2(floor(pos));float2 t=pos-p;{adjust}
    return lerp(lerp({name}At(shape.x+a.x+a.y*shape.y),{name}At(shape.x+b.x+a.y*shape.y),t.x),
                lerp({name}At(shape.x+a.x+b.y*shape.y),{name}At(shape.x+b.x+b.y*shape.y),t.x),t.y);
}}
float3 {name}Sample(float2 uv,float rho){{
    float lod=clamp(log2(max(1.0,rho)),0.0,{f(lim)});
    uint lo=uint(lod);uv={'frac(uv)' if wrap else 'saturate(uv)'};
    return lerp({name}Level(uv,lo),{name}Level(uv,min(lo+1,{lim}u)),lod-lo);
}}
"""


def pixel(scene,i):
    tex=scene.textures[i]
    return VARY+sampler("Image",tex,0,True)+f"""float4 RasterPS(Vary input):SV_Target{{
    float2 texels=input.uv*float2({tex['width']},{tex['height']});
    return float4(ImageSample(input.uv,max(length(ddx(texels)),length(ddy(texels))))*{v([x/255 for x in scene.parts[i]['rgb']])},1);
}}
"""


def output(scene):
    x,y,w,h=scene.viewport
    source=clock(scene)+"Texture2D<float4> Color:register(t0);\nRWByteAddressBuffer Output:register(u0);\n"
    for j in range(3):
        source+=sampler(("Mask0","Mask1","Checker")[j],scene.textures[3+j],1+j,j==2)
    ops=[]
    for i,row in enumerate(scene.layers):
        source+=event(f"Gain{i}",row["gain"])
        add=row["blend"]=="add"
        mask=0 if add else 1
        tex=scene.textures[3+mask];cx,cy,rw,rh=row["rect"]
        tex_rho=max(tex["width"]/(w*rw),tex["height"]/(h*rh))
        coeff,amp,freq,phase=scene.motion
        modulate=""
        if add:
            checker=scene.textures[5]
            rho=max(checker["width"]/(w*rw),checker["height"]/(h*rh))
            modulate=f"""float scale={f(amp)}*sin(6.28318530718*({f(freq)}*beat+{f(phase)}));
            src*=CheckerSample(uv*scale+{f(coeff)}*beat,abs(scale)*{f(rho)});"""
        ops.append(f"""{{
        float2 uv=(screen-{v((cx-rw/2,cy-rh/2))})/{v((rw,rh))};
        if(all(uv>=0)&&all(uv<1)){{
            float3 src=Mask{mask}Sample(uv,{f(tex_rho)});
            {modulate}
            uint gain=uint(saturate(Gain{i}(tick))*255.0);
            color=saturate(color{'+' if add else '-'}src*(float(gain)/255.0));
        }}
    }}""")
    return source+f"""[numthreads(8,8,1)]
void RasterOutputCS(uint3 thread:SV_DispatchThreadID){{
    uint2 pixel=thread.xy;if(pixel.x>={scene.width}u||pixel.y>={scene.height}u)return;
    float3 color=Color.Load(int3(pixel,0)).rgb;
    float2 screen=(float2(pixel)+0.5-float2({x},{y}))/float2({w},{h});
    uint tick=SampleTick();float beat=Beat(tick);
    {''.join(ops)}
    Output.Store4(16u*(pixel.x+{scene.width}u*pixel.y),asuint(float4(color,1)));
}}
"""
