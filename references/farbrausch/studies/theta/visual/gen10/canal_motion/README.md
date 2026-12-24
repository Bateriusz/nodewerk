# Authentic Gen10 gated torus/tetra source-local animation

These are the original **visual** animation controls of the stock source
owners in [canal_torus](../canal_torus/README.md) and
[canal_tetra](../canal_tetra/README.md). Nothing in this study uses audio
samples, waveform analysis or soundtrack material. The named `basspound`
spline below is six authored scalar knots per visual lane, not audio
content. The original source project is only read locally, not redistributed.
No linked duration, full Gen10 history, actual render, world-scene admission,
shared code or shipping change is implied.

## Exact source owner and scoped register restoration

Original root534 (byte68272) calls Nop68152, saving frame beat B from
register0 to register15. Each active source scene event sets its own local
phase. The two actual canal shape owners feed Add161728 → Nop161928 →
`g10tetras` event gate162532 → source Store162760. Unlike ordinary Gen9
camera pulse, this Nop **changes** global beat register15 only inside its
subtree; the original Exec handler restores the variable stack after
execution. The source [animation graph compiler](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/werkkzeug.cpp#L4770-L5040)
connects boxes immediately above by overlapping width, sorts left-to-right,
and emits the automatic arithmetic when a nominally zero-input box has
one predecessor. The actual Nop grid is not a simple `select+phase*select`.
The two live paths are `(B−t)*Select` and `t*(1−Select)`, added and stored
in all lanes of register15:

```
R = (B - t) * Select + t * (1 - Select)
```

All source arithmetic is staged with original binary32 operand order;
`t` is event-local, **not** normalized full-film time. Source event handling
([KOp::ExecEvent and Exec_Misc_Event](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/kdoc.cpp))
sets event variables, but `KEF_NOTIME` leaves the enclosing event's phase
in register0. Exact input events, raw flags/Select and identity event
matrices are pinned in `source.json` along with all five original visual
VM grids and original visual spline keys:

| Child active beat interval | Local phase actually inherited or set | Select |
| --- | --- | --- |
| [381,415) | source `g10tetras`, flag0, [381,415) | 6 |
| [415,416) | flag1 NOTIME, enclosing generation10 [352,416) | 6 |
| [416,448) | same child flag1, enclosing generation10b [416,448) | 6 |
| [448,449) | child flag1, enclosing Event49 Select147108 rewrites var0 to `.95 + .05*frac(B)` before both writer branches | 13 |

The Event49 Select147108 is part of the actual nested execution ancestry: it
uses the saved five-op VM to store var0 for both the recalled travel writer
and the distinct 1024 writer, then restores it on exit. Direct viewport
143744 and 1024 viewport144464 share source Add143532, but have different
target size flags; the Select override is not the raw Event49 local phase.
The omission negative at first final-window tick9349566 distinguishes
actual R=5800.25048828125 from the incorrect raw-phase R=5823.99951171875.

Source torus160156 has opcode0x10 **INVERT**, not sine. Its Y turn is
`(1−R/16)*.4`; other rotation/scale remain unchanged. The source
tetra160428 writes Y turn `−.4*R/16`. Its original scale X/Z are
`1 − .1 * authored_visual_spline_X/Z(frac(R/2))`; Y scale stays one.
The source spline has three six-knot linear lanes, but Y is not stored by
the source mask. The root/child event matrices, curve header, end bounds,
source VM field masks and every connected/load path are checked, including
all five actual named canal view loads. No curves were inferred from
missing music or actual sound playback.

## Stock editable source-local track controls

We convert the exact source-local Y turns into degree tracks using a
constant integer-turn rebase per actual half-open event-parent interval.
This preserves orientation modulo whole turns and stays within the
existing Common ±3600° input bounds. No whole-turn interpolation is
claimed across a source event: both sides of each 415/416/448 boundary
have explicit adjacent integer-sample keys. The guard at the half-open end
copies the last active source value; it is **not** a new active sample.
These are source-local pose tracks before original outer scene transforms
and before reflected-X world conversion; no substitute camera or scene is
created to make them renderable. The eventual actual retained draw path
and world-space composition must use these source transforms, not freeze
or alter them.

The exact integer 48 kHz source timing uses floor(tick ×5888/1875) for
16:16 beat counter; original active interval [7,951,305,9,370,435) contains
1,419,130 integer samples. The independent graph interpreter consumes all
saved VM rows (no ignored connected source instructions) and agrees exactly
with vectorized binary32 source evaluation at 3,719 controls including both
neighbors of 1,776 visual ramp/curve interval changes and source event
boundaries. It is not a statement that every audio sample is a displayed
frame; actual presentation cadence is unknown.

The compact deterministic emitter makes **895** torus / **891** tetra ordinary rotation keys
and **2277** ordinary X/Z scale keys, each including guard. All
integer samples compared against the source vector law: max torus rotation
error .00997341°, tetra .00999954°, scale .000499016. Ordinary stock
`nw13_scene` typed-track parser/evaluator accepts every track/key and
explicit source boundary control. Relative to the actual stock geometry
radial bounds 13.24638 and 12.50303 source units, a conservative local
orientation/scale displacement bound after 1/16 conversion is
.00014412 and .00052640 Common units, respectively (before full world
composition or projection). This is an all-source-tick track bound, not a
pixel or source video comparison. The exact source law remains in the
editable compact `source.json`; the optional emitted editable track JSON
is 340,545 canonical bytes (excluding its final LF) with deterministic
hash recorded in `motion.receipt.json`. There is no retained pose-bank
admission claim or increased limit from this stock track proof.

Run from the repository root with the owner-authorized licensed visual
source and NumPy installed:

```sh
PYTHONPATH=tools python -O references/farbrausch/studies/theta/visual/gen10/canal_motion/animation.py ORIGINAL.k
PYTHONPATH=tools python -O references/farbrausch/studies/theta/visual/gen10/canal_motion/animation.py ORIGINAL.k --write-tracks NEW-MOTION-TRACKS.json
```

The script independently re-extracts the exact original compact control
record, checks stock track reader/evaluator and reproducible receipt.
`--write-tracks` materializes the editable controls in a separate new file;
`--write-receipt NEW.json` makes an independent receipt. Neither overwrites
an existing file. Actual time, scene material/texture, history seed and
cadence, pre-emission resource budgets and full typed master HOLD are
unchanged. No native/RTX/CI/merge qualification. See [Theta attribution and license](../../../../../../../samples/theta/README.md).
