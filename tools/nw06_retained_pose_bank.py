"""Finite source-clock camera and repeated model pose bank for composition."""
from dataclasses import dataclass
import math
import struct

from nw06_raster import integer, object_exact
from nw06_retained_procedural_numeric import (
    bounded_vector, compose, transform,
)
import nw06_retained_scalar_curve as curve

TYPE = "retained_frame_pose_v1"
RESOURCE_NAME = "frame_pose_recipe"
MAGIC = 0x31504652
VERSION = 1
ENTRY = "RetainedV12FramePoseCS"
ROWS_MAX = 32
SLOT = 20
HEADER = struct.Struct("<22I")
MODEL = struct.Struct("<37I")
IDENTITY_SRT = (1.,1.,1.,0.,0.,0.,0.,0.,0.)
MODELS_MAX = 8
MAX_BYTES = 16384


@dataclass(frozen=True)
class Model:
    parent: tuple
    parent_gain: tuple
    step: tuple
    step_gain: tuple
    count: int
    inner: tuple
    repeat_cycles: int
    phase_add: float
    gain: float


@dataclass(frozen=True)
class PoseBank:
    duration: int
    clock: dict
    positions: tuple
    turns: tuple
    jump: tuple
    gain: float
    cycles: int
    models: tuple
    projection: tuple

    @property
    def rows(self):
        return 1+sum(model.count for model in self.models)


def _track(raw, minimum, maximum, title):
    if type(raw) is list and len(raw)>=3 and type(raw[-1]) is list and len(raw[-1])==2 and raw[-1]==raw[-2]:
        if all(type(item) is list and len(item)==2 for item in raw):
            kept = curve.read(raw[:-1],minimum,maximum,title)
            t0,x = kept.keys[-2]
            t1,y = kept.keys[-1]
            span,difference = curve.stage(t1-t0),curve.stage(y-x)
            tangent=curve.stage(curve.stage(span*difference)/span)
            if t1==1 and difference==tangent:
                return kept
    return curve.read(raw,minimum,maximum,title)


def _axes(raw, lower, upper, title):
    object_exact(raw, ("x","y","z"), title)
    return tuple(_track(raw[k],lower,upper,title+"."+k) for k in "xyz")


def _srt(raw, name):
    if type(raw) not in (list, tuple) or len(raw)!=9:
        raise ValueError(name+": expected nine SRT controls")
    return (*bounded_vector(raw[:3],3,.125,32,name+".scale"),
            *bounded_vector(raw[3:6],3,-16,16,name+".rotation"),
            *bounded_vector(raw[6:],3,-64,64,name+".translation"))


