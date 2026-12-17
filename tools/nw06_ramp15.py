"""Editable affine packed-15 color ramp for the closed RDL3 texture owner."""

from dataclasses import dataclass
import re

from nw06_retained_contract import RAMP15, RAMP15_FIELDS


@dataclass(frozen=True)
class Ramp:
    width: int
    height: int
    low: tuple[int, int, int, int]
    high: tuple[int, int, int, int]
    origin: int
    step_x: int
    step_y: int


def read(node, version="1.0.0"):
    def field(name, bounds):
        tokens = node.params[name]
        if len(tokens) != 1 or not re.fullmatch(r"[+-]?[0-9]+", tokens[0]):
            raise ValueError(f"ramp15 {name} requires one decimal integer")
        raw = tokens[0]
        digits = raw.lstrip("+-").lstrip("0") or "0"
        if len(digits) > 19:
            raise ValueError(f"ramp15 {name} exceeds int64")
        value = int(digits) * (-1 if raw.startswith("-") else 1)
        if not bounds[0] <= value <= bounds[1]:
            raise ValueError(f"ramp15 {name} is outside {bounds}")
        return value

    if (node.operator_id, node.version, node.frequency, node.residency) != (
            RAMP15, version, "initialization", "logical") or node.inputs or node.history is not None:
        raise ValueError(f"ramp15 requires an input-free initialization/logical {version} source")
    if set(node.params) != set(RAMP15_FIELDS):
        raise ValueError("ramp15 requires exactly its thirteen integer parameters")
    values = {key: field(key, bounds) for key, bounds in RAMP15_FIELDS.items()}
    w, h = values["width"], values["height"]
    if (w & (w - 1)) or (h & (h - 1)):
        raise ValueError("ramp15 extents must be powers of two")
    return Ramp(w, h, *(tuple(values[f"{end}_{lane}"] for lane in "rgba")
                        for end in ("low", "high")),
                values["origin_q15"], values["step_x_q15"], values["step_y_q15"])


def owned_source(document):
    nodes = document.nodes
    ramps = [node for node in nodes.values() if node.operator_id == RAMP15 and node.version != "2.0.0"]
    if not ramps:
        return None

    def is_node(node, operator, version, frequency, residency):
        return node is not None and (
            node.operator_id, node.version, node.frequency, node.residency, node.history
        ) == (operator, version, frequency, residency, None)

    ramp = ramps[0]
    read(ramp)
    uses = [(node, port, upstream) for node in nodes.values()
            for port, upstream in node.inputs.items() if upstream[0] == ramp.node_id]
    presents = [node for node in nodes.values() if node.operator_id == "nw.render.present"]
    message = "ramp15 requires a sole closed retained_passes@3 texture owner, assembly@2 and Present@1"
    if len(nodes) != 4 or len(ramps) != 1 or len(uses) != 1 or len(presents) != 1:
        raise ValueError(message)
    render, port, upstream = uses[0]
    if (port != "texture" or upstream[1] != "out" or set(render.inputs) != {"texture", "mesh"} or
            not is_node(render, "nw.render.retained_passes", "3.0.0", "frame", "gpu")):
        raise ValueError(message)
    mesh_id, mesh_port = render.inputs["mesh"]
    mesh = nodes.get(mesh_id)
    present = presents[0]
    if (mesh_port != "out" or not is_node(mesh, "nw.mesh.assembly", "2.0.0", "initialization", "logical") or
            mesh.inputs or not is_node(present, "nw.render.present", "1.0.0", "frame", "gpu") or
            present.inputs != {"image": (render.node_id, "image")} or present.params):
        raise ValueError(message)
    return ramp


def ramp_body(ramp):
    def expand(color):
        return "uint4(" + ",".join(f"{(v << 7) | (v >> 1)}u" for v in color) + ")"

    # Integer affine evaluation for lattice texels. With admitted coefficients,
    # abs(origin) + abs(dx)*(width-1) + abs(dy)*(height-1) < INT32_MAX.
    return f"""int q={ramp.origin}+({ramp.step_x})*pixel.x+({ramp.step_y})*pixel.y;
    uint t=uint(clamp(q,0,32767));
    uint inv=min(32768u-t,32767u);
    uint4 c=2u*((({expand(ramp.low)}*inv)>>16u)+(({expand(ramp.high)}*t)>>16u));"""


def work_stage(ramp):
    from nw06_multipart_images import PACK, declaration, make_stage, shader

    entry = "RetainedImageWorkCS"
    body = ramp_body(ramp) + """
    uint2 packed=Pack15(c);
    Out[2u*i]=packed.x;Out[2u*i+1u]=packed.y;"""
    return make_stage(entry, (6, 7, 8), ramp.width * ramp.height,
                      shader(entry, (ramp.width, ramp.height), body, declaration(6, "Out") + PACK))
