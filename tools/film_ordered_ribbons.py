"""Static source ribbons with a single ordered display-domain accumulator."""
from dataclasses import dataclass
from functools import lru_cache
from math import ceil, floor, hypot, isfinite, log2, radians, sqrt, tan

import film_ribbon_wire as wire
from film_ribbon_wire import KEY
from film_quad_source import transform_point
from film_wire_numeric import fp32


MARKER = "#define NW_ORDERED_RIBBONS_V1 1"
PRIMARY_MARKER = "#define NW_RIBBON_COMPOSITE_V1 1"
PREPARE_MARKER = "#define NW_RIBBON_PREPARE_V1 1"
PIXEL_WORK = 192
BOUND_WORK = 192
TRIANGLE_WORK = 768
PREPARE_WORK = 16384


def _fail(reason):
    raise ValueError(f"{KEY}: {reason}")


def _number(raw,low,high):
    if type(raw) not in (int,float) or not low<=raw<=high:
        _fail(f"expected a binary32 number in [{low}, {high}]")
    value=fp32(raw)
    if raw and abs(value)<2**-126:
        _fail("nonzero scalar must survive binary32 storage and execution")
    return value or 0.


def _uint(raw,low,high):
    if type(raw) is not int or not low<=raw<=high:
        _fail(f"expected an integer in [{low}, {high}]")
    return raw


def _vector(raw,length,low,high):
    if type(raw) is not list or len(raw)!=length:
        _fail(f"expected exactly {length} numeric components")
    return tuple(_number(x,low,high) for x in raw)


def _record(raw,fields):
    if type(raw) is not dict or raw.keys()!=set(fields.split()):
        _fail(f"expected exactly {fields}")
    return raw


def _rgb(raw):
    if type(raw) is not list or len(raw)!=3:
        _fail("texture colors require exactly three byte channels")
    return tuple(_uint(x,0,255) for x in raw)


def _q8(value):
    return floor(255*max(0.,min(1.,value))+.5)


def _glow_gamma(index,denominator,power,alpha):
    return min(32767,max(0,int(fp32(fp32(1.-fp32((index/denominator)**power))*alpha))))


