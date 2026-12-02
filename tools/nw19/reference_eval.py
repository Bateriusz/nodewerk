"""Small, non-runtime semantic witness for the pinned NW-19 reference.

We interpret only the arithmetic subset needed for the observed field and
camera writers, not Werkkzeug scripts in general. No host eval, plug-ins,
layout generation, parser side-effects, original bytecode or runtime code.
Input fields have the original stored binary32 values; expressions below
describe real-number semantics, not an instruction-for-instruction D3D9 model.
"""
from __future__ import annotations

import ast
import math
import operator
import re


class MissingInput(ValueError):
    """A known external reference input has intentionally not been modeled."""


def _expease(t, ratio):
    if t<=0.:return 0.
    if t>=1.:return 1.
    def phase(x):
        if x<1.:
            return x+math.expm1(-x)
        start=math.exp(-1.)
        return start-(1.-start)*math.expm1(1.-x)
    return phase(t*ratio)/phase(ratio)


def _smoothstep(t):
    t=min(1.,max(0.,t))
    return t*t*(3.-2.*t)


FUNCTIONS={
    "sin":(1,math.sin), "cos":(1,math.cos),
    "sin1":(1,lambda t:math.sin(math.tau*t)), "cos1":(1,lambda t:math.cos(math.tau*t)),
    "min":(2,min), "max":(2,max), "clamp":(3,lambda x,a,b:min(max(x,a),b)),
    "smoothstep":(1,_smoothstep), "expease":(2,_expease),
}
ARITHMETIC={ast.Add:operator.add,ast.Sub:operator.sub,ast.Mult:operator.mul,ast.Div:operator.truediv}
LINES=re.compile(r"/\*.*?\*/|//[^\n]*|\#[^\n]*",re.S)
ASSIGN=re.compile(r"([a-z][a-z0-9_]*)(?:\.([xyzw]))?\s*(?::\s*(float))?\s*(?:=\s*(.+))?\Z",re.S)


def _parts(a,b,operation):
    if isinstance(a,tuple) or isinstance(b,tuple):
        n=len(a) if isinstance(a,tuple) else len(b)
        aa=a if isinstance(a,tuple) else (a,)*n
        bb=b if isinstance(b,tuple) else (b,)*n
        return tuple(operation(x,y) for x,y in zip(aa,bb,strict=True))
    return operation(a,b)


def _component(value,part):
    if not isinstance(value,tuple) or part not in ("x","y","z","w"):
        raise ValueError("invalid vector component")
    index="xyzw".index(part)
    if index>=len(value):
        raise ValueError("vector component outside the declared span")
    result=value[index]
    if isinstance(result,MissingInput):
        raise result
    return result


def _bounded_expression(tree,names,external,depth=0):
    if depth>20:
        raise ValueError("reference expression too deep")
    visit=lambda node:_bounded_expression(node,names,external,depth+1)
    if isinstance(tree,ast.Constant) and type(tree.value) in (float,int):
        return float(tree.value)
    if isinstance(tree,ast.Name):
        if tree.id not in names:
            raise ValueError(f"unbound reference name {tree.id}")
        value=names[tree.id]
        if isinstance(value,MissingInput):
            raise value
        return value
    if isinstance(tree,ast.Attribute):
        return _component(visit(tree.value),tree.attr)
    if isinstance(tree,ast.List) and 2<=len(tree.elts)<=4:
        values=tuple(visit(elem) for elem in tree.elts)
        if any(isinstance(v,tuple) for v in values):
            raise ValueError("nested reference vector")
        return values
    if isinstance(tree,ast.BinOp) and (op:=ARITHMETIC.get(type(tree.op))):
        return _parts(visit(tree.left),visit(tree.right),op)
    if isinstance(tree,ast.UnaryOp) and isinstance(tree.op,(ast.UAdd,ast.USub)):
        return _parts(visit(tree.operand),-1. if isinstance(tree.op,ast.USub) else 1.,operator.mul)
    if isinstance(tree,ast.Call) and isinstance(tree.func,ast.Name) and not tree.keywords:
        name=tree.func.id
        if name in external and len(tree.args)==1:
            if external[name] is None:raise MissingInput(name)
            return tuple(external[name](visit(tree.args[0])))
        if name in FUNCTIONS:
            n,fn=FUNCTIONS[name]
            args=tuple(visit(x) for x in tree.args)
            if len(args)==n and all(not isinstance(x,tuple) for x in args):
                return fn(*args)
        raise ValueError(f"unadmitted reference call {name}")
    if isinstance(tree,ast.Subscript) and isinstance(tree.slice,ast.Constant) and type(tree.slice.value) is int:
        values=visit(tree.value)
        if isinstance(values,tuple) and 0<=tree.slice.value<len(values):
            return values[tree.slice.value]
    raise ValueError(f"unadmitted reference expression {type(tree).__name__}")


