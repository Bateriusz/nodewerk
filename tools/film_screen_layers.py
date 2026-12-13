"""Typed screen_layers and independent exact-tick RGB reference.

No compiler or package admission is implied by parsing this option. The
caller must enforce the supported film/backend and resource proof contracts.
"""
from bisect import bisect_right
from dataclasses import dataclass
import math

KEY = "screen_layers"
Q = 65536


def _object(raw, keys, label):
    if type(raw) is not dict or set(raw) != set(keys):
        raise ValueError(f"{label}: expected exactly {', '.join(keys)}")


def _integer(v, lo, hi, label):
    if type(v) is not int or not lo <= v <= hi:
        raise ValueError(f"{label}: expected integer in [{lo}, {hi}]")
    return v


def _vec(raw, size, lo, hi, label):
    if type(raw) is not list or len(raw) != size:
        raise ValueError(f"{label}: expected {size} components")
    return tuple(_integer(v, lo, hi, label) for v in raw)


def _code(n, d=1):
    return max(0, min(255, n // (256*d)))


@dataclass(frozen=True)
class Layer:
    blend: str
    rect: tuple[int, ...]
    base: tuple[int, ...]
    interpolation: str
    ticks: tuple[int, ...]
    offsets: tuple[tuple[int, ...], ...]

    def codes(self, tick):
        """Independent rational interpolation, clamp and Q8 conversion."""
        i = bisect_right(self.ticks, tick) - 1
        i = max(0, i)
        a = self.offsets[i]
        if (self.interpolation == "step" or tick <= self.ticks[0]
                or i == len(self.ticks)-1 or tick == self.ticks[i]):
            return tuple(_code(c+v) for c, v in zip(self.base, a, strict=True))
        d = self.ticks[i+1]-self.ticks[i]
        n = tick-self.ticks[i]
        return tuple(_code((c+v)*d+(w-v)*n, d)
                     for c, v, w in zip(self.base, a, self.offsets[i+1], strict=True))

    def bounds(self, width, height):
        def edge(v, extent):
            return max(0, min(extent, -((Q-2*extent*v)//(2*Q))))
        l, t, r, b = self.rect
        return edge(l,width), edge(t,height), edge(r,width), edge(b,height)


def parse(raw, duration, *, max_version=2):
    """Validate the opted-in object and the R2 linear factor certificate."""
    _integer(duration, 1, 0xfffffffe, "child duration")
    _object(raw, ("version", "layers"), KEY)
    version = _integer(raw["version"], 1, max_version, KEY+".version")
    blends = ("multiply", "add") if version == 1 else ("multiply", "add", "subtract")
    if type(raw["layers"]) is not list or not raw["layers"]:
        raise ValueError(f"{KEY}: expected nonempty layers")
    result = []
    for i, row in enumerate(raw["layers"]):
        label = f"{KEY}.layers[{i}]"
        if type(row) is not dict:
            raise ValueError(f"{label}: expected layer object")
        constant = "offset_q16" in row
        _object(row, ("blend", "rect_q16", "base_rgb_q16",
                      "offset_q16" if constant else "offset_track"), label)
        if row["blend"] not in blends:
            raise ValueError(f"{label}: unsupported blend")
        rect = _vec(row["rect_q16"], 4, 0, Q, label+".rect")
        if not (rect[0] < rect[2] and rect[1] < rect[3]):
            raise ValueError(f"{label}: invalid rectangle")
        base = _vec(row["base_rgb_q16"], 3, 0, Q, label+".base")
        def offset(v):
            return _vec(v, 3, -2**31, 2**31-1, label+".offset")
        if constant:
            mode, ticks, values = "step", (0,), (offset(row["offset_q16"]),)
        else:
            track = row["offset_track"]
            _object(track, ("interpolation", "keys"), label+".track")
            mode = track["interpolation"]
            if mode not in ("linear", "step") or type(track["keys"]) is not list or not track["keys"]:
                raise ValueError(f"{label}: invalid track")
            ticks, values = [], []
            for key in track["keys"]:
                _object(key, ("tick", "value_q16"), label+".key")
                t = _integer(key["tick"], 0, duration, label+".tick")
                if ticks and t <= ticks[-1]:
                    raise ValueError(f"{label}: ticks must strictly increase")
                ticks.append(t)
                values.append(offset(key["value_q16"]))
            if mode == "linear":
                for j, (a, b) in enumerate(zip(values, values[1:])):
                    if ticks[j+1]-ticks[j] <= 1:
                        continue  # no interior integer tick
                    for ch, (c, x, y) in enumerate(zip(base, a, b, strict=True)):
                        if max(c+x,c+y) <= 0 or min(c+x,c+y) >= Q:
                            continue  # same saturated extreme
                        # 64 * 2^-24 * (1 + M) < 1/512, exact integer form.
                        if max(abs(x),abs(y)) >= 511*Q:
                            raise ValueError(f"{label}: unproved linear factor interval {j}, channel {ch}")
            ticks, values = tuple(ticks), tuple(values)
        result.append(Layer(row["blend"], rect, base, mode, ticks, values))
    return tuple(result)


def apply_pixel(layers, rgb, x, y, width, height, tick):
    """Output-domain reference; caller supplies the full-raster pixel and local tick."""
    _integer(width, 1, 2**32-1, "width")
    _integer(height, 1, 2**32-1, "height")
    _integer(x, 0, width-1, "x")
    _integer(y, 0, height-1, "y")
    _integer(tick, 0, 0xfffffffe, "tick")
    c = tuple(rgb)
    if len(c) != 3 or not all(math.isfinite(v) for v in c):
        raise ValueError("screen_layers: expected finite input RGB")
    for layer in layers:
        l,t,r,b = layer.bounds(width,height)
        if not (l <= x < r and t <= y < b):
            continue
        k = tuple(v/255 for v in layer.codes(tick))
        c = tuple(max(0.,min(1.,v)) for v in c)
        if layer.blend == "multiply":
            c = tuple(v*f for v,f in zip(c,k,strict=True))
        elif layer.blend == "add":
            c = tuple(min(1.,v+f) for v,f in zip(c,k,strict=True))
        else:
            c = tuple(max(0.,v-f) for v,f in zip(c,k,strict=True))
    return c


def admit(settings, scene, dispatch, feedback, emitter):
    """Admit only the R2 ordinary stateless solid Common source."""
    if KEY not in settings:
        return ()
    if (dispatch.profile != "production-v1" or feedback is not None
            or emitter is not None or "analytic_surfaces" in settings or "media" in settings):
        raise ValueError(f"{KEY}: requires an ordinary stateless solid film")
    return parse(settings[KEY], scene.duration_ticks)


def apply_crop(layers, image, region, width, height, tick):
    """Apply at final raster centers after stock bloom/tone and before titles.

    Input RGBA alpha is deliberately ignored; the opted-in output is opaque.
    No-layer input preserves the original object and its legacy alpha.
    """
    if not layers:
        return image
    x0,y0,x1,y1 = region
    if not (0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height
            and len(image) == 4*(x1-x0)*(y1-y0)):
        raise ValueError(f"{KEY}: invalid output crop")
    result = []
    for y in range(y0,y1):
        for x in range(x0,x1):
            i = 4*((y-y0)*(x1-x0)+x-x0)
            result.extend((*apply_pixel(layers,image[i:i+3],x,y,width,height,tick),1.0))
    return result


def admit_work(layers, dispatch, report, policy):
    """Charge the ordered layer loop once per final output pixel, not per ray."""
    if not layers:
        return report
    from film_resources import require
    from film_screen_layers_hlsl import shader_source
    from nwp_package import MAX_BLOB_BYTES
    # At most one balanced track lookup per covering layer; the fixed
    # allowance includes coverage, factor conversion, clamp and RGB arithmetic.
    cost = sum(128 + 32*max(1,len(layer.ticks)).bit_length() for layer in layers)
    total = report["work_units"] + cost
    require("worst pixel iterations with screen layers", total, policy["max_pixel_iterations"],
            "reduce authored layer/key work or adjust the measured film work budget")
    code_bytes = len(shader_source(layers,dispatch.width,dispatch.height).encode("ascii"))
    require("screen-layer generated shader source bytes", code_bytes, MAX_BLOB_BYTES,
            "reuse keys or split the film")
    return dict(report,work_units=total,screen_layer_pixel_work=cost,
                screen_layer_frame_work=cost*dispatch.width*dispatch.height,
                screen_layer_code_bytes=code_bytes)
