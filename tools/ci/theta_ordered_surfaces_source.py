"""Explicit pinned Counterorbit source exercise for the complete RDL7 shot.

This opt-in receiver helper reads one authenticated original project and the
already-qualified two-group source graph. It emits an ordinary editable graph,
never a final mesh/image, renderer override or original-project carrier.
"""
from argparse import ArgumentParser
from copy import deepcopy
from hashlib import sha256
import json
import math
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import nw03_compiler as compiler
import nw06_retained as retained

PROJECT_SHA = "abe5e5e1cfb4a92635a1ba7a6e607c2b187f582ab87cf909d5d18b36d30c2f48"
REFERENCE_SHA = "d9c5360d8cc30ebd150b0ca36405178fb59319c8fc6b9967c698126f16a2db08"
REFERENCE = ROOT / "fixtures/graphs/channels15/source-two-group.nwgraph"
# Exact operator record spans in that authenticated project. Names, links and
# animation bytes are included in each receipt, not copied into the graph.
RECORDS = {
    82: (11004, 11068, 132),
    85: (11244, 11308, 132),
    94: (12004, 12104, 165),
    95: (12104, 12204, 165),
    104: (12772, 12896, 149),
    107: (13044, 13168, 149),
    117: (13844, 13952, 129),
    119: (14028, 14096, 135),
    123: (14320, 14416, 136),
    164: (17952, 18304, 208),
    166: (18656, 18724, 33),
    167: (18724, 18792, 33),
    178: (19888, 19988, 57),
    179: (19988, 20088, 57),
    219: (23968, 24332, 208),
    221: (24684, 25056, 208),
    568: (71148, 71244, 136),
    569: (71244, 71344, 196),
    573: (71580, 71680, 196),
    574: (71680, 71836, 195),
    576: (71928, 72024, 136),
    581: (72356, 72452, 194),
    582: (72452, 72608, 195),
    584: (72708, 72900, 195),
}


def need(ok, reason):
    if not ok:
        raise ValueError("Counterorbit ordered surfaces: " + reason)


def f32(x):
    return struct.unpack("<f", struct.pack("<f", x))[0]


def rgba(word):
    return [(word >> n) & 255 for n in (16, 8, 0, 24)]


