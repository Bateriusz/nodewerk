"""Explicit source-backed local controls. Not collected by default pytest."""

from argparse import ArgumentParser
import ast
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
import re
import struct
import sys
import types

import contrast


_PINNED_MESH = (14981, "ac0064df77acab420cef3e031e86eb876a3b3e2f5c0226b6a33014a43406a316")
_PINNED_GENERATOR = (19232, "cea3efdbfff410bc85a8e32dd62720fb9c1ac0904c65956d99e59febe02d9a84")


def _pin(data, pin):
    if type(data) is not bytes or (len(data), sha256(data).hexdigest()) != pin:
        raise contrast.InvalidWitness("generator or graph revision differs from pinned source")
    return data


def _stock_sources(graph, mesh_source, shader_source):
    # The specimen producer uses the graph and stock emitter, never contrast's
    # literal parser. Execute only exact authenticated mesh code and functions
    # selected from the exact authenticated emitter; no repo import paths.
    _pin(graph, contrast.SOURCE_PINS[0])
    _pin(mesh_source, _PINNED_MESH)
    _pin(shader_source, _PINNED_GENERATOR)
    mesh = types.ModuleType("_candytron_pinned_mesh")
    sys.modules[mesh.__name__] = mesh
    try:
        exec(compile(mesh_source, "pinned_raster_mesh.py", "exec"), mesh.__dict__)
    finally:
        del sys.modules[mesh.__name__]
    exports = {"bits", "f", "v", "u", "array", "_HEADER", "_THREAD", "seed", "subdivide"}
    nodes = [
        node for node in ast.parse(shader_source).body
        if (isinstance(node, ast.FunctionDef) and node.name in exports)
        or (isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id in exports)
    ]
    generated = {"struct": struct}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "pinned_raster_shaders.py", "exec"), generated)

    def params(node):
        region = graph.decode("utf-8").split(f"node {node} ", 1)[1].split("\nnode ", 1)[0]
        return dict(re.findall(r"^  param (\S+) (.*)$", region, re.MULTILINE))

    box, surface = params("room_box"), params("room_surface")
    tessellation = tuple(map(int, box["tessellation"].split()))
    scale = tuple(map(float, box["scale"].split()))
    translation = tuple(map(float, box["translation"].split()))
    grid, levels = mesh.derive(tessellation, scale, translation,
                               int(surface["iterations"]), float(surface["alpha"]),
                               uv_layout=box["uv_layout"])
    scene = types.SimpleNamespace(grid=grid, tessellation=tessellation, mesh_scale=scale,
                                  mesh_translation=translation, levels=levels)
    seed = generated["seed"](scene).encode()
    layers = tuple(generated["subdivide"](scene, j, slots=(0, 1, 2, 7)).encode()
                   for j in (1, 2, 3))
    # Materialize candidate bytes independently from the authored tuple stream.
    offsets, terms = [0], bytearray()
    for row in levels[3].stencils:
        for index, weight in row:
            terms.extend(struct.pack("<If", index, weight))
        offsets.append(len(terms) // 8)
    payload = struct.pack(f"<{len(offsets)}I", *offsets) + terms
    host_words = tuple(x for vertex in levels[2].positions for x in vertex)
    return (graph, seed, *layers), payload, struct.pack("<774f", *host_words)


def _replace_word(raw, at, word):
    result = bytearray(raw)
    struct.pack_into("<I", result, at, word)
    return bytes(result)


def _require_reject(case):
    name, message, invoke = case
    try:
        invoke()
    except contrast.InvalidWitness as error:
        if message in str(error):
            return name
        raise RuntimeError(f"{name}: wrong rejection category") from error
    raise RuntimeError(f"{name}: false acceptance")


def run(graph, mesh, shader):
    sources, payload, narrowed_host = _stock_sources(graph, mesh, shader)
    stock = contrast.reference(*sources)
    previous = struct.pack("<774I", *stock.level2)
    result = contrast.verify_transport(stock, previous, payload)
    index0, weight0 = struct.unpack_from("<II", payload, 4108)
    index1, weight1 = struct.unpack_from("<II", payload, 4116)

    def stale_seed():
        altered = sources[1].replace(b"0xbd8f4800u", b"0xbd8f4801u")
        contrast.reference(sources[0], altered, *sources[2:])

    def wrong_weight_address(role, i):
        return contrast.candidate_address("index" if role == "weight" else role, i)

    def wrong_pair_address(role, i):
        return contrast.candidate_address({"index": "weight", "weight": "index"}.get(role, role), i)

    def outside_buffer(role, i):
        return len(payload) if role == "weight" else contrast.candidate_address(role, i)

    def untouched_expected_zero():
        zero_index = stock.level3.index(0)
        omitted = False

        def omit(write, index, word):
            nonlocal omitted
            if index == zero_index and word == 0:
                omitted = True
                return
            contrast.candidate_store(write, index, word)

        try:
            contrast.verify_transport(stock, previous, payload, store=omit)
        finally:
            if not omitted:
                raise RuntimeError("expected +0 store was not reached")

    cases = (
        ("untouched expected-zero output", "incomplete level 3 writes", untouched_expected_zero),
        ("changed graph", "wrong stock source: graph",
         lambda: contrast.reference(b"?" + sources[0][1:], *sources[1:])),
        ("changed seed Y translation", "wrong stock source: seed", stale_seed),
        ("L1 masquerading as L2", "wrong stock source: level2",
         lambda: contrast.reference(*sources[:3], sources[2], sources[4])),
        ("valid-size stale L2", "level 2 input differs",
         lambda: contrast.verify_transport(stock, _replace_word(previous, 4,
             struct.unpack_from("<I", previous, 4)[0] ^ 1), payload)),
        ("same-size host-double L2", "level 2 input differs",
         lambda: contrast.verify_transport(stock, narrowed_host, payload)),
        ("same-length in-range index mutation", "raw index word",
         lambda: contrast.verify_transport(stock, previous, _replace_word(payload, 4108, (index0 + 1) % 258))),
        ("same-length weight mutation", "raw weight word",
         lambda: contrast.verify_transport(stock, previous, _replace_word(payload, 4112, weight0 ^ 1))),
        ("same-length term reordering", "word differs from stock",
         lambda: contrast.verify_transport(stock, previous,
             payload[:4108] + struct.pack("<IIII", index1, weight1, index0, weight0) + payload[4124:])),
        ("terminal offset", "raw offset word",
         lambda: contrast.verify_transport(stock, previous, _replace_word(payload, 4104, 11523))),
        ("extra word", "raw payload length",
         lambda: contrast.verify_transport(stock, previous, payload + b"\x00" * 4)),
        ("missing word", "raw payload length",
         lambda: contrast.verify_transport(stock, previous, payload[:-4])),
        ("aligned weight reads index", "wrong raw weight address",
         lambda: contrast.verify_transport(stock, previous, payload, address=wrong_weight_address)),
        ("aligned index/weight swap", "wrong raw index address",
         lambda: contrast.verify_transport(stock, previous, payload, address=wrong_pair_address)),
        ("out of bounds aligned address", "outside alignment/range",
         lambda: contrast.verify_transport(stock, previous, payload, address=outside_buffer)),
    )
    # Independent bounded in-memory checks share only immutable inputs.
    with ThreadPoolExecutor(max_workers=2) as pool:
        return result, tuple(pool.map(_require_reject, cases))


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("pinned_source", type=Path)
    root = parser.parse_args().pinned_source
    try:
        graph, mesh, shader = (
            contrast._read_exact(root / path, pin[0]) for path, pin in (
                ("samples/candytron/start.nwgraph", contrast.SOURCE_PINS[0]),
                ("tools/nw06_raster_mesh.py", _PINNED_MESH),
                ("tools/nw06_raster_shaders.py", _PINNED_GENERATOR),
            )
        )
        result, rejected = run(graph, mesh, shader)
    except OSError:
        parser.exit(1, "M1.1 REFUSED: cannot read input\n")
    except (contrast.InvalidWitness, RuntimeError) as error:
        parser.exit(1, f"M1.1 REFUSED: {error}\n")
    print(f"M1.1 PORTABLE_CONTROLS_PASS matched={len(result)} rejected={len(rejected)} "
          f"level3_sha256={sha256(struct.pack('<3078I', *result)).hexdigest()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
