"""Disposable complete-source and actual Studio authoring controls."""
from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/ci")]
import nw03_compiler as compiler
import nw06_retained as retained
import nw06_retained_surface_shaders as shaders
import theta_ordered_surfaces_source as source

SOURCE_SHA = "18c9109b947e719fa214a68fc94f0e7ca20179ced9d9803fd0570ae98ebbfc74"
MANIFEST_SHA = "87b9d0bc4bf481712fc2887b82f263ed21e49472e1802a2a1b3b0f19a20f88d4"
ORIGINAL_URL = ("https://raw.githubusercontent.com/farbrausch/fr_public/"
    "8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/data/theta/theta_final.k")


def need(condition, reason):
    if not condition:
        raise ValueError("ordered surface source: " + reason)


def put_json(document, node, key, value):
    document.nodes[node].params[key] = [json.dumps(value, separators=(",", ":"), allow_nan=False)]


def stage_sources(original, folder):
    document, receipt = source.source_graph(original)
    folder.mkdir()
    graph = folder / "counterorbit.nwgraph"
    graph.write_text(compiler.emit_semantic_graph_text(document), encoding="utf-8", newline="\n")
    need(sha256(graph.read_bytes()).hexdigest() == SOURCE_SHA, "complete preregistered source changed")
    receipt["source_sha256"] = SOURCE_SHA
    (folder / "source.json").write_text(json.dumps(receipt, indent=2, sort_keys=True)+"\n", encoding="utf-8", newline="\n")
    control = front_control()
    (folder / "front.nwgraph").write_text(compiler.emit_semantic_graph_text(control), encoding="utf-8", newline="\n")
    return graph


def front_control():
    """An admitted neutral foreground shell makes the two pass orders differ."""
    document = compiler.load_graph(ROOT / "fixtures/graphs/channels15/neutral-ordered-surfaces.nwgraph")
    model = deepcopy(document.nodes["surface_motion"])
    model.node_id = "foreground_motion"
    value = json.loads(model.params["transforms"][0])
    value["stages"][0]["translation"] = [0, 0, -4]
    model.params["transforms"] = [json.dumps(value, separators=(",", ":"))]
    document.nodes[model.node_id] = model
    document.nodes["render"].inputs["model_1"] = (model.node_id, "out")
    batches = json.loads(document.nodes["render"].params["instances"][0])
    batches["batches"][1].update(model=1, batch_scale=2)
    put_json(document, "render", "instances", batches)
    for node, color in (("image2", [100, 20, 10, 255]), ("image3", [0, 0, 0, 255])):
        recipe = json.loads(document.nodes[node].params["recipe"][0])
        recipe["branches"][0].update(base_rgba8=color, rectangles=[dict(center=[.5, .5],
            radius=[0, 0], half_size=[.5, .5], rgba8=color, alpha=0, power=1)])
        put_json(document, node, "recipe", recipe)
    retained.read(document)
    return document


def edit_cases():
    # Each invalid edit crosses an existing source admission boundary.
    # Each positive edit remains within the same complete editable closure.
    return (
        ("light", "render", "lights", lambda r: r["rows"][0].update(gain=r["rows"][0]["gain"]*.75),
         lambda r: r["rows"][0].update(gain=5)),
        ("shell-count", "render", "instances", lambda r: r["batches"][4].update(count=6),
         lambda r: r["batches"][4].update(count=33)),
        ("shell-extrusion", "render", "instances", lambda r: r["batches"][4].update(normal_step=.0025),
         lambda r: r["batches"][4].update(normal_step=.011)),
        ("uv", "shell", "recipe", lambda r: r["uv_offset"].__setitem__(0, r["uv_offset"][0]+.03125),
         lambda r: r.update(uv_scale=9)),
        ("body-level", "body", "recipe", lambda r: r.update(levels=2), lambda r: r.update(levels=4)),
        ("body-scale", "render", "instances", lambda r: r["batches"][0].update(batch_scale=r["batches"][0]["batch_scale"]*.99),
         lambda r: r["batches"][0].update(batch_scale=97)),
        ("image", "sparkles0", "recipe", lambda r: r["branches"][0]["rectangles"][0].update(alpha=.45),
         lambda r: r.update(width=16)),
        ("model", "surface_motion_0", "transforms", lambda r: r["stages"][0]["scale"].__setitem__(0, r["stages"][0]["scale"][0]*.99),
         lambda r: r["stages"][0]["scale"].__setitem__(0, 0)),
    )


def studio_roundtrips(graph, folder):
    from nw08_studio import GraphEditorSession
    folder.mkdir()
    session = GraphEditorSession.open(graph)
    need(session.semantic_digest_canonical, "Studio did not use the verified native semantic helper")
    before = session.semantic_digest
    base = compiler.emit_semantic_graph_text(session.document)
    kernels = {kind: sha256(shaders.prototype_kernel(kind).encode()).hexdigest() for kind in ("box", "sphere")}
    original = retained.lower_program(session.document)
    original_data = {p.parameter_id: sha256(p.value).hexdigest() for p in original.parameters if p.parameter_id in (152, 153)}
    records = []
    for name, node, key, valid_edit, invalid_edit in edit_cases():
        value = json.loads(session.document.nodes[node].params[key][0])
        bad = deepcopy(value)
        invalid_edit(bad)
        generation = session.snapshot_generation
        rejected = session.set_parameter(node, key, json.dumps(bad, separators=(",", ":")))
        need(not rejected.valid and rejected.semantic_digest == before and session.snapshot_generation == generation
             and compiler.emit_semantic_graph_text(session.document) == base and not session.undo_available,
             "Studio did not transactionally reject " + name)
        valid_edit(value)
        edited = session.set_parameter(node, key, json.dumps(value, separators=(",", ":")))
        need(edited.valid and edited.semantic_digest != before and session.semantic_digest_canonical,
             "Studio did not apply canonical " + name)
        path = session.save(folder / (name+".nwgraph"))
        reopened = GraphEditorSession.open(path)
        need(reopened.semantic_digest_canonical and reopened.semantic_digest == edited.semantic_digest
             and json.loads(reopened.document.nodes[node].params[key][0]) == value,
             "Studio did not preserve the saved " + name)
        program = retained.lower_program(reopened.document)
        actual = {kind: sha256(next(r.generated.hlsl for r in program.shaders if r.shader_id == ident).encode()).hexdigest()
                  for kind, ident in (("box", 605), ("sphere", 606))}
        need(actual == kernels, "prototype edit changed a fixed generic kernel")
        data = {p.parameter_id: sha256(p.value).hexdigest() for p in program.parameters if p.parameter_id in (152, 153)}
        need((data != original_data) == (name in ("uv", "body-level")), "unexpected prototype data edit")
        restored = session.undo()
        need(restored.valid and restored.semantic_digest == before and session.semantic_digest_canonical
             and compiler.emit_semantic_graph_text(session.document) == base and not session.undo_available,
             "Studio did not undo " + name)
        records.append(dict(name=name, node=node, parameter=key, before=before, edited=edited.semantic_digest,
            reopened=reopened.semantic_digest, undone=restored.semantic_digest, rejected_diagnostics=len(rejected.diagnostics),
            saved_sha256=sha256(path.read_bytes()).hexdigest(), kernels=actual, prototype_payloads=data))
    return dict(graph_sha256=sha256(graph.read_bytes()).hexdigest(), canonical_nw02=True, cases=records)
