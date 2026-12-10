"""Independent numeric controls for the finite Theta image and generated mesh.

Inputs are the traced upstream operator values from the final project. This
module does not import the source compiler, generated HLSL, or wire decoder.
"""
from functools import lru_cache
import math
import struct


def single(x):
    return struct.unpack("<f",struct.pack("<f",x))[0]


def periodic(uv,dimension):
    """Python integers give the mathematically wide before-modulo reference."""
    return math.trunc(single(single(uv)*dimension)*65536) % (dimension*65536)


def interp(a,b,q):
    return a+2*((b-a)*(q>>1)//65536)


def box_blur_row(row,span,vertical):
    size=round(single(128*single(span)*len(row)))
    middle=2*(size//128)+1
    edge=(size%128)//2
    weights=[edge,*([64]*middle),edge]
    gain=4194304//sum(weights)
    values=[]
    for p,value in enumerate(row):
        total=(value*sum(weights) if vertical else sum(weight*row[(p+offset-middle//2-1)%len(row)]
               for offset,weight in enumerate(weights)))
        values.append(min(32767,((total//64)*gain)//65536))
    return values


@lru_cache(maxsize=2)
def source_height(translation=.527):
    # 173/184..283. Every source Y row of this particular recipe is equal.
    # Fade64(black,white,65534) gives 32766 from an original 32767 white.
    dim=1024
    centers=[single(.025+.1*i)*dim for i in range(10)]
    half=single(.025)*dim
    row=[32766 if any(abs(x-c)<=half for c in centers) else 0 for x in range(dim)]
    for vertical in (False,False,True,True):
        row=box_blur_row(row,.015,vertical)
    # Transform 1432, source offset and fixed-matrix half-extent subtraction.
    shift=round(single(single(translation)*dim*65536-(dim*65536)//2))
    result=[]
    for i in range(dim):
        q=(i*65536+shift)%(dim*65536)
        result.append(max(0,interp(row[q>>16],row[((q>>16)+1)%dim],q&65535)))
    return tuple(result)


def sampled_height(u):
    row=source_height();q=periodic(u,len(row))
    return max(0,interp(row[q>>16],row[((q>>16)+1)%len(row)],q&65535))


def station(i,sy,sz,part):
    x=single(single(single(i/255)-.5)*256)
    u=single(-x+single(.052))
    v=single(single(sy*.5)*single(.98)+.5)
    height=sampled_height(u)
    aliases=3 if i in (0,255) else 2
    h=(height-16384)/32767
    before=(-(sy*.5+sy*2*h/aliases)*5.75,x+(128,140.125)[part],sz*single(.01)*.5)
    cx=single(-103.222)
    q=before[0]-cx
    theta=2*math.pi*2*min(1,max(0,before[1]/512))
    tail=before[1]-min(512,max(0,before[1]))
    return (cx+q*math.cos(theta)-tail*math.sin(theta),q*math.sin(theta)+tail*math.cos(theta),before[2]), (u*.25,v),height


@lru_cache(maxsize=1)
def center():
    pair=[station(i,y,z,part)[0] for i in range(256) for y in (-1,1) for z in (-1,1) for part in range(2)]
    return tuple((min(axis)+max(axis))*.5 for axis in zip(*pair))


def vertex(part,vertex_id):
    j=vertex_id
    for axis in range(3):
        a,b=(axis+1)%3,(axis+2)%3
        nu,nv=(255,1,1)[a],(255,1,1)[b]
        for positive in (0,1):
            count=(nu+1)*(nv+1)
            if j<count:
                grid=[0,0,0]
                grid[axis]=(255,1,1)[axis]*positive
                grid[a]=j%(nu+1)
                grid[b]=j//(nu+1)
                p,uv,height=station(grid[0],grid[1]*2-1,grid[2]*2-1,part)
                return tuple(a-b for a,b in zip(p,center())),uv,height
            j-=count
    raise ValueError("outside source face grid")


def normal(part,index):
    """Sum the oriented triangle areas touching this retained face-grid vertex."""
    offset=0
    for axis in range(3):
        nx=(255,1,1)[(axis+1)%3]
        ny=(255,1,1)[(axis+2)%3]
        count=(nx+1)*(ny+1)
        for side in (-1,1):
            if offset<=index<offset+count:
                gx,gy=(index-offset)%(nx+1),(index-offset)//(nx+1)
                total=[0.,0.,0.]
                for y in range(max(0,gy-1),min(ny,gy+1)):
                    for x in range(max(0,gx-1),min(nx,gx+1)):
                        a=offset+y*(nx+1)+x
                        for triangle in ((a,a+1,a+nx+2),(a,a+nx+2,a+nx+1)):
                            if index not in triangle:
                                continue
                            p,q,r=(vertex(part,k)[0] for k in triangle)
                            u=tuple(b-a for a,b in zip(p,q))
                            v=tuple(b-a for a,b in zip(p,r))
                            for k in range(3):
                                b,c=(k+1)%3,(k+2)%3
                                total[k]+=side*(u[b]*v[c]-u[c]*v[b])
                length=math.hypot(*total)
                return tuple(t/length for t in total) if length else (0.,0.,0.)
            offset+=count
    raise ValueError("outside source face grid")


def instance(index):
    angle=2*math.pi*single(-.028)*index
    z=10.875*sum(single(.89000004529953)**i for i in range(index))
    scale=single(.89000004529953)**index*1.75
    return (scale*math.cos(angle),scale*math.sin(angle),1.75*z-150)


def phase(keys,tick):
    if tick<=keys[0][0]:return keys[0][1]
    for (a,x),(b,y) in zip(keys,keys[1:]):
        if tick<b:return x+(tick-a)*(y-x)/(b-a)
    return keys[-1][1]
