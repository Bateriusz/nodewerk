"""Typed, source-side window driver for the prepared Common bank proof.

This is not a package reader. The caller must pass the selected ordinary
production clip, its validated raster and existing record-sized visit budget.
No camera controls, cut ownership, projection, or stock lowering are changed.
"""

from bisect import bisect_left
from dataclasses import dataclass
from fractions import Fraction
from functools import cached_property, lru_cache
from math import comb, factorial
from operator import attrgetter
import struct

import film_camera_bank as bank
import film_camera_bank_proof as proof
from film_wire_numeric import fp32, valid_lens


@dataclass(frozen=True)
class _Poly:
    """Exact power coefficients on one common interval parameter s in [0,1]."""

    coefficients: tuple[Fraction, ...]

    @classmethod
    def make(cls, coefficients):
        first = list(coefficients)
        while len(first) > 1 and not first[-1]:
            first.pop()
        return cls(tuple(first))

    @classmethod
    def constant(cls, value):
        return cls((Fraction(value),))

    def __neg__(self):
        return _Poly(tuple(-value for value in self.coefficients))

    def __add__(self, other):
        a,b = self.coefficients,other.coefficients
        result = [Fraction(0)]*max(len(a),len(b))
        for i,v in enumerate(a):
            result[i] += v
        for i,v in enumerate(b):
            result[i] += v
        return _Poly.make(result)

    def __mul__(self, other):
        a,b = self.coefficients,other.coefficients
        result = [Fraction(0)]*(len(a)+len(b)-1)
        for i,x in enumerate(a):
            for j,y in enumerate(b):
                result[i+j] += x*y
        return _Poly.make(result)

    @cached_property
    def bounds(self):
        # Bernstein control hull is an exact outward enclosure; a moving
        # rail shared by eye and target cancels before either is boxed.
        n = len(self.coefficients)-1
        controls = [sum(Fraction(comb(j,k),comb(n,k))*self.coefficients[k]
                        for k in range(j+1)) for j in range(n+1)]
        return proof._Range(min(controls),max(controls))


@dataclass(frozen=True)
class _Curve:
    nominal: _Poly
    error: Fraction = Fraction(0)

    @classmethod
    def from_control(cls, source):
        exact = bank._ratio(source)
        try:
            packed = bank._ratio(fp32(float(exact)))
        except (OverflowError, struct.error) as error:
            raise bank.CameraBankError("camera bank control is not finite binary32") from error
        return cls(_Poly.constant(packed), abs(exact-packed))

    @property
    def lane(self):
        return proof.CameraLane(self.nominal.bounds.low,self.nominal.bounds.high,self.error)

    def _ftz_error(self):
        return self.error + proof._ftz_loss(self.nominal.bounds.widen(self.error))

    def __neg__(self):
        return _Curve(-self.nominal,self.error)

    def __add__(self, other):
        poly = self.nominal + other.nominal
        allowed = proof._with_rounding(poly.bounds,self._ftz_error()+other._ftz_error())
        return _Curve(poly, allowed.error)

    def __sub__(self,other):
        return self + (-other)

    def __mul__(self, other):
        a,b = self._ftz_error(),other._ftz_error()
        error = a*other.nominal.bounds.magnitude + b*self.nominal.bounds.magnitude + a*b
        poly = self.nominal * other.nominal
        return _Curve(poly,proof._with_rounding(poly.bounds,error).error)


def _literal(value):
    return _Curve(_Poly.constant(value))


def _weight(start,stop,a,b,smooth):
    # The integer division domain here is the same as trackAt/cameraAt.
    # Unlike bankSegmentPhase, the stock alpha is *not* shader-clamped.
    if not start <= a <= b <= stop or stop <= start:
        raise bank.CameraBankError("camera bank encountered an invalid stock alpha interval")
    span = stop-start
    poly = _Poly.make((Fraction(a-start,span),Fraction(b-a,span)))
    alpha = _Curve(poly,poly.bounds.magnitude*bank._ALPHA_ROUNDOFF)
    if not smooth:
        return alpha
    return (alpha*alpha)*(_literal(3)-_literal(2)*alpha)


