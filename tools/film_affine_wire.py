"""Bound the affine operators used by NFS1 frameAt, without expanding the clock."""
from dataclasses import dataclass
import math

from film_wire_numeric import (
    FLOAT32_MAX, FLOAT32_NORMAL_MIN, _SAFE_DOT_MAX, MAX_LINEAR_NORM,
    fp32, shader_alpha_bounds, shader_lerp_values,
)

_NONE = 0xffffffff
_U = 2.0**-24
_COMPONENT_MIN = (1.+8*_U) / MAX_LINEAR_NORM
_RAY_MIN = math.sqrt(3.) * _COMPONENT_MIN
_RAY_MAX = math.sqrt(_SAFE_DOT_MAX)


def _norm(m):
    return math.sqrt(max(sum(map(abs,r)) for r in m)
                     * max(sum(map(abs,c)) for c in zip(*m)))


def _matrix_bounds(m):
    # All coefficients are stored binary32. Use a downward-padded determinant
    # and an upward-padded adjugate norm so cancellation is never proof of rank.
    (a,b,c),(d,e,f),(g,h,i)=m
    def cof(x,y,z,w):
        ab,cd=x*y,z*w
        return abs(ab-cd)+8*2.0**-53*(abs(ab)+abs(cd))
    adj=((cof(e,i,f,h),cof(c,h,b,i),cof(b,f,c,e)),
         (cof(f,g,d,i),cof(a,i,c,g),cof(c,d,a,f)),
         (cof(d,h,e,g),cof(b,g,a,h),cof(a,e,b,d)))
    terms=(a*e*i,b*f*g,c*d*h,-c*e*g,-b*d*i,-a*f*h)
    det=abs(math.fsum(terms))-16*2.0**-53*sum(map(abs,terms))
    adj_upper=_norm(adj)*(1+8*2.0**-53)
    return (max(0.,det)/adj_upper if adj_upper else 0.), _norm(m)


def _abs_bounds(v):
    a,b=v
    return (0. if a<=0<=b else min(abs(a),abs(b))),max(abs(a),abs(b))


def _point(v):
    return tuple((x,x) for x in v)


@dataclass(slots=True)
class _Kernel:
    low: float
    high: float
    diagonal: tuple | None             # per-axis absolute range if EXACTLY aligned
    offset: tuple                     # per-axis absolute translation bounds
    matrix: tuple | None = None        # fixed nominal local linear kernel
    errors: tuple | None = None        # componentwise bound on local kernel error


@dataclass(slots=True)
class _State:
    low: float
    high: float
    diagonal: tuple | None
    prefix_axes: tuple | None
    prefix: float
    offset: tuple
    depth: int
    max_segment: float


_ROOT=_State(1.,1.,_point((1.,1.,1.)),_point((1.,1.,1.)),1.,(0.,0.,0.),0,1.)


def _cached(row):
    kernel=row[19:]
    if kernel[12:] != (0.,0.,0.,1.):
        return _Kernel(0.,math.inf,None,(math.inf,)*3)
    m=tuple(tuple(kernel[r*4:r*4+3]) for r in range(3))
    off=tuple(abs(kernel[4*r+3]) for r in range(3))
    flushed=tuple(tuple(0. if abs(x)<FLOAT32_NORMAL_MIN else x for x in r) for r in m)
    errors=tuple(tuple(abs(x-y) for x,y in zip(r,q)) for r,q in zip(m,flushed))
    e=_norm(errors)
    low,high=_matrix_bounds(flushed);low,high=max(0.,low-e),high+e
    diagonal=None
    if all(m[r][c]==0 for r in range(3) for c in range(3) if r!=c):
        diagonal=_point(tuple(abs(m[r][r]) for r in range(3)))
    return _Kernel(low,high,diagonal,off,flushed,errors)


