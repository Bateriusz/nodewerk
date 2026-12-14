"""Fixed RGR2 INIT for creased, procedurally deformed static box groups."""

from nw06_retained_geometry_wire import GRADIENTS, permutation
from nw06_retained_shaders import array, v
from nw06_static_group_shader import kernel as static_kernel


def kernel():
    basis, separator, _ = static_kernel().partition("[numthreads(64,1,1)]")
    if not separator:
        raise ValueError("static group shader basis anchor changed")
    return (basis + array("uint", "DeformPermutation", (f"{x}u" for x in permutation()))
            + array("float3", "DeformGradient", (v(row) for row in GRADIENTS)) + _DEFORM)


_DEFORM = """
precise float DeformDot(float3 a, float3 b) {
    precise float3 products = a*b;
    precise float xy = products.x+products.y;
    return xy+products.z;
}

precise float3 DeformCross(float3 a, float3 b) {
    precise float3 ab = a.yzx*b.zxy, ba = a.zxy*b.yzx;
    return ab-ba;
}

precise float3 DeformNoise(float3 samplePoint) {
    precise float3 lower = floor(samplePoint);
    uint3 cell = uint3(int3(lower))&255u;
    precise float3 q = samplePoint-lower, q2 = q*q, q3 = q2*q;
    precise float3 term = 6.0*q;
    term = term-15.0;
    term = q*term;
    term = 10.0+term;
    precise float3 weight = q3*term, result = 0;
    [unroll] for (uint z=0u; z<2u; ++z) {
        [unroll] for (uint y=0u; y<2u; ++y) {
            [unroll] for (uint x=0u; x<2u; ++x) {
                uint index = DeformPermutation[DeformPermutation[DeformPermutation[cell.x+x]+cell.y+y]+cell.z+z]&15u;
                precise float a = x!=0u ? weight.x : 1.0-weight.x;
                precise float b = y!=0u ? weight.y : 1.0-weight.y;
                precise float c = z!=0u ? weight.z : 1.0-weight.z;
                precise float ab = a*b, w = ab*c;
                precise float3 contribution = w*DeformGradient[index];
                result = result+contribution;
            }
        }
    }
    return result;
}

precise float3 DeformStep(float3 p, uint4 step) {
    if (step.x == 0u) return Transform(p,step.z);
    if (step.x == 6u) {
        precise float3 interval = LoadExtra(step.w);
        precise float span = interval.y-interval.x, offset = p.y-interval.x;
        precise float t = saturate(offset/span);
        precise float3 a = Transform(p,step.y), b = Transform(p,step.z);
        precise float3 delta = b-a, blend = delta*t;
        return a+blend;
    }
    if (step.x == 7u) {
        precise float3 samplePoint = p*LoadExtra(step.y);
        precise float3 displacement = DeformNoise(samplePoint)*LoadExtra(step.z);
        return p+displacement;
    }
    return p;
}

precise float3 DeformAssembly(float3 p) {
    uint raw = RecipeSection(12u);
    precise float3 scale = asfloat(Recipe.Load3(raw));
    float3x3 columns = float3x3(asfloat(Recipe.Load3(raw+12u)), asfloat(Recipe.Load3(raw+24u)),
                                asfloat(Recipe.Load3(raw+36u)));
    precise float3 scaled = p*scale;
    return RotateOrdered(scaled,columns)+asfloat(Recipe.Load3(raw+48u));
}

precise float3 DeformNeighbor(uint3 placement, uint3 key) {
    uint4 prototype = LoadPrimitive(placement.x);
    precise float3 p = float3(key)/float3(LoadTessellation(placement.x))-.5;
    if ((prototype.z&4u)!=0u) p.y += .5;
    p = Transform(p,prototype.w);
    [loop] for (uint i=0u; i<placement.z; ++i) p = DeformStep(p,LoadStep(placement.y+i));
    return DeformAssembly(p);
}

precise float3 DeformNormal(uint3 placement, uint4 key, float3 center) {
    uint side = key.w, axis = side/2u;
    uint u = axis==0u ? 1u : 0u, v = axis==2u ? 1u : 2u;
    uint3 tess = LoadTessellation(placement.x);
    precise float3 sidesU[2], sidesV[2];
    bool validU[2], validV[2];
    [unroll] for (int i=0; i<2; ++i) {
        int delta = 2*i-1;
        int nextU = int(key[u])+delta, nextV = int(key[v])+delta;
        validU[i] = nextU>=0 && nextU<=int(tess[u]);
        validV[i] = nextV>=0 && nextV<=int(tess[v]);
        sidesU[i] = 0;
        sidesV[i] = 0;
        uint3 neighbor = key.xyz;
        if (validU[i]) { neighbor[u] = uint(nextU); sidesU[i] = DeformNeighbor(placement,neighbor)-center; }
        neighbor = key.xyz;
        if (validV[i]) { neighbor[v] = uint(nextV); sidesV[i] = DeformNeighbor(placement,neighbor)-center; }
    }
    precise float3 sum = 0;
    [unroll] for (int i=0; i<2; ++i) {
        [unroll] for (int j=0; j<2; ++j) {
            if (validU[i] && validV[j]) {
                precise float3 a = sidesU[i], b = sidesV[j];
                bool reverse = ((side&1u)==0u) != (axis==1u);
                reverse = reverse != (i!=j);
                precise float3 cross = reverse ? DeformCross(b,a) : DeformCross(a,b);
                precise float aa = DeformDot(a,a), bb = DeformDot(b,b), denominator = aa*bb;
                precise float weight = 1.0/denominator;
                precise float3 contribution = cross*weight;
                sum = sum+contribution;
            }
        }
    }
    precise float length = sqrt(DeformDot(sum,sum)), inverse = 1.0/length;
    return sum*inverse;
}

[numthreads(64,1,1)]
void RetainedStaticGroupDeformedCS(uint3 id : SV_DispatchThreadID) {
    uint ordinal = Recipe.Load(12u);
    uint row = 16u + (12u*countbits(DrawTable[11]) + ordinal)*32u;
    if (id.x >= DrawTable[row+9u]) return;
    uint destination = DrawTable[row+8u] + id.x;
    uint tri = id.x/3u;
    uint2 item = LoadTriangleFace(tri);
    uint3 placement = LoadPlacement(item.x), face = LoadFaceIndex(item.y);
    uint selected = LoadTriangleCorners(tri)[id.x%3u];
    precise float3 p, ignored, uv, projected[3];
    Basis(placement.x,face,selected,p,ignored,uv);
    [unroll] for (uint j=0u; j<3u; ++j) {
        precise float3 ignoredNormal, ignoredUV;
        Basis(placement.x,face,j,projected[j],ignoredNormal,ignoredUV);
    }
    [loop] for (uint i=0u; i<placement.z; ++i) {
        uint4 step = LoadStep(placement.y+i);
        if (step.x == 0u) {
            [unroll] for (uint j=0u; j<3u; ++j) projected[j] = Transform(projected[j],step.z);
        } else if (step.x == 1u) {
            uv = Transform(uv,step.z);
        } else if (step.x == 5u) {
            precise float3 a = projected[1]-projected[0], b = projected[2]-projected[0];
            precise float3 n = DeformCross(a,b);
            float3 magnitude = abs(n);
            uint axis = magnitude.x>=magnitude.y && magnitude.x>=magnitude.z ? 0u :
                        (magnitude.y>=magnitude.z ? 1u : 2u);
            float side = n[axis]>0 ? 1.0 : -1.0;
            precise float3 uvPoint = Transform(p,step.z);
            uv = axis==0u ? float3(side*uvPoint.z,-uvPoint.y,0) :
                 axis==1u ? float3(uvPoint.x,-side*uvPoint.z,0) : float3(-side*uvPoint.x,-uvPoint.y,0);
        }
        p = DeformStep(p,step);
    }
    p = DeformAssembly(p);
    precise float3 normal = DeformNormal(placement,LoadCorner(face.x+selected),p);
    Vertices.Store3(destination*32u,asuint(p));
    Vertices.Store3(destination*32u+12u,asuint(normal));
    Vertices.Store2(destination*32u+24u,asuint(uv.xy));
    Indices[destination] = destination;
}
"""