def _lerp(left,right,alpha):
    # Captures both compiled split and contracted mad forms. The exact
    # nominal polynomial can cancel common motion; roundoff stays charged
    # for the actual eye and target before their independent subtraction.
    return left + (right-left)*alpha


def _controls(values):
    return tuple(map(_Curve.from_control,values))


def _track(base, track, a, b):
    if track is None:
        return _controls(base)
    keys = track.keys
    if a <= keys[0].tick:
        if b > keys[0].tick:
            raise bank.CameraBankError("camera bank window crosses the first stock key")
        return _controls(keys[0].value)
    if a >= keys[-1].tick:
        return _controls(keys[-1].value)
    # First right endpoint is significant: an interior step key retains the
    # previous row at exactly its tick, whereas final clamp owns its exact tick.
    r = bisect_left(keys,a,lo=1,key=attrgetter("tick"))
    left,right = keys[r-1],keys[r]
    if b > right.tick or b >= keys[-1].tick:
        raise bank.CameraBankError("camera bank window crosses a stock key")
    if right.interpolation == "step":
        return _controls(left.value)
    w = _weight(left.tick,right.tick,a,b,right.interpolation == "smoothstep")
    return tuple(_lerp(o,n,w) for o,n in zip(_controls(left.value),_controls(right.value),strict=True))


def _shot_vectors(shot,a,b):
    return (_track(shot.position,shot.position_track,a,b),
            _track(shot.target,shot.target_track,a,b))


def _forward(shot, prior, a, b):
    eye,target = _shot_vectors(shot,a,b)
    if prior is not None:
        old_eye,old_target = _shot_vectors(prior,a,b)
        w = _weight(shot.start_tick,shot.start_tick+shot.transition_ticks,a,b,
                    shot.transition == "smoothstep")
        eye = tuple(_lerp(o,n,w) for o,n in zip(old_eye,eye,strict=True))
        target = tuple(_lerp(o,n,w) for o,n in zip(old_target,target,strict=True))
    return tuple((t-e).lane for e,t in zip(eye,target,strict=True))


def _trig_at(value, odd):
    # On [0, pi/2], the alternating Taylor tails decrease by this order.
    # Retain exact rational remainder, not a platform-libm tolerance.
    n = 12
    offset = int(odd)
    series = sum(Fraction((-1)**k,factorial(2*k+offset))*value**(2*k+offset) for k in range(n))
    next_sum = series + Fraction((-1)**n,factorial(2*n+offset))*value**(2*n+offset)
    return proof._Range(min(series,next_sum),max(series,next_sum))


# Corresponds to the rounded constant in actual Common SM6.0 DXIL. The
# compiled program still uses Tan opcode 14; DXIL 1.8.2407 specifies the
# result classes, not an absolute/relative Tan precision allowance.
# https://github.com/microsoft/DirectXShaderCompiler/blob/v1.8.2407/docs/DXIL.rst#tan
_TAN_CONVERTER = bank._ratio(fp32(0.008726646259971648))


@lru_cache(maxsize=32)
def _stock_aspect(fov, aspect, near, far):
    packed = tuple(map(fp32,(fov,aspect,near,far)))
    if not valid_lens(*packed):
        raise bank.CameraBankError("camera bank requires the valid stock packed lens")
    value = _Curve.from_control(aspect).lane.actual
    return value.low,value.high


@lru_cache(maxsize=32)
def reference_tangent_bounds(fov):
    """Enclose mathematical tan at both source and rounded stock half-FOV.

    This is useful for source/reference tests. It does NOT certify the
    returned stock DXIL Tan value: the installed compiler emits opcode 14,
    not the optional documented approximation with separate sin/cos/div.
    """
    ratio = proof._Range(proof._TAU.low/720,proof._TAU.high/720)
    error = max(abs(_TAN_CONVERTER-ratio.low),abs(_TAN_CONVERTER-ratio.high))
    angle = (_Curve.from_control(fov) *
             _Curve(_Poly.constant(_TAN_CONVERTER),error)).lane.actual
    if not 0 < angle.low <= angle.high < proof._TAU.low/4:
        raise bank.CameraBankError("camera bank cannot certify the mathematical half-FOV domain")
    # Positive sin increases and positive cos decreases over this interval.
    sine = (_trig_at(angle.low,True).low,_trig_at(angle.high,True).high)
    cosine = (_trig_at(angle.high,False).low,_trig_at(angle.low,False).high)
    if sine[0] <= 0 or cosine[0] <= 0:
        raise bank.CameraBankError("camera bank cannot bound the positive mathematical tangent")
    return proof._floor(sine[0]/cosine[1]),proof._ceil(sine[1]/cosine[0])


