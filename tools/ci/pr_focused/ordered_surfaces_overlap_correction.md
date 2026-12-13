# Source-only correction of the additive-overlap preregistration

**Narrow second-arm observation correction, pending independent disposition.**
The second arm at `2f5dd75ff14f5534e4edfced2a97f5f489ef431f` was held
before dispatch. It has no native acceptance result. The ordinary source,
shader arithmetic, 17 sessions, 35 frames, all other predicates and containment
deadlines remain unchanged. This corrects an incomplete geometry oracle;
it does not reclassify the failed first-arm attempt or relax its fixed samples.

## Invalid original point

At local tick 250434, pixel `(752,272)` is covered by legacy ambient row 24,
triangle 85. Its nominal depth is `0.9871922653549856`, with minimum
barycentric coordinate `0.06355031332726158`. Every one of the seven
additive row-48 instances lies behind it; the least nominal depth gap is
`0.00983780101386389`. The original preregistration inspected only the new
opaque prototype, so its claim that this point excluded all opaque geometry
was false. An ordinary/black-image comparison there cannot establish the
intended visible overlap.

The existing receipt and independent finding remain retained. The corrected
module explicitly rejects this old point; it is not silently treated as an
equivalent passing sample.

## Replacement selected from complete source geometry

The full graph remains
`18c9109b947e719fa214a68fc94f0e7ca20179ced9d9803fd0570ae98ebbfc74`.
The replacement uses only its canonical source geometry, camera and material
mapping. No captured RGBA value participates in selection or admission.
Selection scans the same 16-pixel grid in row-major order inside the actual
viewport `(240,0,1440,1080)`. The first admitted point is **`(1568,240)` at
local tick 250434**. Admission thereafter recomputes this exact frozen point
and the two declared instance/triangle identities; it never searches again.

| Source row / instance / triangle | Minimum nominal barycentric coordinate | Wrapped source-spot radius | Nominal D32 depth |
| --- | ---: | ---: | ---: |
| 48 / 0 / 455 | 0.042731970004939224 | 0.14700944454463483 | 0.996106162382151 |
| 48 / 5 / 569 | 0.046711660486105144 | 0.13600023397967453 | 0.9961408534196421 |

The original strict criteria remain: minimum barycentric coordinate greater
than `.025`, source-spot radius below `.16`, and exclusion of every ordinary
camera-depth-writing triangle with the original `.01` barycentric margin.
The complete inventory is legacy ambient rows 24 and 25 plus opaque rows
44 through 47, containing 8,264 source triangles. Homogeneous clipping is
performed before perspective division. Ambient/opaque back-face culling and
the additive double-sided state follow their original row states. Each row
has a separate exclusion receipt, including clipped front fragments.

| Camera-depth row | Largest minimum barycentric coordinate across its projected front fragments |
| ---: | ---: |
| 24 | -0.5345465572106838 |
| 25 | -1.5616535209428517 |
| 44 | -52.32869720451642 |
| 45 | -72.87661504467587 |
| 46 | -40.08496112781049 |
| 47 | -270.52157979730544 |

These are nominal source-geometry margins, not a universal raster precision
certificate. The same ordinary native frame/control comparison remains the
actual adapter observation.

## Bind the image and the observable contribution

Both selected layers belong to row 48, prototype 3, batch 4, material 221,
source pass 0, image index 2 and retained image resource 23. The material
input `texture_add` resolves to `sparkles0`, a 512 by 512 image. Its one
circle has center `(0.5,0.5)`, radius `(0.25,0.25)`, RGBA `(11,11,51,255)`
and positive power/alpha. The module asserts this mapping from the actual
source and draw table; it does not guess an image ordinal from the row name.

The existing background-disabled source changes only that image's RGB to
zero. At the frozen replacement pixel, require every ordinary RGB component
to be at least its black-image-control component and at least one to be
strictly greater. Source admission requires two distinct visible additive
instances before this comparison. Zero contribution or an occluded source
point cannot satisfy the combined gate. The source verifier still binds all
ordinary and control shaders, packages, full INIT words, actual reader,
adapter, clock and retired readback identities independently.

## Exact evidence and scope

The new disposable module is `ordered_surfaces_source_geometry.py`, SHA-256
`5e4ae176239359b216c015e39e1d4575493eb4822dec13ae88ad91c2a6b60901`.
Its source-only admission receipt is
`bc849817bddf2a30f10c1a4f57b60b2746ae50acdacd22e3ea7846e4c4271d4b`.
The check receipt is
`ada6005b07eca8ee10c6e0fa3a9b84960bb757b5d8f18f61e1b3154ce8d99628`.
It rejects omitted legacy ownership, changed row state, changed INIT position
or index words, a nonfinite normal, an incomplete INIT pair, the obsolete
overlap point and a wrong image mapping. A separate control exercises
homogeneous clipping, ambient winding and additive double-sided behavior.

The same module also independently enumerates the first arm's complete
nominal depth owners from actual source INIT. All 54 owner identities match
the retained independent diagnosis; maximum nominal depth difference is
`2.220446049250313e-16`. That receipt is
`75e815d62e4ae94ffd86b8c5afdd62194dbd9503627c28285b6dca9e232432b8`.
It supports the already approved owner correction; it does not replace the
new exact native full/isolated D32 comparisons or the original eight-layer
`2*A + abs(observed-nominal) <= 3e-6` gate.

The first arm's six crops and 54 pixels remain byte-for-byte unchanged.
Its reviewed 66-frame correction and the second arm's unchanged 35-frame
inventory use the existing explicit focused dispatcher and bounded owners.
No shipping renderer, source, shader or package semantic changes in this
observation correction. Both native arms and independent receiving must
pass before full-source adoption; exact final reviews and Ready CI remain
required before integration.
