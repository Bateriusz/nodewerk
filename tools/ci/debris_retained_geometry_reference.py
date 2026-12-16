"""Independent source equations for the 48 by 27 retained geometry observation."""
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
import json
import math
from pathlib import Path
import struct

import nw03_compiler as compiler
import nw06_retained as retained
import nw06_retained_mesh as mesh
from nw06_raster import rotation

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "fixtures/nw06/retained-clothing/dual-receiver-fhd.nwgraph"
FIXTURE_SHA256 = "2d63ab5c420214fc68d6eb8f46a419001afdc869fac6909c77cf5299c629a6fe"
EXTENT = (48, 27)
TICKS = (0, 634587, 705096, 0)
RENDERER = "nw.render.retained_passes"
INIT_FILES = {
    "producer_0_vertices.bin": 1152, "producer_0_indices.bin": 144,
    "producer_1_vertices.bin": 9216, "producer_1_indices.bin": 1152,
    "receiver_vertices.bin": 1536, "receiver_indices.bin": 288, "attributes.bin": 64,
}
POSE_BYTES = 128
IMAGE_BYTES = 16 * math.prod(EXTENT)


def require(condition, message):
    if not condition:
        raise ValueError("retained geometry: " + message)


def neutral_document():
    source = FIXTURE.read_bytes()
    require(sha256(source).hexdigest() == FIXTURE_SHA256, "neutral source fixture changed")
    document, diagnostics = compiler.parse_graph_text(source.decode("utf-8"))
    require(not diagnostics, f"neutral source admission failed: {diagnostics}")
    for key, value in zip(("nw06_output_width", "nw06_output_height"), EXTENT, strict=True):
        document.settings[key] = str(value)
    parameter = document.nodes["fragments_aux"].params["recipe"]
    fragments = json.loads(parameter[0])
    require(fragments["branches"][0]["uv_source"] == "position", "auxiliary UV source changed")
    fragments["branches"][0]["uv_source"] = "uv"
    parameter[0] = json.dumps(fragments, separators=(",", ":"))
    return document


def source_text(document, mode):
    literal = compiler.emit_semantic_graph_text(document)
    token = RENDERER + "@2.0.0"
    require(literal.count(token) == 1, "neutral literal renderer is missing or ambiguous")
    require(mode in ("literal", "recipe"), "unknown source mode")
    selected = literal if mode == "literal" else literal.replace(token, RENDERER + "@8.0.0", 1)
    return selected.encode("utf-8")


def triangle_normal(points, indices):
    a, b, c = (points[i] for i in indices)
    return mesh.cross(mesh.sub(b, a), mesh.sub(c, a))


def unit(vector):
    return mesh.unit(vector), mesh.dot(vector, vector)


def vertex(point, normal, uv):
    direction, condition = unit(normal)
    return (*point, *direction, *uv[:2]), condition


def producer_vertices(producer):
    geometry = producer.assembly
    active = {(placement, face.source_face): face for _, placement, face in mesh.assembly_faces(geometry)}
    rows = []
    for placement, source_face, corners in producer.triangles:
        face = active[placement, source_face]
        points = tuple(mesh.srt(p, geometry["transform"]) for p in face.positions)
        normal = triangle_normal(points, (0, 1, 2))
        rows.extend(vertex(points[corner], normal, face.uv[corner]) for corner in corners)
    return rows