def _phase(track,a,b):
    if track is None:
        return proof.PhaseBand.fixed(0)
    r = bisect_left(track.keys,a,lo=1,key=attrgetter("tick"))
    before,after = track.keys[r-1:r+1]
    return proof.PhaseBand.segment(before,after,a,b)


@dataclass(frozen=True)
class CertifiedWindow:
    shot_index: int
    start_tick: int
    end_tick_inclusive: int
    bound: proof.BankFrameBound


@dataclass(frozen=True)
class CertifiedTrack:
    visits: int
    window_count: int
    worst_orientation_error_sq_1080p: Fraction


def _boundaries(shot,prior,track,first,last):
    events = {first,last+1}
    if prior is not None:
        events.add(max(first,min(last+1,shot.start_tick+shot.transition_ticks)))
    reads = [(shot,last)]
    if prior is not None:
        reads.append((prior,min(last,shot.start_tick+shot.transition_ticks-1)))
    for s,limit in reads:
        for v in (s.position_track,s.target_track):
            if v is not None:
                for key in v.keys:
                    events.update(t for t in (key.tick,key.tick+1) if first < t <= limit)
    if track is not None:
        for key in track.keys:
            events.update(t for t in (key.tick,key.tick+1) if first < t <= last)
    return sorted(events)


def certify_camera_windows(scene, tracks, extent, *, tangent_ranges, visit_budget,
                           first_tick=0, last_tick=None, observe_window=None):
    """Cover every reachable local integer tick of the resolved ordinary clip.

    `tracks` maps stock shot indices to canonical bank tracks; absent rows use
    phase zero through the same proof. The caller must enforce the supported
    topology and bind `extent` and the reachable closed range to the actual
    selected output. `tangent_ranges` are separately proven positive bounds
    per selected shot, not scene metadata or implicitly reference tan. The
    current stock DXIL Tan is not qualified by `reference_tangent_bounds`.
    The default covers the standalone final terminal pose.
    The existing camera/scene record-sized visit budget is supplied, not an
    extra time, angle, shot-count, or key-count policy. Per-window results
    may be streamed to a proof observer; production validation needn't keep
    a list of all certified windows in memory.
    """
    if not scene.contiguous_shots or not scene.shots:
        raise bank.CameraBankError("camera bank requires ordinary contiguous stock shots")
    end = bank._tick(scene.duration_ticks)
    first_tick = bank._tick(first_tick)
    last_tick = end if last_tick is None else bank._tick(last_tick)
    if not first_tick <= last_tick <= end:
        raise bank.CameraBankError("camera bank reachable range is outside the clip")
    if type(visit_budget) is not int or visit_budget <= 0:
        raise bank.CameraBankError("camera bank requires the existing positive visit budget")
    if not tracks:
        raise bank.CameraBankError("camera bank requires at least one typed track")
    for index,keyed in tracks.items():
        if type(index) is not int or not 0 <= index < len(scene.shots) or type(keyed) is not bank.BankTrack:
            raise bank.CameraBankError("camera bank track does not bind a stock shot")
        shot = scene.shots[index]
        if (keyed.start_tick,keyed.end_tick) != (shot.start_tick,shot.end_tick):
            raise bank.CameraBankError("camera bank track must anchor the actual stock shot")

    next_tick,visits,count,maximum = first_tick,0,0,Fraction(0)
    for i,shot in enumerate(scene.shots):
        a,b = max(first_tick,shot.start_tick),min(last_tick,shot.end_tick-(i+1 != len(scene.shots)))
        if a>b:
            continue
        predecessor = scene.shots[i-1] if i and shot.transition != "cut" and shot.transition_ticks else None
        transition = shot.start_tick+shot.transition_ticks
        active_old = predecessor if a < transition else None
        track = tracks.get(i)
        if i not in tangent_ranges:
            raise bank.CameraBankError(f"camera bank shot {i}: no independently bounded tangent")
        tangent = bank._positive_interval(tangent_ranges[i])
        aspect = _stock_aspect(shot.fov_degrees,shot.aspect,shot.near,shot.far)
        up = tuple(c.lane for c in _controls(shot.up))
        events = _boundaries(shot,active_old,track,a,b)
        for lo,hi in zip(events,events[1:]):
            queue = [(lo,hi-1)]
            while queue:
                a,b = queue.pop()
                visits += 1
                if visits>visit_budget:
                    raise bank.CameraBankError(f"camera bank shot {i} tick {a}: existing proof visit budget exhausted")
                prior = active_old if a < transition else None
                try:
                    bound = proof.certify_bank_frame(extent,tangent,aspect,
                                                      _forward(shot,prior,a,b),up,_phase(track,a,b))
                except bank.CameraBankError as error:
                    if a == b:
                        raise bank.CameraBankError(f"camera bank shot {i} tick {a}: {error}") from error
                    split = (a+b)//2
                    queue.extend(((split+1,b),(a,split)))
                    continue
                if a != next_tick:
                    raise bank.CameraBankError("camera bank windows do not cover the actual selected clock")
                next_tick = b+1
                count += 1
                maximum = max(maximum,bound.orientation_error_sq_1080p)
                if observe_window is not None:
                    observe_window(CertifiedWindow(i,a,b,bound))
    if next_tick != last_tick+1:
        raise bank.CameraBankError("camera bank windows do not cover the actual selected clock")
    return CertifiedTrack(visits,count,maximum)


