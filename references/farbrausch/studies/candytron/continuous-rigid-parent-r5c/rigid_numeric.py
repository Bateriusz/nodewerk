"""Private exact source-clock and rounded-rigid numeric model, not native trig."""
from dataclasses import dataclass
from fractions import Fraction as F
from pathlib import Path
import math
import struct
import sys

HERE=Path(__file__).resolve().parent
ROOT=next(p for p in HERE.parents if (p/"tools/nw06_source_tcb.py").is_file())
sys.path[:0]=[str(ROOT/"tools"),str(HERE.parent/"continuous-guard-r1")]
from guarded_curve import read_private as guard_read
from nw06_exact_float import normal_value,round_ratio

Q=65536
U=F(1,2**24)
TINY=F(1,2**126)
PI_LO=F("3.14159265358979323846264338327950288419716939937510")
PI_HI=PI_LO+F(1,10**50)


def require(ok,msg):
    if not ok:raise ValueError("private rigid: "+msg)


def verify_pi():
    # Machin identity and alternating rational arctan series independently
    # enclose pi in the declared decimal interval.
    def atan_bounds(x,count):
        total=sum((-1)**i*x**(2*i+1)/F(2*i+1) for i in range(count))
        next_term=(-1)**count*x**(2*count+1)/F(2*count+1)
        return min(total,total+next_term),max(total,total+next_term)
    a,b=atan_bounds(F(1,5),40);c,d=atan_bounds(F(1,239),14)
    require(PI_LO<=16*a-4*d<=16*b-4*c<=PI_HI,"certified pi interval")


verify_pi()


def integer(x,a,b):
    require(type(x) is int and a<=x<=b,"integer domain")
    return x


def vec(x):
    require(type(x) is list and len(x)==3,"vector")
    return tuple(integer(v,-64*Q,64*Q) for v in x)


@dataclass(frozen=True)
class Segment:
    begin:int
    end:int
    axes:tuple


@dataclass(frozen=True)
class Curve:
    base:tuple
    keys:tuple
    segments:tuple
    bounds:tuple


def read_curve(raw,bound,*,guard=False):
    fields={"version","tension_q16","continuity_q16","base_q16","keys"}
    require(type(raw) is dict and set(raw)==(fields|{"tangent_guard"} if guard else fields),"closed source curve")
    if guard:
        g=guard_read(raw);base=g.base_q16;keys=g.keys
        segments=tuple(Segment(s.begin,s.end,s.axes) for s in g.segments)
    else:
        integer(raw["version"],1,1)
        tension=F(integer(raw["tension_q16"],-4*Q,Q),Q)
        cont=F(integer(raw["continuity_q16"],-Q,Q),Q)
        base=vec(raw["base_q16"])
        require(type(raw["keys"]) is list and 1<=len(raw["keys"])<=8,"key count")
        keys=[]
        for row in raw["keys"]:
            require(type(row) is list and len(row)==2,"key")
            phase=integer(row[0],0,Q)
            require(not keys or phase>keys[-1][0],"strict keys")
            keys.append((phase,vec(row[1])))
        keys=tuple(keys);segments=[]
        for j,((begin,left),(end,right)) in enumerate(zip(keys,keys[1:])):
            before=keys[j-1] if j else (2*begin-end,right)
            after=keys[j+2] if j+2<len(keys) else (2*end-begin,left)
            A=(1-tension)*(1-cont)/2;B=(1-tension)*(1+cont)/2
            a1=-A if not j else A;b2=-A if j+2==len(keys) else A
            span=end-begin;axes=[]
            for axis in range(3):
                p0,p1,p2,p3=(F(p[axis],Q) for p in (before[1],left,right,after[1]))
                if tension==cont==0:
                    m1=p2-p1 if not j else F(span,end-before[0])*(p2-p0)
                    m2=p2-p1 if j+2==len(keys) else F(span,after[0]-begin)*(p3-p1)
                else:
                    m1=(a1*(p1-p0)+B*(p2-p1))*F(2*span,end-before[0])
                    m2=(B*(p2-p1)+b2*(p3-p2))*F(2*span,after[0]-begin)
                exact=(p1,m1,3*(p2-p1)-2*m1-m2,m1+m2-2*(p2-p1))
                require(all(abs(x)<=1024 for x in exact),"coefficient domain")
                axes.append(tuple(normal_value(x) for x in exact))
            segments.append(Segment(begin,end,tuple(axes)))
        segments=tuple(segments)
    bounds=[[F(min(p[i] for _,p in keys)+base[i],Q),F(max(p[i] for _,p in keys)+base[i],Q)] for i in range(3)]
    for seg in segments:
        for i,row in enumerate(seg.axes):
            a,b,c,d=map(F,row);h=(a,a+b/3,a+(2*b+c)/3,a+b+c+d)
            margin=(1+sum(abs(x) for x in map(F,row)))*F(1,2**19)+F(1,2*Q)
            shift=F(base[i],Q)
            bounds[i][0]=min(bounds[i][0],min(h)+shift-margin)
            bounds[i][1]=max(bounds[i][1],max(h)+shift+margin)
    require(all(-bound<=a<=b<=bound for a,b in bounds),"active curve domain")
    return Curve(base,keys,segments,tuple(tuple(x) for x in bounds))


