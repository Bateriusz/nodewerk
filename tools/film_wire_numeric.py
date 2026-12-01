"""NFS1 numeric predicates shared by the authored proof and isolated reader.

Keep this module standard-library only: physical handoff verifies packages
without shipping the authoring renderer or its toolchain.
"""
import math
import struct

TRANSFORM_PIVOT_EPSILON = 1.0e-12
FLOAT32_NORMAL_MIN = 2.0**-126
FLOAT32_MAX = (2.0-2.0**-23)*2.0**127
_CAMERA_LENGTH2 = 1.0e-18  # The independent camera's existing 1e-9 basis floor.
# Margin for the stored vector, tick conversion, eased alpha and fused/nonfused lerp.
_INTERPOLATION_ULPS = 32*2.0**-24
_SAFE_DOT_MAX = FLOAT32_MAX*(1-_INTERPOLATION_ULPS)
# Model the two rounded forward products, normalized components and the
# possible fused/unfused subtract. The positive reciprocal length is common
# to both products, so apply the margin before dividing by the forward norm.
_BASIS_PRODUCT_ERROR = 8*2.0**-24
# Unit world rays pass through the inverse and then length()/normalize().
MAX_LINEAR_NORM = 1.0/math.sqrt(FLOAT32_NORMAL_MIN)


def fp32(value):
    return struct.unpack("<f", struct.pack("<f", value))[0]


def vec32(value):
    return tuple(map(fp32, value))


def usable_scale(value):
    return TRANSFORM_PIVOT_EPSILON < abs(value) <= MAX_LINEAR_NORM


def valid_lens(fov, aspect, near, far):
    angle = fov*math.pi/360
    if not (FLOAT32_NORMAL_MIN <= angle and fov < 180 and
            FLOAT32_NORMAL_MIN <= near < far and aspect >= FLOAT32_NORMAL_MIN):
        return False
    # The unnormalized primary-ray basis coefficients are at most these.
    tangent=math.tan(angle)
    return 3*(1+tangent+tangent*aspect)**2 <= _SAFE_DOT_MAX


def plus(a, b):
    return a[0]+b[0], a[1]+b[1]


def minus(a, b):
    return a[0]-b[1], a[1]-b[0]


def times(a, b):
    product = [x*y for x in a for y in b]
    return min(product), max(product)


def length2_limits(vector):
    return (sum(0 if lo <= 0 <= hi else min(lo*lo, hi*hi) for lo,hi in vector),
            sum(max(lo*lo, hi*hi) for lo,hi in vector))


def _loss_to_ftz(interval, normal_threshold):
    lo,hi=interval
    smallest=0 if lo<=0<=hi else min(abs(lo),abs(hi))
    return min(max(abs(lo),abs(hi)),normal_threshold) if smallest<normal_threshold else 0.


def _product_ftz(first,second,product,forward_floor,product_floor):
    return (_loss_to_ftz(first,forward_floor)*max(map(abs,second)) +
            _loss_to_ftz(second,FLOAT32_NORMAL_MIN)*max(map(abs,first)) +
            _loss_to_ftz(product,product_floor))


def allow_input_ftz(value):
    return (min(0.,value),max(0.,value)) if 0<abs(value)<FLOAT32_NORMAL_MIN else (value,value)


def valid_forward(forward, up):
    """Prove nonzero, usable forward and normalized cross-product ranges."""
    lower, upper = length2_limits(forward)
    if not (_CAMERA_LENGTH2 < lower <= upper <= _SAFE_DOT_MAX):
        return False
    # The binary32 input, its normalized component, or the cross product
    # multiply can be flushed on devices that do not preserve subnormals.
    # Convert the latter two thresholds back into unnormalized units.
    product_floor=FLOAT32_NORMAL_MIN*math.sqrt(upper)*(1+_BASIS_PRODUCT_ERROR)
    forward_floor=max(FLOAT32_NORMAL_MIN,product_floor)
    cross = []
    for j,k in ((1,2),(2,0),(0,1)):
        left,right=times(forward[j],up[k]),times(forward[k],up[j])
        lo,hi=minus(left,right)
        margin=_BASIS_PRODUCT_ERROR*(max(map(abs,left))+max(map(abs,right)))
        margin+=_product_ftz(forward[j],up[k],left,forward_floor,product_floor)
        margin+=_product_ftz(forward[k],up[j],right,forward_floor,product_floor)
        cross.append((lo-margin,hi+margin))
    a,b = length2_limits(cross)
    return _CAMERA_LENGTH2*upper < a and b <= _SAFE_DOT_MAX*lower


def valid_static_camera(eye, target, up):
    return valid_forward([minus(allow_input_ftz(t),allow_input_ftz(e))
                          for e,t in zip(eye,target,strict=True)], [allow_input_ftz(v) for v in up])


# FP32 reciprocal/divide and eased interpolation may round slightly above one.
# Include their operation envelope; this is not a coordinate restriction.
LERP_ALPHA_MAX = 1+16*2.0**-24
_ROUND_TO_INFINITY = FLOAT32_MAX+2.0**103