def receiver_outputs(receivers):
    vertices, indices = [], []
    for receiver in receivers:
        # The frozen source selects one quad per independent branch/receiver.
        # Each of its four lattice corners has just this face as a normal alias.
        (branch_id, face), = mesh.receiver_faces(receiver.recipe)
        branch, = receiver.recipe["branches"]
        require(branch_id == branch["id"] and len(face.positions) == 4,
                "neutral receiver must own one quad per branch")
        base_face = mesh.primitive_faces(branch["primitive"])[face.source_face]
        selected = mesh.apply_steps(base_face, branch["steps"])
        noise = branch["displacement"]
        require(selected.active and noise and len(set(selected.positions)) == 4 and
                all(all(abs(point[k] - noise["center"][k]) <= noise["size"][k] / 2 for k in range(3))
                    for point in selected.positions), "neutral noise/normal-alias witness changed")
        front = face.positions
        center = tuple(sum(p[k] for p in front) / 4 for k in range(3))
        f0 = triangle_normal(front, (0, 1, 2))
        f1 = triangle_normal(front, (0, 2, 3))
        smooth, condition = unit(f0)
        require(condition < 1e-21 or condition > 1e-16, "neutral input normal in conditioning band")
        back = tuple(mesh.sub(mesh.add(center, mesh.mul(mesh.sub(p, center), 1 - receiver.recipe["flatness"])),
                              mesh.mul(smooth, receiver.recipe["extrude"])) for p in front)
        b0 = triangle_normal(back, (2, 1, 0))
        b1 = triangle_normal(back, (3, 2, 0))
        start = len(vertices)
        for points, first, second in ((front, f0, f1), (back, b0, b1)):
            blend = mesh.add(unit(first)[0], unit(second)[0])
            normals = (blend, first, blend, second)
            vertices.extend(vertex(p, n, uv) for p, n, uv in zip(points, normals, face.uv, strict=True))
        indices.extend(start + i for i in (0, 1, 2, 0, 2, 3, 6, 5, 4, 7, 6, 4))
        for i in range(4):
            j = (i + 1) % 4
            normal = triangle_normal((back[i], back[j], front[j]), (0, 1, 2))
            first = len(vertices)
            vertices.extend(vertex(p, normal, face.uv[corner])
                            for p, corner in ((front[i], i), (front[j], j), (back[i], i), (back[j], j)))
            indices.extend(first + k for k in (2, 3, 1, 2, 1, 0))
    return vertices, indices


