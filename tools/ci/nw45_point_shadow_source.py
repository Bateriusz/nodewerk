"""Exact authored NW-45 adoption and its historical material-only projection."""
from hashlib import sha256

SOURCE = "samples/nw45-stairwell/end-gallery.nwgraph"
PREVIOUS_SHA = "35f903f6c1739a428852acdab7a516a511fe54ef4a9f6deeb4a5171dff167b41"
LIVE_SHA = "c8243839e61587d46d457cc9ecab373e35000bfa5a256d122ee1c6666490db0d"
STOCK_SHA = "38dbc4f440e8178011131bdcad0fd5d77bd38423de19cfd00d3d37137620e526"
MEMBER = br',\"point_shadow_casters\":{\"version\":1,\"exclude\":[\"outer_es07_shell\"]}'

RELIEF_SHA = "dde673d85ad81999ec673c572b81aeef696072531b1a18ca88a465d3baa4380d"
_RELIEF_ROW = br'\"brick_terminal_north\":{'
_RELIEF_MEMBER = (br'\"rounded_relief\":{\"flat_half\":[0,0],\"height\":0.45,'
                  br'\"inverse_edge\":[3,5],\"phase_offset\":[0,0.03125]},')
_SHADOW_TAIL = br',\"point_shadow_casters\"'


def prior_gallery(raw):
    """Project the exact adopted relief child to the frozen shadow proof."""
    digest = sha256(raw).hexdigest()
    if digest == LIVE_SHA:
        return raw
    if digest != RELIEF_SHA:
        raise ValueError("NW-45 live relief source drift")
    line = next((line for line in raw.splitlines() if line.startswith(b"  param production ")), b"")
    old_version = br',\"version\":3}' + _SHADOW_TAIL
    new_version = br',\"version\":4}' + _SHADOW_TAIL
    anchors = ((new_version, old_version), (_RELIEF_ROW + _RELIEF_MEMBER, _RELIEF_ROW))
    if any(line.count(old) != 1 or raw.count(old) != 1 for old,_ in anchors):
        raise ValueError("NW-45 relief requires unique scoped source tokens")
    projected = raw
    for old, new in anchors:
        projected = projected.replace(old, new, 1)
    if sha256(projected).hexdigest() != LIVE_SHA:
        raise ValueError("NW-45 relief source differs beyond the selected material and version")
    restored = projected
    for old,new in anchors:
        if restored.count(new) != 1:
            raise ValueError("NW-45 relief cannot restore unique live source tokens")
        restored = restored.replace(new,old,1)
    if restored != raw:
        raise ValueError("NW-45 relief cannot round-trip the exact live child")
    return projected


def stock_projection(raw):
    # Authenticate all original bytes before locating or removing the one
    # canonical member. Parsing/reserializing could conceal unrelated edits.
    if sha256(raw).hexdigest() != LIVE_SHA or raw.count(MEMBER) != 1:
        raise ValueError("NW-45 point-shadow live source drift")
    projected = raw.replace(MEMBER, b"", 1)
    if sha256(projected).hexdigest() != STOCK_SHA:
        raise ValueError("NW-45 source differs beyond the point-shadow declaration")
    return projected


def historical_projection(raw):
    """Recover the frozen material/camera source after the two later adoptions."""
    projected = stock_projection(raw)
    for registered, original in (
        (b"[[-0.375,0,0],[0,-0.375,0]]", b"[[-0.88,0,0],[0,-1.32,0]]"),
        (br'rounded_rect_array\",\"phase\":[0.09375,0.97625]', br'rounded_rect_array\",\"phase\":[0,0]'),
    ):
        if projected.count(registered) != 1:
            raise ValueError("NW-45 registered course source drift")
        projected = projected.replace(registered, original, 1)
    if sha256(projected).hexdigest() != PREVIOUS_SHA:
        raise ValueError("NW-45 source differs beyond the north-wall course registration")
    return projected


def projection_record(raw):
    prior = prior_gallery(raw)
    projected = historical_projection(prior)
    record = dict(live_source_sha256=LIVE_SHA, historical_source_sha256=sha256(projected).hexdigest(),
                  removed_member="point_shadow_casters", restored_course_fields=["axes", "phase"],
                  scope="historical material/camera comparison only")
    if prior != raw:
        record.update(live_source_sha256=RELIEF_SHA, prior_source_sha256=LIVE_SHA,
                      removed_relief_member="rounded_relief", restored_solid_surface_version=3)
    return record


EXTENT = (160, 90)
TICK = 540000
STOCK_WITNESS_SHA = "1e9d2d95c015c8afe7b519cdb59f59e95b0a588c1952430c9e3faaa612118341"
RECEIVER = "north_terminal_masonry"
ROOF = "outer_es07_shell"
RIB = "gallery_rib_11"
LIGHT = "source_es07_17115"
ANCHORS = ((80, 45), (98, 45), (61, 35))
TOLERANCE = .004


def full_source_variants(raw):
    """The two source-derived donor policies at the full gallery extent."""
    prior = prior_gallery(raw)
    stock = stock_projection(prior)
    # Current shipping-receiver negatives must retain the current relief
    # to isolate exactly the source-selected caster policy. Historical
    # c824 inputs continue to yield their original byte-pinned donor arms.
    if raw != prior:
        stock = raw.replace(MEMBER,b"",1)
    wrong = raw.replace(MEMBER, MEMBER.replace(ROOF.encode(), RIB.encode()), 1)
    return {"stock": stock, "wrong-mask": wrong}


def reduced_sources(raw):
    """Derive the registered three-object source and all predeclared counterexamples."""
    from nw45_rounded_rect_native import encode, parsed, rewrite

    stock = stock_projection(prior_gallery(raw))
    selected = {}
    for name in ("stock", "selected", "global-off", "rib-roof", "removed"):
        _, _, scene, production = parsed(stock)
        objects = {RECEIVER, RIB} if name == "removed" else {RECEIVER, ROOF, RIB}
        scene["objects"] = [row for row in scene["objects"] if row["id"] in objects]
        scene["lights"] = [row for row in scene["lights"] if row["id"] == LIGHT]
        if {row["id"] for row in scene["objects"]} != objects or len(scene["lights"]) != 1:
            raise ValueError("NW-45 reduced source lacks an authored object or light")
        materials = {row["material"] for row in scene["objects"]}
        scene["materials"] = [row for row in scene["materials"] if row["id"] in materials]
        solid = production["solid_surface"]
        solid["materials"] = {key: value for key, value in solid["materials"].items() if key in materials}
        production["rendering"].update(width=EXTENT[0], height=EXTENT[1])
        production["effects"] = {}
        if name in ("selected", "rib-roof"):
            exclusions = [ROOF] if name == "selected" else [ROOF, RIB]
            production["point_shadow_casters"] = {"version": 1, "exclude": exclusions}
        if name == "global-off":
            production["rendering"]["shadows"] = False
        selected[name] = rewrite(stock, {"setting nw05_output_width": EXTENT[0],
                                         "setting nw05_output_height": EXTENT[1],
                                         "  param scene": encode(encode(scene)),
                                         "  param production": encode(encode(production))})
    if sha256(selected["stock"]).hexdigest() != STOCK_WITNESS_SHA:
        raise ValueError("NW-45 reduced stock source differs from the registered gallery")
    return selected
