"""Source-free ordered static-ribbon scene and prepared layout."""
import struct

from film_quad_wire import affine_interval


KEY = "ordered_ribbons"
SCENE_VERSION = 6
MAGIC = 0x3142524e  # NRB1
HEADER = struct.Struct("<8I")
MARKER = struct.Struct("<12f")
LINE = struct.Struct("<4I14f")
MAX_LINES = 25
POINTS = 32
TRIANGLES = 2*(POINTS-1)
PREPARED_LINE_BYTES = 2*POINTS*16
TEXTURE_SIDE = 64
MIPS = 7
TEXTURE_BYTES = 4*sum((TEXTURE_SIDE >> level)**2 for level in range(MIPS))
DOMAIN = 512


def layout(data,start):
    """Return the optional fracture, marker, line and mip ranges."""
    if not 0<=start<=len(data)-HEADER.size:
        raise ValueError("invalid ordered ribbon header span")
    magic,version,prepared,length,count,markers,material,reserved = HEADER.unpack_from(data,start)
    fracture = start+HEADER.size
    marker = fracture+length
    lines = marker+2*MARKER.size
    texture = lines+count*LINE.size
    if ((magic,version,prepared,markers,reserved)!=(MAGIC,1,1,2,0)
            or not 1<=count<=MAX_LINES or not 0<material<0xffffffff
            or texture+TEXTURE_BYTES!=len(data)):
        raise ValueError("invalid ordered ribbon layout")
    return fracture, marker, lines, texture, count


def line_bounds(markers,a,b,length,width):
    """Enclose ordered marker arithmetic, sag, ground clamp and both edges."""
    ends = tuple(affine_interval(m,p,p) for m,p in zip(markers,(a,b),strict=True))
    low = [min(end[0][i] for end in ends) for i in range(3)]
    high = [max(end[1][i] for end in ends) for i in range(3)]
    low[1] = max(0.,low[1]-.40001*length)
    high[1] = max(0.,high[1])
    margin = width*.50001+2**-9
    return tuple(x-margin for x in low),tuple(x+margin for x in high)


def mip_down(data,side):
    out = bytearray((side//2)**2*4)
    for y in range(side//2):
        for x in range(side//2):
            p=4*(2*x+2*y*side)
            for c in range(4):
                out[4*(x+y*(side//2))+c]=(2+sum(data[p+offset+c] for offset in (0,4,4*side,4*side+4)))//4
    return out


def valid_tail(data,start,extra):
    try:
        _,marker,lines,texture,count = layout(data,start)
    except ValueError:
        return False
    if extra[4]!=1 or any(extra[i] for i in (1,2,7,8)):
        return False
    markers=[]
    for coefficients in MARKER.iter_unpack(memoryview(data)[marker:lines]):
        if any(not -(DOMAIN if i%4==3 else 64)<=x<=(DOMAIN if i%4==3 else 64)
               for i,x in enumerate(coefficients)):
            return False
        markers.append(tuple(coefficients[i:i+4] for i in (0,4,8)))
    owners=set()
    prior=32
    for owner,rank,first,second,*control in LINE.iter_unpack(memoryview(data)[lines:texture]):
        a,b,length,width,lo,hi = control[:3],control[3:6],control[6],control[7],control[8:11],control[11:14]
        if (not 0<owner<0xffffffff or owner in owners or rank>=prior or (first,second)!=(0,1)
                or any(not -DOMAIN<=v<=DOMAIN for v in (*a,*b,*lo,*hi))
                or not 2**-16<=length<=64 or not 2**-16<=width<=1):
            return False
        owners.add(owner)
        prior=rank
        lower,upper=line_bounds(markers,a,b,length,width)
        if any(not actual_lo<=bound_lo<=bound_hi<=actual_hi for actual_lo,bound_lo,bound_hi,actual_hi in
               zip(lo,lower,upper,hi,strict=True)):
            return False
    side=TEXTURE_SIDE
    pixels=memoryview(data)[texture:texture+4*side*side]
    if any(alpha!=255 for alpha in pixels[3::4]):
        return False
    while side>1:
        texture+=len(pixels)
        expected=mip_down(pixels,side)
        side//=2
        pixels=memoryview(data)[texture:texture+len(expected)]
        if pixels!=expected:
            return False
    return True