def attributes(receivers, *, global_fragment=False):
    result = []
    for receiver in receivers:
        motion = receiver.recipe["motion"]
        seed = motion["seed"]
        state = initial = (139 * seed + 121 * seed // 17) & 0xFFFFFFFF

        def draw():
            nonlocal state
            first = (0x343FD * state + 0x269EC3) & 0xFFFFFFFF
            state = (0x343FD * first + 0x269EC3) & 0xFFFFFFFF
            return (((state >> 10) & 0xFFFF) | ((first << 6) & 0x3FFF0000)) / 0x40000000

        for _ in range(3):
            draw()
            state ^= initial
        draw()
        for _, face in mesh.receiver_faces(receiver.recipe):
            center = tuple(sum(p[k] for p in face.positions) / 4 for k in range(3))
            for _ in range((len(result) * 7 if global_fragment else 0) + 3):
                draw()
            distance = mesh.sub(center, motion["center"])
            delay = (motion["delay_constant"] + motion["delay_distance"] *
                     mesh.dot(distance, distance)**motion["delay_power"] + motion["delay_random"] * draw())
            rates = tuple((2 * draw() - 1) * motion["rotation_rate"][k] for k in (2, 1, 0))
            result.append((*center, delay, *reversed(rates), 0.0))
    return result


def poses(scene, rows, *, shared_clock=False):
    frames = []
    for tick in TICKS:
        elapsed, output = [], []
        for i, row in enumerate(rows):
            motion = scene.receivers[0 if shared_clock else i].recipe["motion"]
            normalized = min(tick, scene.duration) / scene.duration
            local = motion["time_scale"] * (motion["source_time_scale"] * normalized) + motion["time_offset"]
            tau = max(0.0, local - row[3])
            matrix = rotation(tuple(rate * tau for rate in row[4:7]))
            center = row[:3]
            translation = tuple(center[k] + motion["gravity"][k] * tau**2 -
                                sum(center[j] * matrix[j][k] for j in range(3)) for k in range(3))
            output.append(tuple(value for axis in matrix for value in (*axis, 0.0)) + (*translation, 1.0))
            elapsed.append(tau)
        frames.append({"tick": tick, "local_elapsed": elapsed, "rows": output})
    return frames


def numeric(actual, expected, absolute, relative, label):
    require(math.isfinite(actual) and abs(actual - expected) <= absolute + relative * abs(expected),
            f"{label}: expected {expected:.9g}, read {actual:.9g}")


def compare_init(name, data, reference):
    require(len(data) == INIT_FILES[name], f"{name} size differs")
    if name.endswith("indices.bin"):
        require([i for (i,) in struct.iter_unpack("<I", data)] == reference["indices"][name],
                f"{name} topology/index differs")
        return
    if name == "attributes.bin":
        for i, (actual, expected) in enumerate(zip(struct.iter_unpack("<8f", data), reference["attributes"], strict=True)):
            for k in range(7):
                numeric(actual[k], expected[k], 1e-4, 2e-5, f"{name} fragment {i} component {k}")
            require(data[32*i + 28:32*i + 32] == bytes(4), f"{name} fragment {i} padding differs")
        return
    for i, (actual, (expected, normal_squared)) in enumerate(zip(struct.iter_unpack("<8f", data), reference["vertices"][name], strict=True)):
        for k in (0, 1, 2, 6, 7):
            numeric(actual[k], expected[k], 1e-4, 2e-5, f"{name} vertex {i} position/UV {k}")
        for k in (3, 4, 5):
            require(normal_squared < 1e-21 or normal_squared > 1e-16, f"{name} conditioning band")
            numeric(actual[k], expected[k] if normal_squared > 1e-16 else 0.0,
                    2e-3, 0, f"{name} vertex {i} normal {k}")


def compare_pose(data, reference):
    require(len(data) == POSE_BYTES, "pose bank size differs")
    for i, (actual, expected, elapsed) in enumerate(zip(struct.iter_unpack("<16f", data), reference["rows"],
                                                        reference["local_elapsed"], strict=True)):
        words = struct.unpack_from("<16I", data, 64*i)
        require(tuple(words[k] for k in (3, 7, 11, 15)) == (0, 0, 0, 0x3F800000), f"pose {i} padding differs")
        for k in (0, 1, 2, 4, 5, 6, 8, 9, 10, 12, 13, 14):
            numeric(actual[k], expected[k], 2e-3 if elapsed else 0,
                    2e-5 if elapsed and k >= 12 else 0, f"pose {i} component {k}")


def make_reference(document):
    scene = retained.read(document)
    require(len(scene.producers) == len(scene.receivers) == 2, "neutral producer/receiver inventory differs")
    vertices, indices = {}, {}
    for i, producer in enumerate(scene.producers):
        rows = producer_vertices(producer)
        require(len(rows) == (36, 288)[i] and all(squared > 1e-16 for _, squared in rows),
                "neutral producer vertex count or normal conditioning changed")
        vertices[f"producer_{i}_vertices.bin"] = rows
        indices[f"producer_{i}_indices.bin"] = list(range(len(rows)))
    vertices["receiver_vertices.bin"], indices["receiver_indices.bin"] = receiver_outputs(scene.receivers)
    attrs = attributes(scene.receivers)
    frames = poses(scene, attrs)
    require([tuple(t > 0 for t in frame["local_elapsed"]) for frame in frames] ==
            [(False, False), (True, False), (True, True), (False, False)], "neutral receiver clocks lost discrimination")
    require(all(squared < 1e-21 or squared > 1e-16 for _, squared in vertices["receiver_vertices.bin"]),
            "neutral receiver normal conditioning changed")
    reference = {"fixture_sha256": FIXTURE_SHA256, "extent": EXTENT,
                 "positions_and_uv": [1e-4, 2e-5], "normal_absolute": 2e-3,
                 "normal_squared_conditioning": [1e-21, 1e-16],
                 "moving_rotation_absolute": 2e-3, "moving_translation": [2e-3, 2e-5],
                 "vertices": vertices, "indices": indices, "attributes": attrs, "frames": frames}
    wrong_uv = deepcopy(scene.receivers[1].recipe)
    wrong_uv["branches"][0]["uv_source"] = "position"
    bad_vertices, _ = receiver_outputs((scene.receivers[0], replace(scene.receivers[1], recipe=wrong_uv)))
    encode = lambda spec, rows: b"".join(struct.pack(spec, *row) for row in rows)
    wrong_rate = [(*correct[:4], *wrong[4:7], correct[7]) for correct, wrong in
                  zip(attrs, attributes(scene.receivers, global_fragment=True), strict=True)]
    wrong_delay = [tuple(a + 0.125 if i == 3 else a for i, a in enumerate(row)) for row in attrs]
    wrong_clock = poses(scene, attrs, shared_clock=True)[1]
    controls = {}
    for control, check, args in (
        ("auxiliary_branch_uv", compare_init, ("receiver_vertices.bin", encode("<8f", (row for row, _ in bad_vertices)), reference)),
        ("global_fragment_rate", compare_init, ("attributes.bin", encode("<8f", wrong_rate), reference)),
        ("changed_delay", compare_init, ("attributes.bin", encode("<8f", wrong_delay), reference)),
        ("shared_receiver_clock", compare_pose, (encode("<16f", wrong_clock["rows"]), frames[1])),
    ):
        try:
            check(*args)
        except ValueError as exc:
            controls[control] = str(exc)
        else:
            raise ValueError(f"retained geometry: {control} mutant matched independent source")
    reference["negative_controls"] = controls
    return reference
