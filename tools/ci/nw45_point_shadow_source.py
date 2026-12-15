"""Exact authored NW-45 adoption and its historical material-only projection."""
from hashlib import sha1, sha256
import os
from pathlib import Path
import stat

SOURCE = "samples/nw45-stairwell/end-gallery.nwgraph"
PREVIOUS_SHA = "35f903f6c1739a428852acdab7a516a511fe54ef4a9f6deeb4a5171dff167b41"
LIVE_SHA = "c8243839e61587d46d457cc9ecab373e35000bfa5a256d122ee1c6666490db0d"
STOCK_SHA = "38dbc4f440e8178011131bdcad0fd5d77bd38423de19cfd00d3d37137620e526"
MEMBER = br',\"point_shadow_casters\":{\"version\":1,\"exclude\":[\"outer_es07_shell\"]}'

ROOT = Path(__file__).resolve().parents[2]
CALIBRATION = "fixtures/nw13/nw45-point-shadow-r3.nwgraph"
CALIBRATION_MODE = "historical-r3"
CALIBRATION_REVISION = "103c4ea34ad31d09fbcc56ab13a8f8606fe01bea"
CALIBRATION_ORIGIN = "samples/nw45-stairwell/end-gallery.nwgraph"
CALIBRATION_BLOB = "0be37e759278bf28456982ae84e1203cb1239883"
CALIBRATION_BYTES = 57338
CALIBRATION_SHA = "c8243839e61587d46d457cc9ecab373e35000bfa5a256d122ee1c6666490db0d"


def calibration_identity():
    """The fixed calibration is independent of today's authored gallery."""
    return dict(role="historical-calibration", revision=CALIBRATION_REVISION,
                origin=CALIBRATION_ORIGIN, fixture=CALIBRATION, blob=CALIBRATION_BLOB,
                bytes=CALIBRATION_BYTES, sha256=CALIBRATION_SHA)


def calibration_bytes(raw):
    """Authenticate a bounded checkout or packet member against fixed constants."""
    if (type(raw) is not bytes or len(raw) != CALIBRATION_BYTES
            or sha256(raw).hexdigest() != CALIBRATION_SHA
            or sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest() != CALIBRATION_BLOB):
        raise ValueError("historical gallery calibration bytes differ")
    return raw


def calibration_source():
    """Read only the fixed fixture, never a caller-selected path or revision."""
    path = ROOT / CALIBRATION
    for member in (*reversed(path.parents), path):
        info = member.lstat()
        expected = stat.S_ISREG if member == path else stat.S_ISDIR
        if (not expected(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400
                or (member == path and info.st_nlink != 1)):
            raise ValueError("linked or nonregular historical gallery calibration")
    with os.fdopen(os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)), "rb") as stream:
        opened = os.fstat(stream.fileno())
        if (not stat.S_ISREG(opened.st_mode) or opened.st_nlink != 1 or opened.st_size != CALIBRATION_BYTES
                or (opened.st_dev, opened.st_ino) != (info.st_dev, info.st_ino)):
            raise ValueError("historical gallery calibration file changed")
        raw = stream.read(CALIBRATION_BYTES + 1)
    return calibration_bytes(raw)


def require_calibration_objects(objects):
    if type(objects) is not dict or objects.get(CALIBRATION) != CALIBRATION_BLOB:
        raise ValueError("historical gallery calibration object is missing or different")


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
    projected = historical_projection(raw)
    return dict(live_source_sha256=LIVE_SHA, historical_source_sha256=sha256(projected).hexdigest(),
                removed_member="point_shadow_casters", restored_course_fields=["axes", "phase"],
                scope="historical material/camera comparison only")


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
    stock = stock_projection(raw)
    wrong = raw.replace(MEMBER, MEMBER.replace(ROOF.encode(), RIB.encode()), 1)
    return {"stock": stock, "wrong-mask": wrong}


def reduced_sources(raw):
    """Derive the registered three-object source and all predeclared counterexamples."""
    from nw45_rounded_rect_native import encode, parsed, rewrite

    stock = stock_projection(raw)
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