def lerp_overflow(left, right, alpha=LERP_ALPHA_MAX):
    """First nonfinite intermediate in the packed shader's scalar lerp."""
    if not (math.isfinite(left) and math.isfinite(right)) or max(abs(left),abs(right))>=_ROUND_TO_INFINITY:
        return "input"
    if max(abs(left),abs(right)) <= FLOAT32_MAX/4:
        return None  # Even worst-case subtraction, multiply and add fit.
    if left == right:
        return None
    diff = right-left
    if abs(diff) >= _ROUND_TO_INFINITY:
        return "right-left difference"
    delta = fp32(max(-FLOAT32_MAX,min(FLOAT32_MAX,diff)))
    product = delta*alpha
    if abs(product) >= _ROUND_TO_INFINITY:
        return "scaled difference"
    split_product = fp32(max(-FLOAT32_MAX,min(FLOAT32_MAX,product)))
    if max(abs(left+product),abs(left+split_product)) >= _ROUND_TO_INFINITY:
        return "interpolated result"
    return None


def _bounds(values):
    values=tuple(values)
    return min(values),max(values)


def shader_alpha_bounds(first,last,a,b,smooth):
    # The shader converts each unsigned distance to binary32 before divide.
    # Division may be reciprocal/multiply. Padding this unit-scale quantity
    # charges its rounding against slope, never against absolute position.
    denominator=fp32(last-first)
    values=[fp32((fp32(t-first))/denominator) for t in (a,b)]
    allowance=8*2.0**-24*max(values)
    lo,hi=max(0,values[0]-allowance),values[1]+allowance
    if smooth:
        controls=[lo,hi]+([1.0] if lo<1.0<hi else [])
        lo,hi=_bounds(w*w*(3-2*w) for w in controls)
        allowance=8*2.0**-24*max(abs(lo),abs(hi))
        lo,hi=max(0,lo-allowance),hi+allowance
    return lo,hi


def shader_lerp_values(left,right,weights):
    """Enclose both DXIL fused and split lerp, with device-selectable FTZ."""
    values=[]
    xs=(left,0.) if 0<abs(left)<FLOAT32_NORMAL_MIN else (left,)
    ys=(right,0.) if 0<abs(right)<FLOAT32_NORMAL_MIN else (right,)
    for x in xs:
        for y in ys:
            delta=fp32(y-x)
            deltas=(delta,0.) if 0<abs(delta)<FLOAT32_NORMAL_MIN else (delta,)
            for w in weights:
                for d in deltas:
                    product=fp32(d*w)
                    values.extend((fp32(x+d*w),fp32(x+product)))
                    if 0<abs(product)<FLOAT32_NORMAL_MIN: values.append(x)
    if any(0<abs(v)<FLOAT32_NORMAL_MIN for v in values):values.append(0.)
    return values


def _lerp_corners(left,right,weights):
    return [x+(y-x)*w for x in left for y in right for w in weights]


def _lerp_error(base,delta,weights):
    """Absolute per-operation error around one shared affine GPU interpolator."""
    products=[delta*w for w in weights]
    stream=[base+d for d in products]
    magnitude=max(map(abs,stream)) + max(map(abs,products))
    # A multiply or its result can pass *through* the denormal interval even
    # when both endpoint evaluations are normal. FTZ can lose a full normal
    # minimum, not a few ULPs of that tiny value.
    return (2*2.0**-24*magnitude + _loss_to_ftz(_bounds(products),FLOAT32_NORMAL_MIN)
            + _loss_to_ftz(_bounds(stream),FLOAT32_NORMAL_MIN))


def _blend_error(before,current,weights):
    if before[0]==before[1]==current[0]==current[1]:
        return 0.
    deltas=[y-x for x in before for y in current]
    largest_delta=max(map(abs,deltas))
    outputs=_lerp_corners(before,current,weights)
    # Runtime recomputes the rounded delta, then multiplies/adds (possibly
    # fused). The absolute error is charged to that delta and result only.
    unit=2.0**-24
    weight=max(map(abs,weights))
    products=times(_bounds(deltas),weights)
    loss=lambda v:_loss_to_ftz(v,FLOAT32_NORMAL_MIN)
    return ((2*largest_delta*weight+max(map(abs,outputs)))*unit*(1+4*unit)
            + (1+weight)*loss(before) + weight*(loss(current)+loss(_bounds(deltas)))
            + loss(products) + loss(_bounds(outputs)))


def scale_segment_bounds(left, right, duration, last, eased):
    """Bound a positive scale channel on the integer ticks that run shader lerp.

    Unlike camera positions, an interpolated scale is inverted. Positive
    finite keys do not suffice: cancellation may make a near-end tick zero.
    The terminal key itself is fetched directly (except at an inner key).
    """
    if left == right or not last:
        return min(left, right), max(left, right)
    alpha = shader_alpha_bounds(0, duration, last, last, eased)[1]
    # The rounded fused and split lerps are monotone in w for either sign of
    # their fixed rounded slope. Include both endpoints (including CPU keys).
    values = shader_lerp_values(left, right, (0., alpha))
    return min(left, right, *values), max(left, right, *values)