def _dynamic(pos,rot,scale):
    sc=tuple(_abs_bounds(x) for x in scale)
    if any(v[0]<=0 for v in sc):
        return _Kernel(0.,math.inf,None,(math.inf,)*3)
    inv=tuple(((1-4*_U)/b,(1+4*_U)/a) for a,b in sc)
    rotation=tuple(_abs_bounds(r)[1] for r in rot)
    position=tuple(_abs_bounds(p)[1] for p in pos)
    aligned=not any(rotation)
    fixed=all(a==b for a,b in (*rot,*scale))
    # Bound rotation error before row scaling, not in unrelated axis units.
    # DXIL Sin/Cos permit an absolute error of 0.0008 on [-100π,100π]
    # only; ±zero have exact intrinsic results. The historical shader
    # multiplies packed degrees by binary32 radians(1) before sincos.
    # Per-axis 2×2 [c,-s;s,c] perturbation norm is hypot(dc,ds).
    # Compose three unit-norm rotations *before* scaling rows. This bounds
    # all coefficients as well as sigma_min without mixing unrelated axes.
    # https://github.com/microsoft/DirectXShaderCompiler/blob/main/docs/DXIL.rst#cos
    inflation=1.
    for degrees in rotation:
        if not degrees:continue
        phase=abs(fp32(degrees*fp32(math.pi/180)))
        if phase>100*math.pi:
            return _Kernel(0.,math.inf,None,(math.inf,)*3)
        delta=0.0008+4*_U*phase
        inflation*=1.+math.sqrt(2.)*delta+16*_U
    error=inflation-1.
    low=min(v[0] for v in inv)*max(0.,1-error)
    high=max(v[1] for v in inv)*(1+error)
    # Propagate structural zeros in the same Z,Y,X order as rotateAxis.
    # An authored Z turn cannot send a large Z position into a scaled X
    # row: neither the exact functions nor their permitted errors mix Z.
    support=[[i==j for j in range(3)] for i in range(3)]
    perturbed=[[False]*3 for _ in range(3)]
    for axis in (2,1,0):
        if not rotation[axis]:continue
        j,k=(axis+1)%3,(axis+2)%3
        both=[a or b for a,b in zip(support[j],support[k])]
        support[j]=support[k]=both
        perturbed[j]=perturbed[k]=both
    matrix=rows=errors=None
    if fixed:
        x,y,z=(-math.radians(v[0]) for v in rot)
        cx,cy,cz=map(math.cos,(x,y,z));sx,sy,sz=map(math.sin,(x,y,z))
        rotation=((cy*cz,-cy*sz,sy),(sx*sy*cz+cx*sz,cx*cz-sx*sy*sz,-sx*cy),
                  (sx*sz-cx*sy*cz,cx*sy*sz+sx*cz,cx*cy))
        matrix=tuple(tuple(v/scale[i][0] for v in r) for i,r in enumerate(rotation))
        errors=tuple(tuple(4*_U*abs(v)+(error/sc[i][0] if perturbed[i][j] else 0.)
                           for j,v in enumerate(row)) for i,row in enumerate(matrix))
        rows=tuple(tuple(abs(v)+e for v,e in zip(row,err)) for row,err in zip(matrix,errors))
    if aligned:offset=tuple(p*v[1] for p,v in zip(position,inv))
    elif rows:offset=tuple(sum(v*p for v,p in zip(r,position)) for r in rows)
    else:offset=tuple(math.hypot(*(p for p,used in zip(position,support[i]) if used))*v[1]*(1+error)
                      for i,v in enumerate(inv))
    offset=tuple(o*(1+8*_U) for o in offset)
    return _Kernel(low,high,inv if aligned else None,offset,matrix,errors)


def _compose(local,parent):
    pad=8*_U if parent.depth else 0.
    prefix_axes=None
    if local.diagonal is not None and parent.diagonal is not None:
        diag=tuple((a[0]*b[0]*(1-pad),a[1]*b[1]*(1+pad))
                   for a,b in zip(local.diagonal,parent.diagonal))
        low,high=min(v[0] for v in diag),max(v[1] for v in diag)
        prefix_axes=tuple((min(a[0],a[0]*b[0]*(1-pad)),max(a[1],a[1]*b[1]*(1+pad)))
                          for a,b in zip(local.diagonal,parent.prefix_axes))
        prefix=(max(v[1] for v in prefix_axes) if min(v[0] for v in prefix_axes)>2*FLOAT32_NORMAL_MIN
                else math.inf)
        off=tuple((x+y[1]*z)*(1+pad) for x,y,z in zip(local.offset,local.diagonal,parent.offset))
    else:
        diag=None
        low=local.low*parent.low; high=local.high*parent.high
        prefix=max(local.high,local.high*parent.prefix)
        # 2-norm of the offset; store it in just one lane since only its
        # vector norm is used above a non-axis-aligned ancestor.
        off=((math.hypot(*local.offset)+local.high*math.hypot(*parent.offset))*(1+pad),0.,0.)
    return _State(low,high,diag,prefix_axes,prefix,off,parent.depth+1,max(prefix,parent.max_segment))