@lru_cache(maxsize=8)
def _texture(flat,glows):
    """Evaluate the fixed-size flat and two circular Q15 GlowRect passes."""
    side=wire.TEXTURE_SIDE
    image=[[x*257>>1 for x in flat] for _ in range(side*side)]
    for center,radius,plateau,rgb,alpha,power in glows:
        cx,cy=map(lambda v:v*side,center)
        rx,ry=(1/max(v*side,2**-16)**2 for v in radius)
        sx,sy=map(lambda v:v*side,plateau)
        exponent=fp32(.5/power)
        gamma=[_glow_gamma(i,1024,exponent,alpha*32768.) for i in range(1025)]
        low=[_glow_gamma(i,32768,exponent,alpha*32768.) for i in range(32)]
        tint=tuple(x*257>>1 for x in rgb)
        for y in range(side):
            dy=max(0.,abs(y-cy)-sy)
            for x in range(side):
                dx=max(0.,abs(x-cx)-sx)
                weight=fp32(fp32(dx*dx*rx)+fp32(dy*dy*ry))
                if weight>=1.-2**-15:
                    continue
                index=int(weight*32768)
                if index<32:
                    amount=low[index]
                else:
                    cell,fraction=divmod(index,32)
                    amount=gamma[cell]+((gamma[cell+1]-gamma[cell])*fraction//32)
                inverse=min(32767,32768-amount)
                pixel=image[y*side+x]
                image[y*side+x]=[2*((a*inverse>>16)+(b*amount>>16)) for a,b in zip(pixel,tint,strict=True)]
    mips=[bytes(component for pixel in image for component in (*(_q8(v/32767.) for v in pixel),255))]
    while side>1:
        mips.append(bytes(wire.mip_down(mips[-1],side)))
        side//=2
    return tuple(mips)


@dataclass(frozen=True)
class Line:
    owner: int
    enqueue: int
    endpoints: tuple
    length: float
    width: float
    bounds: tuple


@dataclass(frozen=True)
class RibbonProfile:
    material: int
    markers: tuple
    lines: tuple
    mips: tuple

    @property
    def size(self):
        return wire.HEADER.size+2*wire.MARKER.size+len(self.lines)*wire.LINE.size+wire.TEXTURE_BYTES

    def wire(self,fracture):
        return b"".join((wire.HEADER.pack(wire.MAGIC,1,1,len(fracture),len(self.lines),2,self.material,0),fracture,
                         *(wire.MARKER.pack(*[v for row in marker for v in row]) for marker in self.markers),
                         *(wire.LINE.pack(line.owner,line.enqueue,0,1,*line.endpoints[0],*line.endpoints[1],
                                          line.length,line.width,*line.bounds[0],*line.bounds[1]) for line in self.lines),
                         *self.mips))


def admit(settings,scene,dispatch,feedback,emitter,graph_settings):
    if KEY not in settings:
        return None
    from film_point_shadow_casters import compile_options
    from film_quad_wire import SOURCE_VERSION

    raw=_record(settings[KEY],"version material markers lines texture")
    _uint(raw["version"],1,1)
    material=_uint(raw["material"],1,0xfffffffe)
    if (dispatch.profile!="production-v1" or feedback is not None or emitter is not None or len(scene.shots)!=1
            or settings.get("effects") or settings["rendering"]["reflection_bounces"] or settings["rendering"]["samples"]!=1
            or any(key in settings for key in ("analytic_surfaces","solid_surface","projected_surface","screen_layers","media"))
            or (scene.film_quad_fracture is not None and scene.film_quad_fracture.version != SOURCE_VERSION)):
        _fail("requires one stateless single-sample Common shot with stock surfaces or ordered source fracture")
    if not 0<settings["rendering"]["max_distance"]<=256:
        _fail("the camera ray must fit the finite 256-unit reach")
    shot=scene.shots[0]
    if (shot.position_track is not None or shot.target_track is not None or shot.transition!="cut" or shot.transition_ticks):
        _fail("the closed profile needs a single fixed base shot")
    tangent=tan(radians(shot.fov_degrees)*.5)
    if not shot.far*hypot(1.,tangent,tangent*shot.aspect)*(1+2**-16)<settings["rendering"]["max_distance"]:
        _fail("camera far corners exceed the finite primary reach")
    compile_options(optimization=graph_settings.get("optimization","O2"),
                    target="cs_"+graph_settings.get("shader_model","6_0"),feature=KEY)
    markers=raw["markers"]
    if type(markers) is not list or len(markers)!=2:
        _fail("requires two ordered static marker poses")
    matrices=[]
    for matrix in markers:
        if type(matrix) is not list or len(matrix)!=3:
            _fail("each marker requires three affine rows")
        rows=[]
        for row in matrix:
            if type(row) is not list or len(row)!=4:
                _fail("marker rows require three basis lanes and a translation")
            rows.append((*_vector(row[:3],3,-64,64),_number(row[3],-512,512)))
        matrices.append(tuple(rows))
    lines=raw["lines"]
    if type(lines) is not list or not 1<=len(lines)<=wire.MAX_LINES:
        _fail("requires 1–25 live line owners in source enqueue order")
    prior=-1
    owners=set()
    clean=[]
    for row in lines:
        _record(row,"owner enqueue markers a b length width")
        owner=_uint(row["owner"],1,0xfffffffe)
        rank=_uint(row["enqueue"],0,31)
        if (owner in owners or rank<=prior or type(row["markers"]) is not list or len(row["markers"])!=2
                or tuple(_uint(x,0,1) for x in row["markers"])!=(0,1)):
            _fail("owners must be unique and increasing in enqueue order with the two ordered marker references")
        owners.add(owner)
        prior=rank
        a,b=(_vector(row[key],3,-wire.DOMAIN,wire.DOMAIN) for key in ("a","b"))
        length,width=_number(row["length"],2**-16,64),_number(row["width"],2**-16,1)
        lo,hi=wire.line_bounds(matrices,a,b,length,width)
        bounds=(tuple(fp32(x-2**-10) for x in lo),tuple(fp32(x+2**-10) for x in hi))
        if any(max(map(abs,p))>wire.DOMAIN or not scene.contains_point(p) for p in bounds):
            _fail("ordered line and both view-facing edges must fit the scene domain")
        clean.append(Line(owner,rank,(a,b),length,width,bounds))
    texture=_record(raw["texture"],"flat glows")
    if type(texture["glows"]) is not list or len(texture["glows"])!=2:
        _fail("the opaque 64² texture takes two ordered circular GlowRect passes")
    glows=[]
    for raw_glow in texture["glows"]:
        row=_record(raw_glow,"center radius plateau color alpha power")
        glows.append((_vector(row["center"],2,0,1),_vector(row["radius"],2,0,1),_vector(row["plateau"],2,0,1),
                      _rgb(row["color"]),_number(row["alpha"],0,1),_number(row["power"],2**-16,4)))
    return RibbonProfile(material,tuple(matrices),tuple(reversed(clean)),_texture(_rgb(texture["flat"]),tuple(glows)))


def specialize(source,scene,entry,extent,shaders):
    profile=scene.film_ordered_ribbons
    if profile is None or entry not in ("CSMain","FilmPrepare"):
        return source
    from film_resources import require
    from nw13_film import _specialize_once as change
    from nwp_package import MAX_BLOB_BYTES

    marker=PRIMARY_MARKER if entry=="CSMain" else PREPARE_MARKER
    declarations=MARKER+"\n"+marker+"\n"
    if entry=="CSMain":
        optics=scene.film_camera_optics
        x,y,width,height=optics.rectangle(*extent) if optics else (0,0,*extent)
        declarations+=f"#define RIBBON_ORIGIN int2({x},{y})\n#define RIBBON_EXTENT int2({width},{height})\n"
        anchor="float3 sceneSample("
        source=change(source,anchor,(shaders/"film_ordered_ribbons.hlsl").read_text(encoding="utf-8")+"\n"+anchor)
        source=change(source,"""    float3 forward=normalize(cam.target-cam.eye), right=normalize(cross(forward,cam.up));
    float3 up=normalize(cross(right,forward));
    float2 q=(uv*2-1)*tan(radians(cam.lens.x)*0.5)*float2(cam.lens.y,-1);""",
            """    float3x3 axes=ribbonBasis(cam);
    float3 right=axes[0], up=axes[1], forward=axes[2];
    float2 q=ribbonSlope(uv,cam);""")
        anchor="#if FILM_CAPTURE_DEPTH\n    outputImage.Store4"
        source=change(source,anchor,
            "    color=ribbonComposite(color,int2(pixel.xy),cam,stateBase,tileDepth[local.x+local.y*TILE_WIDTH]);\n"+anchor)
    else:
        anchor="[numthreads(GROUP_X,GROUP_Y,1)]\nvoid FilmPrepare"
        source=change(source,anchor,(shaders/"film_ordered_ribbons.hlsl").read_text(encoding="utf-8")+"\n"+anchor)
        anchor="        preparedScene.Store3(base,asuint(c.eye));"
        source=change(source,anchor,"        ribbonCamera=c;\n"+anchor)
        anchor="    if(i<word(20)){"
        source=change(source,anchor,"""    if(group.x==0u){
        GroupMemoryBarrierWithGroupSync();
        if(i<ribbonCount())ribbonPrepare(base,i,ribbonCamera);
    }
"""+anchor)
    source=declarations+source
    require("ordered ribbon generated shader bytes",len(source.encode("utf-8")),MAX_BLOB_BYTES,
            "reuse ordered ribbon owners or split the film")
    return source


def _sub(a,b):
    return tuple(fp32(x-y) for x,y in zip(a,b,strict=True))


def _dot(a,b):
    x,y,z=(fp32(l*r) for l,r in zip(a,b,strict=True))
    return fp32(fp32(x+y)+z)


def _cross(a,b):
    return tuple(fp32(fp32(a[j]*b[k])-fp32(a[k]*b[j])) for j,k in ((1,2),(2,0),(0,1)))


def _unit(v):
    squared=_dot(v,v)
    if squared<=1e-20:
        return 1.,0.,0.
    length=fp32(sqrt(squared))
    return tuple(fp32(x/length) for x in v)


def centers(profile,line):
    a,b=(transform_point(p,matrix) for p,matrix in zip(line.endpoints,profile.markers,strict=True))
    delta=_sub(b,a)
    intervals=wire.POINTS-1
    length=fp32(line.length/intervals)
    effective=fp32(fp32(fp32(length*intervals)*length)*intervals)
    sag=fp32(fp32(sqrt(max(0.,fp32(effective-_dot(delta,delta)))))*fp32(.4))
    base=intervals*.5
    points=[]
    for i in range(wire.POINTS):
        phase=fp32(i/intervals)
        u=fp32((i-base)/base)
        x,y,z=(fp32(origin+fp32(shift*phase)) for origin,shift in zip(a,delta,strict=True))
        lift=fp32(fp32(1.-fp32(u*u))*sag)
        points.append((x,max(0.,fp32(y-lift)),z))
    return points


def _slab(origin,ray,lo,hi,near,far):
    for a,d,lower,upper in zip(origin,ray,lo,hi,strict=True):
        if not d:
            if not lower<=a<=upper:
                return False
        else:
            s,t=(lower-a)/d,(upper-a)/d
            near,far=max(near,min(s,t)),min(far,max(s,t))
    return near<=far


def _vertices(profile,line,eye,basis):
    points=centers(profile,line)
    vertices=[]
    for index,at in enumerate(points):
        tangent=_unit(_sub(points[max(0,index-1)],points[min(wire.POINTS-1,index+1)]))
        # The chart reflects X. Negate the cross-product pseudovector to
        # keep the same original edge and therefore the same V assignment.
        offset=tuple(fp32(-line.width*.5*x) for x in _cross(tangent,basis[2]))
        for sign in (1,-1):
            delta=_sub(tuple(fp32(x+sign*d) for x,d in zip(at,offset,strict=True)),eye)
            vertices.append(tuple(_dot(delta,axis) for axis in basis))
    return vertices


def intersect(points,uv,ray,step,edges,vertices):
    """Ray/shear edge functions and analytic perspective UV derivatives."""
    x,y=ray
    sheared=tuple((fp32(px-fp32(x*z)),fp32(py-fp32(y*z))) for px,py,z in points)
    pairs=((1,2),(2,0),(0,1))
    weight=tuple(fp32(fp32(sheared[j][0]*sheared[k][1])-fp32(sheared[j][1]*sheared[k][0])) for j,k in pairs)
    total=fp32(fp32(weight[0]+weight[1])+weight[2])
    if total==0 or any(w*total<0 for w in weight):
        return None
    zero=sum(1<<i for i,w in enumerate(weight) if w==0)
    if zero:
        if zero in (1,2,4):
            if zero&edges==0:
                return None
        elif (7^zero)&vertices==0:
            return None
    bary=tuple(value/total for value in weight)
    depth=sum(w*p[2] for w,p in zip(bary,points,strict=True))
    mapped=tuple(sum(w*p[i] for w,p in zip(bary,uv,strict=True)) for i in range(2))
    derivatives=tuple(_cross(points[j],points[k]) for j,k in pairs)
    grad=tuple(tuple(sum(w[axis]*(coord[i]-mapped[i]) for w,coord in zip(derivatives,uv,strict=True))*step[axis]/total
                     for i in range(2)) for axis in range(2))
    return depth,mapped,grad


def _bilinear(data,side,uv):
    x,y=(side*(v-floor(v))-.5 for v in uv)
    ix,iy=floor(x),floor(y)
    fx,fy=x-ix,y-iy
    result=[0.,0.,0.]
    for i,j,w in ((0,0,(1-fx)*(1-fy)),(1,0,fx*(1-fy)),(0,1,(1-fx)*fy),(1,1,fx*fy)):
        start=4*(((ix+i)&(side-1))+side*((iy+j)&(side-1)))
        for channel in range(3):
            result[channel]+=w*data[start+channel]/255
    return result


def texture_at(profile,uv,grad):
    dx,dy=(tuple(wire.TEXTURE_SIDE*v for v in derivative) for derivative in grad)
    if any(not isfinite(v) or abs(v)>=256 for v in (*dx,*dy)):
        return tuple(v/255 for v in profile.mips[-1][:3])
    a=dx[0]**2+dy[0]**2
    b=dx[1]**2+dy[1]**2
    c=dx[0]*dx[1]+dy[0]*dy[1]
    large=(a+b+hypot(a-b,2*c))*.5
    major=sqrt(large)
    minor=abs(dx[0]*dy[1]-dx[1]*dy[0])/major if major else 0.
    floor_axis=max(1.,minor,major*.25)
    lod=min(wire.MIPS-1,log2(floor_axis))
    level=floor(lod)
    upper=min(wire.MIPS-1,level+1)
    taps=max(1,min(4,ceil(major/floor_axis)))
    direction=(large-b,c) if a>=b else (c,large-a)
    length=hypot(*direction)
    advance=tuple(v*major/(length*wire.TEXTURE_SIDE) for v in direction) if length else (0.,0.)
    result=[0.,0.,0.]
    for tap in range(taps):
        shift=(tap+.5)/taps-.5
        point=tuple(v+shift*d for v,d in zip(uv,advance,strict=True))
        low=_bilinear(profile.mips[level],wire.TEXTURE_SIDE>>level,point)
        high=_bilinear(profile.mips[upper],wire.TEXTURE_SIDE>>upper,point)
        for i in range(3):
            result[i]+=(low[i]+(high[i]-low[i])*(lod-level))/taps
    return result


def _project(z,near,far):
    return fp32(max(0.,min(1.,fp32(fp32(far/fp32(far-near))*fp32(1.-fp32(near/z))))))


def apply_crop(profile,image,depth,region,extent,camera,rectangle):
    left,top,width,height=rectangle
    x0,y0,x1,y1=region
    if not (0<=x0<x1<=extent[0] and 0<=y0<y1<=extent[1]):
        _fail("reference crop outside output raster")
    eye=tuple(map(fp32,camera.position))
    forward=_unit(camera.forward)
    right=_unit(_cross(forward,camera.up))
    up=_unit(_cross(right,forward))
    basis=(right,up,forward)
    prepared=tuple(_vertices(profile,line,eye,basis) for line in profile.lines)
    near,far=fp32(camera.near),fp32(camera.far)
    tangent=tan(radians(camera.fov_degrees)*.5)
    step=(2*tangent*camera.aspect/width,-2*tangent/height)
    for y in range(y0,y1):
        for x in range(x0,x1):
            if not left<=x<left+width or not top<=y<top+height:
                continue
            i=(y-y0)*(x1-x0)+x-x0
            opaque=_project(depth[i],near,far) if depth[i]<=far else 1.
            rgb=tuple(_q8(v)/255 for v in image[4*i:4*i+3])
            ray=(fp32(step[0]*(x+.5-left-width*.5)),fp32(step[1]*(y+.5-top-height*.5)))
            direction=tuple(fp32(f+r*ray[0]+u*ray[1]) for f,r,u in zip(forward,right,up,strict=True))
            for line,points in zip(profile.lines,prepared,strict=True):
                if not _slab(eye,direction,*line.bounds,near,far):
                    continue
                for strip in range(wire.POINTS-1):
                    a,b,c,d=(2*strip+offset for offset in (3,2,0,1))
                    fan=((a,b,c),(a,c,d))
                    for side,triangle in enumerate(fan):
                        edge=(7,3 if strip==0 else 2)[side]
                        vertex=(7 if strip==0 else 3,4 if strip==0 else 0)[side]
                        hit=intersect(tuple(points[p] for p in triangle),tuple((p//2,p%2) for p in triangle),
                                      ray,step,edge,vertex)
                        if hit is None or not near<=hit[0]<=far or _project(hit[0],near,far)>opaque:
                            continue
                        rgb=tuple(_q8(2*s*v)/255 for s,v in zip(texture_at(profile,hit[1],hit[2]),rgb,strict=True))
            image[4*i:4*i+3]=rgb
    return image
