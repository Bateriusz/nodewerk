"""Deterministic preimages of local support for an enclosed affine shader map.

A caller must prove that its coefficient and support intervals enclose the
actual rounded frame, field and trace. This module cannot supply that input
proof or replace the CPU admission check; in particular certified geometric
containment alone isn't a certificate for finite-precision ray traversal.
"""
from dataclasses import dataclass
from fractions import Fraction

from film_sweep_numeric import Interval, rn_binary64, stored_f32


_ZERO=Interval.point(0)
_ONE=Interval.point(1)


def _adjugate(m):
    (a,b,c),(d,e,f),(g,h,i)=m
    return ((e*i-f*h,c*h-b*i,b*f-c*e),
            (f*g-d*i,a*i-c*g,c*d-a*f),
            (d*h-e*g,b*g-a*h,a*e-b*d))


def _det(m,adj):
    return m[0][0]*adj[0][0]+m[0][1]*adj[1][0]+m[0][2]*adj[2][0]


def _dot(row,column):
    return sum((a*b for a,b in zip(row,column,strict=True)),_ZERO)


def _midpoint_inv(m):
    # All endpoint values are dyadic; exact rational inversion of a fixed
    # size is bounded independently of the scene's tick count.
    mid=tuple(tuple((v.low+v.high)/2 for v in row) for row in m)
    adj=_adjugate(mid)
    d=_det(mid,adj)
    return tuple(tuple(Interval.point(v/d) for v in row) for row in adj) if d else None


def _residual_candidate(matrix,rhs):
    w=_midpoint_inv(matrix)
    if w is None:
        return None,None
    wt=tuple(zip(*matrix,strict=True))
    sums=tuple(sum(((_ONE if r==c else _ZERO)-_dot(row,column)).magnitude()
                   for c,column in enumerate(wt)) for r,row in enumerate(w))
    rho=max(sums)
    if rho >= 1:
        return None,rho
    b=tuple(_dot(row,rhs) for row in w)
    radius=max(v.magnitude() for v in b)/(1-rho)
    return tuple(Interval(v.low-s*radius,v.high+s*radius)
                 for v,s in zip(b,sums,strict=True)),rho


def _determinant_candidate(matrix,rhs):
    adj=_adjugate(matrix)
    d=_det(matrix,adj)
    return (None if d.low <= 0 <= d.high else tuple(_dot(row,rhs)/d for row in adj)),d


def _norm_candidate(exact_inverse_norm,rounded_error_norm,rhs):
    if exact_inverse_norm is None:
        if rounded_error_norm is not None:
            raise ValueError("portable sweep norm fallback lacks inverse norm bound")
        return None
    if rounded_error_norm is None:
        raise ValueError("portable sweep norm fallback lacks rounding error bound")
    bound,error=Fraction(exact_inverse_norm),Fraction(rounded_error_norm)
    if bound <= 0 or error < 0:
        raise ValueError("invalid portable sweep norm fallback bounds")
    if bound*error >= 1:
        return None
    radius=bound*max(v.magnitude() for v in rhs)/(1-bound*error)
    return (Interval(-radius,radius),)*3


@dataclass(frozen=True)
class AffineCertificate:
    bounds: tuple
    methods: tuple
    residual_norm: Fraction | None
    determinant: Interval

    def wire_bounds(self):
        # Direct directed rounding to the emitted finite endpoints.
        return (tuple(stored_f32(i.low,"down") for i in self.bounds),
                tuple(stored_f32(i.high,"up") for i in self.bounds))


def certify_preimage(matrix,offset,local_support,*,exact_inverse_norm=None,rounded_error_norm=None):
    """Enclose {(x,y,z): matrix * (x,y,z) + offset in local_support}.

    Inputs are 3x3 and 3-vectors of closed, authoritative coefficient ranges.
    Optional norm operands are certified exact product-inverse norm and rounded
    product-error norm upper bounds; never pass a sampled norm or legacy
    authored swept box. None means subdivision or diagnostic, not permission
    to store an uncertified leaf. Names in the result are deterministic proof
    witnesses; the published schema need not expose them.
    """
    if (len(matrix)!=3 or any(len(row)!=3 for row in matrix)
            or len(offset)!=3 or len(local_support)!=3):
        raise ValueError("portable sweep preimage needs a 3D affine map")
    rhs=tuple(x-b for x,b in zip(local_support,offset,strict=True))
    residual,rho=_residual_candidate(matrix,rhs)
    adjugate,d=_determinant_candidate(matrix,rhs)
    norm=_norm_candidate(exact_inverse_norm,rounded_error_norm,rhs)
    candidates=tuple((name,box) for name,box in
                     (("residual",residual),("determinant",adjugate),("inverse_norm",norm))
                     if box is not None)
    if not candidates:
        return None
    intervals=tuple(zip(*(box for _,box in candidates),strict=True))
    result=tuple(Interval(max(i.low for i in axis),min(i.high for i in axis)) for axis in intervals)
    return AffineCertificate(result,tuple(name for name,_ in candidates),rho,d)

