"""Reconstruct ordinary neutral FHD variants and bind complete package ownership."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import struct

from nw13_audio import compile_to_nwas
from nw03_compiler import emit_semantic_graph_text, load_graph
from nw06_retained_geometry_recipe import relocate
from nw06_retained_geometry_wire import DEFORMED_TYPE
from nw20_composition import read as read_film
import nw05_optimizer as optimizer
import nw06_retained as retained
import nwp_package as nwp
import nwp_retained
from raster_shader_verify import role_contract
from release_sample_delivery import check_raster_program

EXTENT = (1920, 1080)
VIEWPORT = (420, 0, 1080, 1080)
NAMES = ("pre", "base", "edit", "linked")
SCENES = ("pre", "base", "edit")
TICKS = {"pre": (0,), "base": (0,), "edit": (0,), "linked": (0, 2400, 4800)}
FIXTURE = "fixtures/graphs/channels15/neutral-group-deformation.nwgraph"
TEMPLATE = (
    "fixtures/whole_film/projection-translation/neutral-film.nwgraph",
    "fixtures/whole_film/projection-translation/neutral-clock.song.json",
)
SOURCE_FILES = {name + ".nwgraph" for name in NAMES} | {"neutral-clock.song.json"}
VERSION = "1.8.2407.7"

def need(condition, reason):
    if not condition:
        raise ValueError("NW-247 grouped proof: " + reason)


def stage(root, output):
    fixture = root / FIXTURE
    templates = root / "fixtures/whole_film/projection-translation"
    output.mkdir(parents=True, exist_ok=False)
    for variant in SCENES:
        doc = load_graph(fixture)
        doc.settings.update(nw06_output_width="1920", nw06_output_height="1080")
        for name in ("mesh", "mesh_aux"):
            node = doc.nodes[name]
            recipe = json.loads(node.params["recipe"][0])
            for placement in recipe["placements"]:
                if variant == "pre":
                    placement["steps"] = [row for row in placement["steps"] if row["op"] not in ("bend", "perlin_displace")]
                elif variant == "edit":
                    if name == "mesh":
                        placement["steps"][0]["srt"][0] = 9 / 8
                    else:
                        placement["steps"][2]["amplitude"] = [0, 0, 0]
            node.params["recipe"] = [json.dumps(recipe, separators=(",", ":"))]
        (output / (variant + ".nwgraph")).write_text(emit_semantic_graph_text(doc), encoding="utf8", newline="\n")
    master = load_graph(templates / "neutral-film.nwgraph")
    score = json.loads((templates / "neutral-clock.song.json").read_bytes())
    score["duration_ticks"] = 7200
    score_bytes = (json.dumps(score, sort_keys=True, separators=(",", ":"))+"\n").encode()
    (output / "neutral-clock.song.json").write_bytes(score_bytes)
    master.nodes["score"].params["sha256"] = [sha256(compile_to_nwas(score)).hexdigest()]
    template = master.nodes.pop("plate")
    master.layout.pop("plate")
    previous = "clips"
    for label, child in [("baseline", "base"), ("edit", "edit"), ("return", "base")]:
        clip = deepcopy(template)
        clip.node_id = label
        clip.params = dict(production=[child + ".nwgraph"],duration=["2400"],local_start=["0"],label=[label])
        clip.inputs = {"previous": (previous, "out")}
        master.nodes[label] = clip
        previous = label
    master.nodes["sequence"].inputs["clips"] = (previous, "out")
    (output / "linked.nwgraph").write_text(emit_semantic_graph_text(master), encoding="utf8", newline="\n")
    return output



def check_sources(root, candidate, expected):
    stage(root, expected)
    need({x.name for x in candidate.iterdir()} == SOURCE_FILES, "incomplete source inventory")
    for name in sorted(SOURCE_FILES):
        path = candidate / name
        need(path.is_file() and not path.is_symlink() and path.stat().st_size <= 128*1024 and
             path.read_bytes() == (expected/name).read_bytes(), "different neutral source " + name)


def direct_program(path, model):
    document = load_graph(path)
    optimized = optimizer.optimize_graph(document)
    source = optimized.materialize_document(apply_accepted_fusions=False)
    scene = retained.read(source)
    need(scene.viewport == VIEWPORT and scene.deformed and scene.duration == 2400 and
         scene.triangles == (100, 328), "direct geometry/viewport scope differs")
    leaf = retained.lower_program(source, EXTENT)
    rows = []
    generated = []
    need(len(model.shaders) == len(leaf.shaders), "unexpected direct shader inventory")
    for actual, role in zip(model.shaders, leaf.shaders, strict=True):
        spec = role.generated
        need(actual == nwp.ShaderRecord(role.shader_id, spec.entry_point, spec.target, actual.blob,
            role.root_signature_id, spec.family, *spec.thread_group), "direct shader/role binding differs")
        generated.append(spec)
        rows.append(dict(shader_id=actual.shader_id, entry_point=spec.entry_point, target=spec.target,
                         family=spec.family, hlsl_sha256=spec.hlsl_sha256, blob=actual.blob,
                         measured_dxc_version=model.capability.toolchain_dxc_version))
    expected = retained.build_package(source, rows, EXTENT, semantic_digest=optimized.ir_sha256(),
                                      allow_test_payloads=False)
    need(nwp.encode_package(expected) == nwp.encode_package(model), "direct package differs from ordinary lowering")
    return tuple(generated)


def package_roles(model, ownership):
    resources = {r.resource_id: r for r in model.resources}
    captures = []
    draw_owners = set()
    for bank in ownership.banks:
        need(bank.version == 6 and (bank.width, bank.height) == EXTENT and len(bank.rows) == 8,
             "unexpected group bank")
        draw_owners.add(bank.table)
        vb, ib = bank.rows[0].vertex, bank.rows[0].index
        roles = [(vb, 0, "vertices", "receiver_vertices", 2, 41088, "DXGI_FORMAT_R32G32B32A32_FLOAT"),
                 (ib, 0, "indices", "receiver_indices", 3, 5136, "DXGI_FORMAT_R32_UINT")]
        for i, row in enumerate(bank.rows):
            group = i % 2
            need((row.vertex, row.index, row.first_index, row.index_count) ==
                 (vb, ib, 300 if group else 0, 984 if group else 300) and row.vertex_count == 1284 and
                 row.reserved[0] == group and row.first_instance == 0 and row.instance_count == 1,
                 "draw-range geometry differs")
            roles.append((row.arguments, i, "arguments", "arguments", 7, 20, "DXGI_FORMAT_R32_UINT"))
        for resource, ordinal, role, name, slot, length, format_id in roles:
            r = resources[resource]
            need(resource in bank.resources and (r.name, r.kind, r.usage, r.binding_slot, r.binding_space,
                 r.size_bytes, r.format, r.pass_family) == (name, "buffer", "uav", slot, 0, length,
                 format_id, "compute.nw06.retained_init.v6"), "grouped buffer descriptor differs")
            captures.append(dict(owner=bank.table, resource=resource, role=role, ordinal=ordinal,
                                 bytes=length, file=f"grouped_{bank.table}_{role}_{ordinal}.bin"))
    need(len(draw_owners) == len(ownership.banks) and
         len(set(r["resource"] for r in captures)) == len(captures), "grouped owners or ranges overlap")
    return sorted(captures, key=lambda r: (r["owner"], {"vertices":0, "indices":1, "arguments":2}[r["role"]],
                                            r["ordinal"]))


def bind_packages(sources, packages, *, development=False):
    result = {}
    for name in NAMES:
        path = packages / (name + ".nwp")
        need(path.is_file() and not path.is_symlink() and 0 < path.stat().st_size <= 4*1024**2,
             "invalid exact package size: " + name)
        raw = path.read_bytes()
        model = nwp.decode_package(raw, allow_dev=development)
        proof = nwp_retained.parse_ownership(model)
        linked = name == "linked"
        flags = (0 if development else 1) | (nwp.AUDIO_EXTENSION_FLAG if linked else 0)
        need(nwp.encode_package(model) == raw and model.flags == flags and
             len(proof.banks) == (2 if linked else 1) and len(model.shaders) == (77 if linked else 38),
             "ordinary authored package type or inventory differs: " + name)
        if not development:
            need(model.capability.toolchain_dxc_version == VERSION and
                 model.capability.toolchain_identity == "dxc:" + VERSION, "foreign Windows release compiler")
        document_path = sources / (name + ".nwgraph")
        if linked:
            document = load_graph(document_path)
            film = read_film(document)
            need(film.end == film.score_end == 7200 and not film.titles and
                 model.audio_song == film.score and
                 [(c.start,c.end,c.local_start) for c in film.clips] == [(0,2400,0),(2400,4800,0),(4800,7200,0)],
                 "whole film clock or neutral score differs")
            generated = check_raster_program(document, film, model)
            a, b, a2 = [model.frame[lo:hi] for lo,hi in proof.body_spans]
            need(a == a2 and a != b, "linked baseline does not re-enter the original owner")
            expected_values = []
            for direct, bank in zip(("base", "edit"), proof.banks, strict=True):
                earlier = result[direct]["model"]
                expected_values.extend(relocate(p.value, {10:bank.table}) for p in earlier.parameters
                                       if p.type == DEFORMED_TYPE)
            need([p.value for p in model.parameters if p.type == DEFORMED_TYPE] == expected_values,
                 "linked typed recipes differ from direct after relocation")
        else:
            generated = direct_program(document_path, model)
            need(not model.audio_song and len(proof.body_spans) == 1, "direct scope unexpectedly linked")
        for spec in generated:
            role_contract(spec.entry_point, spec.target, spec.thread_group, spec.family)
        need(sum(p.type == DEFORMED_TYPE for p in model.parameters) == 2*len(proof.banks),
             "wrong count of deformed sidecars")
        result[name] = dict(model=model, generated=generated, geometry=package_roles(model, proof),
                            sha256=sha256(raw).hexdigest(), graph_sha256=sha256(document_path.read_bytes()).hexdigest())
    return result


def expected_args(row):
    count, first = (300,0) if row["ordinal"] % 2 == 0 else (984,300)
    return struct.pack("<5I", count, 1, first, 0, 0)
