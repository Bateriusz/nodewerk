"""Source-free RDL7 ordered-surface layout and finite instruction roles.

Local identifiers are relocated by the ordinary linked-film owner. These
functions describe the new bank only; historical RDL1--6 layouts are frozen.
"""
import struct

import nw06_retained_layout as abi

HEADER_WORDS = 32
PROTOTYPE, BATCH = 27, 29
OPAQUE_ROLE, ADDITIVE_ROLE = 5, 6
ADDITIVE = 0x108
IMAGES = (14, 17, 23, 26)
RECIPES = (150, 151, 152, 153)
IMAGE_ROOTS = (61, 62, 63, 64)
SAMPLED_ROOTS = (65, 66, 67, 68)
PROTOTYPE_ROOT = 53
UNSHADOWED_ROOT = 56
OUTPUT_ROOT = 69


def shadow_depths(shadow_mask):
    return tuple(range(40, 40 + 6 * shadow_mask.bit_count()))


def light_root(index, shadow_mask):
    return (57 + (shadow_mask & ((1 << index) - 1)).bit_count()
            if shadow_mask & (1 << index) else UNSHADOWED_ROOT)


def draw_rows(ranges, triangles, batches, light_count, shadow_mask, caster_mask):
    """Ranges are two (indices, material, pass) triples; batches are typed rows.

    A batch tuple is (prototype, material, instances, pass). Its position is
    its source ordinal. Material IDs never establish the ordered pass policy.
    """
    rows = []
    spans = []
    cursor = 0
    for count in triangles:
        spans.append((cursor, 3 * count))
        cursor += 3 * count

    def add(prototype, material, source_pass, role, root, state, *, light=0,
            face=0, image=abi.UINT_MAX, depth=abi.DEPTH, batch=abi.UINT_MAX,
            instances=1):
        first, count = spans[prototype]
        abi._append_row(rows, 1, role, len(rows), image, abi.VERTICES, abi.INDICES,
                        first, count, 0, cursor, 0, root,
                        abi.SHADOW_COLOR if role == abi.SHADOW_ROLE else abi.COLOR,
                        depth, state, material,
                        IMAGES[image] if image != abi.UINT_MAX else 0,
                        light, face, prototype)
        row = list(rows[-1])
        row[abi.INSTANCE_COUNT] = instances
        row[abi.SOURCE_PASS], row[BATCH] = source_pass, batch
        rows[-1] = tuple(row)

    for light in range(light_count):
        if not shadow_mask & (1 << light):
            continue
        dense = (shadow_mask & ((1 << light) - 1)).bit_count()
        for face in range(6):
            for group, (_, material, source_pass) in enumerate(ranges):
                if caster_mask & (1 << group):
                    add(group, material, source_pass, abi.SHADOW_ROLE, abi.SHADOW_ROOT,
                        abi.SHADOW, light=light+1, face=face, depth=40+6*dense+face)
    for group, (_, material, source_pass) in enumerate(ranges):
        add(group, material, source_pass, abi.AMBIENT_ROLE, abi.AMBIENT_ROOT, abi.AMBIENT)
    for light in range(light_count):
        for group, (_, material, source_pass) in enumerate(ranges):
            add(group, material, source_pass, abi.LIGHT_ROLE, light_root(light, shadow_mask),
                abi.LIGHT, light=light+1)
    for group, (_, material, source_pass) in enumerate(ranges):
        add(group, material, source_pass, abi.POST_ROLE, SAMPLED_ROOTS[group], abi.POST, image=group)
    for batch, (prototype, material, instances, source_pass) in enumerate(batches):
        opaque = prototype == 2
        image = abi.UINT_MAX if opaque else 2+source_pass
        add(prototype, material, source_pass, OPAQUE_ROLE if opaque else ADDITIVE_ROLE,
            abi.AMBIENT_ROOT if opaque else SAMPLED_ROOTS[image],
            abi.OPAQUE if opaque else ADDITIVE, image=image, batch=batch, instances=instances)
    return tuple(rows)


