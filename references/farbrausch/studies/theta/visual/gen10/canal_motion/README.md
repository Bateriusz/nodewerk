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
`t` is event-local, **not** normalized full-film time. The original source
project header is format **13**. [WerkDoc::Read](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/werkkzeug.cpp#L6304-L6346)
reads word3 as runtime Select and word6 as the editor's Line; only format14+
serializes Flags. [KEvent::Init and KOp::ExecEvent](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/kdoc.cpp#L679-L714)
initialize Flags to zero and set var0 to StartInterval plus clamped local
phase times EndInterval minus StartInterval, var3 to runtime Select.
Every actual child has Flags0; no child inherits NOTIME. The actual interval
fields follow the identity SRT and empty spline name. Six exact source
records and all five original visual VM grids are pinned in `source.json`.

| Actual child interval | Stored StartInterval / EndInterval | Runtime Select | Editor Line | Result R |
| --- | --- | --- | --- | --- |
| [381,415) | 415 / 415 | 0 | 6 | 415 |
| [415,448) | 0 / 0 | 1 | 6 | B |
| [448,449) | 0 / 1 | 1 | 13 | B−child local phase (448) |

Parent Event0, Event40 and Event49 each have Flags0, runtime Select0 and
0 / 1 interval. Event49 Select147108 rewrites **parent** var0 to
`.95+.05*frac(B)` before both recalled writer branches, but the actual
child ExecEvent then replaces var0/var3 and restores parent variables on
exit. Thus the override still affects the parent camera/Crashzoom, not the
canal child pose. The regression explicitly rejects the previously wrong
UI-line-as-Select/word3-as-flags interpretation. At first final-window
tick9349566 correct R=448 versus prior incorrect 5800.25048828125; disabling
parent override yields the exact same corrected child pose at all selected
boundaries. The prior 3,719-control receipt and its derived tracks are
superseded, not historical display evidence.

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
with vectorized binary32 source evaluation at 483 controls including both
neighbors of 149 visual ramp/curve interval changes and source event
boundaries. It is not a statement that every audio sample is a displayed
frame; actual presentation cadence is unknown.

The compact deterministic emitter makes **9** torus / **9** tetra ordinary rotation keys
and **139** ordinary X/Z scale keys, each including guard. All
integer samples compared against the source vector law: max torus rotation
error .000504329°, tetra .000601922°, scale .000384543. Ordinary stock
`nw13_scene` typed-track parser/evaluator accepts every track/key and
explicit source boundary control. Relative to the actual stock geometry
radial bounds 13.24638 and 12.50303 source units, a conservative local
orientation/scale displacement bound after 1/16 conversion is
.000007288 and .000308710 Common units, respectively (before full world
composition or projection). This is an all-source-tick track bound, not a
pixel or source video comparison. The exact source law remains in the
editable compact `source.json`; the optional emitted editable track JSON
is 16,544 canonical bytes (excluding its final LF) with deterministic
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
