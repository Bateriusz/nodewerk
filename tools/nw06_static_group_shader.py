"""One fixed Common INIT program for both independent RGR1 static groups."""
from nw06_retained_geometry_wire import STATIC_GROUP
from nw06_retained_shaders import _recipe_reads, PRODUCER_OUTPUTS


def kernel():
    return PRODUCER_OUTPUTS + _recipe_reads(STATIC_GROUP) + _GROUP


_GROUP = """
Buffer<uint> DrawTable : register(t1);

precise float3 RotateOrdered(float3 q, float3x3 matrixRows) {
    precise float3 x = q.x * matrixRows[0], y = q.y * matrixRows[1], z = q.z * matrixRows[2];
    precise float3 xy = x + y;
    return xy + z;
}

precise float3 Transform(float3 p, uint id) {
    precise float3 scaled = p * LoadScale(id);
    return RotateOrdered(scaled, LoadRotation(id)) + LoadTranslation(id);
}

precise float3 NormalTransform(float3 n, uint id) {
    precise float3 q = n / LoadScale(id);
    return RotateOrdered(q, LoadRotation(id));
}

void Basis(uint proto, uint3 face, uint lane, out precise float3 position,
           out precise float3 normal, out precise float3 uv) {
    uint4 key = LoadCorner(face.x + lane);
    uint4 spec = LoadPrimitive(proto);
    uint3 tess = LoadTessellation(proto);
    precise float3 p;
    if (spec.x == 0u) {
        p = float3(key.xyz) / float3(tess) - .5;
        uint side = key.w;
        float sign = (side & 1u) != 0u ? 1.0 : -1.0;
        normal = 0;
        normal[side/2u] = sign;
        precise float3 s = (spec.z & 8u) != 0u ? LoadScale(spec.w) : float3(1,1,1);
        if (side/2u == 0u)
            uv = float3(sign*p.z*s.z + s.z*.5, -p.y*s.y + s.y*.5, 0);
        else if (side/2u == 1u)
            uv = float3(p.x*s.x + s.x*.5, -sign*p.z*s.z + s.z*.5, 0);
        else
            uv = float3(-sign*p.x*s.x + s.x*.5, -p.y*s.y + s.y*.5, 0);
        if ((spec.z & 2u) != 0u) {
            if (side == 4u) uv.x += s.z;
            else if (side == 1u) uv.x += s.z+s.x;
            else if (side == 5u) uv.x += 2*s.z+s.x;
        }
        if ((spec.z & 4u) != 0u) p.y += .5;
    } else {
        float2 ring = asfloat(LoadRing(LoadRingIndex(proto).x + key.x));
        if (key.z != 0u) ring = 0;
        p = float3(ring.x, float(key.y) - (spec.z == 2u ? 0.0 : .5), ring.y);
        if (key.w == 0u) {
            normal = float3(2*p.x, 0, 2*p.z);
            uv = float3(float(face.z + (lane < 2u ? 1u : 0u)) / float(tess.x), 1-float(key.y), 0);
        } else {
            normal = float3(0, key.y == 1u ? 1.0 : -1.0, 0);
            uv = float3(p.x+.5, .5-normal.y*p.z, 0);
        }
    }
    position = Transform(p, spec.w);
    normal = NormalTransform(normal, spec.w);
}

[numthreads(64,1,1)]
void RetainedStaticGroupCS(uint3 id : SV_DispatchThreadID) {
    uint ordinal = Recipe.Load(12u);
    uint row = 16u + (12u*countbits(DrawTable[11]) + ordinal)*32u;
    if (id.x >= DrawTable[row+9u]) return;
    uint destination = DrawTable[row+8u] + id.x;
    uint tri = id.x / 3u;
    uint2 item = LoadTriangleFace(tri);
    uint3 placement = LoadPlacement(item.x);
    uint3 face = LoadFaceIndex(item.y);
    uint selected = LoadTriangleCorners(tri)[id.x % 3u];
    precise float3 points[4];
    precise float3 normal = 0, uv = 0;
    [unroll] for (uint lane=0u; lane<4u; ++lane) {
        precise float3 n, tex;
        Basis(placement.x, face, lane, points[lane], n, tex);
        if (lane == selected) {
            normal = n;
            uv = tex;
        }
    }
    [loop] for (uint i=0u; i<placement.z; ++i) {
        uint4 step = LoadStep(placement.y+i);
        if (step.x == 0u) {
            [unroll] for (uint j=0u; j<4u; ++j) points[j] = Transform(points[j], step.z);
            normal = NormalTransform(normal, step.z);
        } else if (step.x == 1u) {
            uv = Transform(uv, step.z);
        } else {
            precise float3 a = points[1]-points[0], b = points[2]-points[0];
            precise float3 c = a.yzx*b.zxy - a.zxy*b.yzx;
            float3 magnitude = abs(c);
            uint axis = magnitude.x >= magnitude.y && magnitude.x >= magnitude.z ? 0u :
                        (magnitude.y >= magnitude.z ? 1u : 2u);
            float sign = c[axis] > 0 ? 1.0 : -1.0;
            precise float3 q = Transform(points[selected], step.z);
            uv = axis == 0u ? float3(sign*q.z, -q.y, 0) :
                 (axis == 1u ? float3(q.x, -sign*q.z, 0) : float3(-sign*q.x, -q.y, 0));
        }
    }
    uint base = RecipeSection(12u);
    float3 scale = asfloat(Recipe.Load3(base));
    float3x3 rotation = float3x3(asfloat(Recipe.Load3(base+12u)), asfloat(Recipe.Load3(base+24u)),
                                asfloat(Recipe.Load3(base+36u)));
    precise float3 p = RotateOrdered(points[selected]*scale, rotation) + asfloat(Recipe.Load3(base+48u));
    precise float3 n = RotateOrdered(normal/scale, rotation);
    precise float square = (n.x*n.x+n.y*n.y) + n.z*n.z;
    precise float3 unitNormal = n / sqrt(square);
    Vertices.Store3(destination*32u, asuint(p));
    Vertices.Store3(destination*32u+12u, asuint(unitNormal));
    Vertices.Store2(destination*32u+24u, asuint(uv.xy));
    Indices[destination] = destination;
}
"""