def _good(state,upper):
    if (not state.prefix < FLOAT32_MAX/16 or
            not all(math.isfinite(x) and x<=FLOAT32_MAX for x in state.offset)):
        return False
    if state.diagonal is not None:
        # The shader may flush each squared component independently. For a
        # unit ray, minimize the largest |diagonal_i * ray_i|, not the sum
        # of three squares that might all have flushed before addition.
        values=[a for a,_ in state.diagonal]
        return (min(values)>0. and math.hypot(*(1./v for v in values))<=1./_COMPONENT_MIN
                and state.high<=upper)
    rel=8*_U*(state.depth-1)
    if rel>=.5:return False
    slack=state.high*rel/(1-rel)+state.depth*16*FLOAT32_NORMAL_MIN*state.max_segment
    return _RAY_MIN<=state.low-slack and state.high+slack<=upper


def _fixed_safe(kernels,upper):
    # Evaluate actual child-to-parent product order; absolute products bound
    # every operation, including when independent error terms do not cancel.
    product=errors=offset=None
    def mul(a,b):
        return tuple(tuple(sum(x*y for x,y in zip(row,col)) for col in zip(*b)) for row in a)
    def plus(a,b):return tuple(tuple(x+y for x,y in zip(r,q)) for r,q in zip(a,b))
    def absolute(a):return tuple(tuple(map(abs,r)) for r in a)
    for k in reversed(kernels):
        if k.matrix is None or any(not v<=FLOAT32_MAX for v in k.offset):return False
        if product is None:
            product,errors,offset=k.matrix,k.errors,k.offset
            continue
        a,b=absolute(product),absolute(k.matrix)
        awide,bwide=plus(a,errors),plus(b,k.errors)
        offset=tuple((o+sum(v*p for v,p in zip(r,k.offset)))*(1+8*_U) for o,r in zip(offset,awide))
        if any(not v<=FLOAT32_MAX for v in offset):return False
        wide=mul(awide,bwide)
        if not _norm(wide)<FLOAT32_MAX/16:return False
        cross=plus(mul(a,k.errors),mul(errors,bwide))
        product=mul(product,k.matrix)
        errors=tuple(tuple(c+8*_U*w+8*min(FLOAT32_NORMAL_MIN,w) for c,w in zip(r,q)) for r,q in zip(cross,wide))
    slack=_norm(errors)
    low,high=_matrix_bounds(product)
    threshold=_RAY_MIN
    if all(product[i][j]==0 for i in range(3) for j in range(3) if i!=j):
        axis=[abs(product[i][i]) for i in range(3)]
        low=1/math.hypot(*(1/x for x in axis)) if min(axis)>0 else 0.
        threshold=_COMPONENT_MIN
    return low-slack>=threshold and high+slack<=upper



class _OutOfBudget(Exception):
    pass


