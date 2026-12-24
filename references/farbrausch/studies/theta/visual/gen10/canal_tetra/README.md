# Gen10 canal: actual tetra bank and its sampled source demand

The same original `g10tetras` gate as [the canal torus](../canal_torus/README.md)
contains a separate actual tetra owner. This is source-local editable
geometry and texture-input evidence, not a linked Gen10 rendered scene or
an admitted complete retained graph. No staged master or shared engine
files are modified.

## Exact 35 × 15 source geometry

The source stored mesh `mesh.tetra` is cylinder9632 (three sectors, one
vertical section, both caps, bottom origin) → UV TransEx9776 (mask1) →
cap cubic projection10136 → cube selection10536 (mask 0x10100, mode2) →
selected UV TransEx11068 → selected geometry SRT11908 → SmoothAngle12424
→ Store12976. The selected top ring is scaled horizontally to .001 and
height .7199999094; the original six vertices and both caps remain. It is
not a collapsed four-vertex proxy. The source Load154736 feeds material
154964 (`mat.BWTetra`), mesh SRT155228 (+5.289999485 Z), Multiply156108
**35** times (pure Y turn .028599999845), Multiply157268 **15** times (Y turn
.014000000432 and +.849999964 Y), ShadowEnable158616 (0), final 2.25 scale
159584, animated ancestor160428 and event control161928, gate162532
`g10tetras`, Add162704 and Store162760 `scene.generationcanal`. Exact
source records prove the gate intervals [381,415), [415,448), [448,449).
Animated outer transform/event-control bytes are pinned separately; they
are not baked/frozen into this local geometry recipe. The caller scene
uses the same five original Load occurrences proved by the preceding
canal-torus study, not arbitrary synthetic placement owners.

A single 35-count repeat would exceed the stock per-repeat 32 limit. The
actual pure-yaw repeat is factored as seven consecutive copies followed
by five ordered blocks of seven, then the original fifteen outer copies.
The resulting stock `assembly6` interpreter retains the original
last-repeat/earlier-input order (outer index ×35 + inner index), not a
sorted or random replacement, and uses no increased limits. The local
numeric material label 25856 is the pinned original material's **byte
offset**, not a shipping resource ID or historic operator index.

The stock assembly reader verifies 525 placements, eight triangles per
seed, 4,200 triangles, and roundtrips/relocalizes its 696-byte local RPG1
recipe. Independent trigonometric coordinates verify all 3,150 original
vertex positions in ordered placements (maximum observed source-unit
residual 7.2304e−6), the cap/side UV charts including the selected
upper-only translation (max residual 4.47035e−8), nine independent
crease edges and every repeated UV corner. This is source-coordinate
and stock recipe evidence, **not** historical SSE bit parity. Source
operator behavior is documented in the pinned Farbrausch
[mesh implementation](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genmesh.cpp).

An optional reciprocal structural-carrier experiment uses the existing
Arrow structural fixture as a positive, then substitutes only the real
525-placement geometry into that same temporary carrier. The actual
`nodewerkc validate` rejects the latter with `RDL12 visual work capacity`.
The fixture carries its own lit/caster roles and cannot represent a final
Gen10 source view. The refusal is an additional measurable demand, not
proof that every possible minimal owner graph exceeds capacity. No
operator cap, material policy or fixture is weakened to claim admission.

## The actual sampled `tex.BWTetra` is not a single rotated stripe

The source material25856 samples Store22776 `tex.BWTetra`. This is a true
three-input packed15 ADD merge22016 (mode0):

| Source base/brush/affine | Branch semantics | Isolated stock RPI1 recipe |
| --- | --- | --- |
| 17816 →19688 →20788 | black 1024², white GlowRect center(.66,.5), source +.0833-turn affine | 116 B, 13 generated stages |
| 17884 →19788 →20876 | black 1024², white GlowRect center(.338,.5), source −.083-turn affine | 116 B, 13 stages |
| 19620 →20688 | black 1024², white GlowRect center(.5,−.022), wrap1; two actual generated wrap centers | 92 B, 12 stages |

`bw_tetra.source.json` preserves the editable independent stock branch
operands and exact source merge mode; it is **not** a stock combined
program. Each branch separately passes the existing channels15@4 reader,
RPI1 encode/decode and generated stage/role check. Omitting either affine
removes its actual stage; disabling the third branch wrap changes emitted
brush code. The original source calls `Bitmap_Merge` mode0 (ADD) on all
three packed15 values before storage/mip generation. See pinned
[bitmap implementation](https://github.com/farbrausch/fr_public/blob/8c8f82c2ae01133370e649bbc05916e7aceecadd/werkkzeug3/genbitmap.cpp).
The isolated branch store/mip stages do not implement that combined image.

Actual old multipart v2 rejects a three-branch candidate (`image branches:
expected 1..2 rows`), and even the two ordinary rotated 1024² source
branches exceed its parallel scratch-region contract. Its rectangle
schema also lacks the third branch's source wrap field. The stock RPI1
strict reader rejects an extra merge field. We retain those explicit
refusals; the exact three-branch merge is not currently admitted by
these stock forms. Do not silently drop a branch, replace it with a
checker/neutral placeholder, or combine precomputed 8-bit mip images.
Three source 1024² packed15 banks have 3,145,728 pixels / 25,165,824
logical bytes; this sum is not a required concurrent scratch/VRAM peak,
and the later extension needs a real serial-or-parallel lifetime proof.
The local geometry recipe and independent branch bytes (696+116+116+92)
are measurable operands, not an aggregate retained PARM pre-emission
reservation, full scene cost or source execution evidence.

From the repository root with the licensed visual source:

```sh
PYTHONPATH=tools python -O references/farbrausch/studies/theta/visual/gen10/canal_tetra/gated_tetra.py ORIGINAL.k --check-carrier
PYTHONPATH=tools python -O references/farbrausch/studies/theta/visual/gen10/canal_tetra/bw_tetra.py ORIGINAL.k
```

Each extractor compares the canonical checked-in source asset; optional
`--write NEW.json` writes a separate editable copy only. No original
project/audio files distributed. The actual full Gen10 history and
historical source configuration/initial seed/cadence, geometry/material
closure, pre-emission retained parameter/resource budgets, shared design
and linked Gen10 remain HOLD. No CI, native/RTX, visual parity, shipping
or merge qualification. See [Theta attribution and license](../../../../../../../samples/theta/README.md).