def evaluate(c,phase):
    require(type(c) is Curve,"private curve")
    integer(phase,0,Q)
    if phase<=c.keys[0][0]:p=c.keys[0][1]
    elif phase>=c.keys[-1][0]:p=c.keys[-1][1]
    else:p=next((x for t,x in c.keys if t==phase),None)
    if p is not None:return tuple(a+b for a,b in zip(c.base,p))
    s=next(x for x in c.segments if x.begin<phase<x.end)
    t=F(normal_value(F(phase-s.begin,s.end-s.begin)))
    rows=[]
    for coefficients,b in zip(s.axes,c.base):
        z=F(coefficients[-1])
        for a in reversed(coefficients[:-1]):
            z=F(normal_value(z*t));z=F(normal_value(z+F(a)))
        rows.append(round_ratio(z.numerator*Q,z.denominator)+b)
    return tuple(rows)


def f32(x):
    """Private RNE ratio model for bounded exact Taylor fractions (large rationals)."""
    x=F(x)
    require(max(x.numerator.bit_length(),x.denominator.bit_length())<=8192,"Taylor rational bound")
    if not x:return 0.
    sign=-1 if x<0 else 1;x=abs(x);n,d=x.numerator,x.denominator
    e=n.bit_length()-d.bit_length()
    if (n<d<<e) if e>=0 else (n<<-e<d):e-=1
    e=max(-126,e);shift=23-e
    a,b=(n<<shift,d) if shift>=0 else (n,d<<-shift)
    q,r=divmod(a,b)
    if 2*r>b or 2*r==b and q&1:q+=1
    if q==1<<24:q>>=1;e+=1
    require(e<=127,"nonfinite arithmetic")
    if q<1<<23:return 0. # explicit FTZ model, includes below-min-normal
    word=(0x80000000 if sign<0 else 0)|((e+127)<<23)|(q&0x7fffff)
    return struct.unpack("<f",struct.pack("<I",word))[0]


def taylor(x,cosine):
    # For 0<=x<=.8 terms alternate and decrease; 13 terms plus next term
    # give closed exact-rational error interval, independent of host libm.
    require(0<=x<=F(4,5),"trig reduced argument")
    term=F(1) if cosine else x;total=term
    k0=0 if cosine else 1
    for i in range(1,13):
        k=k0+2*i
        term=-term*x*x/F(k*(k-1));total+=term
    k=k0+26;next_term=-term*x*x/F(k*(k-1))
    return min(total,total+next_term),max(total,total+next_term)


def trig_bounds(a):
    x=F(a)
    k=math.floor(float(x)/(math.pi/2)+.5)
    shifts=(F(k,2)*PI_LO,F(k,2)*PI_HI)
    lo,hi=x-max(shifts),x-min(shifts)
    require(max(abs(lo),abs(hi))<=F(4,5),"range reduction refused")
    def sin_bound(y):
        if y>=0:return taylor(y,False)
        a,b=taylor(-y,False);return -b,-a
    sin_lo=sin_bound(lo)[0];sin_hi=sin_bound(hi)[1]
    min_abs=F(0) if lo<=0<=hi else min(abs(lo),abs(hi))
    max_abs=max(abs(lo),abs(hi))
    cos_lo=taylor(max_abs,True)[0];cos_hi=taylor(min_abs,True)[1]
    sin=(sin_lo,sin_hi);cos=(cos_lo,cos_hi)
    neg=lambda v:(-v[1],-v[0])
    return ((sin,cos),(cos,neg(sin)),(neg(sin),neg(cos)),(neg(cos),sin))[k%4]


