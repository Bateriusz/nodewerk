# Latchkey Protocol and Umbra Relay: visual reauthoring

Both native delivery targets use the updated productions in place:
`nw15.latchkey` (74 s) and `nw15.umbra` (76 s). The original films and their
measurements are preserved at [the parent revision](https://github.com/Bateriusz/nodewerk/tree/7e8191f069b463b7fee78fb3257a2a7eb081ca58/productions/nw15).
The new sources are not additional distribution variants. Each still goes
through the existing import, package and native Windows delivery path.

| Production | Visible changes | Representative review ticks |
| --- | --- | --- |
| Latchkey Protocol | An industrial ferry with distinct panels, ports and exhaust, a spatial hotel interior with lit thresholds and fixtures, layered clothing and facial geometry, and clearer posing through the door, corridor and escape sequence. | 5.4 s ferry, 13.74 s arrival, 21.16 s boot/door, 26.5 s suite, 55.592 s corridor |
| Umbra Relay | The freighter's light ceramic cargo shells, separate panels/latches and twin throats are distinct from the intercepting craft's dark cowl, narrow intakes and central bell. Cleaved ore, foreground spall and stars add depth; the relay has a segmented body and fitted service hardware. Baked flight rails pass through waypoints without applying separate ease-to-stop curves at each point. | 5 s freighter, 14.5 s intercept, 43.78/44.73/45.7 s fracture progression, 65.5 s approach |

The shapes are original public v1 geometry operations, assembled materials and
lights, not external meshes, photographs, recordings or a shader/viewer for
one fixture. The frozen/reversed action and independent camera in Latchkey,
the four moving fragments in Umbra, the original titles/endings and the
48 kHz cue assignments are retained. The two original score documents are
unchanged byte-for-byte. The recipes move and light some cameras/subjects
differently; an old/new frame comparison is matched by **story time**, not
identical camera or a benchmark of one variable.

Source quality is still bounded by the current renderer. For example, the
canopies use opaque shaped geometry and smooth shaded material, not true
refractive glass; the thrust/exhaust shapes are stylized; faces are constructed
as rigid procedural pieces, not deforming skin or performance capture. The
higher step allowance and small bloom kernel are intentional authored quality
settings, not evidence of sustained physical playback performance.

The earlier four-second NW-15A scalability studies remain historical fixtures.
Their optional authoring-side regeneration reads a
[small input seed](../../fixtures/film-scale/fragment-source.v1.json), extracted
from the actual NW-15 Git blobs at `b2ab899ccff1d08ac3d682a5a3883012d1ce3c55`.
The seed records each original byte digest and contains only the selected object
and solid definitions, material and instrument inputs, and relevant settings.
No full prior production or binary is included. This keeps the original study
outputs byte-identical without using active productions, Git history or network
access when regenerating them.

## Review and verification

- Regenerate or verify checked-in editable assets using
  `python tools/nw15/author.py --check latchkey umbra`.
- `python -m pytest -q tests/test_nw15_productions.py` checks both full HD
  targets, cue/transport boundaries, contact tests, real shared package
  structure and before/after model comparison paths.
- For a low-resolution portable diagnostic, run
  `python tools/nw15/evidence.py preview umbra build/umbra-cpu --width 192 --seconds 5 14.5 44.73 65.5`.
  Run the same command with the named Latchkey ticks for that film.
- Use the ordinary `current-production-<tested-merge-SHA>` delivery when CI is
  green. Check the linked executable, package, shader and score receipts
  before comparing real native readback at the representative ticks above.
  CPU previews and Linux compilation are not a native Windows capture.
- Physical RTX 4060 Ti, display pacing and WASAPI qualification are deferred
  until NW-19. No physical or artistic acceptance transfers from the originals.
