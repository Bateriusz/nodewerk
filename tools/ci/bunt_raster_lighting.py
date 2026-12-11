"""Six ordinary raster-lighting controls owned by the existing Bunt native run.

The three neutral probes come from the independently projected flat stock-box
triangles in the approved #131 design. They are fixed fixture mathematics, not
a second renderer or reference capture. All packages use ordinary source HLSL.
"""
from __future__ import annotations

import math
from pathlib import Path
import struct

CASES = (
    ("neutral-stock-point", 0),
    ("neutral-directional", 0),
    ("neutral-mixed", 0),
    ("neutral-reversed", 0),
    ("source-room-point", 87270),
    ("source-room-mixed", 87270),
)
FIXTURES = "fixtures/nw06/raster-lighting"
WIDTH, HEIGHT = 64, 48
PROBES = ((27, 21, .2269059480312316), (33, 24, .24340169943749473),
          (35, 26, .23020509831248423))
TOLERANCE = 1 / 255 + 2e-6


def need(condition, reason):
    if not condition:
        raise ValueError("raster lighting: " + reason)


def verify(readbacks):
    """Check only the six named ordinary frames, after native lifecycle checks."""
    need(set(readbacks) == {name for name, _ in CASES}, "incomplete ordinary frame set")
    images = {}
    for name, _ in CASES:
        raw = Path(readbacks[name]).read_bytes()
        need(len(raw) == WIDTH * HEIGHT * 16, "incomplete RGBA32F frame: " + name)
        pixels = tuple(struct.iter_unpack("<4f", raw))
        need(all(all(math.isfinite(v) and 0 <= v <= 1 for v in rgba) and rgba[3] == 1
                 for rgba in pixels), "nonfinite, out-of-range or nonopaque frame: " + name)
        need(any(any(v != 0 for v in rgba[:3]) for rgba in pixels), "black ordinary frame: " + name)
        images[name] = pixels
    probes = {}
    for name, _ in CASES[:4]:
        actual = []
        for x, y, red in PROBES:
            expected = {
                "neutral-stock-point": (red, 0, 0),
                "neutral-directional": (0, .125, .5),
                "neutral-mixed": (red, .125, .5),
                "neutral-reversed": (red, .125, 0),
            }[name]
            rgb = images[name][y * WIDTH + x][:3]
            need(all(abs(a - b) <= TOLERANCE for a, b in zip(rgb, expected, strict=True)),
                 f"{name} RGB differs at ({x},{y}): {rgb}, expected {expected}")
            actual.append({"pixel": [x, y], "rgb": list(rgb), "expected_rgb": list(expected)})
        if name != "neutral-directional":
            need(actual[1]["rgb"][0] - actual[0]["rgb"][0] >= .008,
                 "separated point receivers lost their red difference: " + name)
        probes[name] = actual
    differences = [max(abs(a - b) for a, b in zip(point[:3], mixed[:3], strict=True))
                   for point, mixed in zip(images["source-room-point"], images["source-room-mixed"], strict=True)]
    changed = sum(delta > 0 for delta in differences)
    maximum = max(differences)
    need(changed >= 64 and maximum > .02, "source-selected room does not show the directional term")
    return {"ordinary_source_frames": len(CASES), "neutral_probes": probes,
            "channel_tolerance": TOLERANCE, "source_room_changed_pixels": changed,
            "source_room_maximum_rgb_difference": maximum,
            "scope": "Bounded ordinary raster lighting; no original-demo visual equivalence"}