def evaluate_script(script, stored, time, external=None):
    """Apply active statements in order to a fresh copy of the base fields.

    Missing known external values affect their own lanes and are recorded;
    other independent assignments still execute. Unrecognized syntax, keys
    and calls fail instead of being quietly treated like comments/defaults.
    """
    if len(script)>16384 or not math.isfinite(time):
        raise ValueError("unadmitted reference script length or time")
    script=LINES.sub("",script).strip().lower()
    statements=[s.strip() for s in script.split(";")]
    if len(statements)>128 or (script and statements[-1]):
        raise ValueError("unadmitted reference statement count or terminator")
    names={k.lower():tuple(v) if isinstance(v,(tuple,list)) else v for k,v in stored.items()}
    protected={"pi":math.pi,"pi2":math.tau,"time":time}
    names.update(protected)
    writes=[]
    reserved=set(protected)|set(FUNCTIONS)|set(external or {})
    for row in statements:
        if not row:
            continue
        if not (match:=ASSIGN.fullmatch(row)):
            raise ValueError("unadmitted reference assignment")
        name,component,declaration,expression=match.groups()
        if name in reserved or (declaration and (component or name in names)) or (not declaration and name not in names):
            raise ValueError(f"invalid reference write {name}")
        if declaration:
            names[name]=0.
        if expression is None:
            if not declaration:raise ValueError("assignment without expression")
            continue
        try:
            value=_bounded_expression(ast.parse(expression.strip(),mode="eval").body,names,external or {})
        except MissingInput as exc:
            value=exc
        if component:
            vector=names[name]
            index="xyzw".index(component)
            if not isinstance(vector,tuple) or index>=len(vector) or isinstance(value,tuple):
                raise ValueError("invalid vector component assignment")
            items=list(vector);items[index]=value;value=tuple(items)
        elif isinstance(names[name],tuple):
            n=len(names[name])
            if not isinstance(value,tuple):
                value=(value,)*n
            elif len(value)!=n:
                raise ValueError("vector assignment size changed")
        elif isinstance(value,tuple):
            raise ValueError("scalar assignment cannot become vector")
        for x in value if isinstance(value,tuple) else (value,):
            if not isinstance(x,MissingInput) and not math.isfinite(x):
                raise ValueError("nonfinite reference expression result")
        names[name]=value
        if name in stored:writes.append(name+("."+component if component else ""))
    effective={};missing={}
    for name in stored:
        value=names[name]
        if isinstance(value,MissingInput):
            missing[name]=str(value)
        elif isinstance(value,tuple) and any(isinstance(v,MissingInput) for v in value):
            missing[name]=[str(v) if isinstance(v,MissingInput) else None for v in value]
        else:
            effective[name]=value
    return {"effective":effective,"writes":writes,"unresolved":missing}


def child_time(clip,beat):
    """Return no child-time outside the original half-open visual gate."""
    a,n=clip["start_beat"],clip["duration_beats"]
    if not clip["enabled"] or not a<=beat<a+n:
        return None
    if clip["flags"]!=1:
        raise ValueError("unadmitted reference clip time mapping")
    t0,t1=clip["child_start"],clip["child_end"]
    return t0+float((beat-a)/n)*(t1-t0)


def remap_field(value,flags):
    mode=flags&3
    if mode==1:
        value=math.sin(math.tau*value)
    elif mode==2:
        value=value-math.floor(value)
    elif mode==3:
        value=max(0.,math.sin(math.tau*value))
    return 1.-value if flags&32 else value


def coverage_tint(value,coverage,color_band,flags):
    covered=coverage[0]<=value<=coverage[1]
    tint=color_band[0]<value<color_band[1]
    return covered, not tint if flags&16 else tint