def source_records(path):
    data = path.read_bytes()
    need(len(data) == 1276504 and sha256(data).hexdigest() == PROJECT_SHA, "pinned project bytes differ")
    result, receipts = {}, []
    for ordinal, (start, end, expected_class) in RECORDS.items():
        raw = data[start:end]
        header = struct.unpack_from("<13I", raw)
        need(header[0] == expected_class, "operator class differs")
        cursor = 52
        for _ in range(1 + ((header[6] >> 12) & 15)):
            count, = struct.unpack_from("<I", raw, cursor)
            cursor += 4 + 4*((count+3)//4)
            need(cursor <= len(raw), "operator string exceeds its pinned span")
        count = header[6] & 255
        need(cursor + 4*count <= len(raw), "operator parameters exceed its pinned span")
        words = struct.unpack_from(f"<{count}I", raw, cursor)
        floats = struct.unpack_from(f"<{count}f", raw, cursor)
        result[ordinal] = (words, floats, raw)
        receipts.append(dict(operator=ordinal, start=start, end=end, sha256=sha256(raw).hexdigest()))
    return result, receipts


def repeated_y(turns, count):
    angle = f32(turns*f32(math.tau))
    sine, cosine = f32(math.sin(angle)), f32(math.cos(angle))
    step = ((cosine, 0., -sine), (0., 1., 0.), (sine, 0., cosine))
    result = []
    matrix = ((1., 0., 0.), (0., 1., 0.), (0., 0., 1.))
    for _ in range(count):
        result.append(matrix)
        matrix = tuple(tuple(f32(f32(f32(matrix[i][0]*step[0][j]) +
                    f32(matrix[i][1]*step[1][j])) + f32(matrix[i][2]*step[2][j]))
                    for j in range(3)) for i in range(3))
    return tuple(result)


def authored_screen_layers(path):
    """Keep the existing authored fade authority across full-source adoption.

    The historical production stores it inside production JSON; the retained
    renderer exposes the same value directly. Neither path infers new keys or
    coefficients from native pixels.
    """
    document = compiler.load_graph(path)
    render = document.nodes.get("render")
    if render is not None and render.operator_id == "nw.render.retained_passes" and render.version == "10.0.0":
        need("film" not in document.nodes and "screen_layers" in render.params,
             "ambiguous or missing retained subtract authority")
        return json.loads(render.params["screen_layers"][0])
    film = document.nodes.get("film")
    need(film is not None and "production" in film.params, "missing historical subtract authority")
    return json.loads(film.params["production"][0])["screen_layers"]


def source_graph(project):
    records, receipts = source_records(project)
    w = lambda i: records[i][0]
    f = lambda i: records[i][1]
    need(sha256(REFERENCE.read_bytes()).hexdigest() == REFERENCE_SHA, "two-group authority differs")
    need(w(82) == w(85) == (27,20) and w(117)[:4] == (1,1,1,10) and w(119) == (0,0x3f800000,3),
         "prototype source operation differs")
    need(w(94) == w(95) and w(94)[10] == 1 and w(104)[:9] == w(107)[:9]
         and w(104)[10:] == w(107)[10:] and (w(104)[9],w(107)[9]) == (21,7), "shell controls differ")
    need([(w(i)[0], w(i)[48], w(i)[49]) for i in (164,221,219)] ==
         [(0x300,1,0),(0x2202,16385,0),(0x2202,16385,1)], "material pass policy differs")
    need(w(581)[9] == 3 and all(w(i)[0] == w(i)[1] == 9 for i in (166,167)), "instance or image domain differs")
    doc = compiler.load_graph(REFERENCE)
    doc.settings.update(nw06_output_width="1920",nw06_output_height="1080")
    render = doc.nodes["render"]
    render.version = "10.0.0"
    def add(name, template, field, value, version=None):
        node = deepcopy(doc.nodes[template]); node.node_id = name
        node.params = {field: [json.dumps(value,separators=(",",":"),allow_nan=False)]}
        if version is not None: node.version = version
        doc.nodes[name] = node
        return node
    def set_json(name, value): render.params[name] = [json.dumps(value,separators=(",",":"),allow_nan=False)]
    add("body", "mesh", "recipe", dict(version=4,kind="box",levels=w(119)[2]), "4.0.0")
    add("shell", "mesh", "recipe", dict(version=4,kind="sphere",sectors=w(82)[0],stacks=w(82)[1],
        uv_scale=f(94)[1],uv_offset=f(94)[7:10]), "4.0.0")
    render.inputs.update(body=("body","out"), shell=("shell","out"))
    for name, flat, rectangle in (("sparkles0",167,179),("sparkles1",166,178)):
        params = f(rectangle)
        need(w(rectangle)[9:] == (1,0) and params[:2] == (.5,.5) and params[2:4] == (.25,.25),
             "wrapped glow rectangle extends beyond the selected source contract")
        image = dict(width=1<<w(flat)[0],height=1<<w(flat)[1],branches=[dict(base_rgba8=rgba(w(flat)[2]),
            rectangles=[dict(center=params[:2],radius=params[2:4],half_size=params[4:6],rgba8=rgba(w(rectangle)[6]),
                             alpha=params[7],power=params[8])],transforms=[])],blur=[0,0],transforms=[])
        add(name,"pattern","recipe",image)
    render.inputs.update(texture_add=("sparkles0","out"),texture_add_aux=("sparkles1","out"))
    materials=json.loads(render.params["receiver_materials"][0])
    for row in materials["rows"]: row["role"]="lit"
    materials["version"]=3
    materials["rows"].extend((dict(id=164,role="opaque",rgb8=rgba(w(164)[28])[:3]),
        dict(id=221,role="additive",**{"pass":0},texture_input="texture_add"),
        dict(id=219,role="additive",**{"pass":1},texture_input="texture_add_aux")))
    set_json("receiver_materials",materials)
    clock=json.loads(doc.nodes["motion"].params["transforms"][0])["clock"]
    def stage(scale=1., rotation=(0,0,0), translation=(0,0,0), spin=0.):
        terms=[]
        if spin:
            terms=[dict(channel="transform.rotation",interpolation="linear",phase=dict(multiply=1,add=0,repeat=False),
                        gain=spin,keys=[[0,[0,0,0]],[1,[1,1,1]]])]
        return dict(scale=[scale]*3,rotation_turns=rotation,translation=translation,terms=terms)
    matrices=repeated_y(f(581)[4],w(581)[9])
    model_rows=[[stage(f(576)[1],spin=1.)]]
    representation=[]
    for matrix in matrices:
        # Affine2 stores an Euler angle. The source repeats matrices; expose
        # that residual explicitly to the independent numeric receiver.
        angle=f32(math.atan2(matrix[2][0],matrix[0][0])/math.tau)
        model_rows.append([stage(f(568)[1],translation=f(574)[6:9],spin=1.),stage(rotation=(0,angle,0))])
        representation.append(dict(source_matrix=matrix,authored_turn=angle))
    background_spin, = struct.unpack_from("<f", records[584][2], 156)
    need(background_spin == f32(.1), "background animation scalar differs")
    model_rows.append([stage(spin=background_spin)])
    for i, stages in enumerate(model_rows):
        name=f"surface_motion_{i}"
        add(name,"motion","transforms",dict(version=2,clock=clock,stages=stages))
        render.inputs[f"model_{i}"]=(name,"out")
    batches=[dict(prototype="body",material=164,model=i,count=1,batch_scale=1) for i in range(4)]
    def shell(model,material,count,scale,inner=1):
        return dict(prototype="shell",material=material,model=model,count=count,batch_scale=scale,
                    normal_step=f(104)[16],rotation_step_turns=f(104)[3:6],inner_scale=inner)
    batches.append(shell(4,221,w(107)[9],f(584)[0]))
    batches.extend(shell(i,219,w(104)[9],1,f(123)[1]) for i in range(4))
    set_json("instances",dict(version=1,batches=batches))
    original_lights=json.loads(render.params["lights"][0])
    light_rows=[]
    for copy,matrix in enumerate(matrices):
        for operator in (573,569):
            values=f(operator);words=w(operator);point=values[3:6]
            position=[f32(f32(f32(point[0]*matrix[0][k])+f32(point[1]*matrix[1][k]))+f32(point[2]*matrix[2][k])) for k in range(3)]
            light_rows.append(dict(id=operator+1000*copy,position=position,rgb=[x/255 for x in rgba(words[8])[:3]],
                                   gain=values[9],range=values[10],shadow=bool(words[6]&2)))
    for operator in (587,583):
        source=next(row for row in original_lights["rows"] if row["id"]==operator)
        light_rows.append({key:value for key,value in source.items() if key not in ("kind","rotation_turns")})
    original_lights["rows"]=light_rows;set_json("lights",original_lights)
    # The current editable #237 source remains the authority for local tick
    # subtraction. This does not infer a curve from its rendered appearance.
    set_json("screen_layers",authored_screen_layers(ROOT/"samples/theta/counterorbit.nwgraph"))
    scene=retained.read(doc);program=retained.lower_program(doc)
    counts=tuple(map(len,(program.resources,program.parameters,program.initialization,program.frame_body,program.roots,program.shaders)))
    need(counts==(102,13,760,393,20,212),"actual six-array source ledger differs")
    need(scene.triangles==(5120,72,768,1134) and sum(r["count"] for r in scene.surfaces)==95
         and sum(len(g["placements"]) for g in scene.assembly)==46 and len(scene.lights["rows"])==8,
         "complete source inventory differs")
    receipt=dict(project_sha256=PROJECT_SHA,reference_sha256=REFERENCE_SHA,records=receipts,
        geometry_placements=141,materials=[307,310,164,221,219],images=[1024,1024,512,512],lights=8,
        shadow_mask=scene.shadow_mask,triangles=scene.triangles,six_arrays=counts,
        repeated_matrix_to_euler=representation,source_order_policy="opaque, additive pass0, additive pass1",
        adaptation="fixed eight authored contributions; source light culling and allocator-dependent pass0 ties remain qualified adaptations")
    return doc,receipt


def main(argv=None):
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("--project",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args(argv)
    document,receipt=source_graph(args.project)
    text=compiler.emit_semantic_graph_text(document)
    args.out.parent.mkdir(parents=True,exist_ok=True);args.out.write_text(text,encoding="utf-8",newline="\n")
    receipt["source_sha256"]=sha256(args.out.read_bytes()).hexdigest()
    args.out.with_suffix(".source.json").write_text(json.dumps(receipt,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    print(json.dumps({key:receipt[key] for key in ("source_sha256","geometry_placements","triangles","six_arrays")},sort_keys=True))


if __name__=="__main__":
    main()
