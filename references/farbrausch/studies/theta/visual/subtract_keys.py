"""Re-author the ten legacy subtract fades on the original quantized visual clock."""
from hashlib import sha256
import json

# Cue origin and exclusive end in source beats; individual records use signed
# start beats: negative = incoming (source gate 524), positive = outgoing (529).
CUES = {
    "counterorbit.nwgraph": (48, 64, (62,)),
    "grid_cascade.nwgraph": (64, 80, (-64, 78)),
    "red_wells.nwgraph": (80, 112, (-80, 110)),
    "interlock.nwgraph": (112, 128, (-112, 126)),
    "tripod_array.nwgraph": (128, 160, (-128, 158)),
    "orbital_transit.nwgraph": (160, 208, (-160,)),
}
# The other three sources are also authenticated before the framing transform.
PINS = {
    "counterorbit.nwgraph": "18c9109b947e719fa214a68fc94f0e7ca20179ced9d9803fd0570ae98ebbfc74",
    "grid_cascade.nwgraph": "783b79681f398051a96e0def4707d513fa14341d3c7b797503f0890d80127d5e",
    "red_wells.nwgraph": "f6bb5d4ea7b5f55bf2075e768c6d6f347816c3bfa773d12d3a128f86cfc3568d",
    "interlock.nwgraph": "312d658f1b36261d5001ad508b058092625953609feb9bfb3ffa83db91d8f45a",
    "tripod_array.nwgraph": "7fd7aed1d552c94b23c866ec27e264731d7b8edbebabda9a25d539a2a440cdc0",
    "orbital_transit.nwgraph": "fc69f5b781100114f6f1df1035c66b342ba3f31d4387f0eb0e1a428eff89e52f",
}


def sample(beat):
    return (480000 * beat + 22) // 23


def keys(start, end, gates):
    # Every active source tick is tested; only original byte changes are emitted.
    # Work scales with the 10 short event windows, not the frame count or resolution.
    changes = {0: 0}
    origin = sample(start)
    for signed in gates:
        a = abs(signed)
        last = None
        for t in range(sample(a), sample(a + 2)):
            delta = (t * 5888 // 1875) - (a << 16)
            value = (255 * ((2 << 16) - delta if signed < 0 else delta)) // (2 << 16)
            if value != last:
                changes[t - origin] = value
                last = value
        if a + 2 < end:
            changes[sample(a + 2) - origin] = 0
    out = []
    previous = None
    for t, value in sorted(changes.items()):
        if value != previous:
            out.append({"tick": t, "value_q16": [256 * value] * 3})
            previous = value
    return out


def apply(name, stock, framed):
    if sha256(stock.encode()).hexdigest() != PINS[name]:
        raise ValueError(f"{name}: source changed; reconcile original subtract owner")
    retained = name in ("grid_cascade.nwgraph", "counterorbit.nwgraph", "tripod_array.nwgraph")
    prefix = "  param " + ("screen_layers " if retained else "production ")
    lines = framed.splitlines(keepends=True)
    i, = (i for i, line in enumerate(lines) if line.startswith(prefix))
    params = json.loads(json.loads(lines[i][len(prefix):]))
    layers = (params if retained else params["screen_layers"])["layers"]
    owner, = (l for l in layers if l["blend"] == "subtract" and
              l["rect_q16"] == [0, 0, 65536, 65536])
    if owner.get("base_rgb_q16") != [0]*3 or owner["offset_track"]["interpolation"] != "linear":
        raise ValueError(f"{name}: unexpected subtract track")
    steps = keys(*CUES[name])
    if retained:
        # The retained reader only accepts linear same-channel tracks. Author
        # actual plateaus, ending each constant segment immediately before its
        # new byte. The only sloped intervals are one integer tick wide.
        holds = [steps[0]]
        for k in steps[1:]:
            t = k["tick"] - 1
            if t > holds[-1]["tick"]:
                holds.append({"tick": t, "value_q16": holds[-1]["value_q16"]})
            holds.append(k)
        owner["offset_track"] = {"interpolation": "linear", "keys": holds}
    else:
        owner["offset_track"] = {"interpolation": "step", "keys": steps}
    lines[i] = prefix + json.dumps(json.dumps(params, sort_keys=True, separators=(",", ":"))) + "\n"
    return "".join(lines)