@dataclass(frozen=True)
class BankCueObservation:
    """Independent candidate identity; scene_bytes is the *bound* diagnostic v5."""
    child_sha256: str
    clock: tuple[int, int, int]
    extent: tuple[int, int]
    scene_resource: int
    scene_bytes: bytes


def certify_linked_bank_windows(parent, ordinal, raw_bank, observed, *, observe_window=None):
    """CPU proof for one ordinary linked saved child at its authored extent.

    Replay the stock parent selection, not the candidate's camera or metadata.
    Compare the isolated v5 bytes to that v1 core + its authored canonical tail.
    The tangent belongs only to the proposed Bank primary, NOT stock DXIL Tan.
    Nothing here authenticates a sealed program, schedules v5, or enables it.
    """
    import json
    from dataclasses import replace
    import film_camera_bank_source as source
    import film_camera_bank_tangent as tangent
    import film_camera_bank_wire as wire
    import film_scene_table as table
    import nw03_compiler as compiler
    import nw13_film as film
    import nw20_composition as composition
    import nw20_whole_film as whole

    def require(ok, message):
        if not ok:
            raise bank.CameraBankError("camera bank proof: " + message)

    authored = composition.read(parent)
    require(not whole.uses_reference_lowering(parent) and authored.credit is None,
            "requires ordinary linked source without reference promotion or coda")
    require(type(ordinal) is int and 0 <= ordinal < len(authored.clips), "invalid cue")
    clip = authored.clips[ordinal]
    require(set(clip.sources) == {"graph"} and observed.child_sha256 == clip.sources["graph"],
            "wrong saved source graph")
    extent = (authored.width, authored.height)
    clock = (clip.start, clip.end, clip.local_start)
    def exact_ints(value, expected):
        return type(value) is tuple and all(type(x) is int for x in value) and value == expected

    require(exact_ints(observed.clock, clock), "wrong selected presentation/local clock")
    require(exact_ints(observed.extent, extent), "wrong authored raster")
    child, errors = compiler.parse_graph_text(clip.graph, source_name=clip.target)
    require(child is not None and not errors, "invalid saved film")
    root, = compiler._reachable_shader_roots(child)  # composition.read checked the Present chain
    (args, dispatch, _) = film.admit_film(child, root, portable_scene=True)
    _, _, _, scene, settings, emitter = args
    require(dispatch.profile == "production-v1" and dispatch.extent == extent and emitter is None
            and not film.history.read_feedback(child)
            and not any((scene.film_surfaces, scene.film_media, scene.film_solid_surfaces,
                         scene.film_projected_surfaces, scene.film_screen_layers)),
            "requires the ordinary particle-free prepared camera")

    declared = source.read(raw_bank)
    require(bool(declared.banks), "requires opt-in source")
    plain = declared.document
    plain["version"] = 1
    for camera in plain["cameras"]:
        for shot in camera["shots"]:
            shot.pop("bank_track", None)
    canonical = lambda obj: json.dumps(obj, sort_keys=True, allow_nan=False, separators=(",", ":"))
    require(canonical(plain) == canonical(json.loads(root.params["scene"][0])),
            "bank declaration does not match the selected stock scene")
    tracks = declared.bind(replace(scene, source=declared.document))

    # Obtain the actual selected scene SRV/clock/entries from ordinary lowering
    # (including earlier clips with different numbers of passes). Never infer
    # a camera row, shader slot, or table from the candidate's claimed ordinal.
    _, params, _, frame, _, shaders, _ = whole.lower_program(
        parent, authored, whole.overlay_atlas(authored, extent), extent)
    selects = [i for i, op in enumerate(frame) if op.opcode == "frame.select_cue"]
    block = frame[selects[ordinal]:selects[ordinal+1] if ordinal+1 < len(selects) else len(frame)]
    values = lambda op: tuple(arg.value for arg in op.operands)
    require(values(block[0]) == clock, "scheduled clock does not match saved source")
    block = block[:next(i for i, op in enumerate(block) if op.opcode == "frame.global_clock")]
    roles = tuple(shaders[values(op)[-1]-1].entry_point for op in block if op.opcode == "frame.dispatch")
    require(roles == ("FilmPrepare", "FilmRefit", "CSMain"), "not the stock prepared draw")
    bindings = [values(o)[2] for o in block
                if o.opcode == "frame.set_descriptor_table" and values(o)[:2] == (2, "cbv_srv_uav")]
    require(type(observed.scene_resource) is int and bindings == [observed.scene_resource], "wrong selected scene binding")
    core, = (p.value for p in params if p.parameter_id == bindings[0] and p.type == "film_scene_v1")
    require(table.validate(core), "invalid selected stock scene table")
    tail = wire.encode_tail(core, tracks)
    require(type(observed.scene_bytes) is bytes and
            observed.scene_bytes == core[:4] + struct.pack("<I", wire.BANK_VERSION) + core[8:] + tail,
            "wrong selected stock core or canonical bank tail")
    _, start, count = wire._core(memoryview(core), wire.NFS_CORE_VERSION)
    require(count == len(scene.shots), "wrong packed shot count")
    tangent_ranges = {}
    first = clip.local_start
    last = first + clip.end - clip.start - 1
    for i, shot in enumerate(scene.shots):
        if shot.start_tick > last or shot.end_tick <= first:
            continue  # unreachable shot, not a bound for this cue
        row = table.SHOT.unpack_from(core, start + i*table.SHOT.size)
        packed_lens = row[13:17]
        require(packed_lens == tuple(map(fp32,(shot.fov_degrees,shot.aspect,shot.near,shot.far))),
                "packed lens differs from selected shot")
        aspect = _stock_aspect(shot.fov_degrees,shot.aspect,shot.near,shot.far)
        tangent_ranges[i] = tangent.certify_bank_tangent(packed_lens[0], aspect).tangent_range
    rendering = settings["rendering"]
    visits = max(1,min(film.film_resources.policy(rendering)["max_scene_bytes"],
                       film.nwp.MAX_BLOB_BYTES)//table.KEY.size)
    return certify_camera_windows(scene, tracks, extent, tangent_ranges=tangent_ranges,
                                  visit_budget=visits, first_tick=first, last_tick=last,
                                  observe_window=observe_window)