def read(raw, duration, projection=(.125,(.5,1.),(0.,0.))):
    object_exact(raw,("clock","position","rotation_turns","position_term","models"),"frame pose bank")
    clock_raw=raw["clock"]
    object_exact(clock_raw,("numerator","denominator","remainder","offset","span"),"frame pose clock")
    n=integer(clock_raw["numerator"],1,65535,"frame pose clock numerator")
    d=integer(clock_raw["denominator"],1,65535,"frame pose clock denominator")
    span=integer(clock_raw["span"],1,1<<24,"frame pose clock span")
    rem=integer(clock_raw["remainder"],0,d-1,"frame pose clock remainder")
    offset=integer(clock_raw["offset"],0,span,"frame pose clock offset")
    if math.gcd(n,d)!=1 or span&(span-1) or duration*n+rem>0xffffffff or offset+(duration*n+rem)//d>0xffffffff:
        raise ValueError("frame pose clock exceeds finite uint32 phase domain")
    clock=dict(numerator=n,denominator=d,remainder=rem,offset=offset,span=span)
    positions=_axes(raw["position"],-128,128,"camera.position")
    turns=_axes(raw["rotation_turns"],-16,16,"camera.rotation")
    jump=()
    gain,cycles=0.,0
    if raw["position_term"] is not None:
        term=raw["position_term"]
        object_exact(term,("axes","gain","cycles"),"camera repeated term")
        jump=_axes(term["axes"],-128,128,"camera.position_term")
        gain=curve.control(term["gain"],-4,4,"camera repeated gain")
        cycles=integer(term["cycles"],1,32,"camera repeated cycles")
        for a,b in zip(positions,jump,strict=True):
            bounds=[x+y*gain for x in a.bounds for y in b.bounds]
            if min(bounds)<-127 or max(bounds)>127:
                raise ValueError("camera repeated term exceeds pose hull")
    elif any(a.bounds[0]<-127 or a.bounds[1]>127 for a in positions):
        raise ValueError("camera position exceeds pose hull")
    if any(a.bounds[0]<-16 or a.bounds[1]>16 for a in turns):
        raise ValueError("camera rotation exceeds pose hull")
    if sum(len(row.keys) for row in (*positions,*turns,*jump))>curve.MAX_BANK_KEYS:
        raise ValueError("frame pose aggregate curve key capacity")
    models=[]
    if type(raw["models"]) is not list or not 1<=len(raw["models"])<=MODELS_MAX:
        raise ValueError("frame pose model group capacity")
    for row in raw["models"]:
        object_exact(row,("parent","parent_gain","step","step_gain","count","inner","translation_term"),"frame pose model")
        count=integer(row["count"],1,ROWS_MAX-1,"frame pose repeat count")
        parent,step,inner=(_srt(row[k],"frame pose "+k) for k in ("parent","step","inner"))
        pg,sg=(bounded_vector(row[k],3,-16,16,"frame pose "+k) for k in ("parent_gain","step_gain"))
        if any(abs(a+b)>16 for base,gain3 in ((parent,pg),(step,sg)) for a,b in zip(base[3:6],gain3,strict=True)):
            raise ValueError("frame pose rotation exceeds the inherited envelope")
        phase_add,gain_term,repeat_cycles=0.,0.,0
        term=row["translation_term"]
        if term is not None:
            object_exact(term,("cycles","phase_add","gain"),"model translation term")
            if not jump:
                raise ValueError("model translation requires the owned repeated XYZ tracks")
            repeat_cycles=integer(term["cycles"],1,32,"model repeat cycles")
            phase_add=curve.control(term["phase_add"],-16,16,"model phase offset")
            gain_term=curve.control(term["gain"],-4,4,"model translation gain")
            if gain_term==0:
                raise ValueError("active model translation must have nonzero gain")
        elif _words(inner)!=_words(IDENTITY_SRT):
            raise ValueError("inactive model translation carries an inner transform")
        model=Model(parent,pg,step,sg,count,inner,repeat_cycles,phase_add,gain_term)
        model_bound(model,jump,0.)
        _check_normal_support(model)
        models.append(model)
    near,zoom,center=projection
    checked_projection=(curve.control(near,.0625,16,"camera near"),bounded_vector(zoom,2,.125,16,"camera zoom"),
                        bounded_vector(center,2,-1,1,"camera center"))
    bank=PoseBank(duration,clock,positions,turns,jump,gain,cycles,tuple(models),checked_projection)
    if bank.rows>ROWS_MAX:
        raise ValueError("frame pose row capacity")
    return bank


def _check_normal_support(model):
    """Enclose every emitted linear transform before the cofactor normal path."""
    q=curve.stage
    reserve=2**-12

    def bounds(srt):
        # Includes the Euler envelope and rounding each scaled row.
        return q(min(srt[:3])*(1-reserve)),q(max(srt[:3])*(1+reserve))

    def then(a,b):
        lo,hi=q(a[0]*b[0]),q(a[1]*b[1])
        delta=q(reserve*hi)
        return q(lo-delta),q(hi+delta)

    stack,step,inner=map(bounds,(model.parent,model.step,model.inner))
    for i in range(model.count):
        # Translation is linear identity. The active inner belongs to this
        # emitted row only, never to the prefix accumulated for the next row.
        lo,hi=then(inner,stack) if model.repeat_cycles else stack
        if not (lo>=2**-16 and lo>=hi/16 and hi<=256):
            raise ValueError("frame pose normal conditioning exceeds safe support")
        if i+1<model.count:
            stack=then(step,stack)


def model_bound(model,jump,geometry_radius):
    """Conservative source-space radius with the existing Euler envelope."""
    safety=1+2**-12
    bound=safety*(max(model.inner[:3])*geometry_radius+math.hypot(*model.inner[6:]))
    if model.repeat_cycles:
        delta=[safety*max(abs(x*model.gain) for x in track.bounds) for track in jump]
        bound+=math.hypot(*delta)
    scale=max(model.step[:3])*safety
    step_move=math.hypot(*model.step[6:])*safety
    peak=bound
    for _ in range(model.count-1):
        bound=scale*bound+step_move
        peak=max(peak,bound)
    parent=max(model.parent[:3])*safety
    if (parent*peak+safety*math.hypot(*model.parent[6:])>128 or
            parent*max(1.,scale**(model.count-1))*max(model.inner[:3])*safety>128):
        raise ValueError("frame pose repeat envelope exceeds model bound")
    return parent*peak+safety*math.hypot(*model.parent[6:])


