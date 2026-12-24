"""Private dry Render11 shape/parts planner for checked fixture views.

No source parser, shader, G1, or production hook. The fixture custodian
supplies *actually admitted* mesh/draw facts and owns provenance. This module
checks the compact projection's structural consistency; a manufactured view
cannot attest geometry, source bounds or eligibility for product use.
"""
import math
import struct
from typing import NamedTuple

_HEADER=struct.Struct('<36I')
_DIR=struct.Struct('<8I')
_DRAW=struct.Struct('<20I')
_ROLE=struct.Struct('<HHBBHH')
_RULES=((1,4),(1,12),(1,8),(1,8),(1,8),(1,4),(1,64))
_PARTS_LIMIT=6672
_ROLE_LIMIT=256
_FIXED=1024  # fixed small cohort/schedule scalars and pack/unpack scratch
_STORAGE_LIMIT=_FIXED+2*_PARTS_LIMIT+2*_ROLE_LIMIT*_ROLE.size
_SUPPORTED=((1920,1080),(2560,1440),(3840,2160))
_U32=0xffffffff

class Refusal(ValueError):
    pass


class Prototype(NamedTuple):
    vertices:int
    indices:int
    version:int


class Scene(NamedTuple):
    parent:int  # -1 for no parent
    stages:int
    flags:int
    bank:int  # -1 for bank-free scene


class Group(NamedTuple):
    prototype:int
    scene:int
    bank:int


class Material(NamedTuple):
    image:int
    blend:int  # replace/add/smooth: 0/1/2
    depth:int  # off/read/read_write: 0/4/12
    cull:int  # back/front/none: 0/16/32
    source_normal:int
    light_mask:int


class Image(NamedTuple):
    width:int
    height:int
    version:int


class Light(NamedTuple):
    kind:int  # directional/point: 1/2
    mask:int


class FixtureView(NamedTuple):
    author_extent:tuple
    extent:tuple
    duration:int
    aspect:tuple
    pool:tuple
    prototypes:tuple
    scenes:tuple
    groups:tuple
    materials:tuple  # one nonempty tuple of Material per prototype
    images:tuple
    lights:tuple
    bank_placements:tuple
    taps:int
    layers:int


class Counts(NamedTuple):
    resources:int
    parameters:int
    roots:int
    init:int
    shaders:int
    frame:int


class Plan(NamedTuple):
    table:bytes
    schedule:bytes
    counts:Counts
    placements:int
    draw_offset:int
    live_backing:int


# Fixed role IDs for this dry shape. Owner index/domain and ordinal are
# separately packed; there is no HLSL, empty dummy source, or stock compiler.
_ENTRIES=(
    ('RasterInstanceBankCS','cs_6_0',(64,1,1)),
    ('RasterArgumentsCS','cs_6_0',(64,1,1)),
    ('RasterImageCS','cs_6_0',(64,1,1)),
    ('RasterMipCS','cs_6_0',(64,1,1)),
    ('RasterVS','vs_6_0',(1,1,1)),
    ('RasterPS','ps_6_0',(1,1,1)),
    ('RasterSpatialSeedCS','cs_6_0',(8,8,1)),
    ('RasterSpatialTapCS','cs_6_0',(8,8,1)),
    ('RasterSpatialTintCS','cs_6_0',(8,8,1)),
    ('RasterOutputCS','cs_6_0',(8,8,1)),
)
BANK,ARGS,IMAGE,MIP,VS,PS,SEED,TAP,TINT,OUTPUT=range(len(_ENTRIES))
_OWNER_DOMAINS=('bank','placement','image','draw','post','out')


class Role(NamedTuple):
    shader:int
    root:int
    entry:str
    target:str
    threads:tuple
    domain:str
    owner:int
    ordinal:int


def _need(ok,reason):
    if not ok:raise Refusal(reason)


def _uint(n,lo,hi,label):
    _need(type(n) is int and lo<=n<=hi,label)
    return n


def _shape(rows,lo,hi,label):
    _need(type(rows) is tuple and lo<=len(rows)<=hi,label)
    return len(rows)