@dataclass(slots=True)
class SweepWork:
    remaining: int
    intervals: int = 0
    chain_visits: int = 0

    @classmethod
    def for_scene(cls,object_count,key_count):
        if object_count < 1 or key_count < 0:
            raise ValueError("portable sweep needs admitted record counts")
        return cls(64*(object_count+key_count+1))


class SweepIncomplete(ValueError):
    """The authoring proof is incomplete, not evidence that the scene is unsafe."""


def swept_preimage(identifier,last,keys,chain_length,work,prove):
    """Union certified spans, never iterate the presentation clock.

    `last` and `keys` are already verified packed action ticks; `keys` includes
    all controls of the compressed shader chain. `prove(a,b)` must return a
    certificate for the *closed integer* span or None when subdivision is
    needed. Time is not a work criterion and no unchecked result is emitted.
    The same work ledger is shared by all leaves of a scene.
    """
    if not 0 <= last < 1 << 32 or chain_length < 1:
        raise ValueError("portable sweep needs validated action ticks and chain")
    # At inner keys, HLSL trackAt can still evaluate the preceding interval;
    # either side of tick+1 may use a different key pair or step value.
    boundaries={0,last+1}
    for key in keys:
        if not 0 <= key <= last:
            raise ValueError("portable sweep key outside validated action domain")
        boundaries.update((key,key+1))
    cuts=sorted(boundaries)
    pending=list(reversed([(a,b-1) for a,b in zip(cuts,cuts[1:])]))
    result=None
    while pending:
        a,b=pending.pop()
        charge=1+chain_length
        if work.remaining<charge:
            raise SweepIncomplete(f"film object {identifier} at ticks {a}..{b}: incomplete portable sweep proof (work exhausted)")
        work.remaining-=charge
        work.intervals+=1
        work.chain_visits+=chain_length
        proof=prove(a,b)
        if proof is not None:
            result=proof.bounds if result is None else tuple(
                Interval(min(p.low,q.low),max(p.high,q.high))
                for p,q in zip(result,proof.bounds,strict=True))
        elif a==b:
            raise SweepIncomplete(f"film object {identifier} at ticks {a}..{b}: incomplete portable sweep proof (no enclosing certificate)")
        else:
            mid=(a+b)//2
            pending.extend(((mid+1,b),(a,mid)))
    return result


def packed_swept_tree(certified_boxes):
    """Build the existing median NFS1 shape from proved leaves, in authored order.

    Each leaf is a complete three-axis interval certificate (e.g. the result
    of swept_preimage), not an authored approximation. The caller still owes
    the ray/slab proof. This function does not choose a writer or certify
    scene admission. NFS1's existing flatten() can serialize the result.
    """
    leaves=[]
    for index,box in enumerate(certified_boxes):
        if box is None or len(box)!=3 or not all(isinstance(v,Interval) for v in box):
            raise SweepIncomplete(f"film object {index}: missing certified sweep box")
        low=tuple(stored_f32(v.low,"down") for v in box)
        high=tuple(stored_f32(v.high,"up") for v in box)
        # Conversion of a decoded binary32 to Fraction is exact. Use separate
        # nearest-even f64 operations as in the portable median writer:
        # addition for the sort key, then multiplication by half for center.
        keys=tuple(rn_binary64(Fraction(a)+Fraction(b)) for a,b in zip(low,high,strict=True))
        centers=tuple(rn_binary64(k/2) for k in keys)
        leaves.append(((low,high,index),keys,centers))
    if not leaves:
        raise ValueError("portable sweep tree requires certified leaves")

    def split(rows):
        if len(rows)==1:
            return rows[0][0]
        def extent(axis):
            values=[row[2][axis] for row in rows]
            return rn_binary64(max(values)-min(values))
        # Python max keeps the first axis on a tie, and the original authored
        # IDs explicitly settle coincident rounded sort keys.
        axis=max(range(3),key=extent)
        order=sorted(rows,key=lambda row:(row[1][axis],row[0][2]))
        mid=len(rows)//2
        left,right=split(order[:mid]),split(order[mid:])
        # IEEE endpoints were directed exactly once in the leaves. Branch
        # extrema only select their existing packed values; no further rounding.
        low=tuple(map(min,zip(left[0],right[0],strict=True)))
        high=tuple(map(max,zip(left[1],right[1],strict=True)))
        return low,high,(left,right)

    return split(leaves)