def _segments(track):
    keys=track.keys
    result=[]
    for i,((a,x),(b,y)) in enumerate(zip(keys,keys[1:])):
        span,difference=curve.stage(b-a),curve.stage(y-x)
        before=curve.stage(curve.stage(span*curve.stage(y-keys[i-1][1]))/curve.stage(b-keys[i-1][0])) if i else difference
        after=curve.stage(curve.stage(span*curve.stage(keys[i+2][1]-x))/curve.stage(keys[i+2][0]-a)) if i+2<len(keys) else difference
        result.append((a,b,x,difference,before,after))
    return result


def scalar(track, time):
    if time<=track.keys[0][0]:
        return track.keys[0][1]
    if time>=track.keys[-1][0]:
        return track.keys[-1][1]
    a,b,x,difference,d0,d1=next(row for row in _segments(track) if time<row[1])
    q=curve.stage
    t=q(q(time-a)/q(b-a))
    c=q(q(d0+d1)-q(2*difference))
    y=q(q(q(q(c*t)+q(3*difference))-q(2*d0))-d1)
    return q(q(q(q(y*t)+d0)*t)+x)


def _at(srt, gain, phase):
    turns = tuple(curve.stage(a+curve.stage(b*phase)) for a,b in zip(srt[3:6],gain,strict=True))
    return transform((*srt[:3],*turns,*srt[6:]))


