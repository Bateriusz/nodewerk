"""Fixed INIT roles for the bounded RSH1 seed, ping-pong stencils and fan emit.

Arithmetic is adapted from the source subdivision in nw06_retained_shell_wire.
Copyright (c) 2002-2012, Dierk Ohlerich, Fabian Giesen, Christoph Muetze,
Tammo Hinrichs. All rights reserved.
Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:
1. Redistributions of source code must retain the above copyright notice,
   this list of conditions and the following disclaimer.
2. Redistributions in binary form must reproduce the above copyright notice,
   this list of conditions and the following disclaimer in the documentation
   and/or other materials provided with the distribution.
THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE
ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT OWNER OR CONTRIBUTORS BE
LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR
CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
POSSIBILITY OF SUCH DAMAGE.
"""
import nw06_retained_shell_wire as wire

_BINDINGS = '''RWByteAddressBuffer Vertices:register(u0);
RWBuffer<uint> Indices:register(u1);
RWByteAddressBuffer ShellInput:register(u2);
RWByteAddressBuffer ShellOutput:register(u3);
Buffer<uint> DrawTable:register(t8);
Buffer<uint> ShellRecipe:register(t0);
uint ShellAliases(){return ShellRecipe[16u+8u*(ShellRecipe[4u]-1u)+2u];}
precise float4 ShellLoad(uint index){return asfloat(ShellInput.Load4(16u*index));}
void ShellStore(uint index,float4 value){ShellOutput.Store4(16u*index,asuint(value));}
'''


def seed():
    words=','.join(f'0x{v:08x}u' for row in wire.SEED_WORDS for v in row)
    return _BINDINGS+'static const uint ShellSeed[120]={'+words+'''};
[numthreads(64,1,1)]
void RetainedV10ShellSeedCS(uint3 id:SV_DispatchThreadID){
    uint count=ShellAliases(),i=id.x;if(i>=2u*count)return;
    uint alias=i%count;precise float4 value=0;
    if(alias<24u){
        uint at=5u*alias;
        if(i<count)value=float4(asfloat(uint3(ShellSeed[at],ShellSeed[at+1u],ShellSeed[at+2u])),0);
        else value=float4(asfloat(uint2(ShellSeed[at+3u],ShellSeed[at+4u])),0,0);
    }
    ShellStore(i,value);
}
'''


_STENCIL = '''
precise float4 ShellRead(uint row,uint index,uint plane){
    return ShellLoad(ShellRecipe[row+2u+index]+plane);
}
precise float4 ShellFace(uint row,uint first,uint plane){
    precise float4 sum=0;
    [unroll]for(uint k=0u;k<4u;++k){sum=sum+ShellRead(row,first+k,plane);}
    return sum*.25;
}
precise float4 ShellStencil(uint row,uint plane){
    uint kind=ShellRecipe[row],count=ShellRecipe[row+1u];
    if(kind==1u)return ShellFace(row,0u,plane);
    if(kind==2u||kind==3u){
        precise float w1=kind==2u?asfloat(0x3de38e39u):.0625;
        precise float w2=kind==2u?asfloat(0x3eaaaaaau):.5;
        precise float4 sum=ShellRead(row,0u,plane)*w2;
        [loop]for(uint j=1u;j<count;j+=5u){
            precise float4 neighbor=ShellRead(row,j,plane)*w1;
            sum=sum+neighbor;
            precise float4 center=ShellFace(row,j+1u,plane)*w1;
            sum=sum+center;
        }
        return sum;
    }
    if(kind==4u){
        precise float4 ends=ShellRead(row,0u,plane)+ShellRead(row,1u,plane);
        precise float4 centers=ShellFace(row,2u,plane)+ShellFace(row,6u,plane);
        precise float4 a=ends*.25,b=centers*.25;
        return a+b;
    }
    if(kind==5u)return ShellRead(row,0u,plane);
    precise float4 ends=ShellRead(row,0u,plane)+ShellRead(row,1u,plane);
    return ends*.5;
}
'''


def step(level):
    wire._uint(level,1,3,'shader level')
    return _BINDINGS+_STENCIL+f'''
[numthreads(64,1,1)]
void RetainedV10ShellStep{level}CS(uint3 id:SV_DispatchThreadID){{
    uint directory=16u+8u*{level-1}u,count=ShellRecipe[directory+2u],i=id.x;
    if(i>=2u*count)return;
    uint plane=i<count?0u:ShellAliases(),alias=i%count;
    uint first=ShellRecipe[directory+(i<count?4u:5u)];
    uint row=ShellRecipe[11u]+24u*(first+alias);
    ShellStore(plane+alias,ShellStencil(row,plane));
}}
'''


def emit():
    return _BINDINGS+'''
precise float3 ShellPosition(uint alias){
    precise float3 first=ShellLoad(alias).xyz*asfloat(ShellRecipe[8u]);
    return first*asfloat(ShellRecipe[9u]);
}
[numthreads(64,1,1)]
void RetainedV10ShellEmitCS(uint3 id:SV_DispatchThreadID){
    uint row=DrawTable[18u]+12u*ShellRecipe[3u],i=id.x;
    if(i>=DrawTable[row+4u])return;
    uint tri=i/3u,lane=i%3u,face=ShellRecipe[12u]+4u*(tri/2u);
    uint3 fan=(tri&1u)!=0u?uint3(0u,2u,3u):uint3(0u,1u,2u);
    uint3 aliases=uint3(ShellRecipe[face+fan.x],ShellRecipe[face+fan.y],ShellRecipe[face+fan.z]);
    precise float3 a=ShellPosition(aliases.x),b=ShellPosition(aliases.y),c=ShellPosition(aliases.z);
    precise float3 u=b-a,v=c-a;
    precise float3 crossValue=float3(u.y*v.z-u.z*v.y,u.z*v.x-u.x*v.z,u.x*v.y-u.y*v.x);
    precise float normalSquare=dot(crossValue,crossValue);
    precise float3 normal=crossValue*rsqrt(normalSquare);
    precise float3 position=lane==0u?a:(lane==1u?b:c);
    precise float2 uv=ShellLoad(ShellAliases()+aliases[lane]).xy;
    uint destination=DrawTable[row+3u]+i,at=32u*destination;
    Vertices.Store3(at,asuint(position));Vertices.Store3(at+12u,asuint(normal));
    Vertices.Store2(at+24u,asuint(uv));Indices[destination]=destination;
}
'''


def source(phase,level=0):
    if phase=='shell_seed':return seed()
    if phase=='shell_step':return step(level)
    if phase=='shell_emit':return emit()
    raise ValueError('RSH1 unknown shader phase')