def verify_sources(folder, dxc, run):
    """Use the existing direct/linked source and Windows role verifiers."""
    from dataclasses import replace
    import nw03_compiler as compiler
    import nw06_raster as raster
    import nw20_composition as composition
    import nwp_package as nwp
    import release_sample_delivery as delivery
    import start004_projection_native as source_proof

    models, leaves, roles = {}, {}, []
    for name, _ in CASES:
        document = compiler.load_graph(folder / (name + ".nwgraph"))
        model = nwp.decode_package((folder / (name + ".nwp")).read_bytes())
        leaf = source_proof.direct_model(document, model)
        models[name], leaves[name] = model, leaf
        for role, record in zip(leaf.shaders, model.shaders, strict=True):
            if role.generated.entry_point == "RasterVS":
                checked = source_proof.windows_role(role.generated, record.blob, "raster-" + str(role.shader_id),
                    folder / f"replay-{name}-{role.shader_id}", dxc, run=run)
                roles.append({"source": name, "slot": role.shader_id, **checked})

    document = compiler.load_graph(folder / "source-room-film.nwgraph")
    film = composition.read(document)
    model = nwp.decode_package((folder / "source-room-film.nwp").read_bytes())
    need([(clip.start, clip.end, clip.local_start) for clip in film.clips] ==
         [(0, 174542, 0), (174542, 523625, 0)] and film.end == film.score_end == 523625
         and not film.titles and film.credit is None, "linked room clock or composition differs")
    need(film.clips[0].graph.encode() == (folder / "bunt-prefix.nwgraph").read_bytes() ==
         (Path(__file__).resolve().parents[2] / "samples/candytron-opening/bunt.nwgraph").read_bytes(),
         "linked room timing prefix differs from the unchanged Bunt source")
    original = (folder / "source-room-mixed.nwgraph").read_bytes()
    for before, after in ((b"setting nw06_output_width 64", b"setting nw06_output_width 1920"),
                          (b"setting nw06_output_height 48", b"setting nw06_output_height 1080")):
        need(original.count(before) == 1, "linked room source extent marker differs")
        original = original.replace(before, after, 1)
    need(film.clips[1].graph.encode() == original == (folder / "source-room-linked.nwgraph").read_bytes(),
         "linked room differs from the mixed source beyond the two output dimensions")
    generated = delivery.check_raster_program(document, film, model)
    rows = delivery.raster_program_rows(document, film, model)
    direct = raster.lower_program(compiler.load_graph(folder / "source-room-linked.nwgraph"))
    expected_vs = [role.generated for role in direct.shaders if role.generated.entry_point == "RasterVS"]
    linked_vs = [shader for row, shader in zip(rows, generated, strict=True)
                 if shader.entry_point == "RasterVS" and any(ordinal == 1 for ordinal, _ in row["occurrences"])]
    need([shader.hlsl for shader in linked_vs] == [shader.hlsl for shader in expected_vs],
         "linker changed the source-selected room vertex lighting")
    for row, shader, record in zip(rows, generated, model.shaders, strict=True):
        if shader.entry_point == "RasterVS":
            checked = source_proof.windows_role(shader, record.blob, "shader-" + str(row["ordinal"]),
                folder / f"replay-source-room-film-{row['slot']}", dxc, run=run)
            roles.append({"source": "source-room-film", "slot": row["slot"], **checked})

    # A fully valid same-stage donor survives structural source reconstruction;
    # the existing independently compiled role comparison must reject it.
    mixed = models["source-room-mixed"]
    slot = next(i for i, role in enumerate(leaves["source-room-mixed"].shaders)
                if role.generated.entry_point == "RasterVS")
    donor = models["source-room-point"].shaders[slot]
    shaders = list(mixed.shaders)
    shaders[slot] = replace(shaders[slot], blob=donor.blob)
    stale = nwp.decode_package(nwp.encode_package(replace(mixed, shaders=shaders)))
    source_proof.direct_model(compiler.load_graph(folder / "source-room-mixed.nwgraph"), stale)
    try:
        source_proof.require_role_bytes(mixed.shaders[slot].blob, stale.shaders[slot].blob)
    except ValueError as exc:
        need("source-selected material role bytes differ" in str(exc), "unrelated stale-role failure")
    else:
        raise ValueError("raster lighting: stale point-only vertex shader was accepted")
    return {"ordinary_packages": len(CASES), "linked_packages": 1,
            "windows_vertex_roles": roles, "stale_point_vertex_rejected": True}
