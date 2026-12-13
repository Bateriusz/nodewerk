"""Exact authored NW-45 adoption and its historical material-only projection."""
from hashlib import sha256

SOURCE = "samples/nw45-stairwell/end-gallery.nwgraph"
PREVIOUS_SHA = "35f903f6c1739a428852acdab7a516a511fe54ef4a9f6deeb4a5171dff167b41"
LIVE_SHA = "a63bac415da5cd6d4939d3b893dd2b0c851b3252c9f360a18116488590b2bf8c"
MEMBER = br',\"point_shadow_casters\":{\"version\":1,\"exclude\":[\"outer_es07_shell\"]}'


def historical_projection(raw):
    # Authenticate all original bytes before locating or removing the one
    # canonical member. Parsing/reserializing could conceal unrelated edits.
    if sha256(raw).hexdigest() != LIVE_SHA or raw.count(MEMBER) != 1:
        raise ValueError("NW-45 point-shadow live source drift")
    projected = raw.replace(MEMBER, b"", 1)
    if sha256(projected).hexdigest() != PREVIOUS_SHA:
        raise ValueError("NW-45 source differs beyond the point-shadow declaration")
    return projected


def projection_record(raw):
    projected = historical_projection(raw)
    return dict(live_source_sha256=LIVE_SHA, historical_source_sha256=sha256(projected).hexdigest(),
                removed_member="point_shadow_casters", scope="historical material/camera comparison only")
