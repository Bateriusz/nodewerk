"""Neutral editable source12 operands shared by engine contract controls."""
from copy import deepcopy
import json
from pathlib import Path

import nw03_compiler as compiler

ROOT = Path(__file__).resolve().parents[1]
IDENTITY = [1, 1, 1, 0, 0, 0, 0, 0, 0]


def put(node, name, value):
    node.params[name] = [json.dumps(value, separators=(",", ":"))]


def program(document):
    return json.loads(document.nodes["render"].params["surface_program"][0])


def composition_document():
    base = compiler.load_graph(ROOT / "fixtures/graphs/channels15/neutral-group-deformation.nwgraph")
    document = deepcopy(base)
    document.nodes.clear()
    render = deepcopy(base.nodes["render"])
    render.version = "12.0.0"
    render.inputs.clear()
    for name in ("receiver_materials", "sampling"):
        del render.params[name]
    document.nodes["render"] = render
    document.nodes["present"] = deepcopy(base.nodes["present"])
    materials = []
    for i, ident in enumerate((307, 71, 70)):
        node = deepcopy(base.nodes["mesh"])
        node.node_id = f"geometry{i}"
        if i:
            node.version = "3.0.0"
            recipe = dict(version=3, prototypes=[dict(id=1, kind="box", tessellation=[1, 1, 1],
                flags=1, srt=IDENTITY)], placements=[dict(prototype=1, material=ident, source_pass=0, steps=[])],
                transform=([32,32,32,0,0,0,0,0,0] if i == 2 else IDENTITY))
            put(node, "recipe", recipe)
        document.nodes[node.node_id] = node
        render.inputs[f"geometry_{i}"] = (node.node_id, "out")
        image = deepcopy(base.nodes["pattern"])
        image.node_id = f"image{i}"
        document.nodes[image.node_id] = image
        render.inputs[f"image_{i}"] = (image.node_id, "out")
        materials.append(dict(id=ident, role="unlit_mul2" if i == 2 else "lit_mul2", image=i,
            base_rgb=[.125,.25,.5] if i != 2 else [.25,.25,.25], post_rgb=[.5,.5,-0.0] if i == 2 else [.5,.5,.5],
            sampling="uv0_point_wrap_nomip_v1" if i == 2 else "uv0_wrap_trilinear_v1" if i else "uv0_wrap_aniso4_v1",
            cull="front" if i == 2 else "back"))
    for i in range(6):
        model = deepcopy(base.nodes["motion"])
        model.node_id = f"model{i}"
        recipe = json.loads(model.params["transforms"][0])
        recipe["stages"][0]["translation"] = [i-3, 0, 0]
        put(model, "transforms", recipe)
        document.nodes[model.node_id] = model
        render.inputs[f"model_{i}"] = (model.node_id, "out")
    rows = [dict(id=i+1, position=[-2+i*2, 3, -2], rgb=[1,1,1], gain=.5, range=16, shadow=i != 1)
            for i in range(3)]
    put(render, "lights", dict(rows=rows, shadow_size=512, shadow_near=.125, shadow_bias=.001))
    put(render, "surface_program", dict(version=1, materials=materials, batches=[
        dict(geometry=0, material=307, models=[0], casts_shadow=True),
        dict(geometry=1, material=71, models=[1,2,3,4,5], casts_shadow=True),
        dict(geometry=2, material=70, models=[0], casts_shadow=False)]))
    return document


def moving_composition_document():
    document = composition_document()
    for i in range(1, 6):
        node = document.nodes[f"model{i}"]
        recipe = json.loads(node.params["transforms"][0])
        recipe["stages"][0]["terms"] = [dict(channel="transform.position", interpolation="linear",
            phase=dict(multiply=16, add=0, repeat=False), gain=1,
            keys=[[0, [0,0,0]], [1, [i*.125,(i%2)*.25,0]]])]
        put(node, "transforms", recipe)
    return document


def linked_composition(folder, make_document=moving_composition_document):
    """Ordinary FHD A/B/A with two source-selected banks and a neutral score."""
    from hashlib import sha256
    import nw13_audio
    from test_nw06_retained_film import structural_program
    folder.mkdir(parents=True, exist_ok=True)
    first = make_document()
    first.nodes["render"].params["duration_ticks"] = ["4000"]
    sibling = deepcopy(first)
    recipe = json.loads(sibling.nodes["model3"].params["transforms"][0])
    recipe["stages"][0]["terms"][0]["gain"] = 1.125
    put(sibling.nodes["model3"], "transforms", recipe)
    for name, document in (("first.nwgraph", first), ("sibling.nwgraph", sibling)):
        document.settings.update(nw06_output_width="1920", nw06_output_height="1080")
        (folder/name).write_text(compiler.emit_semantic_graph_text(document), encoding="utf-8")
    fixtures = ROOT/"fixtures/whole_film/projection-translation"
    master = compiler.load_graph(fixtures/"neutral-film.nwgraph")
    template = master.nodes.pop("plate")
    previous = "clips"
    for name, target in (("first", "first.nwgraph"), ("sibling", "sibling.nwgraph"), ("return", "first.nwgraph")):
        clip = deepcopy(template); clip.node_id = name
        clip.params = {"production": [target], "duration": ["1000"], "local_start": ["0"], "label": [name]}
        clip.inputs = {"previous": (previous, "out")}
        master.nodes[name] = clip; previous = name
    master.nodes["sequence"].inputs["clips"] = (previous, "out")
    song = json.loads((fixtures/"neutral-clock.song.json").read_bytes())
    song["duration_ticks"] = 3000
    score = nw13_audio.compile_to_nwas(song)
    (folder/"neutral-clock.song.json").write_text(json.dumps(song), encoding="utf-8")
    master.nodes["score"].params["sha256"] = [sha256(score).hexdigest()]
    path = folder/"neutral-film.nwgraph"
    path.write_text(compiler.emit_semantic_graph_text(master), encoding="utf-8")
    return structural_program(compiler.load_graph(path), (1920,1080))