def sincos(a):
    sin,cos=trig_bounds(a)
    def unique(box):
        lower,upper=map(f32,box)
        require(lower==upper,"ambiguous correctly rounded trig")
        return lower
    return unique(sin),unique(cos)


def matrix(q16):
    require(len(q16)==3 and all(type(x) is int and -32*Q<=x<=32*Q for x in q16),"Euler turn range")
    tau=f32(2*PI_LO)
    require(tau==f32(2*PI_HI),"unique rounded turn constant")
    s,c=zip(*(sincos(f32(F(x,Q)*F(tau))) for x in q16))
    sx,sy,sz=s;cx,cy,cz=c
    mul=lambda x,y:f32(F(x)*F(y))
    add=lambda x,y:f32(F(x)+F(y))
    triple=lambda a,b,c:mul(mul(a,b),c)
    return ((mul(cy,cz),mul(cy,sz),-sy),
            (add(-mul(cx,sz),triple(sx,sy,cz)),add(mul(cx,cz),triple(sx,sy,sz)),mul(sx,cy)),
            (add(mul(sx,sz),triple(cx,sy,cz)),add(-mul(sx,cz),triple(cx,sy,sz)),mul(cx,cy)))


def transform(p,m,t=(0.,0.,0.)):
    out=[]
    for j in range(3):
        q=tuple(f32(F(p[i])*F(m[i][j])) for i in range(3))
        v=f32(F(f32(F(q[0])+F(q[1])))+F(q[2]))
        out.append(f32(F(v)+F(t[j])))
    return tuple(out)


def direction(base_plus_offset,parent):
    return transform(matrix(base_plus_offset)[2],parent)


def reflected_quarter(p):
    require(len(p)==3,"point lanes")
    return tuple(f32(F(v)*F(sign,4)) for v,sign in zip(p,(-1,1,1)))


def point_toward(world_position,local_lamp,parent,translation,source_range):
    require(0<source_range<=256,"source range")
    world_lamp=transform(local_lamp,parent,translation)
    l,p=reflected_quarter(world_lamp),reflected_quarter(world_position)
    return tuple(f32(F(a)-F(b)) for a,b in zip(l,p)),f32(F(source_range)/4)


def direction_toward(base_plus_offset,parent):
    d=direction(base_plus_offset,parent)
    return tuple(-sign*x for sign,x in zip((-1,1,1),d))


def model_matrix_error():
    def product(x,y):
        m,e=x;n,f=y;return (m*n,m*f+n*e+e*f+U*(m+e)*(n+f)+TINY)
    def summation(x,y):
        m,e=x;n,f=y;return (m+n,e+f+U*(m+n+e+f)+TINY)
    trig=(F(1),U+TINY);p2=product(trig,trig);p3=product(p2,trig)
    entry=max(p2[1],summation(p2,p3)[1])
    return 3*entry


ER=model_matrix_error()


def suffix_error(radius,prefix_error,shift):
    # Exact rational upper. sqrt(3) conservatively bounded by exact 1.733.
    r,e,t=map(F,(radius,prefix_error,shift));rr=r+e;rn=1+ER
    gamma=5*U/(1-5*U)
    dot=gamma*F(1733,1000)*rn*rr
    shift_round=U*(rn*rr+dot+t)
    return e+rr*ER+dot+shift_round+F(1,10**36)


def pair_lower(distance,point_radius,prefix_error,lamp_radius,shift):
    eg=suffix_error(point_radius,prefix_error,shift);el=suffix_error(lamp_radius,0,shift)
    lo=F(distance)-eg-el
    subtract=U*(F(point_radius)+F(shift)+eg+F(lamp_radius)+F(shift)+el)/4+F(1,10**36)
    return lo,lo/4-subtract,eg,el


def squared_lower(length):
    length=F(length)
    require(length>0,"nonpositive rounded length")
    return (1-U)**5*length*length-8*TINY


def require_direction(length):
    lo=squared_lower(length)
    require(lo>F(1,2**36),"FiniteUnit threshold")
    return lo


def direction_certificate():
    e0=suffix_error(1,0,0);e1=suffix_error(1,e0,0)
    lo=require_direction(1-e1)
    return e1,lo