def evaluate(bank,tick):
    q=bank.clock
    tick=min(integer(tick,0,0xffffffff,"frame pose tick"),bank.duration)
    phase=min(q["span"],q["offset"]+(tick*q["numerator"]+q["remainder"])//q["denominator"])
    p=curve.stage(phase/q["span"])
    eye = tuple(scalar(row,p) for row in bank.positions)
    if bank.jump:
        angle=curve.stage(bank.cycles*p)
        wrapped=curve.stage(angle-math.floor(angle))
        eye=tuple(curve.stage(x+curve.stage(bank.gain*scalar(row,wrapped))) for x,row in zip(eye,bank.jump,strict=True))
    yield _at((1.,1.,1.,*(scalar(row,p) for row in bank.turns),*eye),(0.,0.,0.),p)
    for model in bank.models:
        stack=_at(model.parent,model.parent_gain,p)
        step=_at(model.step,model.step_gain,p)
        if model.repeat_cycles:
            term=curve.stage(curve.stage(model.repeat_cycles*p)+model.phase_add)
            wrapped=curve.stage(term-math.floor(term))
            shift=tuple(curve.stage(model.gain*scalar(row,wrapped)) for row in bank.jump)
            translation=transform((*IDENTITY_SRT[:6],*shift))
            inner=transform(model.inner)
        for i in range(model.count):
            yield compose(inner,compose(translation,stack)) if model.repeat_cycles else stack
            if i+1<model.count:
                stack=compose(step,stack)


def _words(values):
    return struct.unpack("<"+"I"*len(values),struct.pack("<"+"f"*len(values),*values))


def _floats(words):
    return struct.unpack("<"+"f"*len(words),struct.pack("<"+"I"*len(words),*words))


def payload(bank,owner,result):
    integer(owner,1,0xffffffff,"pose owner")
    integer(result,1,0xffffffff,"pose result")
    lenses=tuple(row.keys for row in (*bank.positions,*bank.turns,*bank.jump))
    data=HEADER.pack(MAGIC,VERSION,owner,result,bank.duration,*bank.clock.values(),bank.cycles,
                     _words((bank.gain,))[0],len(lenses),len(bank.models),bank.rows,0,0,
                     *_words((bank.projection[0],*bank.projection[1],*bank.projection[2])))
    for keys in lenses:
        words = _words(tuple(x for item in keys for x in item))
        data+=struct.pack("<"+"I"*(1+len(words)),len(keys),*words)
    for model in bank.models:
        data+=MODEL.pack(model.count,*_words((*model.parent,*model.parent_gain,*model.step,*model.step_gain,*model.inner)),
                         model.repeat_cycles,*_words((model.phase_add,model.gain)))
    return data


def decode(raw):
    if not HEADER.size<=len(raw)<=MAX_BYTES:
        raise ValueError("frame pose serialized extent")
    fields=HEADER.unpack_from(raw)
    magic,version,owner,result,duration=fields[:5]
    cycles,gain,n,models,rows,z0,z1=fields[10:17]
    near,*projection=_floats(fields[17:22])
    if ((magic,version)!=(MAGIC,VERSION) or not owner or not result or owner==result or not duration
            or n not in (6,9) or bool(cycles)!=(n==9) or not 1<=models<=MODELS_MAX or z0 or z1):
        raise ValueError("frame pose header")
    at=HEADER.size
    axes=[]
    for _ in range(n):
        if at+4>len(raw):
            raise ValueError("frame pose truncated scalar track")
        count,=struct.unpack_from("<I",raw,at)
        if not 2<=count<=curve.MAX_KEYS or at+4+8*count>len(raw):
            raise ValueError("frame pose scalar extent")
        axes.append([list(struct.unpack_from("<2f",raw,at+4+8*i)) for i in range(count)])
        at+=4+8*count
    if at+models*MODEL.size!=len(raw):
        raise ValueError("frame pose model extent")
    model_rows=[]
    for i in range(models):
        count,*words,repeats,shift,strength=MODEL.unpack_from(raw,at+i*MODEL.size)
        values=_floats(words)
        if not repeats and (shift or strength):
            raise ValueError("inactive model translation carries phase controls")
        term = dict(cycles=repeats,phase_add=_floats((shift,))[0],gain=_floats((strength,))[0]) if repeats else None
        model_rows.append(dict(count=count,parent=values[:9],parent_gain=values[9:12],
                               step=values[12:21],step_gain=values[21:24],inner=values[24:33],
                               translation_term=term))
    clock=dict(zip(("numerator","denominator","remainder","offset","span"),fields[5:10],strict=True))
    bank=read(dict(clock=clock,position=dict(zip("xyz",axes[:3],strict=True)),
                   rotation_turns=dict(zip("xyz",axes[3:6],strict=True)),models=model_rows,
                   position_term=dict(axes=dict(zip("xyz",axes[6:],strict=True)),gain=_floats((gain,))[0],
                                      cycles=cycles) if n==9 else None),duration,(near,projection[:2],projection[2:]))
    if bank.rows!=rows or payload(bank,owner,result)!=raw:
        raise ValueError("frame pose noncanonical byte fields")
    return owner,result,bank


def relocate(raw,resource_ids):
    owner,result,bank=decode(raw)
    return payload(bank,resource_ids[owner],resource_ids[result])


def _curve_hlsl(name, track):
    from nw06_raster_shaders import f

    keys=track.keys
    rows=",".join("float3("+",".join(f(a) for a in (s[2],s[3],s[4]))+")" for s in _segments(track))
    end=",".join(f(s[5]) for s in _segments(track))
    times=",".join(f(a) for a,_ in keys)
    return f"""
static const float {name}T[{len(keys)}]={{{times}}};
static const float3 {name}P[{len(keys)-1}]={{{rows}}};
static const float {name}D[{len(keys)-1}]={{{end}}};
precise float {name}(float p){{
    if(p<={f(keys[0][0])})return {f(keys[0][1])};
    if(p>={f(keys[-1][0])})return {f(keys[-1][1])};
    uint i=0u;
    [loop]for(uint k=1u;k<{len(keys)-1}u;++k)if(p>={name}T[k])i=k;
    precise float a=RetainedScalarFTZ(p-{name}T[i]),b=RetainedScalarFTZ({name}T[i+1u]-{name}T[i]);
    precise float u=RetainedScalarFTZ(a/b);
    precise float3 q={name}P[i];precise float e={name}D[i];
    precise float c=RetainedScalarFTZ(RetainedScalarFTZ(q.z+e)-RetainedScalarFTZ(2.0*q.y));
    precise float p0=RetainedScalarFTZ(RetainedScalarFTZ(c*u)+RetainedScalarFTZ(3.0*q.y));
    precise float p1=RetainedScalarFTZ(RetainedScalarFTZ(p0-RetainedScalarFTZ(2.0*q.z))-e);
    precise float p2=RetainedScalarFTZ(RetainedScalarFTZ(p1*u)+q.z);
    return RetainedScalarFTZ(RetainedScalarFTZ(p2*u)+q.x);
}}
"""


def shader(bank):
    from nw06_raster_shaders import f, v
    from nw06_retained_shaders import TIME
    from nw06_retained_surface_shaders import _BOUNDED_EULER

    lines=[]
    for name,tracks in (("Position",bank.positions),("Rotation",bank.turns),("Jump",bank.jump)):
        lines.extend(_curve_hlsl(name+axis,track) for axis,track in zip("XYZ",tracks))
    add=""
    if bank.jump:
        add=f"""
    precise float scaled=RetainedScalarFTZ(p*{f(bank.cycles)});
    precise float wrapped=RetainedScalarFTZ(scaled-floor(scaled));
    precise float3 delta=Q3(float3(JumpX(wrapped),JumpY(wrapped),JumpZ(wrapped))*{f(bank.gain)});
    eye=Q3(eye+delta);
"""
    model_source=[]
    start=1
    for model in bank.models:
        preamble=""
        output="stack"
        if model.repeat_cycles:
            preamble=f"""
        precise float angle=RetainedScalarFTZ(p*{f(model.repeat_cycles)});
        precise float shifted=RetainedScalarFTZ(angle+{f(model.phase_add)});
        precise float wrapped=RetainedScalarFTZ(shifted-floor(shifted));
        precise float3 jump=Q3(float3(JumpX(wrapped),JumpY(wrapped),JumpZ(wrapped))*{f(model.gain)});
        PoseMatrix translation=MakePose(float3(1,1,1),float3(0,0,0),jump);
        PoseMatrix inner=MakePose({v(model.inner[:3])},{v(model.inner[3:6])},{v(model.inner[6:])});"""
            output="Then(inner,Then(translation,stack))"
        model_source.append(f"""{{
        PoseMatrix stack=MakePose({v(model.parent[:3])},Q3({v(model.parent[3:6])}+Q3(p*{v(model.parent_gain)})),{v(model.parent[6:])});
        PoseMatrix step=MakePose({v(model.step[:3])},Q3({v(model.step[3:6])}+Q3(p*{v(model.step_gain)})),{v(model.step[6:])});{preamble}
        [loop]for(uint i=0u;i<{model.count}u;++i){{
            StorePose({start}u+i,{output});
            if(i+1u<{model.count}u)stack=Then(step,stack);
        }}
    }}""")
        start+=model.count
    c=bank.clock
    return TIME+_BOUNDED_EULER+curve.FTZ_HLSL+"""
RWByteAddressBuffer Pose:register(u0);
Buffer<uint> PoseRecipe:register(t0);
float3 Q3(float3 x){return float3(RetainedScalarFTZ(x.x),RetainedScalarFTZ(x.y),RetainedScalarFTZ(x.z));}
struct PoseMatrix{float3x3 rows;float3 move;};
PoseMatrix MakePose(float3 scale,float3 turns,float3 move){
    PoseMatrix result;
    float3x3 r=all(abs(turns)<1e-6)?float3x3(1,0,0,0,1,0,0,0,1):Euler(turns);
    precise float3 a=Q3(r[0]*scale.x),b=Q3(r[1]*scale.y),c=Q3(r[2]*scale.z);
    result.rows=float3x3(a,b,c);result.move=move;return result;
}
precise float3 Linear(float3 x,float3x3 r){
    precise float3 a=Q3(x.x*r[0]),b=Q3(x.y*r[1]),c=Q3(x.z*r[2]);
    precise float3 ab=Q3(a+b);return Q3(ab+c);
}
PoseMatrix Then(PoseMatrix first,PoseMatrix second){
    PoseMatrix result;result.rows=float3x3(Linear(first.rows[0],second.rows),Linear(first.rows[1],second.rows),Linear(first.rows[2],second.rows));
    precise float3 p=Linear(first.move,second.rows);result.move=Q3(p+second.move);return result;
}
void StorePose(uint i,PoseMatrix p){
    uint b=i*64u;Pose.Store4(b,asuint(float4(p.rows[0],0)));
    Pose.Store4(b+16u,asuint(float4(p.rows[1],0)));Pose.Store4(b+32u,asuint(float4(p.rows[2],0)));
    Pose.Store4(b+48u,asuint(float4(p.move,1)));
}
"""+''.join(lines)+f"""
[numthreads(1,1,1)]
void {ENTRY}(uint3 thread:SV_DispatchThreadID){{
    uint tick=min(Tick,PoseRecipe[4u]);
    uint q=min({c['span']}u,{c['offset']}u+(tick*{c['numerator']}u+{c['remainder']}u)/{c['denominator']}u);
    precise float p=float(q)/float({c['span']}u);
    precise float3 eye=float3(PositionX(p),PositionY(p),PositionZ(p));{add}
    StorePose(0u,MakePose(float3(1,1,1),float3(RotationX(p),RotationY(p),RotationZ(p)),eye));
    {''.join(model_source)}
}}
"""