def evaluate_field(field,point,texture_scalar=None):
    """Reference scalar/coverage witness, without inventing singular clipping."""
    if len(point)!=3 or not all(map(math.isfinite,point)):
        raise ValueError("invalid reference sample point")
    total=0.
    for source in field["sources"]:
        distance=math.dist(source["center"],point)
        if not distance:
            # Even 0/0 is undefined; do not silently add an engine core.
            raise MissingInput("source singularity")
        total+=source["strength"]/distance
    flags=field["flags"]
    if flags&8:
        if total==0.:raise MissingInput("reciprocal singularity")
        total=1./total
    total=total*field["amplitude"]+field["bias"]
    if field["sampler"] is not None:
        if field["texture_amplitude"] is None:
            raise MissingInput("texture amplitude")
        if texture_scalar is None or not math.isfinite(texture_scalar):
            raise MissingInput("texture sample")
        total+=texture_scalar*field["texture_amplitude"]
    value=remap_field(total,flags)
    return (value,*coverage_tint(value,field["coverage_window"],field["tint_window"],flags))


def _unit(a):
    d=math.hypot(*a)
    if d<=0.:raise MissingInput("degenerate camera direction")
    return tuple(x/d for x in a)


def _cross(a,b):
    return tuple(a[j]*b[k]-a[k]*b[j] for j,k in ((1,2),(2,0),(0,1)))


def _rotate_basis(v,angles):
    x,y,z=v
    a,b,c=(math.tau*t for t in angles)
    y,z=y*math.cos(a)-z*math.sin(a),y*math.sin(a)+z*math.cos(a)
    x,z=x*math.cos(b)+z*math.sin(b),-x*math.sin(b)+z*math.cos(b)
    x,y=x*math.cos(c)-y*math.sin(c),x*math.sin(c)+y*math.cos(c)
    return x,y,z


def camera_pose(mode,parameters,aspect=16/9):
    """Perspective positioned view of observed fixed, Euler and target modes."""
    if mode not in (0,1,2):
        raise MissingInput("shot-scoped camera spline")
    if parameters["zoom"]<=0. or aspect<=0.:
        raise MissingInput("degenerate camera projection")
    eye=parameters["position"]
    if mode==0:
        forward=_unit(tuple(x-y for x,y in zip(parameters["target"],eye,strict=True)))
        right=_unit(_cross((0.,1.,0.),forward))
        up=_cross(forward,right)
    else:
        right,up,forward=(_rotate_basis(b,parameters["rot"]) for b in ((1.,0.,0.),(0.,1.,0.),(0.,0.,1.)))
        if mode==2:
            eye=tuple(a-b*parameters["distance"] for a,b in zip(parameters["target"],forward,strict=True))
    tilt=math.tau*parameters["tilt"]
    cos,sin=math.cos(tilt),math.sin(tilt)
    a=tuple(x*cos+y*sin for x,y in zip(right,up,strict=True))
    b=tuple(y*cos-x*sin for x,y in zip(right,up,strict=True))
    zoom=parameters["zoom"]
    zx,zy=(zoom/aspect,zoom) if aspect>=1 else (zoom,zoom*aspect)
    return {"eye":eye,"forward":forward,"right":a,"up":b,"aspect":aspect,
            "zoom_xy":(zx,zy),"fov_y_degrees":math.degrees(2*math.atan(1./zy)),
            "near_far":(parameters["near"],parameters["far"])}

def radial_fog_gain(distance, parameters):
    """One enabled source radial fog, before post and with no ground fog."""
    if not math.isfinite(distance) or distance<0:
        raise ValueError("unadmitted reference fog distance")
    span=max(.001,parameters["fog_span"])
    f=min(1.,max(0.,(distance-parameters["fog_near"])/span))
    return min(1.,(2*f-f*f)*parameters["fog_density"])


def panel_intersections(families, origin, direction, near, far):
    """Geometric intersections of bounded axis panels, before cull/shading.

    The normalized-ray distances use an inclusive near/exclusive far gate.
    Parallel and coplanar rays do not have a unique panel crossing; reject the
    coplanar case explicitly rather than quietly inventing a first hit.
    """
    if not (len(origin)==len(direction)==3 and all(map(math.isfinite,(*origin,*direction,near,far)))
            and 0.<=near<far and math.hypot(*direction)>0.):
        raise ValueError("unadmitted panel ray")
    ray=_unit(direction)
    events=[]
    for family in families:
        axis=family["axis"]
        other=tuple(i for i in range(3) if i!=axis)
        for center in family["centers"]:
            if ray[axis]==0.:
                if origin[axis]==center:
                    raise MissingInput("coplanar carrier ray")
                continue
            t=(center-origin[axis])/ray[axis]
            if not near<=t<far:
                continue
            p=tuple(o+t*d for o,d in zip(origin,ray,strict=True))
            if all(abs(p[i])<=h for i,h in zip(other,family["half_spans"],strict=True)):
                events.append((t,axis,center,p,family["id"]))
    return sorted(events)
