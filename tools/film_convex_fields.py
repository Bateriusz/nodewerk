"""Canonical convex stock-field plans; no scene-table or player ABI.

Only an explicit production declaration selects this policy. The compiler
counts expansion before constructing exact affine contexts or plane arrays.
Rounded words, including signed FTZ, are authoritative for support bounds.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from decimal import Decimal, localcontext
from fractions import Fraction as Q
from functools import cached_property
from itertools import product
import math
import struct

import film_wire_transform

KEY = "convex_fields"
MARKER = "#define NW_CONVEX_FIELDS_V1 1"
SUPPORTED = frozenset(("box", "intersection", "translate", "rotate", "scale"))
PLANE_WORK = 48
CONTROL_WORK = 128
U = Q(1, 2**24)
ETA = Q(1, 2**126)
IDENTITY = ((Q(1), Q(0), Q(0)), (Q(0), Q(1), Q(0)), (Q(0), Q(0), Q(1)))
ZERO = (Q(0), Q(0), Q(0))


def _fail(message):
    raise ValueError(f"{KEY}: {message}")


def parse(raw, recipes, used):
    if type(raw) is not dict or set(raw) != {"version", "roots"}:
        _fail("expected exactly version and roots")
    if type(raw["version"]) is not int or raw["version"] != 1:
        _fail("version must be the original JSON integer 1")
    roots = raw["roots"]
    if (type(roots) is not list or not roots or
            any(type(x) is not str or not x for x in roots) or len(set(roots)) != len(roots)):
        _fail("roots must be a nonempty list of unique geometry IDs")
    if any(x not in recipes or x not in used for x in roots):
        _fail("every selected root must exist and be used by a scene object")
    return tuple(sorted(roots))


def _rounded_integer(n, d):
    value, remainder = divmod(n, d)
    return value + (2*remainder > d or (2*remainder == d and value & 1))


def canonical(value):
    """Exact RNE binary32 conversion followed by signed output FTZ.

    Integer ratios avoid a binary64 double-rounding decision at a midpoint.
    Extreme exponents are rejected/flushed before creating a large shift.
    """
    if isinstance(value, float) and not math.isfinite(value):
        _fail("nonfinite static coefficient")
    negative = (value.is_signed() if isinstance(value, Decimal) else
                math.copysign(1., value) < 0 if isinstance(value, float) else value < 0)
    x = abs(Q(value))
    sign = 0x80000000 if negative else 0
    bits = 0
    if x:
        n, d = x.numerator, x.denominator
        exponent = n.bit_length() - d.bit_length()
        if exponent > 128:
            _fail("static coefficient exceeds finite binary32")
        if exponent >= -150:
            if (n < d << exponent) if exponent >= 0 else (n << -exponent < d):
                exponent -= 1
            shift = 149 if exponent < -126 else 23-exponent
            significand = (_rounded_integer(n << shift, d) if shift >= 0 else
                           _rounded_integer(n, d << -shift))
            if exponent < -126:
                # All rounded subnormal words become zero; the halfway tie
                # below minimum-normal rounds to its even normal word.
                bits = 0x00800000 if significand >= 2**23 else 0
            else:
                if significand == 2**24:
                    significand >>= 1
                    exponent += 1
                if exponent > 127:
                    _fail("static coefficient exceeds finite binary32")
                bits = ((exponent+127) << 23) | (significand-2**23)
    return struct.unpack("<f", struct.pack("<I", sign | bits))[0]


def word(value):
    return struct.unpack("<I", struct.pack("<f", value))[0]


def literal(value):
    return f"asfloat(0x{word(value):08x}u)"


@dataclass(frozen=True)
class Node:
    id: str
    op: str
    parameters: dict
    children: tuple[str, ...]


@dataclass(frozen=True)
class Leaf:
    # Exact composition of the selected binary32 transform constants.
    exact_planes: tuple[tuple[Q, Q, Q, Q], ...]
    planes: tuple[tuple[float, float, float, float], ...]
    bounds: tuple[tuple[Q, Q, Q], tuple[Q, Q, Q]]
    attenuation: Q
    path: tuple[str, ...]


@dataclass(frozen=True)
class Field:
    root: str
    nodes: tuple[Node, ...]
    leaves: tuple[Leaf, ...]
    planes: tuple[tuple[float, float, float, float], ...]
    bounds: tuple[tuple[Q, Q, Q], tuple[Q, Q, Q]]
    empty: bool
    expanded_nodes: int
    rational_work: int
    construction_bytes: int = 0
    scale_min: float = 2.0**-40
    scale_max: float = 2.0**60

    @cached_property
    def by_id(self):
        return {node.id: node for node in self.nodes}

    def candidate_work(self, field_weight):
        # Empty roots conservatively retain their pre-expansion charge.
        return PLANE_WORK*len(self.planes) + CONTROL_WORK + 6*field_weight


class _Arithmetic:
    """Charge prospective rational limbs before multiplication/allocation."""
    def __init__(self, budget, reserved):
        from nwp_package import MAX_BLOB_BYTES
        self.memory_limit = min(budget.max_memory_bytes, MAX_BLOB_BYTES)
        self.work_limit = budget.max_evaluation_steps
        self.memory = reserved
        self.work = 0
        self._check()

    def _check(self):
        if self.memory > self.memory_limit or self.work > self.work_limit:
            _fail("exact affine construction exceeds the existing geometry memory/evaluation budget")

    def operation(self, a, b, *, multiply):
        na = max(a.numerator.bit_length(), a.denominator.bit_length(), 1)
        nb = max(b.numerator.bit_length(), b.denominator.bit_length(), 1)
        limbs_a, limbs_b = (na+63)//64, (nb+63)//64
        self.work += limbs_a*limbs_b + limbs_a + limbs_b
        # Addition cross-multiplies denominators too. This intentionally
        # overcounts transient allocations instead of hiding large integers.
        self.memory += 64 + (4*(na+nb)+7)//8
        self._check()
        return a/b if multiply is None else a*b if multiply else a+b

    def add(self, a, b):
        return self.operation(a, b, multiply=False)

    def mul(self, a, b):
        return self.operation(a, b, multiply=True)

    def div(self, a, b):
        return self.operation(a, b, multiply=None)

    def dot(self, a, b):
        out = Q(0)
        for x, y in zip(a, b):
            out = self.add(out, self.mul(x, y))
        return out


def _inverse3(matrix, arithmetic=None):
    add = arithmetic.add if arithmetic else lambda a,b: a+b
    mul = arithmetic.mul if arithmetic else lambda a,b: a*b
    div = arithmetic.div if arithmetic else lambda a,b: a/b
    determinant2 = lambda a,b,c,d: add(mul(a,b),-mul(c,d))
    (a,b,c), (d,e,f), (g,h,i) = matrix
    adj = ((determinant2(e,i,f,h), determinant2(c,h,b,i), determinant2(b,f,c,e)),
           (determinant2(f,g,d,i), determinant2(a,i,c,g), determinant2(c,d,a,f)),
           (determinant2(d,h,e,g), determinant2(b,g,a,h), determinant2(a,e,b,d)))
    det = add(add(mul(a,adj[0][0]), mul(b,adj[1][0])), mul(c,adj[2][0]))
    if not det:
        _fail("rounded signed-FTZ leaf map is singular")
    return tuple(tuple(div(x,det) for x in row) for row in adj)


def leaf_bounds(planes, arithmetic=None):
    """Exact coordinate bounds of the canonical six-plane affine box."""
    rows, low, high = [], [], []
    for axis in range(3):
        minus, plus = planes[2*axis:2*axis+2]
        if tuple(Q(x) for x in minus[:3]) != tuple(-Q(x) for x in plus[:3]):
            _fail("leaf opposite plane normals are inconsistent")
        rows.append(tuple(Q(x) for x in plus[:3]))
        low.append(-Q(minus[3])); high.append(Q(plus[3]))
    if any(a > b for a,b in zip(low, high)):
        _fail("leaf opposite offsets describe a reversed box")
    inverse = _inverse3(rows,arithmetic)
    dot = arithmetic.dot if arithmetic else lambda a,b: sum(x*y for x,y in zip(a,b))
    vertices = [tuple(dot(row,corner) for row in inverse)
                for corner in product(*zip(low, high))]
    return (tuple(min(p[i] for p in vertices) for i in range(3)),
            tuple(max(p[i] for p in vertices) for i in range(3)))


def _canonical_node(recipe):
    op = recipe["operator"].removeprefix("nw.geom.")
    p = recipe["parameters"]
    if op == "box":
        params = {"half_extents": tuple(canonical(x) for x in p["half_extents"])}
    elif op == "translate":
        params = {"offset": tuple(canonical(x) for x in p["offset"])}
    elif op == "scale":
        params = {"inverse": tuple(canonical(1/Q(x)) for x in p["scale"]),
                  "attenuation": canonical(min(p["scale"]))}
        if not params["attenuation"] or any(not x for x in params["inverse"]):
            _fail("positive scale is unusable after canonicalization")
    elif op == "rotate":
        with localcontext(film_wire_transform._CONTEXT):
            sine, cosine = film_wire_transform._sincos_degrees(-float(p["degrees"]))
            params = {"axis": p["axis"], "sin": canonical(sine), "cos": canonical(cosine)}
    else:
        params = {}
    return Node(recipe["id"], op, params, tuple(c["id"] for c in recipe["children"]))


def _rotation(node):
    c, s = Q(node.parameters["cos"]), Q(node.parameters["sin"])
    if node.parameters["axis"] == "x":
        return ((Q(1),Q(0),Q(0)), (Q(0),c,-s), (Q(0),s,c))
    if node.parameters["axis"] == "y":
        return ((c,Q(0),s), (Q(0),Q(1),Q(0)), (-s,Q(0),c))
    return ((c,-s,Q(0)), (s,c,Q(0)), (Q(0),Q(0),Q(1)))


def construct(root, recipes, budget):
    """Build one unique selected root after a DAG expansion/allocation pass."""
    needed = set()
    todo = [root]
    while todo:
        name = todo.pop()
        if name in needed:
            continue
        recipe = recipes[name]
        op = recipe["operator"].removeprefix("nw.geom.")
        if op not in SUPPORTED:
            _fail(f"selected root {root!r} contains unsupported {recipe['operator']}")
        expected = 0 if op == "box" else 2 if op == "intersection" else 1
        if len(recipe["children"]) != expected:
            _fail("selected stock subtree has an invalid child count")
        needed.add(name)
        todo.extend(c["id"] for c in recipe["children"])
    # The ordinary graph recipe map is child-before-parent, not a recursive
    # expanded tree. Saturate by rejection before constructing any arrays.
    counts = {}
    for name, recipe in recipes.items():
        if name not in needed:
            continue
        children = [c["id"] for c in recipe["children"]]
        if any(c not in counts for c in children):
            _fail("selected recipes must be acyclic dependency order")
        leaves = sum(counts[c][0] for c in children) if children else 1
        expanded = 1 + sum(counts[c][1] for c in children)
        if expanded > budget.max_evaluation_steps:
            _fail("selected DAG expansion exceeds the geometry evaluation budget")
        counts[name] = leaves, expanded
    leaf_count, expanded = counts[root]
    # Fixed rounded 3x3 inversion/corners have bounded binary32-sized limbs;
    # reserve metadata plus their conservative transient storage beforehand.
    arithmetic = _Arithmetic(budget, leaf_count*(6*16+32768) + len(needed)*512)
    nodes = tuple(_canonical_node(r) for name,r in recipes.items() if name in needed)
    by_id = {node.id: node for node in nodes}
    leaves = []
    stack = [(root, IDENTITY, ZERO, Q(1), None)]
    while stack:
        name, A, b, attenuation, path = stack.pop()
        node = by_id[name]
        p = node.parameters
        # Persistent links avoid quadratic path copying through a long DAG
        # prefix. Materialized leaf paths are charged before allocation.
        path = (name, path, 1 + (path[2] if path else 0))
        if node.op == "intersection":
            stack.extend((child, A, b, attenuation, path) for child in reversed(node.children))
            continue
        if node.op == "box":
            arithmetic.work += path[2]
            arithmetic.memory += 8*path[2]
            arithmetic._check()
            names, cursor = [], path
            while cursor:
                names.append(cursor[0]); cursor = cursor[1]
            exact = tuple((*tuple(sign*x for x in A[k]), arithmetic.add(Q(p["half_extents"][k]),-sign*b[k]))
                          for k in range(3) for sign in (-1,1))
            wire = tuple(tuple(canonical(x) for x in plane) for plane in exact)
            bound = leaf_bounds(wire,arithmetic)
            leaves.append(Leaf(exact, wire, bound, attenuation, tuple(reversed(names))))
            continue
        if node.op == "translate":
            b = tuple(arithmetic.add(x, -Q(y)) for x,y in zip(b, p["offset"]))
        elif node.op == "scale":
            factors = tuple(map(Q, p["inverse"]))
            A = tuple(tuple(arithmetic.mul(x, factors[k]) for x in row) for k,row in enumerate(A))
            b = tuple(arithmetic.mul(x,y) for x,y in zip(b,factors))
            attenuation = arithmetic.mul(attenuation, Q(p["attenuation"]))
        elif node.op == "rotate":
            R = _rotation(node)
            columns = tuple(zip(*A))
            A = tuple(tuple(arithmetic.dot(row,col) for col in columns) for row in R)
            b = tuple(arithmetic.dot(row,b) for row in R)
        stack.append((node.children[0], A, b, attenuation, path))
    low = tuple(max(leaf.bounds[0][i] for leaf in leaves) for i in range(3))
    high = tuple(min(leaf.bounds[1][i] for leaf in leaves) for i in range(3))
    return Field(root, nodes, tuple(leaves), tuple(plane for leaf in leaves for plane in leaf.planes),
                 (low, high), any(a>b for a,b in zip(low,high)), expanded, arithmetic.work,
                 construction_bytes=arithmetic.memory)


def prepare(settings, scene, dispatch, prepared, recipes):
    if KEY not in settings:
        return {}
    if dispatch.profile != "production-v1":
        _fail("requires the production-v1 ordinary field renderer")
    if "analytic_surfaces" in settings:
        _fail("cannot be combined with all-object analytic_surfaces")
    roots = parse(settings[KEY], recipes, {o.geometry for o in scene.objects.values()})
    result = {}
    used_memory = used_work = 0
    for root in roots:
        remaining = replace(prepared.budget,
            max_memory_bytes=prepared.budget.max_memory_bytes-used_memory,
            max_evaluation_steps=prepared.budget.max_evaluation_steps-used_work)
        result[root] = field = construct(root, recipes, remaining)
        used_memory += field.construction_bytes
        used_work += field.rational_work
    return result


def compile_options(*, optimization, target="cs_6_0"):
    # These are the optimized ordinary and optional inline-ray roles covered
    # by the ordered scalar arithmetic contract. Other targets need their own
    # emitted-operation qualification; source parsing cannot grant it.
    if optimization not in ("O2", "O3") or target not in ("cs_6_0", "cs_6_5"):
        _fail("requires O2/O3 and the Common cs_6_0 or optional inline-ray cs_6_5 target")


def require_shader(shader, optimization):
    """Reject incompatible compiler overrides before cache or DXC access."""
    if MARKER not in shader.hlsl:
        return
    compile_options(optimization=optimization, target=shader.target)
    if shader.hlsl.count(MARKER) != 1:
        _fail("generated selected-field declaration must have one source identity")


def field_functions(field, prefix):
    """Private canonical copies: a shared unselected node keeps its old body."""
    names = {node.id: f"{prefix}{i}" for i,node in enumerate(field.nodes)}
    vector = lambda values: "float3("+",".join(map(literal,values))+")"
    output = []
    for node in field.nodes:
        p = node.parameters
        children = [names[name] for name in node.children]
        if node.op == "box":
            body = f"return sdBox(p,{vector(p['half_extents'])});"
        elif node.op == "intersection":
            body = f"return max({children[0]}(p),{children[1]}(p));"
        elif node.op == "translate":
            body = f"return {children[0]}(p-{vector(p['offset'])});"
        elif node.op == "scale":
            body = f"return {literal(p['attenuation'])}*{children[0]}(p*{vector(p['inverse'])});"
        else:
            c, s = literal(p["cos"]), literal(p["sin"])
            coordinates = {
                "x": f"p.x,{c}*p.y-{s}*p.z,{s}*p.y+{c}*p.z",
                "y": f"{c}*p.x+{s}*p.z,p.y,-{s}*p.x+{c}*p.z",
                "z": f"{c}*p.x-{s}*p.y,{s}*p.x+{c}*p.y,p.z",
            }[p["axis"]]
            body = f"return {children[0]}(float3({coordinates}));"
        output.append(f"float {names[node.id]}(float3 p){{{body}}}")
    return "\n".join(output), names[field.root]


def selection_function(selected, fields):
    # Constant words are shader literals, not a scene-table extension. A
    # direct indexed word load keeps routing bounded as root count grows.
    count = len(fields)
    words = [0]*((count+31)//32)
    for name in selected:
        index = fields[name]
        words[index//32] |= 1 << (index%32)
    return ("bool convexFieldSelected(uint field){"
            f"if(field>={count}u)return false;"
            f"static const uint selected[{len(words)}]={{"
            + ",".join(f"0x{x:08x}u" for x in words)
            + "};return ((selected[field>>5u]>>(field&31u))&1u)!=0u;}")


def evaluate(field, point):
    """Selected stock evaluator with canonical constants and original order."""
    import film_convex_runtime as fp
    values = []
    stack = [(field.root, tuple(map(fp.f32,point)), False)]
    while stack:
        name, point, leaving = stack.pop()
        node = field.by_id[name]
        params = node.parameters
        if leaving:
            if node.op == "intersection":
                b, a = values.pop(), values.pop()
                values.append(max(a,b))
            elif node.op == "scale":
                values[-1] = fp._mul(values[-1], params["attenuation"])
            continue
        if node.op == "box":
            q = tuple(fp._sub(abs(x),h) for x,h in zip(point,params["half_extents"]))
            positive = tuple(max(x,0.) for x in q)
            square = fp._add(fp._add(fp._mul(positive[0],positive[0]),
                                    fp._mul(positive[1],positive[1])),fp._mul(positive[2],positive[2]))
            values.append(fp._add(fp.f32(math.sqrt(square)),min(max(q),0.)))
            continue
        stack.append((name,point,True))
        if node.op == "intersection":
            stack.extend((child,point,False) for child in reversed(node.children))
            continue
        if node.op == "translate":
            point = tuple(fp._sub(x,y) for x,y in zip(point,params["offset"]))
        elif node.op == "scale":
            point = tuple(fp._mul(x,y) for x,y in zip(point,params["inverse"]))
        else:
            x,y,z = point
            c,s = params["cos"],params["sin"]
            if params["axis"] == "x":
                point = x,fp._sub(fp._mul(c,y),fp._mul(s,z)),fp._add(fp._mul(s,y),fp._mul(c,z))
            elif params["axis"] == "y":
                point = fp._add(fp._mul(c,x),fp._mul(s,z)),y,fp._add(fp._mul(-s,x),fp._mul(c,z))
            else:
                point = fp._sub(fp._mul(c,x),fp._mul(s,y)),fp._add(fp._mul(s,x),fp._mul(c,y)),z
        stack.append((node.children[0],point,False))
    return values[0]


def gradient(field, point, epsilon):
    """Exactly the six ordinary field samples; no clipping-plane normal."""
    import film_convex_runtime as fp
    delta = fp._mul(2.,epsilon)
    result = []
    for axis in range(3):
        hi, lo = list(point), list(point)
        hi[axis] = fp._add(hi[axis],delta)
        lo[axis] = fp._sub(lo[axis],delta)
        result.append(fp._sub(evaluate(field,hi),evaluate(field,lo)))
    return tuple(result)