def transform_failure(object_count, key_count, object_at, key, end, cpu_ids=()):
    """First unsafe object/tick on the actual compressed traversal, or None.

    Global summaries cover the usual case once per record. Only ambiguous
    chains are revisited, intersected with the same presentation tick on every
    link. No loop proportional to a film's uint32 duration.
    """
    budget=64*(object_count+key_count+1)
    def charge(n=1):
        nonlocal budget
        budget-=n
        if budget<0: raise _OutOfBudget()
    cache={};block=32;blocks=(key_count+block-1)//block;tree=None
    empty=((math.inf,-math.inf),)*3
    def merge(a,b):
        return tuple((min(x[0],y[0]),max(x[1],y[1])) for x,y in zip(a,b))
    def record(index,mode):
        cur=key(index); values=cur[1:4]; out=_point(values)
        if not index or not mode or cur[4]==1:return out
        prev=key(index-1);dt=cur[0]-prev[0];last=dt-int(mode==2)
        if last<=0:return out
        weight=shader_alpha_bounds(0,dt,last,last,cur[4]==2)[1]
        result=[]
        for x,y in zip(prev[1:4],values):
            try:
                vals=shader_lerp_values(x,y,(0.,weight)) if x!=y else ()
                result.append((min(x,y,*vals),max(x,y,*vals)))
            except OverflowError:
                # The global block index may straddle unrelated spans. A
                # query's first key is always isolated from its predecessor.
                result.append((-math.inf,math.inf))
        return tuple(result)

    def span(base,first,count):
        nonlocal tree
        if not count:return _point(base)
        name=(first,count)
        if name in cache:return cache[name]
        out=record(first,0)
        if count>1:
            left,right=first+1,first+count-1
            out=merge(out,record(right,2))
            while left<right and left%block:
                out=merge(out,record(left,1));left+=1
            while left<right and right%block:
                right-=1;out=merge(out,record(right,1))
            if left<right:
                if tree is None:
                    # Shared, partially overlapping source spans remain cheap:
                    # O(keys) setup; at most two edge blocks + log(keys) reads.
                    tree=[empty]*(2*blocks)
                    for k in range(key_count):
                        pos=blocks+k//block;tree[pos]=merge(tree[pos],record(k,1))
                    for pos in range(blocks-1,0,-1):
                        tree[pos]=merge(tree[2*pos],tree[2*pos+1])
                left=blocks+left//block;right=blocks+right//block
                while left<right:
                    if left%2:out=merge(out,tree[left]);left+=1
                    if right%2:right-=1;out=merge(out,tree[right])
                    left//=2;right//=2
        cache[name]=out
        return out

    from film_scene_table import _track_segment, _blend_segment_ranges
    models=[];parents=[];states=[None]*object_count
    try:
        # Metadata/key/parent references have already been range-validated.
        for i in range(object_count):
            row=object_at(i)
            if row[13] or row[15] or row[17]:
                channels=[(row[3+3*j:6+3*j],row[12+2*j],row[13+2*j]) for j in range(3)]
                models.append((_dynamic(*(span(*c) for c in channels)),channels))
                parents.append(row[0])
            else:
                cached=_cached(row)
                if cached.low<=0 or cached.high>=FLOAT32_MAX/16:
                    return i,0,"cached inverse"
                models.append((cached,None));parents.append(row[18])

        def precise(chain,start,upper):
            """All local curves are evaluated at the SAME clocks and current segments."""
            tick=start
            while tick<=end:
                charge(len(chain))
                segments=[];stop=end
                for index in chain:
                    _,channels=models[index]
                    if channels is None:
                        segments.append(None);continue
                    active=[_track_segment(*channel,tick,key) for channel in channels]
                    segments.append([p[0] for p in active])
                    stop=min(stop,*(p[1] for p in active))
                todo=[(tick,stop)]
                while todo:
                    lo,hi=todo.pop();charge(len(chain));overall=_ROOT;kernels=[]
                    for index,active in zip(chain,segments):
                        local=(models[index][0] if active is None else
                               _dynamic(*(_blend_segment_ranges(seg,lo,hi) for seg in active)))
                        kernels.append(local)
                        overall=_compose(local,overall)
                    if _good(overall,upper) or _fixed_safe(kernels,upper):continue
                    if lo==hi:return lo
                    mid=(lo+hi)//2
                    todo.extend(((mid+1,hi),(lo,mid)))
                tick=stop+1
            return None

        for i in range(object_count):
            stack=[];current=i
            while current!=_NONE and states[current] is None:
                charge();stack.append(current);current=parents[current]
            for index in reversed(stack):
                cur=models[index][0];par=parents[index]
                state=_compose(cur,_ROOT if par==_NONE else states[par])
                states[index]=state
                upper=1/(math.sqrt(3)*1.e-12) if index in cpu_ids else _RAY_MAX
                if _good(state,upper):continue
                chain=[];j=index
                while j!=_NONE:
                    charge();chain.append(j);j=parents[j]
                if _fixed_safe([models[j][0] for j in reversed(chain)],upper):continue
                if all(models[j][1] is None for j in chain):
                    return index,0,"cached inverse"
                if (tick:=precise(chain[::-1],0,upper)) is not None:
                    return index,tick,"effective affine inverse"
    except (_OutOfBudget,OverflowError,ZeroDivisionError):
        return i,0,"affine proof budget or floating-point range"
    return None
