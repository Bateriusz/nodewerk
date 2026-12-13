"""Private reversible arithmetic design spike; writes no engine files."""
from pathlib import Path
import hashlib
import json
import re
import subprocess
import sys

root, graph, dxc, dest = (Path(x).resolve() for x in sys.argv[1:])
sys.path.insert(0, str(root/'tools'))
import nw03_compiler as compiler
import nw06_retained as retained
import nw06_retained_shaders as shaders

TRIG = '''
void Rdl7SinCos(float turns,out precise float sine,out precise float cosine){
    uint sign=asuint(turns)&0x80000000u;
    precise float absolute=asfloat(asuint(turns)&0x7fffffffu);
    precise float quarter=absolute*4.0;
    uint quadrant=(uint)floor(quarter);
    precise float base=float(quadrant)*.25;
    precise float residual=absolute-base;
    if(residual>.125){residual=residual-.25;quadrant+=1u;}
    precise float a=residual*asfloat(0x40c90fdbu),z=a*a;
    precise float sp=asfloat(0xb2d7322bu);
    sp=asfloat(0x3638ef1du)+z*sp;
    sp=asfloat(0xb9500d01u)+z*sp;
    sp=asfloat(0x3c088889u)+z*sp;
    sp=asfloat(0xbe2aaaabu)+z*sp;
    sp=1.0+z*sp;
    precise float s=a*sp;
    precise float cp=asfloat(0x310f76c7u);
    cp=asfloat(0xb493f27eu)+z*cp;
    cp=asfloat(0x37d00d01u)+z*cp;
    cp=asfloat(0xbab60b61u)+z*cp;
    cp=asfloat(0x3d2aaaabu)+z*cp;
    cp=-.5+z*cp;
    precise float c=1.0+z*cp;
    uint q=quadrant&3u;
    if(q==0u){sine=s;cosine=c;}
    else if(q==1u){sine=c;cosine=-s;}
    else if(q==2u){sine=-s;cosine=-c;}
    else{sine=-c;cosine=s;}
    sine=asfloat(asuint(sine)^sign);
}
float3x3 Euler(float3 turns){
    precise float sx,sy,sz,cx,cy,cz;
    Rdl7SinCos(turns.x,sx,cx);Rdl7SinCos(turns.y,sy,cy);Rdl7SinCos(turns.z,sz,cz);
    precise float3 r0=float3(cy*cz,cy*sz,-sy);
    precise float3 r1=float3(-cx*sz+sx*sy*cz,cx*cz+sx*sy*sz,sx*cy);
    precise float3 r2=float3(sx*sz+cx*sy*cz,-sx*cz+cx*sy*sz,cx*cy);
    return float3x3(r0,r1,r2);
}
'''

UV = '''
precise float RgpOffset(float scaled,uint raw){
    uint magnitude=raw&0x7fffffffu;
    if(magnitude!=0u&&magnitude<0x00800000u){
        return (asuint(scaled)&0x7fffffffu)==0u?asfloat(raw&0x80000000u):scaled;
    }
    precise float result=scaled+asfloat(raw);return result;
}
precise float RgpCylindricalU(float x,float z){
    uint xword=asuint(x),zword=asuint(z);
    precise float ax=asfloat(xword&0x7fffffffu),az=asfloat(zword&0x7fffffffu);
    precise float t=min(ax,az)/max(ax,az),r=t;
    bool transformed=t>.5;
    if(transformed){precise float numerator=t-1.0,denominator=t+1.0;r=numerator/denominator;}
    precise float rr=r*r,p=asfloat(0xbd579436u);
    p=asfloat(0x3d70f0f1u)+rr*p;
    p=asfloat(0xbd888889u)+rr*p;
    p=asfloat(0x3d9d89d9u)+rr*p;
    p=asfloat(0xbdba2e8cu)+rr*p;
    p=asfloat(0x3de38e39u)+rr*p;
    p=asfloat(0xbe124925u)+rr*p;
    p=asfloat(0x3e4ccccdu)+rr*p;
    p=asfloat(0xbeaaaaabu)+rr*p;
    p=1.0+rr*p;
    precise float angle=r*p;
    if(transformed)angle=asfloat(0x3f490fdbu)+angle;
    precise float unit=angle/asfloat(0x40c90fdbu);
    if(ax>az)unit=.25-unit;
    if((zword&0x80000000u)!=0u){
        return (xword&0x80000000u)!=0u?1.0-unit:unit;
    }
    return (xword&0x80000000u)!=0u?.5+unit:.5-unit;
}
'''

