"""R2 projected field source emission; caller owes packed-domain certification."""
import struct

MARKER = "#define NW_PROJECTED_SURFACE_V1 1"
_DIRECT = "float3 direct(FILM_OBJECT_PARAM Hit hit,float3 ray,uint t,uint stateBase) {"
_CALL = "direct(FILM_OBJECT_ARG hit,ray,t,stateBase)"
_BASE = "    Material m=materialAt(hit.objectId);\n    float3 color="


def _f32(x):
    bits = struct.unpack('<I',struct.pack('<f',x))[0]
    return f"asfloat(0x{bits:08x}u)"


def _vec(v):
    return f"float{len(v)}("+",".join(map(_f32,v))+")"


def _track(layer, name):
    ticks, phases = layer.ticks, layer.phases
    def leaf(i):
        a = _vec(phases[i])
        if layer.interpolation == "step" or i == len(ticks)-1 or ticks[i+1]-ticks[i] <= 1:
            return f"return {a};"
        begin,end = ticks[i:i+2]
        b = _vec(phases[i+1])
        return (f"if(t<={begin}u)return {a};\n"
                f"    precise float alpha=saturate(float(t-{begin}u)/float({end-begin}u));\n"
                f"    precise float2 a={a},b={b};\n"
                "    precise float2 delta=b-a;\n"
                "    precise float2 scaled=alpha*delta;\n"
                "    precise float2 p=a+scaled;return p;")
    def branch(a,b):
        if b-a == 1:
            return leaf(a)
        mid = (a+b)//2
        return f"if(t<{ticks[mid]}u){{{branch(a,mid)}}}else{{{branch(mid,b)}}}"
    return f"float2 {name}(uint t){{\n{branch(0,len(ticks))}\n}}"


_MATH = """float nwPSDot(float3 a,float3 b){
    precise float x=a.x*b.x,y=a.y*b.y,z=a.z*b.z;
    precise float xy=x+y;
    precise float xyz=xy+z;return xyz;
}
float3 nwPSBasis(float3 p,float3 r,float3 u,float3 f){
    return float3(nwPSDot(r,p),nwPSDot(u,p),nwPSDot(f,p));
}
float nwPSPulse(float f){
    precise float k=f*(1-f);
    precise float v=(16*k)*k;return v;
}
float nwPSWeight(float3 p,float3 a,float3 b,float2 phase,float opacity){
    precise float2 q=float2(nwPSDot(a,p),nwPSDot(b,p))+phase;
    precise float2 f=frac(q);
    precise float w=opacity*nwPSPulse(f.x);
    precise float mask=w*nwPSPulse(f.y);return saturate(mask);
}"""


def shader_source(materials, material_order):
    """Emit from typed rows and full NFS material order, not hit/object IDs."""
    if not materials:
        return ""
    order=tuple(material_order)
    if len(set(order)) != len(order) or not set(materials)<=set(order):
        raise ValueError("projected_surface: invalid material slot order")
    rows=[(i,materials[name]) for i,name in enumerate(order) if name in materials]
    code=[MARKER,"#if REFLECTIONS || FILM_CAPTURE_DEPTH || defined(INLINE_RAY)",
          "#error projected_surface requires zero-reflection ordinary Common color", "#endif",_MATH]
    for i,layers in rows:
        for j,layer in enumerate(layers):
            code.append(_track(layer,f"nwPSPhase{i}_{j}"))
        code.append(f"void nwPSMaterial{i}(float3 eye,float3 r,float3 u,float3 f,float3 hit,float3 ng,uint t,inout float3 base){{")
        for j,layer in enumerate(layers):
            a,b=map(_vec,layer.axes)
            if layer.coordinates == "camera_position":
                code.extend(("    {", "    precise float3 delta=hit-eye;",
                             "    precise float3 p=nwPSBasis(delta,r,u,f);"))
            else:
                code.extend(("    {", "    float size=max(abs(ng.x),max(abs(ng.y),abs(ng.z)));",
                             "    if(all(isfinite(ng)) && size>=.25 && size<=1.25){",
                             "    precise float3 scaled=ng/size;",
                             "    precise float length2=nwPSDot(scaled,scaled);",
                             "    precise float inv=rsqrt(length2);",
                             "    precise float3 unit=scaled*inv;",
                             "    precise float3 p=nwPSBasis(unit,r,u,f);"))
            code.extend((f"    float w=nwPSWeight(p,{a},{b},nwPSPhase{i}_{j}(t),{_f32(layer.opacity)});",
                         f"    base=lerp(base,{_vec(layer.color)},w);"))
            if layer.coordinates == "camera_normal":
                code.append("    }")
            code.append("    }")
        code.append("}")
    def branch(a,b):
        if b-a == 1:
            i,_=rows[a]
            return f"if(index=={i}u)nwPSMaterial{i}(eye,r,u,f,hit,ng,t,base);"
        mid=(a+b)//2
        return f"if(index<{rows[mid][0]}u){{{branch(a,mid)}}}else{{{branch(mid,b)}}}"
    # Keep the noinline arithmetic boundary: precise material inputs must
    # not propagate into the stock hit/camera producer. SM6.0 DXIL permits
    # neither vector-valued nor pointer-to-vector formals at this boundary.
    # Pass canonical input bits as scalars and reconstruct vectors locally.
    inputs=("eb","rb","ub","fb","pb","nb")
    scalars=",".join(f"uint {name}{c}" for name in inputs for c in "xyz")
    unpack=",".join(f"{dst}=asfloat(uint3({name}x,{name}y,{name}z))"
                    for name,dst in zip(inputs,("eye","r","u","f","hit","ng"),strict=True))
    code.extend((f"[noinline] void nwPSApply(uint index,{scalars},uint t,inout float x,inout float y,inout float z){{",
                 "float3 base=float3(x,y,z);","float3 "+unpack+";",
                 branch(0,len(rows)),"x=base.x;y=base.y;z=base.z;","}"))
    return "\n".join(code)


def specialize(source, materials, material_order):
    """Pass the same resolved primary camera through direct shading, once."""
    if not materials:
        return source
    if (MARKER in source or source.count(_DIRECT)!=1 or source.count(_BASE)!=1
            or source.count(_CALL)!=2):
        raise ValueError("projected_surface: unrecognized or already specialized primary")
    inputs=("eye","right","up","forward","hit.position","hit.normal")
    bits=",".join(f"asuint({v}.{c})" for v in inputs for c in "xyz")
    return source.replace(_DIRECT,shader_source(materials,material_order)+"\n"+
        _DIRECT[:-3]+",float3 eye,float3 right,float3 up,float3 forward) {").replace(
        _CALL,_CALL[:-1]+",cam.eye,right,up,forward)").replace(
        _BASE,"    Material m=materialAt(hit.objectId);\n"
        f"    nwPSApply(word(sceneObject(hit.objectId)+8u),{bits},t,m.base.x,m.base.y,m.base.z);\n    float3 color=")