def table_bytes(rows, dimensions, triangles, batch_count, light_count, shadow_mask,
                caster_mask, surface_instances, table=abi.TABLE):
    header = (abi.V7_DRAW_MAGIC, 7, len(rows), table, 2, batch_count, light_count,
              shadow_mask, *(x for dimension in dimensions for x in dimension),
              *triangles, caster_mask, surface_instances, sum(triangles),
              sum(r[abi.INDEX_COUNT] // 3 * r[abi.INSTANCE_COUNT] for r in rows), 0, 0, 0, 0)
    if len(header) != HEADER_WORDS or not 1 <= len(rows) <= abi.MAX_DRAWS:
        raise ValueError("RDL7 header or draw capacity")
    return struct.pack("<32I", *header) + b"".join(struct.pack("<32I", *row) for row in rows)


def roots(light_count, shadow_mask, caster_mask):
    init, surface = abi.V7_INIT, abi.V7_SURFACE
    result = [
        abi.RootRole(50, init, (("draw_table", "srv", 0, abi.TABLE), ("arguments", "uav", 0, 0))),
        abi.RootRole(51, init, (("vertices", "uav", 0, abi.VERTICES), ("indices", "uav", 1, abi.INDICES),
                               ("draw_table", "srv", 1, abi.TABLE), ("geometry_recipe", "srv", 0, 0))),
        abi.RootRole(52, init, (("attenuation", "uav", 0, abi.ATTENUATION),)),
        abi.RootRole(53, init, (("vertices", "uav", 0, abi.VERTICES), ("indices", "uav", 1, abi.INDICES),
                               ("draw_table", "srv", 1, abi.TABLE), ("retained_prototype", "srv", 0, 0))),
        abi.RootRole(55, surface, (("time", "cbv", 0, abi.CLOCK),), True),
    ]
    if shadow_mask and caster_mask:
        result.append(abi.RootRole(54, surface, (("time", "cbv", 0, abi.CLOCK),), True))
    for light in range(light_count):
        root = light_root(light, shadow_mask)
        if any(r.id == root for r in result):
            continue
        bindings = (("time", "cbv", 0, abi.CLOCK), ("attenuation", "srv", 1, abi.ATTENUATION))
        if shadow_mask & (1 << light):
            first = 40 + 6 * (shadow_mask & ((1 << light) - 1)).bit_count()
            bindings += tuple((f"shadow{face}", "srv", 2+face, first+face) for face in range(6))
        result.append(abi.RootRole(root, surface, bindings, True))
    for i, image in enumerate(IMAGES):
        result.extend((
            abi.RootRole(IMAGE_ROOTS[i], init, (("image_work_a", "uav", 6, image+1),
                ("image_work_b", "uav", 7, image+2), ("image", "uav", 8, image))),
            abi.RootRole(SAMPLED_ROOTS[i], surface, (("time", "cbv", 0, abi.CLOCK),
                ("image", "srv", 1, image)), True),
        ))
    result.append(abi.RootRole(OUTPUT_ROOT, abi.V7_OUTPUT, (("time", "cbv", 0, abi.CLOCK),
        ("color", "srv", 0, abi.COLOR), ("output", "uav", 0, abi.PRESENTED))))
    return tuple(result)


def computes(rows, triangles, chains, extent):
    result = [abi.ComputeRole(500+r[abi.DRAW_ID], 50, "RetainedArgsCS", "init", (1, 1, 1),
                (1, 1, 1), (abi.TABLE, r[abi.ARGUMENT]), "arguments", r[abi.DRAW_ID]) for r in rows]
    result.append(abi.ComputeRole(600, 52, "RetainedAttenuationCS", "init", (64, 1, 1),
                                 (512, 1, 1), (abi.ATTENUATION,), "attenuation"))
    for i, ident in enumerate((601, 604, 605, 606)):
        entry = "RetainedStaticGroupCS" if i < 2 else "RetainedBoxCS" if i == 2 else "RetainedSphereCS"
        result.append(abi.ComputeRole(ident, 51 if i < 2 else 53, entry, "init", (64, 1, 1),
            ((3*triangles[i]+63)//64, 1, 1) if i < 2 else (1, 1, 1),
            (abi.VERTICES, abi.INDICES, abi.TABLE, RECIPES[i]), "group" if i < 2 else "prototype", i))
    for i, stages in enumerate(chains):
        if len(stages) > 29:
            raise ValueError("RDL7 image stage capacity")
        image = IMAGES[i]
        for j, stage in enumerate(stages):
            result.append(abi.ComputeRole(100+40*i+j, IMAGE_ROOTS[i], stage.entry, "init", (64, 1, 1),
                ((stage.threads+63)//64, 1, 1), (image+1, image+2, image), "chain", i, j))
    w, h = extent
    result.append(abi.ComputeRole(607, OUTPUT_ROOT, "RetainedOutputCS", "frame", (8, 8, 1),
        ((w+7)//8, (h+7)//8, 1), (abi.CLOCK, abi.COLOR, abi.PRESENTED), "output"))
    return tuple(result)