program = retained.lower_program(compiler.load_graph(graph))
dest.mkdir(parents=True, exist_ok=True)
report = []
for role in program.shaders:
    if role.shader_id not in (605, 606, 2000, 2096):
        continue
    original = role.generated.hlsl
    candidate = original.replace(shaders.EULER, TRIG)
    if role.shader_id in (605, 606):
        candidate = UV + candidate
        old = '''            precise float3 scaled=position*control.x,q=scaled+control.yzw;
            precise float angle=atan2(q.x,q.z),turn=angle/6.2831854820251465;
            uv=float2(.5-turn,-q.y);'''
        assert candidate.count(old) == 1
        candidate = candidate.replace(old, '''            precise float3 scaled=position*control.x;
            uint3 offsets=Recipe.Load3(Section(0u)+4u);
            precise float3 q=float3(RgpOffset(scaled.x,offsets.x),RgpOffset(scaled.y,offsets.y),RgpOffset(scaled.z,offsets.z));
            uv=float2(RgpCylindricalU(q.x,q.z),-q.y);''')
        if role.shader_id == 606:
            words = json.loads((dest.parent/'numeric-probe.json').read_text())['finite']['reciprocal_words']
            declaration = 'static const uint CapInverse[25]={' + ','.join(word+'u' for word in words) + '};\n'
            candidate = declaration + candidate
            old = 'precise float inverse=1.0/float(sectors);'
            assert candidate.count(old) == 1
            candidate = candidate.replace(old, 'precise float inverse=asfloat(CapInverse[sectors-8u]);')
    else:
        assert candidate != original
    item = dict(id=role.shader_id, entry=role.generated.entry_point, target=role.generated.target)
    for label, hlsl in (('original', original), ('candidate', candidate)):
        name = f'{role.shader_id}-{label}'
        source = dest/(name+'.hlsl')
        output = dest/(name+'.dxil')
        listing = dest/(name+'.lst')
        source.write_text(hlsl)
        argv = [str(dxc), '-T', role.generated.target, '-E', role.generated.entry_point,
                '-HV', '2021', '-O2', '-Qstrip_reflect', '-Qstrip_debug',
                '-Fo', output.name, '-Fc', listing.name, source.name]
        subprocess.run(argv, cwd=dest, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
        listing_text = listing.read_text()
        item[label] = dict(hlsl_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                           dxil_sha256=hashlib.sha256(output.read_bytes()).hexdigest(),
                           dxil_bytes=output.stat().st_size, listing_bytes=listing.stat().st_size,
                           dx_precise=listing_text.count('!dx.precise'),
                           float_ops={op:len(re.findall(r' = '+op+r' ', listing_text)) for op in ('fmul','fadd','fsub','fdiv')},
                           intrinsic_calls={op:len(re.findall(r'; '+op+r'\(', listing_text)) for op in ('Sin','Cos','Atan','Rsqrt','Sqrt')})
        if label == 'candidate':
            assert all(item[label]['intrinsic_calls'][op] == 0 for op in ('Sin','Cos','Atan'))
            assert not re.search(r' = f(?:mul|add|sub|div) (?:fast|reassoc|nnan|ninf|nsz|arcp|contract|afn)', listing_text)
    report.append(item)
(dest/'receipt.json').write_text(json.dumps(report,indent=2,sort_keys=True)+'\n')
print(json.dumps(report,indent=2,sort_keys=True))