def _extent(v):
    _need(type(v) is tuple and len(v)==2 and all(type(n) is int for n in v)
          and v in _SUPPORTED,'unsupported specialization extent')
    return v


def _power_pair(pair,limit,label):
    _shape(pair,2,2,label)
    for n in pair:
        _uint(n,2,limit,label)
        _need(n&(n-1)==0,label)


def _mips(w,h):
    levels=1;texels=w*h
    while w>1 or h>1:
        w=max(1,w//2);h=max(1,h//2)
        levels+=1;texels+=w*h
    return levels,texels


def _layout(counts):
    _shape(counts,7,7,'parts directory count')
    at=_HEADER.size; offsets=[]
    for i,(n,(lo,hi)) in enumerate(zip(counts,_RULES,strict=True)):
        _uint(n,lo,hi,'parts directory row count')
        stride=_DRAW.size if i==6 else _DIR.size
        _need(n<=(_PARTS_LIMIT-at)//stride,'parts byte extent')
        offsets.append(at);at+=n*stride
    return tuple(offsets),at


class _Measure(NamedTuple):
    offsets:tuple
    table_bytes:int
    dirs:tuple
    placement:int
    counts:Counts
    role_bytes:int
    live:int


def _measure(v):
    _need(type(v) is FixtureView,'expected checked typed fixture view')
    _need(_extent(v.author_extent)==(1920,1080),'author extent must be FHD')
    w,h=_extent(v.extent)
    _uint(v.duration,1,0xfffffffe,'source duration')
    _shape(v.aspect,2,2,'content aspect')
    a,b=v.aspect
    _uint(a,1,65535,'content aspect');_uint(b,1,65535,'content aspect')
    _need(math.gcd(a,b)==1,'content aspect must be reduced')
    _power_pair(v.pool,512,'post pool')
    pw,ph=v.pool
    vw,vh=min(w,h*a//b),min(h,w*b//a)
    _need(vw>0 and vh>0,'empty presentation viewport')
    dx=2*vw//math.gcd(vw,1024,pw);dy=2*vh//math.gcd(vh,1024,ph)
    _need(dx<= (1<<24)//dy,'presentation denominator')
    _uint(v.taps,1,8,'post passes');_uint(v.layers,0,2,'screen layers')

    p=_shape(v.prototypes,1,4,'prototype count')
    s=_shape(v.scenes,1,12,'scene count')
    bcount=_shape(v.groups,1,8,'group count')
    i=_shape(v.images,1,8,'image count')
    l=_shape(v.lights,1,4,'light count')
    _shape(v.bank_placements,bcount,bcount,'bank count')
    _shape(v.materials,p,p,'prototype material owners')
    for item in v.prototypes:
        _need(type(item) is Prototype,'typed prototype')
        _uint(item.vertices,3,65536,'vertex count')
        _uint(item.indices,3,98304,'index count')
        _need(item.indices%3==0,'triangle index count')
        _uint(item.version,2,3,'prototype version')
    m=images_seen=0
    for rows in v.materials:
        m+=_shape(rows,1,2,'material count per prototype')
        for row in rows:
            _need(type(row) is Material,'typed material')
            _uint(row.image,0,i-1,'material image owner')
            images_seen|=1<<row.image
            _uint(row.blend,0,2,'material blend')
            for n,domain in ((row.depth,(0,4,12)),(row.cull,(0,16,32))):
                _need(type(n) is int and n in domain,'material flags')
            _uint(row.source_normal,0,1,'normal policy')
            _uint(row.light_mask,0,0xffffff,'material mask')
    _need(images_seen==(1<<i)-1,'unowned image')
    mip_roles=0
    for img in v.images:
        _need(type(img) is Image,'typed image')
        _power_pair((img.width,img.height),256,'image extent')
        _uint(img.version,1,4,'image version')
        mip_roles+=_mips(img.width,img.height)[0]
    for light in v.lights:
        _need(type(light) is Light,'typed light')
        _uint(light.kind,1,2,'light kind')
        _uint(light.mask,1,0xffffff,'light mask')
    total_stages=scene_banks=0
    for j,row in enumerate(v.scenes):
        _need(type(row) is Scene,'typed scene row')
        _uint(row.parent,-1,j-1,'scene parent order')
        _uint(row.stages,1,3,'scene stages')
        _uint(row.flags,0,3,'scene curve flags')
        _uint(row.bank,-1,bcount-1,'scene bank')
        if row.bank>=0:
            _need(not scene_banks&(1<<row.bank),'duplicate scene bank')
            scene_banks|=1<<row.bank
        total_stages+=row.stages
        leaf,depth,stages=row,1,row.stages
        while leaf.parent>=0:
            leaf=v.scenes[leaf.parent];depth+=1;stages+=leaf.stages
            _need(leaf.bank==-1 and depth<=4 and stages<=8,'scene ownership path')
    _need(total_stages<=24,'scene stage count')
    leaf_seen=proto_seen=all_seen=placements=draws=mesh_transitions=0
    prior=-1
    for j,group in enumerate(v.groups):
        _need(type(group) is Group,'typed group')
        _uint(group.prototype,0,p-1,'group prototype')
        _uint(group.scene,0,s-1,'group scene')
        _uint(group.bank,j,j,'canonical group bank order')
        scene=v.scenes[group.scene]
        _need(scene.bank==j and not leaf_seen&(1<<group.scene),'group leaf/bank ownership')
        leaf_seen|=1<<group.scene
        proto_seen|=1<<group.prototype
        at=group.scene
        while at>=0:
            all_seen|=1<<at
            at=v.scenes[at].parent
        n=_uint(v.bank_placements[j],1,32,'bank placements')
        _need(n<=32-placements,'total placements')
        placements+=n
        draws+=n*len(v.materials[group.prototype])
        if prior!=group.prototype:mesh_transitions+=1
        prior=group.prototype
    _need(all_seen==(1<<s)-1 and proto_seen==(1<<p)-1 and
          scene_banks==(1<<bcount)-1,'unowned scene or prototype')

    dirs=(p,s,bcount,m,i,l,draws)
    offsets,table_bytes=_layout(dirs)
    base=bcount+placements
    shader_count=base+mip_roles+2*draws+v.taps+3
    root_count=base+i+draws+2
    res=7+2*p+base+i
    bindings=bcount+2*placements+i+3*draws+6
    _need(shader_count<=_ROLE_LIMIT and root_count<=128 and res<=64 and bindings<=256,
          'producer role/root/resource/binding capacity')
    init=res+root_count+shader_count-draws+1+2*p+3*bcount+4*placements+3*mip_roles
    frame=3+mesh_transitions+6*draws+5*(v.taps+2)+7
    counts=Counts(res,8+2*p+1,root_count,init,shader_count,frame)
    role_bytes=shader_count*_ROLE.size
    return _Measure(offsets,table_bytes,dirs,placements,counts,role_bytes,
                    _FIXED+2*table_bytes+2*role_bytes)


class _Writer:
    """Precharged packed output only, with one deterministic ROLE cursor."""
    def __init__(self,m):
        self.table=bytearray(m.table_bytes)
        self.roles=bytearray(m.role_bytes)
        self.m=m
        self.n=0

    def row(self,kind,i,values):
        _need(0<=i<self.m.dirs[kind],'directory row overflow')
        form=_DRAW if kind==6 else _DIR
        form.pack_into(self.table,self.m.offsets[kind]+i*form.size,*values)

    def role(self,tag,root,domain,owner,ordinal=0):
        _need(self.n<self.m.counts.shaders and 0<root<=self.m.counts.roots,'role schedule cursor')
        shader=self.n+1
        _ROLE.pack_into(self.roles,self.n*_ROLE.size,shader,root,tag,domain,owner,ordinal)
        self.n=shader
        return shader


def _write(v,m):
    out=_Writer(m)
    w,h=v.extent
    pw,ph=v.pool
    _HEADER.pack_into(out.table,0,0x37545052,2,m.table_bytes,24,*m.dirs,v.taps,v.layers,
                      w,h,1024,1024,pw,ph,1,2,20,21,22,23,*m.offsets,*v.aspect,0,0)
    for i,row in enumerate(v.prototypes):
        out.row(0,i,(i,60+2*i,61+2*i,row.vertices,row.indices,row.version,0,0))
    roots=0
    for i in range(len(v.bank_placements)):
        roots+=1;out.role(BANK,roots,0,i)
    for i in range(m.placement):
        roots+=1;out.role(ARGS,roots,1,i)
    for i,row in enumerate(v.images):
        levels,texels=_mips(row.width,row.height)
        out.row(4,i,(i,300+i,row.width,row.height,levels,texels,row.version,int(row.version!=1)))
        roots+=1
        out.role(IMAGE,roots,2,i)
        for level in range(1,levels):
            out.role(MIP,roots,2,i,level)
    for i,row in enumerate(v.scenes):
        depth=1
        parent=row.parent
        while parent>=0:
            depth+=1;parent=v.scenes[parent].parent
        bank=100+row.bank if row.bank>=0 else 0
        count=v.bank_placements[row.bank] if bank else 0
        out.row(1,i,(i,row.parent+1,row.stages,row.flags,bank,count,depth,0))
    i=0
    for p,materials in enumerate(v.materials):
        for ordinal,mat in enumerate(materials):
            out.row(3,i,(i,mat.image,300+mat.image,p,ordinal,mat.blend|mat.depth|mat.cull,
                         mat.source_normal,mat.light_mask))
            i+=1
    for i,light in enumerate(v.lights):
        out.row(5,i,(i,light.kind,light.mask,0,0,0,0,0))
    draw=placement=0
    for i,group in enumerate(v.groups):
        p=group.prototype
        proto=v.prototypes[p]
        mats=v.materials[p]
        first=sum(len(v.materials[j]) for j in range(p))
        size=v.bank_placements[group.bank]
        out.row(2,i,(i,p,group.scene,first,len(mats),draw,len(mats)*size,100+group.bank))
        for instance in range(size):
            for ordinal,mat in enumerate(mats):
                roots+=1
                vs=out.role(VS,roots,3,draw)
                ps=out.role(PS,roots,3,draw)
                out.row(6,draw,(draw,200+placement,60+2*p,61+2*p,0,proto.indices,0,proto.vertices,
                                100+group.bank,instance,1,vs,ps,roots,300+mat.image,i,p,
                                first+ordinal,group.scene,ordinal))
                draw+=1
            placement+=1
    roots+=1
    out.role(SEED,roots,4,0)
    for i in range(v.taps):
        out.role(TAP,roots,4,i+1,i)
    out.role(TINT,roots,4,v.taps+1)
    roots+=1
    out.role(OUTPUT,roots,5,0)
    _need(draw==m.dirs[6] and placement==m.placement and roots==m.counts.roots
          and out.n==m.counts.shaders,'packed producer census drift')
    # Both immutable copies overlap both bytearrays; measured before allocation.
    return Plan(bytes(out.table),bytes(out.roles),m.counts,m.placement,m.offsets[6],m.live)


def dry_plan(view, *, backing_limit=_STORAGE_LIMIT):
    """Pure trusted-fixture planner. No property of arbitrary source is proved."""
    _uint(backing_limit,_FIXED,_STORAGE_LIMIT,'planner backing policy')
    measured=_measure(view)
    _need(measured.live<=backing_limit,'planner backing limit')
    return _write(view,measured)


def roles(plan):
    """Decode bounded schedule rows lazily; not a role grant or an emitter."""
    _need(type(plan) is Plan and type(plan.schedule) is bytes and type(plan.counts) is Counts,
          'typed packed schedule required')
    count=_uint(plan.counts.shaders,1,_ROLE_LIMIT,'schedule row count')
    roots=_uint(plan.counts.roots,1,128,'schedule root count')
    _need(len(plan.schedule)==_ROLE.size*count,'schedule packed byte extent')
    for expected,(shader,root,tag,domain,owner,ordinal) in enumerate(_ROLE.iter_unpack(plan.schedule),1):
        _need(shader==expected and 0<root<=roots and tag<len(_ENTRIES) and domain<len(_OWNER_DOMAINS),
              'invalid packed schedule row')
        entry,target,threads=_ENTRIES[tag]
        yield Role(shader,root,entry,target,threads,_OWNER_DOMAINS[domain],owner,ordinal)
